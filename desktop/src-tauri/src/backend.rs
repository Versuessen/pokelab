//! The local lab engine: PokeLab's Python backend, run on this computer.
//!
//! First start (or after an app update):
//!   1. copy the bundled backend (resources/backend) into the data folder
//!      (Linux ~/.local/share/PokeLab, Windows %LOCALAPPDATA%\PokeLab),
//!      keeping everything the user owns: config/current.yaml, teams, data,
//!      reports, installed engines;
//!   2. with the bundled `uv`, install a private Python and a virtualenv in
//!      that folder and the backend's few Python dependencies.
//! Every start: launch `python pokelab.py api` on 127.0.0.1 with a random
//! token and forward the window's requests to it (`api_request`). The webview
//! itself never opens network connections.

use std::collections::VecDeque;
use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::Duration;

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager};

const PYTHON_VERSION: &str = "3.12";
const LOG_LINES: usize = 400;

/// Files the app owns and replaces on every update.
const MANAGED: &[&str] = &[
    "pokelab", "pokelab.py", "requirements.txt", "setup", "scripts", "docs",
    "config/default.yaml", "VERSION", "README.md", "LICENSE",
];
/// Files the user may edit: copied only when missing.
const SEEDED: &[&str] = &["config/pools", "config/constraints", "teams"];

#[derive(Clone, Serialize, Default)]
pub struct Info {
    pub phase: String, // starting | preparing | running | failed
    pub port: Option<u16>,
    pub home: String,
    pub error: Option<String>,
    pub log: Vec<String>,
    pub version: String,
}

#[derive(Default)]
struct Inner {
    info: Info,
    token: String,
    child: Option<Child>,
    log: VecDeque<String>,
    generation: u64,
}

#[derive(Default)]
pub struct Backend {
    inner: Mutex<Inner>,
}

impl Backend {
    fn with<R>(&self, f: impl FnOnce(&mut Inner) -> R) -> R {
        let mut g = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        f(&mut g)
    }
    pub fn snapshot(&self) -> Info {
        self.with(|i| {
            let mut info = i.info.clone();
            info.log = i.log.iter().cloned().collect();
            info
        })
    }
    pub fn shutdown(&self) {
        self.with(|i| {
            i.generation += 1; // the exiting process must not report "failed"
            if let Some(mut c) = i.child.take() {
                let _ = c.kill();
                let _ = c.wait();
            }
        });
    }
}

fn push_log(app: &AppHandle, line: impl Into<String>) {
    let line = line.into();
    let st = app.state::<Backend>();
    st.with(|i| {
        i.log.push_back(line);
        while i.log.len() > LOG_LINES {
            i.log.pop_front();
        }
    });
}

fn set_phase(app: &AppHandle, phase: &str, error: Option<String>) {
    let st = app.state::<Backend>();
    st.with(|i| {
        i.info.phase = phase.into();
        i.info.error = error;
        if phase != "running" {
            i.info.port = None;
        }
    });
    let _ = app.emit("backend", st.snapshot());
}

pub fn home_dir() -> PathBuf {
    dirs::data_local_dir().unwrap_or_else(|| PathBuf::from(".")).join("PokeLab")
}

fn venv_python(home: &Path) -> PathBuf {
    if cfg!(windows) {
        home.join(".venv").join("Scripts").join("python.exe")
    } else {
        home.join(".venv").join("bin").join("python")
    }
}

fn uv_path() -> Result<PathBuf, String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let dir = exe.parent().ok_or("no exe dir")?;
    let name = if cfg!(windows) { "pokelab-uv.exe" } else { "pokelab-uv" };
    let p = dir.join(name);
    if p.exists() {
        Ok(p)
    } else {
        Err(format!("bundled uv not found next to {}", exe.display()))
    }
}

#[cfg(windows)]
fn no_window(cmd: &mut Command) {
    use std::os::windows::process::CommandExt;
    cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
}
#[cfg(not(windows))]
fn no_window(_cmd: &mut Command) {}

/// Run a setup command, streaming its output into the backend log.
fn run_logged(app: &AppHandle, mut cmd: Command, what: &str) -> Result<(), String> {
    push_log(app, format!("$ {what}"));
    no_window(&mut cmd);
    let mut child = cmd
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("{what}: {e}"))?;
    let out = child.stdout.take().unwrap();
    let err = child.stderr.take().unwrap();
    let a = app.clone();
    let t = thread::spawn(move || {
        for l in BufReader::new(err).lines().map_while(Result::ok) {
            push_log(&a, l);
        }
    });
    for l in BufReader::new(out).lines().map_while(Result::ok) {
        push_log(app, l);
    }
    let _ = t.join();
    let status = child.wait().map_err(|e| e.to_string())?;
    let _ = app.emit("backend", app.state::<Backend>().snapshot());
    if status.success() {
        Ok(())
    } else {
        Err(format!("{what} failed ({status})"))
    }
}

fn copy_tree(src: &Path, dst: &Path, overwrite: bool) -> std::io::Result<u64> {
    let mut n = 0;
    if src.is_file() {
        if overwrite || !dst.exists() {
            if let Some(p) = dst.parent() {
                fs::create_dir_all(p)?;
            }
            fs::copy(src, dst)?;
            n += 1;
        }
        return Ok(n);
    }
    if !src.is_dir() {
        return Ok(0);
    }
    fs::create_dir_all(dst)?;
    for e in fs::read_dir(src)? {
        let e = e?;
        let name = e.file_name();
        if name == "__pycache__" || name == "node_modules" {
            continue;
        }
        n += copy_tree(&e.path(), &dst.join(&name), overwrite)?;
    }
    Ok(n)
}

/// Remove .py files under home/pokelab that the new payload no longer has
/// (a stale module could otherwise shadow a moved one).
fn prune_stale_py(src: &Path, dst: &Path) {
    let Ok(rd) = fs::read_dir(dst) else { return };
    for e in rd.flatten() {
        let p = e.path();
        let rel = src.join(e.file_name());
        if p.is_dir() {
            if e.file_name() != "node_modules" && e.file_name() != "__pycache__" {
                prune_stale_py(&rel, &p);
            }
        } else if p.extension().map(|x| x == "py").unwrap_or(false) && !rel.exists() {
            let _ = fs::remove_file(&p);
        }
    }
}

fn read_trim(p: &Path) -> String {
    fs::read_to_string(p).map(|s| s.trim().to_string()).unwrap_or_default()
}

fn sync_payload(app: &AppHandle, payload: &Path, home: &Path) -> Result<bool, String> {
    let want = read_trim(&payload.join("VERSION"));
    let have = read_trim(&home.join("VERSION"));
    if !want.is_empty() && want == have && home.join("pokelab.py").exists() {
        return Ok(false);
    }
    set_phase(app, "preparing", None);
    push_log(app, format!("installing the lab engine {want} into {}", home.display()));
    for rel in MANAGED {
        copy_tree(&payload.join(rel), &home.join(rel), true).map_err(|e| format!("copy {rel}: {e}"))?;
    }
    for rel in SEEDED {
        copy_tree(&payload.join(rel), &home.join(rel), false).map_err(|e| format!("copy {rel}: {e}"))?;
    }
    prune_stale_py(&payload.join("pokelab"), &home.join("pokelab"));
    Ok(true)
}

fn ensure_python(app: &AppHandle, home: &Path) -> Result<(), String> {
    let py = venv_python(home);
    let req = home.join("requirements.txt");
    let stamp = home.join(".venv").join("pokelab-requirements.txt");
    if py.exists() && read_trim(&stamp) == read_trim(&req) {
        return Ok(());
    }
    set_phase(app, "preparing", None);
    let uv = uv_path()?;
    let runtime = home.join("runtime");
    let uv_cmd = |args: &[&str]| {
        let mut c = Command::new(&uv);
        c.args(args)
            .current_dir(home)
            .env("UV_PYTHON_INSTALL_DIR", runtime.join("python"))
            .env("UV_CACHE_DIR", runtime.join("uv-cache"))
            .env("UV_NO_PROGRESS", "1")
            .env("NO_COLOR", "1");
        c
    };
    run_logged(app, uv_cmd(&["python", "install", PYTHON_VERSION]), "uv python install")?;
    if !py.exists() {
        let venv = home.join(".venv");
        let v = venv.to_string_lossy().to_string();
        run_logged(app, uv_cmd(&["venv", "--seed", "--python", PYTHON_VERSION, &v]), "uv venv")?;
    }
    let pys = py.to_string_lossy().to_string();
    let reqs = req.to_string_lossy().to_string();
    run_logged(app, uv_cmd(&["pip", "install", "--python", &pys, "-r", &reqs]), "uv pip install")?;
    fs::copy(&req, &stamp).map_err(|e| e.to_string())?;
    Ok(())
}

fn spawn_api(app: &AppHandle, home: &Path, generation: u64) -> Result<(), String> {
    let token = uuid::Uuid::new_v4().simple().to_string();
    let mut cmd = Command::new(venv_python(home));
    if let Ok(uv) = uv_path() {
        cmd.env("POKELAB_UV", uv); // the engine installers reuse the bundled uv
    }
    cmd.arg(home.join("pokelab.py"))
        .args(["api", "--port", "0", "--token", &token, "--parent-pid"])
        .arg(std::process::id().to_string())
        .current_dir(home)
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONIOENCODING", "utf-8")
        // UTF-8 for every file and pipe, also on Windows (default there: the
        // ANSI code page, which breaks "Pokémon" and tournament names).
        .env("PYTHONUTF8", "1")
        .env("POKELAB_DESKTOP", "1")
        .env("UV_PYTHON_INSTALL_DIR", home.join("runtime").join("python"))
        .env("UV_CACHE_DIR", home.join("runtime").join("uv-cache"))
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .stdin(Stdio::null());
    no_window(&mut cmd);
    let mut child = cmd.spawn().map_err(|e| format!("could not start the lab engine: {e}"))?;
    let out = child.stdout.take().unwrap();
    let err = child.stderr.take().unwrap();
    {
        let st = app.state::<Backend>();
        st.with(|i| {
            i.token = token;
            i.child = Some(child);
        });
    }
    let a = app.clone();
    thread::spawn(move || {
        for l in BufReader::new(err).lines().map_while(Result::ok) {
            push_log(&a, l);
        }
    });
    let a = app.clone();
    thread::spawn(move || {
        for l in BufReader::new(out).lines().map_while(Result::ok) {
            if let Some(p) = l.strip_prefix("POKELAB_API ") {
                if let Ok(port) = p.trim().parse::<u16>() {
                    let st = a.state::<Backend>();
                    st.with(|i| i.info.port = Some(port));
                    set_phase(&a, "running", None);
                    a.state::<Backend>().with(|i| i.info.port = Some(port));
                    let _ = a.emit("backend", a.state::<Backend>().snapshot());
                    continue;
                }
            }
            push_log(&a, l);
        }
        // stdout closed: the process ended
        let st = a.state::<Backend>();
        let current = st.with(|i| i.generation);
        if current != generation {
            return; // a restart replaced this process
        }
        let code = st.with(|i| i.child.as_mut().and_then(|c| c.wait().ok()).map(|s| s.to_string()));
        set_phase(&a, "failed", Some(format!(
            "The lab engine stopped ({}). The log below shows why; Restart tries again.",
            code.unwrap_or_else(|| "unknown".into())
        )));
    });
    Ok(())
}

/// Prepare (if needed) and start the lab engine, off the UI thread.
pub fn start(app: AppHandle) {
    let generation = app.state::<Backend>().with(|i| {
        i.generation += 1;
        i.info.home = home_dir().to_string_lossy().to_string();
        i.info.version = app.package_info().version.to_string();
        i.info.phase = "starting".into();
        i.info.error = None;
        i.generation
    });
    thread::spawn(move || {
        let home = home_dir();
        let result = (|| -> Result<(), String> {
            fs::create_dir_all(&home).map_err(|e| e.to_string())?;
            let payload = app
                .path()
                .resource_dir()
                .map_err(|e| e.to_string())?
                .join("backend");
            if payload.join("pokelab.py").exists() {
                sync_payload(&app, &payload, &home)?;
            } else if !home.join("pokelab.py").exists() {
                return Err(format!("bundled lab engine missing at {}", payload.display()));
            }
            ensure_python(&app, &home)?;
            push_log(&app, "starting the lab engine");
            spawn_api(&app, &home, generation)
        })();
        if let Err(e) = result {
            push_log(&app, format!("!! {e}"));
            set_phase(&app, "failed", Some(e));
        }
    });
}

#[tauri::command]
pub fn backend_info(state: tauri::State<'_, Backend>) -> Info {
    state.snapshot()
}

#[tauri::command]
pub fn backend_restart(app: AppHandle) {
    app.state::<Backend>().shutdown();
    thread::sleep(Duration::from_millis(300));
    start(app);
}

#[derive(Serialize)]
pub struct ApiResponse {
    status: u16,
    body: String,
}

/// Forward one request from the window to the local lab engine.
#[tauri::command]
pub async fn api_request(
    app: AppHandle,
    method: String,
    path: String,
    body: Option<String>,
) -> Result<ApiResponse, String> {
    let (port, token) = app.state::<Backend>().with(|i| (i.info.port, i.token.clone()));
    let port = port.ok_or("the lab engine is not running")?;
    if !path.starts_with('/') {
        return Err("bad path".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let url = format!("http://127.0.0.1:{port}{path}");
        let req = ureq::request(&method, &url)
            .set("Authorization", &format!("Bearer {token}"))
            .timeout(Duration::from_secs(600));
        let res = match body {
            Some(b) => req.set("Content-Type", "application/json").send_string(&b),
            None => req.call(),
        };
        match res {
            Ok(r) => {
                let status = r.status();
                Ok(ApiResponse { status, body: r.into_string().unwrap_or_default() })
            }
            Err(ureq::Error::Status(code, r)) => {
                Ok(ApiResponse { status: code, body: r.into_string().unwrap_or_default() })
            }
            Err(e) => Err(format!("lab engine unreachable: {e}")),
        }
    })
    .await
    .map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn copy_tree_keeps_user_files_when_seeding() {
        let src = tempfile::tempdir().unwrap();
        let dst = tempfile::tempdir().unwrap();
        fs::create_dir_all(src.path().join("teams/mine")).unwrap();
        fs::write(src.path().join("teams/mine/a.txt"), "shipped").unwrap();
        fs::create_dir_all(dst.path().join("teams/mine")).unwrap();
        fs::write(dst.path().join("teams/mine/a.txt"), "edited by user").unwrap();
        copy_tree(&src.path().join("teams"), &dst.path().join("teams"), false).unwrap();
        assert_eq!(fs::read_to_string(dst.path().join("teams/mine/a.txt")).unwrap(), "edited by user");
        copy_tree(&src.path().join("teams"), &dst.path().join("teams"), true).unwrap();
        assert_eq!(fs::read_to_string(dst.path().join("teams/mine/a.txt")).unwrap(), "shipped");
    }

    #[test]
    fn copy_tree_skips_caches() {
        let src = tempfile::tempdir().unwrap();
        let dst = tempfile::tempdir().unwrap();
        fs::create_dir_all(src.path().join("pokelab/__pycache__")).unwrap();
        fs::write(src.path().join("pokelab/__pycache__/x.pyc"), "x").unwrap();
        fs::write(src.path().join("pokelab/m.py"), "x").unwrap();
        copy_tree(&src.path().join("pokelab"), &dst.path().join("pokelab"), true).unwrap();
        assert!(dst.path().join("pokelab/m.py").exists());
        assert!(!dst.path().join("pokelab/__pycache__").exists());
    }

    #[test]
    fn prune_removes_only_stale_python() {
        let src = tempfile::tempdir().unwrap();
        let dst = tempfile::tempdir().unwrap();
        fs::write(src.path().join("keep.py"), "").unwrap();
        fs::write(dst.path().join("keep.py"), "").unwrap();
        fs::write(dst.path().join("old.py"), "").unwrap();
        fs::write(dst.path().join("notes.txt"), "").unwrap();
        prune_stale_py(src.path(), dst.path());
        assert!(dst.path().join("keep.py").exists());
        assert!(!dst.path().join("old.py").exists());
        assert!(dst.path().join("notes.txt").exists());
    }
}

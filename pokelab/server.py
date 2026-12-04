"""Local Pokemon Showdown server lifecycle. Cross-platform process control."""
from __future__ import annotations

import glob
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

IS_WIN = os.name == "nt"


def port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def free_port(host: str, start: int, tries: int = 20) -> int:
    for p in range(start, start + tries):
        if not port_open(host, p, timeout=0.4):
            return p
    return start


def find_node(explicit: str = "") -> str | None:
    """Locate the node binary without relying on PATH.

    Ubuntu's ~/.bashrc returns early for non-interactive shells, so an
    nvm-installed node is invisible to `bash -lc` and to any process the UI
    spawns. We therefore search real locations instead of trusting PATH.
    """
    if explicit:
        p = Path(os.path.expanduser(explicit))
        if p.exists():
            return str(p)

    found = shutil.which("node")
    if found:
        return found

    candidates = ["/usr/local/bin/node", "/usr/bin/node", "/snap/bin/node"]
    home = os.path.expanduser("~")
    # newest nvm version last -> pick the highest
    candidates += sorted(glob.glob(f"{home}/.nvm/versions/node/*/bin/node"))
    candidates += sorted(glob.glob("/usr/local/n/versions/node/*/bin/node"))
    for c in reversed(candidates):
        if c and Path(c).exists() and os.access(c, os.X_OK):
            return c
    return None


def is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except Exception:
        return False


def linux_only_path(path_value: str | None = None) -> str:
    """Strip Windows directories from PATH.

    WSL appends the whole Windows PATH by default. If a Linux tool is missing,
    the command silently falls through to the Windows .exe/.cmd via binfmt
    interop -- so `npm ci` runs Windows npm against \\wsl.localhost UNC paths
    and fails with "UNC paths are not supported". Removing /mnt/* entries makes
    that impossible.
    """
    raw = path_value if path_value is not None else os.environ.get("PATH", "")
    keep = [p for p in raw.split(os.pathsep)
            if p and not p.startswith("/mnt/") and "/Windows/" not in p]
    return os.pathsep.join(keep)


def find_npm() -> str | None:
    """Find a LINUX npm. Never accept one under /mnt (that is Windows npm)."""
    candidates = []
    found = shutil.which("npm", path=linux_only_path())
    if found:
        candidates.append(found)
    home = os.path.expanduser("~")
    candidates += ["/usr/local/bin/npm", "/usr/bin/npm"]
    candidates += sorted(glob.glob(f"{home}/.nvm/versions/node/*/bin/npm"))
    for c in candidates:
        if c and not c.startswith("/mnt/") and Path(c).exists():
            return c
    return None


def _popen_kwargs() -> dict:
    if IS_WIN:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def terminate(proc: subprocess.Popen | None, grace: float = 8.0) -> None:
    """Kill a process and its children, portably."""
    if proc is None or proc.poll() is not None:
        return
    try:
        if IS_WIN:
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    deadline = time.time() + grace
    while time.time() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.2)
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


class ShowdownServer:
    """Starts `node pokemon-showdown start --no-security` and tails its output."""

    def __init__(self, ps_root: Path, host: str = "localhost", port: int = 8000,
                 max_old_space_mb: int = 4096, log=print, node_bin: str = "",
                 bindaddress: str = "127.0.0.1"):
        self.bindaddress = bindaddress
        self.ps_root = Path(ps_root)
        self.node_bin = node_bin
        self.host, self.port = host, port
        self.max_old_space_mb = max_old_space_mb
        self.log = log
        self.proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self.owned = False   # did we start it, or was it already running?

    @property
    def installed(self) -> bool:
        return (self.ps_root / "pokemon-showdown").exists()

    @property
    def running(self) -> bool:
        return port_open(self.host, self.port)

    def ensure_config(self) -> None:
        cfg = self.ps_root / "config" / "config.js"
        example = self.ps_root / "config" / "config-example.js"
        if not cfg.exists() and example.exists():
            cfg.write_text(example.read_text())
            self.log("created config/config.js from example")
        if not cfg.exists():
            return
        text = cfg.read_text()
        # Battle logs are our primary telemetry source; challenges must be logged.
        if "exports.logchallenges" not in text:
            text += "\n\n// added by pokelab\nexports.logchallenges = true;\n"
            cfg.write_text(text)
            self.log("enabled logchallenges in config.js")
        elif "exports.logchallenges = false" in text:
            text = text.replace("exports.logchallenges = false",
                                "exports.logchallenges = true")
            cfg.write_text(text)
            self.log("flipped logchallenges to true")
        # --no-security means no authentication: never listen beyond loopback.
        # (Showdown's default bindaddress is 0.0.0.0, i.e. the whole network.)
        if self.bindaddress and f"exports.bindaddress = '{self.bindaddress}'" not in text:
            import re as _re
            text = _re.sub(r"\n// added by pokelab: bind\nexports\.bindaddress = '[^']*';\n", "\n", text)
            text += f"\n// added by pokelab: bind\nexports.bindaddress = '{self.bindaddress}';\n"
            cfg.write_text(text)
            self.log(f"server bound to {self.bindaddress} only")

    def start(self, wait: float = 45.0) -> bool:
        if self.running:
            self.log(f"server already listening on {self.host}:{self.port} (not ours)")
            self.owned = False
            return True
        if not self.installed:
            self.log(f"!! pokemon-showdown not found at {self.ps_root}")
            return False
        self.ensure_config()

        node = find_node(self.node_bin)
        if not node:
            self.log("!! Node.js could not be found.")
            self.log("   Looked on PATH, /usr/local/bin, /usr/bin and ~/.nvm/versions/node/*.")
            self.log("   If you installed node with nvm, it is invisible to non-interactive")
            self.log("   shells. Link it system-wide:")
            self.log('     sudo ln -sf "$(nvm which current)" /usr/local/bin/node')
            self.log("   or set server.node_bin in config/current.yaml to its full path.")
            return False
        self.log(f"using node: {node}")

        if not self.ensure_dependencies(node):
            return False

        env = dict(os.environ, PORT=str(self.port))
        # Linux-only PATH: stops any nested `npm`/`node` call inside Showdown's
        # build step from resolving to a Windows executable through interop.
        env["PATH"] = str(Path(node).parent) + os.pathsep + linux_only_path()
        cmd = [node, f"--max-old-space-size={self.max_old_space_mb}",
               "pokemon-showdown", "start", "--no-security", "--port", str(self.port)]
        self.log(f"starting: {' '.join(cmd)}")
        try:
            self.proc = subprocess.Popen(
                cmd, cwd=str(self.ps_root), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, **_popen_kwargs())
        except FileNotFoundError:
            self.log(f"!! could not execute {node}")
            return False
        self.owned = True
        self._reader = threading.Thread(target=self._tail, daemon=True)
        self._reader.start()

        deadline = time.time() + wait
        while time.time() < deadline:
            if self.running:
                self.log(f"server up on {self.host}:{self.port}")
                return True
            if self.proc.poll() is not None:
                self.log(f"!! server exited early (rc={self.proc.returncode})")
                return False
            time.sleep(0.5)
        self.log("!! server did not open the port in time")
        return False

    def ensure_dependencies(self, node: str) -> bool:
        """Make sure node_modules is present and Linux-native.

        Showdown runs `npm ci` itself on first start. Left alone in WSL that can
        pick up Windows npm and produce a node_modules full of Windows binaries,
        which then fails every subsequent start. So we install it ourselves with
        a verified Linux npm.
        """
        nm = self.ps_root / "node_modules"
        esbuild = nm / "esbuild"
        needs = not nm.exists() or not (nm / ".package-lock.json").exists()

        # A Windows-installed esbuild leaves .exe artifacts or no linux binary.
        if esbuild.exists() and not needs:
            has_linux_bin = any(esbuild.rglob("esbuild")) or \
                any((nm / "@esbuild").glob("linux-*")) if (nm / "@esbuild").exists() \
                else any(esbuild.rglob("esbuild"))
            if not has_linux_bin:
                self.log("node_modules looks like a Windows install; reinstalling")
                needs = True

        if not needs:
            return True

        try:
            from .components import npm_command
            npm_cmd = npm_command(node)
        except Exception:  # noqa: BLE001
            npm_cmd = None
        npm = npm_cmd[-1] if npm_cmd else find_npm()
        if not npm:
            self.log("!! Linux npm not found.")
            self.log("   Showdown needs it to build. Windows npm cannot be used:")
            self.log("   it sees WSL files as \\\\wsl.localhost UNC paths and fails.")
            self.log("   Install it:  sudo apt install -y npm")
            self.log("   then re-run:  bash setup/fix-npm.sh")
            return False
        if npm.startswith("/mnt/"):
            self.log(f"!! {npm} is Windows npm; refusing to use it")
            return False

        self.log(f"installing Showdown dependencies with {npm} (a few minutes)")
        env = dict(os.environ)
        env["PATH"] = str(Path(node).parent) + os.pathsep + linux_only_path()
        env.pop("NODE_OPTIONS", None)
        try:
            proc = subprocess.Popen(
                (npm_cmd or [npm]) + ["install", "--no-audit", "--no-fund"],
                cwd=str(self.ps_root), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1)
            for line in proc.stdout:
                line = line.rstrip()
                if line and not line.startswith("npm warn"):
                    self.log(f"[npm] {line}")
            proc.wait()
        except Exception as exc:
            self.log(f"!! npm install failed: {exc}")
            return False
        if proc.returncode != 0:
            self.log(f"!! npm install exited {proc.returncode}")
            self.log("   Try:  bash setup/fix-npm.sh")
            return False
        self.log("dependencies installed")
        return True

    def _tail(self) -> None:
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            line = line.rstrip()
            if line:
                self.log(f"[ps] {line}")

    def stop(self) -> None:
        if self.proc and self.owned:
            self.log("stopping showdown server")
            terminate(self.proc)
        self.proc = None

    @property
    def logs_dir(self) -> Path:
        return self.ps_root / "logs"


def server_from_cfg(cfg, log=print) -> ShowdownServer:
    """The one way to build a server from config (keeps bindaddress etc. consistent)."""
    return ShowdownServer(cfg.path_of("server.ps_root"), cfg.get("server.host"),
                          int(cfg.get("server.port")),
                          int(cfg.get("server.node_max_old_space_mb", 4096)), log=log,
                          node_bin=cfg.get("server.node_bin", ""),
                          bindaddress=cfg.get("server.bindaddress", "127.0.0.1"))

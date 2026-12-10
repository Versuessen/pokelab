"""Installable components, for the desktop app's Setup screen and the CLI.

    pokelab components                 status of every component
    pokelab components install NAME    install one (node, showdown, calc, foulplay, metamon)

Cross-platform (Windows and Linux) for the core: a Node runtime (system Node 20+
if present, otherwise a pinned portable Node from nodejs.org, SHA-256 verified),
the Showdown simulator at a pinned commit (git if available, else a source
tarball), and @smogon/calc. The heavy optional engines reuse the tested Linux
installer (setup/install-engines.sh) and are Linux-only in the desktop app.

Everything is written under the PokeLab folder (external/, pokelab/js/); nothing
is installed system-wide.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import re
import tarfile
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTERNAL = ROOT / "external"
IS_WIN = os.name == "nt"

NODE_VERSION = "22.11.0"                  # LTS "Jod"
NODE_MIN_MAJOR = 20
SHOWDOWN_REPO = "https://github.com/smogon/pokemon-showdown"
SHOWDOWN_COMMIT = "fa76963dc18f29769c412915476caec2864aff5a"   # tested with PokeLab v2
COMMIT_FILE = ".pokelab-commit"


class ComponentError(RuntimeError):
    pass


@dataclass
class Status:
    name: str
    title: str
    installed: bool
    detail: str
    required: bool
    available: bool = True          # can be installed on this platform
    note: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


# ------------------------------------------------------------------ helpers
def _run(cmd: list[str], log, cwd: Path | None = None, env: dict | None = None) -> None:
    log("$ " + " ".join(str(c) for c in cmd))
    kw = {"creationflags": 0x08000000} if IS_WIN else {}       # CREATE_NO_WINDOW
    p = subprocess.Popen([str(c) for c in cmd], cwd=str(cwd) if cwd else None, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", bufsize=1, **kw)
    for line in p.stdout:
        line = line.rstrip()
        if line and not line.startswith("npm warn"):
            log(line)
    if p.wait() != 0:
        raise ComponentError(f"{Path(str(cmd[0])).name} exited with {p.returncode}")


def _download(url: str, log, expect_sha256: str | None = None) -> bytes:
    log(f"downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "PokeLab installer"})
    with urllib.request.urlopen(req, timeout=120) as r:          # noqa: S310
        total = int(r.headers.get("Content-Length") or 0)
        buf = io.BytesIO()
        got, last = 0, -1
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            buf.write(chunk)
            got += len(chunk)
            if total:
                pct = got * 100 // total
                if pct // 10 != last:
                    last = pct // 10
                    log(f"  {pct}% of {total // (1 << 20)} MB")
    data = buf.getvalue()
    if expect_sha256:
        h = hashlib.sha256(data).hexdigest()
        if h != expect_sha256:
            raise ComponentError(f"checksum mismatch for {url}: got {h}, expected {expect_sha256}")
        log("  checksum verified")
    return data


def _node_dist_name() -> tuple[str, str]:
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(
        platform.machine().lower(), "x64")
    if IS_WIN:
        return f"node-v{NODE_VERSION}-win-{arch}", "zip"
    return f"node-v{NODE_VERSION}-linux-{arch}", "tar.xz"


def bundled_node() -> Path | None:
    base, _ = _node_dist_name()
    exe = EXTERNAL / "node" / base / ("node.exe" if IS_WIN else "bin/node")
    return exe if exe.exists() else None


def node_version(node: str) -> int | None:
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=15,
                             **({"creationflags": 0x08000000} if IS_WIN else {})).stdout
        return int(out.strip().lstrip("v").split(".")[0])
    except Exception:  # noqa: BLE001
        return None


def resolve_node(cfg) -> str | None:
    """Configured node, then a system node >= 20, then the bundled portable one."""
    from .server import find_node
    for cand in (cfg.get("server.node_bin") or "", find_node(""), str(bundled_node() or "")):
        if cand and Path(cand).exists() and (node_version(cand) or 0) >= NODE_MIN_MAJOR:
            return cand
    return None


def npm_command(node: str) -> list[str]:
    """npm as `node npm-cli.js`, next to the given node (works for the portable
    Node on Windows and Linux, without a shell and without PATH)."""
    root = Path(node).resolve().parent
    for cli in (root / "node_modules/npm/bin/npm-cli.js",            # Windows layout
                root.parent / "lib/node_modules/npm/bin/npm-cli.js"):  # Linux layout
        if cli.exists():
            return [node, str(cli)]
    from .server import find_npm
    npm = find_npm()
    if not npm:
        raise ComponentError("npm not found next to node or on PATH")
    return [npm]


def _node_env(node: str) -> dict:
    env = dict(os.environ)
    env["PATH"] = str(Path(node).parent) + os.pathsep + env.get("PATH", "")
    env.pop("NODE_OPTIONS", None)
    return env


# ------------------------------------------------------------------ components
def _status_node(cfg) -> Status:
    n = resolve_node(cfg)
    return Status("node", "Node.js runtime", bool(n),
                  f"{n} (v{node_version(n)})" if n else f"not found (needs Node {NODE_MIN_MAJOR}+)",
                  required=True)


def install_node(cfg, log) -> None:
    if resolve_node(cfg):
        log(f"node already available: {resolve_node(cfg)}")
        return
    base, ext = _node_dist_name()
    url = f"https://nodejs.org/dist/v{NODE_VERSION}/"
    sums = _download(url + "SHASUMS256.txt", log).decode()
    want = next((ln.split()[0] for ln in sums.splitlines() if ln.endswith(f"{base}.{ext}")), None)
    if not want:
        raise ComponentError(f"{base}.{ext} is not listed in SHASUMS256.txt")
    data = _download(f"{url}{base}.{ext}", log, want)
    dest = EXTERNAL / "node"
    dest.mkdir(parents=True, exist_ok=True)
    log(f"extracting to {dest}")
    if ext == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(dest)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as t:
            t.extractall(dest, filter="tar") if sys.version_info >= (3, 12) else t.extractall(dest)
    node = bundled_node()
    if not node:
        raise ComponentError("node binary missing after extraction")
    cfg.set("server.node_bin", str(node))
    cfg.save()
    log(f"node {NODE_VERSION} installed: {node}")


def _ps_root(cfg) -> Path:
    return cfg.path_of("server.ps_root")


def _status_showdown(cfg) -> Status:
    root = _ps_root(cfg)
    built = (root / "dist").exists() or (root / ".sim-dist").exists()
    deps = (root / "node_modules" / ".package-lock.json").exists()
    ok = (root / "pokemon-showdown").exists() and deps
    from .showdown import commit
    detail = (f"{root} @ {commit(root)}" + ("" if built else " (builds on first start)")
              if ok else "not installed")
    return Status("showdown", "Pokémon Showdown simulator (local server)", ok, detail,
                  required=True)


def latest_showdown_commit(timeout: float = 30) -> str:
    """The newest commit on Showdown's master branch."""
    git = shutil.which("git")
    if git:
        r = subprocess.run([git, "ls-remote", SHOWDOWN_REPO, "refs/heads/master"],
                           capture_output=True, text=True, timeout=timeout,
                           **({"creationflags": 0x08000000} if IS_WIN else {}))
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.split()[0]
    req = urllib.request.Request(
        "https://api.github.com/repos/smogon/pokemon-showdown/commits/master",
        headers={"Accept": "application/vnd.github.sha", "User-Agent": "PokeLab"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        sha = r.read().decode().strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ComponentError(f"unexpected answer for Showdown's latest commit: {sha[:60]}")
    return sha


def _fetch_showdown(root: Path, ref: str, log) -> None:
    root.parent.mkdir(parents=True, exist_ok=True)
    git = shutil.which("git")
    if git:
        root.mkdir(parents=True, exist_ok=True)
        _run([git, "init", "-q"], log, cwd=root)
        _run([git, "fetch", "--depth", "1", SHOWDOWN_REPO, ref], log, cwd=root)
        _run([git, "checkout", "-q", "FETCH_HEAD"], log, cwd=root)
    else:
        data = _download(f"{SHOWDOWN_REPO}/archive/{ref}.tar.gz", log)
        with tempfile.TemporaryDirectory() as td:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
                if sys.version_info >= (3, 12):
                    t.extractall(td, filter="tar")
                else:
                    t.extractall(td)
            inner = next(Path(td).iterdir())
            shutil.move(str(inner), str(root))
    (root / COMMIT_FILE).write_text(ref + "\n", encoding="utf-8")


def _build_showdown(root: Path, node: str, log) -> None:
    log("installing Showdown's npm dependencies (a few minutes)")
    _run(npm_command(node) + ["install", "--no-audit", "--no-fund"], log, cwd=root,
         env=_node_env(node))
    cfgjs = root / "config" / "config.js"
    if not cfgjs.exists():
        shutil.copy(root / "config" / "config-example.js", cfgjs)
    text = cfgjs.read_text(encoding="utf-8")
    if "exports.logchallenges = true" not in text:
        cfgjs.write_text(text + "\n// added by pokelab: battle logs are our telemetry "
                         "source\nexports.logchallenges = true;\n", encoding="utf-8")
    log("building the simulator")
    _run([node, "build"], log, cwd=root, env=_node_env(node))


def install_showdown(cfg, log, ref: str | None = None) -> None:
    """Install Showdown at `ref` (default: the commit PokeLab was tested with;
    the desktop app passes the latest commit)."""
    node = resolve_node(cfg)
    if not node:
        raise ComponentError("install the Node.js runtime first")
    root = _ps_root(cfg)
    if not (root / "pokemon-showdown").exists():
        _fetch_showdown(root, ref or SHOWDOWN_COMMIT, log)
    _build_showdown(root, node, log)
    log("Showdown installed")


UPDATE_SUFFIX = ".next"


def prepare_showdown_update(cfg, log, latest: str | None = None) -> str | None:
    """Fetch and build the newest Showdown next to the current one. It is
    switched in by apply_showdown_update() at the next start, before any
    battle runs, so a running training never sees files change. Returns the
    prepared commit, or None when already up to date."""
    from .showdown import commit
    node = resolve_node(cfg)
    root = _ps_root(cfg)
    if not node or not (root / "pokemon-showdown").exists():
        return None
    latest = latest or latest_showdown_commit()
    if commit(root) == latest[:12]:
        return None
    nxt = root.with_name(root.name + UPDATE_SUFFIX)
    if (nxt / "dist").exists() and _read(nxt / COMMIT_FILE)[:12] == latest[:12]:
        return latest                       # already prepared
    if nxt.exists():
        shutil.rmtree(nxt, ignore_errors=True)
    log(f"preparing Showdown {latest[:12]} (current {commit(root)})")
    try:
        _fetch_showdown(nxt, latest, log)
        _build_showdown(nxt, node, log)
    except Exception:
        shutil.rmtree(nxt, ignore_errors=True)
        raise
    (nxt / ".pokelab-ready").write_text(latest + "\n", encoding="utf-8")
    return latest


def apply_showdown_update(cfg, log) -> str | None:
    """Switch to a prepared Showdown build (call before the server starts).
    The previous build is kept as .prev until the next successful switch."""
    root = _ps_root(cfg)
    nxt = root.with_name(root.name + UPDATE_SUFFIX)
    if not (nxt / ".pokelab-ready").exists():
        return None
    prev = root.with_name(root.name + ".prev")
    shutil.rmtree(prev, ignore_errors=True)
    try:
        root.rename(prev)
        nxt.rename(root)
    except OSError as exc:                  # e.g. a file is open on Windows
        if not root.exists() and prev.exists():
            prev.rename(root)
        log(f"Showdown update postponed ({exc})")
        return None
    (root / ".pokelab-ready").unlink(missing_ok=True)
    shutil.rmtree(prev, ignore_errors=True)
    new = _read(root / COMMIT_FILE)
    log(f"Showdown updated to {new[:12]}")
    return new


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _status_calc(cfg) -> Status:
    from .calc import available
    return Status("calc", "Damage calculator (@smogon/calc)", available(),
                  "installed" if available() else "not installed", required=False,
                  note="Used by team generation and the game plan's cheat sheet.")


def install_calc(cfg, log) -> None:
    node = resolve_node(cfg)
    if not node:
        raise ComponentError("install the Node.js runtime first")
    _run(npm_command(node) + ["install", "--no-audit", "--no-fund"], log,
         cwd=ROOT / "pokelab" / "js", env=_node_env(node))


def _status_engine(cfg, name: str, title: str, note: str) -> Status:
    from .engines import engine_available
    ok, why = engine_available(name, cfg)
    return Status(name, title, ok, why, required=False, available=not IS_WIN,
                  note=note if not IS_WIN else
                  note + " On Windows, install PokéLab's WSL version (Install-PokeLab.bat) "
                         "to use this engine.")


def install_engine(cfg, name: str, log) -> None:
    if IS_WIN:
        raise ComponentError(f"{name} is not available in the Windows app yet; "
                             "use the WSL install (Install-PokeLab.bat) for it")
    bash = shutil.which("bash")
    if not bash:
        raise ComponentError("bash not found")
    _run([bash, str(ROOT / "setup" / "install-engines.sh"), "--engines", name], log, cwd=ROOT)


COMPONENTS = {
    "node": (_status_node, install_node),
    "showdown": (_status_showdown, install_showdown),
    "calc": (_status_calc, install_calc),
    "foulplay": (lambda c: _status_engine(
        c, "foulplay", "foul-play search engine",
        "A strong search-based opponent (MCTS). Needs a Rust toolchain; about 5 minutes."),
        lambda c, log: install_engine(c, "foulplay", log)),
    "metamon": (lambda c: _status_engine(
        c, "metamon", "Metamon humanlike policies",
        "The humanlike pilot and opponents (Abra, Kakuna, ...). About 3 GB with models; "
        "each model downloads on first use."),
        lambda c, log: install_engine(c, "metamon", log)),
}
ORDER = ["node", "showdown", "calc", "foulplay", "metamon"]


def status(cfg) -> list[dict]:
    out = []
    for name in ORDER:
        try:
            out.append(COMPONENTS[name][0](cfg).as_dict())
        except Exception as e:  # noqa: BLE001
            out.append(Status(name, name, False, f"status check failed: {e}", False).as_dict())
    return out


def install(cfg, name: str, log=print) -> None:
    if name not in COMPONENTS:
        raise ComponentError(f"unknown component {name!r} (known: {', '.join(ORDER)})")
    COMPONENTS[name][1](cfg, log)


def main(cfg, args: list[str]) -> int:
    if args[:1] == ["install"] and len(args) > 1:
        try:
            for name in args[1:]:
                install(cfg, name)
        except ComponentError as e:
            print(f"!! {e}")
            return 1
        return 0
    rows = status(cfg)
    if "--json" in args:
        print(json.dumps(rows))
        return 0
    for r in rows:
        mark = "ok " if r["installed"] else ("-- " if r["available"] else "n/a")
        print(f"[{mark}] {r['title']:<42} {r['detail']}")
    return 0

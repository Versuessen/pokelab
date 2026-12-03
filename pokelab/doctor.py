"""Environment checks. Powers the UI's Setup tab and `--doctor`."""
from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    fix: str = ""
    required: bool = True


def _run(cmd: list[str], cwd=None) -> tuple[bool, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=25, cwd=cwd)
        return p.returncode == 0, (p.stdout or p.stderr).strip().split("\n")[0]
    except Exception as exc:
        return False, str(exc)


def check_python() -> Check:
    v = sys.version_info
    ok = v >= (3, 10)
    return Check("Python", ok, f"{v.major}.{v.minor}.{v.micro} ({sys.executable})",
                 "Install Python 3.11 or 3.12" if not ok else "")


def check_node(cfg=None) -> Check:
    from .server import find_node
    exe = find_node(cfg.get("server.node_bin", "") if cfg else "")
    if not exe:
        return Check("Node.js", False, "not found (PATH, /usr/local/bin, ~/.nvm)",
                     "Install Node 20/22, or link an nvm install: "
                     'sudo ln -sf "$(nvm which current)" /usr/local/bin/node')
    ok, out = _run([exe, "--version"])
    major = 0
    if out.startswith("v"):
        try:
            major = int(out[1:].split(".")[0])
        except ValueError:
            pass
    good = major >= 18
    return Check("Node.js", good, f"{out} ({exe})",
                 "Node 20+ recommended" if not good else "")


def check_npm() -> Check:
    from .server import find_npm, is_wsl
    import shutil as _sh
    npm = find_npm()
    stray = _sh.which("npm")
    if stray and stray.startswith("/mnt/") and is_wsl():
        detail = f"PATH npm is WINDOWS ({stray})"
        if npm:
            return Check("npm (Linux)", True, f"{npm}  [note: {detail}]")
        return Check("npm (Linux)", False, detail,
                     "Windows npm cannot build WSL files. Run: bash setup/fix-npm.sh")
    if not npm:
        return Check("npm (Linux)", False, "not found",
                     "sudo apt install -y npm, then bash setup/fix-npm.sh")
    return Check("npm (Linux)", True, npm)


def check_showdown_deps(cfg) -> Check:
    root = cfg.path_of("server.ps_root")
    nm = root / "node_modules"
    if not root.exists():
        return Check("Showdown deps", False, "Showdown not installed", required=False)
    if not nm.exists():
        return Check("Showdown deps", False, "node_modules missing",
                     "Start the server once, or run: bash setup/fix-npm.sh",
                     required=False)
    return Check("Showdown deps", True, "node_modules present", required=False)


def check_pip_pkg(mod: str, label: str, required=True, fix="") -> Check:
    try:
        m = __import__(mod)
        ver = getattr(m, "__version__", "installed")
        return Check(label, True, str(ver), required=required)
    except ImportError:
        return Check(label, False, "not installed",
                     fix or f"pip install {mod.replace('_','-')}", required=required)


def check_showdown(cfg) -> Check:
    root = cfg.path_of("server.ps_root")
    if not (root / "pokemon-showdown").exists():
        return Check("Pokemon Showdown", False, f"not found at {root}",
                     "Run the setup script, or: git clone "
                     "https://github.com/smogon/pokemon-showdown.git external/pokemon-showdown")
    if not (root / "node_modules").exists():
        return Check("Pokemon Showdown", False, "cloned but dependencies missing",
                     f"cd {root} && npm install")
    cfgjs = "config.js present" if (root / "config" / "config.js").exists() \
        else "config.js MISSING (auto-created on first start)"
    return Check("Pokemon Showdown", True, f"installed · {cfgjs}")


def check_server_running(cfg) -> Check:
    from .server import port_open
    host, port = cfg.get("server.host"), int(cfg.get("server.port"))
    up = port_open(host, port)
    return Check("Server listening", up, f"{host}:{port} {'up' if up else 'down'}",
                 "Start it from the Run tab (or enable auto-start)" if not up else "",
                 required=False)


def check_engine(cfg, name: str) -> Check:
    from .engines import ENGINE_INFO, engine_available
    ok, why = engine_available(name, cfg)
    label = ENGINE_INFO[name]["label"]
    fix = ""
    if not ok:
        if name == "foulplay":
            fix = "bash setup/install-engines.sh --engines foulplay"
        elif name == "metamon":
            fix = "bash setup/install-engines.sh --engines metamon"
    return Check(label, ok, why, fix, required=False)


def check_rust() -> Check:
    exe = shutil.which("cargo")
    if not exe:
        return Check("Rust toolchain", False, "cargo not on PATH",
                     "Only needed for foul-play. Install from rustup.rs",
                     required=False)
    ok, out = _run(["rustc", "--version"])
    return Check("Rust toolchain", ok, out, required=False)


def check_disk() -> Check:
    try:
        usage = shutil.disk_usage(ROOT)
        free_gb = usage.free / 1e9
        ok = free_gb > 5
        return Check("Disk space", ok, f"{free_gb:.1f} GB free",
                     "Battle logs and Showdown deps need a few GB"
                     if not ok else "", required=False)
    except Exception as exc:
        return Check("Disk space", True, str(exc), required=False)


def check_damage_calc() -> Check:
    from .calc import available
    if available():
        return Check("@smogon/calc (generators)", True, "installed", required=False)
    return Check("@smogon/calc (generators)", False, "missing",
                 "cd pokelab/js && npm install   (team generators fall back to a "
                 "cohesion-only pre-filter without it)", required=False)


def check_tk() -> Check:
    try:
        import tkinter  # noqa: F401
        return Check("tkinter (UI)", True, "available", required=False)
    except ImportError:
        return Check("tkinter (UI)", False, "missing",
                     "sudo apt install python3-tk", required=False)


def all_checks(cfg=None) -> list[Check]:
    if cfg is None:
        from . import config as cfgmod
        cfg = cfgmod.load()
    out = [
        check_python(),
        check_node(cfg),
        check_npm(),
        check_pip_pkg("poke_env", "poke-env", True,
                      'pip install "poke-env>=0.15,<0.16"'),
        check_pip_pkg("yaml", "pyyaml", True, "pip install pyyaml"),
        check_showdown(cfg),
        check_showdown_deps(cfg),
        check_server_running(cfg),
        check_damage_calc(),
        check_engine(cfg, "foulplay"),
        check_engine(cfg, "metamon"),
        check_rust(),
        check_tk(),
        check_disk(),
    ]
    return out


def run_doctor(verbose: bool = True, cfg=None) -> bool:
    checks = all_checks(cfg)
    if verbose:
        print(f"\nPokeLab environment · {platform.system()} {platform.release()} "
              f"· {platform.machine()}\n" + "-" * 62)
        for c in checks:
            mark = "OK  " if c.ok else ("FAIL" if c.required else "warn")
            print(f"  [{mark}] {c.name:<28} {c.detail}")
            if not c.ok and c.fix:
                print(f"         -> {c.fix}")
        print("-" * 62)
    return all(c.ok for c in checks if c.required)


def diagnostics_text(cfg=None) -> str:
    """Copyable support blob."""
    lines = ["PokeLab diagnostics",
             f"platform: {platform.platform()}",
             f"python:   {sys.version.split()[0]} @ {sys.executable}",
             f"cwd:      {ROOT}",
             f"env:      WSL={'yes' if 'microsoft' in platform.release().lower() else 'no'}",
             ""]
    for c in all_checks(cfg):
        lines.append(f"[{'OK' if c.ok else 'NO'}] {c.name}: {c.detail}")
    return "\n".join(lines)

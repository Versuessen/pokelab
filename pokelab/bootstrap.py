"""Zero-setup start for the desktop app.

On every start the app calls start(): it makes sure the simulator, Node.js,
the damage calculator and the icons are there (installing what is missing,
with no questions), switches in a Showdown update prepared last time, and then
checks in the background whether Showdown has a newer version, which is
prepared for the next start. Progress is reported through state().
"""
from __future__ import annotations

import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPDATE_CHECK_S = 12 * 3600

STEPS = [
    ("node", "Preparing the JavaScript runtime"),
    ("showdown", "Installing the Pokémon Showdown battle simulator"),
    ("calc", "Installing the damage calculator"),
    ("icons", "Downloading Pokémon icons"),
    ("formats", "Reading formats and rules"),
]

_lock = threading.Lock()
_state: dict = {"phase": "idle", "steps": [], "log": [], "error": None, "update": None}
_thread: threading.Thread | None = None


def _log(msg: str) -> None:
    with _lock:
        _state["log"].append(str(msg))
        del _state["log"][:-200]


def _step(name: str, status: str, detail: str = "") -> None:
    with _lock:
        for s in _state["steps"]:
            if s["name"] == name:
                s["status"] = status
                if detail:
                    s["detail"] = detail


def state() -> dict:
    with _lock:
        return {**_state, "steps": [dict(s) for s in _state["steps"]],
                "log": list(_state["log"][-40:])}


def ready() -> bool:
    return _state["phase"] == "ready"


def _cfg():
    from . import config as cfgmod
    return cfgmod.load(None)


def _run_steps() -> None:
    from . import appdata
    from . import components as C
    cfg = _cfg()
    for name, _ in STEPS:
        _step(name, "running")
        if name == "node":
            if not C.resolve_node(cfg):
                C.install_node(cfg, _log)
            _step(name, "done", C.resolve_node(cfg) or "")
        elif name == "showdown":
            st = C._status_showdown(cfg)
            if st.installed:
                applied = C.apply_showdown_update(cfg, _log)
                if applied:
                    appdata.reset()
            if not st.installed or not (C._ps_root(cfg) / "dist").exists():
                try:
                    ref = C.latest_showdown_commit()
                except Exception as exc:   # offline: the tested commit
                    _log(f"could not look up Showdown's latest version ({exc})")
                    ref = None
                C.install_showdown(cfg, _log, ref=ref)
                appdata.reset()
            from .showdown import commit
            _step(name, "done", commit(C._ps_root(cfg)))
        elif name == "calc":
            if not C._status_calc(cfg).installed:
                C.install_calc(cfg, _log)
            _step(name, "done")
        elif name == "icons":
            try:
                appdata.ensure_icons(_log)
                _step(name, "done")
            except Exception as exc:       # icons are cosmetic: never block on them
                _log(f"icons unavailable for now ({exc}); names are shown instead")
                _step(name, "skipped", "offline")
        elif name == "formats":
            fs = appdata.formats()
            _step(name, "done", f"{sum(f['status'] == 'ready' for f in fs)} formats")


def _check_update() -> None:
    """Background: prepare a newer Showdown for the next start."""
    from . import components as C
    stamp = ROOT / "data" / "app" / "showdown-update-check"
    try:
        if stamp.exists() and time.time() - stamp.stat().st_mtime < UPDATE_CHECK_S:
            return
        cfg = _cfg()
        prepared = C.prepare_showdown_update(cfg, _log)
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        with _lock:
            _state["update"] = ({"commit": prepared[:12], "applies": "next start"}
                                if prepared else None)
    except Exception as exc:
        _log(f"Showdown update check failed ({exc}); will try again later")


def _main() -> None:
    try:
        _run_steps()
        with _lock:
            _state["phase"] = "ready"
        _log("ready")
    except Exception as exc:
        with _lock:
            _state["phase"] = "failed"
            _state["error"] = str(exc) or type(exc).__name__
        _log(traceback.format_exc(limit=3))
        return
    _check_update()


def start(force: bool = False) -> dict:
    """Start (or restart after a failure) in a background thread."""
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return {**_state}
        if _state["phase"] == "ready" and not force:
            return {**_state}
        _state.update(phase="running", error=None,
                      steps=[{"name": n, "title": t, "status": "pending", "detail": ""}
                             for n, t in STEPS])
    _thread = threading.Thread(target=_main, name="pokelab-bootstrap", daemon=True)
    _thread.start()
    return state()

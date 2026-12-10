"""Pause, resume and stop for task processes, the same on every system.

The app's backend runs tasks without a console window. On Windows a process
without a console cannot receive Ctrl+Break, so stopping by signal did nothing
until a hard kill 90 s later (and the training then looked "running" until it
was marked stale). Instead the backend drops a small file next to the task and
the task polls for it four times a second:

  <prefix>.pause   pause: a training stops its battles at once and waits, warm
  <prefix>.resume  continue a paused training (no restart, no simulator start-up)
  <prefix>.quit    stop for good (like Ctrl+C)

POKELAB_CONTROL holds the prefix. Commands that cannot pause treat pause as quit.
"""
from __future__ import annotations

import os
import signal
import threading
from pathlib import Path

POLL_S = 0.25


def prefix() -> Path | None:
    p = os.environ.get("POKELAB_CONTROL")
    return Path(p) if p else None


def _take(p: Path, kind: str) -> bool:
    f = Path(f"{p}.{kind}")
    if f.exists():
        try:
            f.unlink()
        except OSError:
            pass
        return True
    return False


def _interrupt() -> None:
    try:
        signal.raise_signal(signal.SIGINT)
    except Exception:
        os._exit(130)


def _alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


_handlers: dict = {"pause": None, "resume": None, "quit": None}
_started = False


def set_handlers(pause=None, resume=None, quit=None) -> None:
    """A session registers how to pause/resume itself; others get Ctrl+C."""
    _handlers.update(pause=pause, resume=resume, quit=quit)


def watch() -> None:
    """Start polling (once per process). Safe to call when no prefix is set."""
    global _started
    p = prefix()
    if not p or _started:
        return
    _started = True

    parent = int(os.environ.get("POKELAB_PARENT_PID") or 0)
    checks = 0

    def loop():
        nonlocal checks
        ev = threading.Event()
        while not ev.wait(POLL_S):
            checks += 1
            if parent and checks % 8 == 0 and not _alive(parent):
                # The app's backend is gone (window closed, app quit): save and stop,
                # instead of battling on unseen. Continue picks it up next time.
                (_handlers["quit"] or _interrupt)()
                return
            if _take(p, "quit"):
                (_handlers["quit"] or _interrupt)()
            if _take(p, "pause"):
                (_handlers["pause"] or _handlers["quit"] or _interrupt)()
            if _take(p, "resume") and _handlers["resume"]:
                _handlers["resume"]()

    threading.Thread(target=loop, daemon=True, name="control").start()

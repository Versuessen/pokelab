"""Engine adapters. Each seat of a battle is driven by one of these.

  scripted  - poke-env built-in agents (in-process, free, always available)
  foulplay  - MCTS over poke-engine, search-strong (subprocess, own venv)

Subprocess engines are launched as external processes deliberately: they each
vendor incompatible poke-env versions, so they must not share our interpreter.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .server import _popen_kwargs, terminate

ROOT = Path(__file__).resolve().parent.parent

ENGINE_INFO = {
    "scripted": {
        "label": "Scripted (poke-env heuristic)",
        "cost": "~0.3 s/battle",
        "note": "Always available. Rule-based, not humanlike. Best for plumbing and calibration.",
        "needs_subprocess": False,
    },
    "foulplay": {
        "label": "foul-play (MCTS search)",
        "cost": "15-40 s/battle",
        "note": "Tactically strong, slow, plays like a computer. Use for stress tests.",
        "needs_subprocess": True,
    },
}


def venv_python(configured: str | None) -> str:
    """Absolute path to an interpreter WITHOUT resolving symlinks.

    A venv's bin/python is a symlink to the base interpreter. Path.resolve()
    follows it, so you end up running /usr/bin/pythonX with sys.prefix=/usr --
    the venv's site-packages are never on the path and every dependency
    installed into that venv appears to be missing.
    """
    p = (configured or "").strip()
    if not p:
        return sys.executable
    return os.path.abspath(os.path.expanduser(p))   # expands ~, no symlink following


def interpreter_can_import(python: str, module: str, cwd: Path | None = None,
                           timeout: int = 60) -> tuple[bool, str]:
    """Pre-flight: does this interpreter actually have the module?"""
    try:
        r = subprocess.run([python, "-c", f"import {module}"],
                           capture_output=True, text=True, timeout=timeout,
                           cwd=str(cwd) if cwd else None)
        if r.returncode == 0:
            return True, "ok"
        return False, (r.stderr or r.stdout).strip().splitlines()[-1][:200]
    except Exception as exc:
        return False, str(exc)[:200]


@dataclass
class SeatSpec:
    username: str
    team_export: str
    team_path: Path | None
    run_count: int
    battle_format: str
    role: str          # "challenger" | "acceptor"
    opponent: str = ""  # username to challenge, when role == challenger


class EngineError(RuntimeError):
    pass


# --------------------------------------------------------------------------
class SubprocessSeat:
    """Common lifecycle for engines that run as their own OS process."""

    ready_markers = ("logged in", "waiting", "challenge", "connected")

    def __init__(self, cfg, spec: SeatSpec, log_dir: Path, log=print):
        self.cfg, self.spec, self.log = cfg, spec, log
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.log_dir / f"{spec.username}.log"
        self.proc: subprocess.Popen | None = None

    def argv(self) -> list[str]:
        raise NotImplementedError

    def cwd(self) -> Path:
        raise NotImplementedError

    def env(self) -> dict:
        return dict(os.environ, PYTHONUNBUFFERED="1")

    def start(self, ready_timeout: float = 90.0) -> None:
        argv = self.argv()
        self.log(f"spawn {self.spec.username}: {' '.join(argv[:6])} ...")
        with open(self.log_path, "wb") as fh:
            self.proc = subprocess.Popen(
                argv, cwd=str(self.cwd()), stdout=fh,
                stderr=subprocess.STDOUT, env=self.env(), **_popen_kwargs())
        self._await_ready(ready_timeout)

    def _await_ready(self, timeout: float) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.log_path.exists():
                txt = self.log_path.read_text(errors="ignore").lower()
                if any(m in txt for m in self.ready_markers):
                    return
            if self.proc and self.proc.poll() is not None:
                tail = self.tail(20)
                raise EngineError(
                    f"{self.spec.username} exited early (rc={self.proc.returncode}).\n{tail}")
            time.sleep(0.4)
        self.log(f"[warn] {self.spec.username}: no ready marker; continuing anyway")
        time.sleep(2.0)

    def tail(self, n: int = 40) -> str:
        if not self.log_path.exists():
            return "(no log)"
        return "\n".join(self.log_path.read_text(errors="ignore").splitlines()[-n:])

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def exit_code(self) -> int | None:
        return None if self.proc is None else self.proc.poll()

    def finished_ok(self) -> bool:
        """Exited cleanly. A worker that completes its --run-count exits 0;
        treating that as a crash was a real bug."""
        rc = self.exit_code()
        return rc is not None and rc == 0

    def battle_results(self, my_username: str) -> list[int]:
        """Read completed battles straight out of the worker's own log.

        foul-play prints 'Winner: <username>' after each battle. That is the
        authoritative record when Showdown is not writing server-side logs.
        """
        if not self.log_path.exists():
            return []
        out: list[int] = []
        for line in self.log_path.read_text(errors="ignore").splitlines():
            m = re.search(r"\bWinner:\s*(\S+)", line)
            if m:
                out.append(1 if m.group(1).strip() == my_username else 0)
        return out

    def stop(self) -> None:
        terminate(self.proc)
        self.proc = None


# --------------------------------------------------------------------------
class FoulPlaySeat(SubprocessSeat):
    def cwd(self) -> Path:
        return self.cfg.path_of("engines.foulplay.root")

    def python(self) -> str:
        return venv_python(self.cfg.get("engines.foulplay.python"))

    def argv(self) -> list[str]:
        fp = self.cfg.get("engines.foulplay")
        a = fp["args"]
        mode = "challenge_user" if self.spec.role == "challenger" else "accept_challenge"
        argv = [
            self.python(), "run.py",
            a["websocket_uri"], self.cfg.websocket,
            a["username"], self.spec.username,
            a["bot_mode"], mode,
            a["pokemon_format"], self.spec.battle_format,
            a["run_count"], str(self.spec.run_count),
            a["search_time_ms"], str(fp["search_time_ms"]),
            a["search_parallelism"], str(fp["search_parallelism"]),
            a["log_level"], fp["log_level"],
        ]
        if self.spec.team_path:
            argv += [a["team"], self.staged_team()]
        if self.spec.role == "challenger" and self.spec.opponent:
            argv += ["--user-to-challenge", self.spec.opponent]
        return argv

    def staged_team(self) -> str:
        """Write the team where foul-play will find it, in the form it wants.

        Both the directory and the naming form are DISCOVERED by preflight
        (pokelab.preflight.probe_foulplay_team_arg) rather than assumed, because
        they differ between foul-play versions.
        """
        root_cfg = self.cfg.get("engines.foulplay.team_root") or ""
        form = self.cfg.get("engines.foulplay.team_arg_form") or "{fmt}/{stem}.txt"
        stem = self.spec.username
        fmt = self.spec.battle_format

        if form == "__ABS__":
            import tempfile
            dest = Path(tempfile.gettempdir()) / f"{stem}.txt"
            dest.write_text(self.spec.team_export, encoding="utf-8")
            return str(dest)

        root = Path(root_cfg) if root_cfg else (
            self.cfg.path_of("engines.foulplay.root") / "teams" / "teams")
        rel = form.format(fmt=fmt, stem=stem)
        dest = root / (rel if rel.endswith(".txt") else rel + ".txt")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(self.spec.team_export, encoding="utf-8")
        return rel.replace("\\", "/")


SEAT_CLASSES = {"foulplay": FoulPlaySeat}


def make_seat(engine: str, cfg, spec: SeatSpec, log_dir: Path, log=print) -> SubprocessSeat:
    if engine not in SEAT_CLASSES:
        raise EngineError(f"{engine!r} is not a subprocess engine")
    return SEAT_CLASSES[engine](cfg, spec, log_dir, log)


def engine_available(engine: str, cfg) -> tuple[bool, str]:
    """Cheap pre-flight so the UI can grey out engines that aren't installed."""
    if engine == "scripted":
        try:
            import poke_env  # noqa: F401
            return True, "ready"
        except ImportError:
            return False, "poke-env not installed"
    root = cfg.path_of(f"engines.{engine}.root")
    if not root.exists():
        return False, f"not found at {root}"
    py_cfg = cfg.get(f"engines.{engine}.python") or ""
    if not py_cfg:
        return False, "no interpreter configured (needs its own venv)"
    py = venv_python(py_cfg)
    if not Path(py).exists():
        return False, f"interpreter missing: {py}"
    probe = {"foulplay": "fp"}[engine]
    ok, why = interpreter_can_import(py, probe, cwd=root)
    if not ok:
        return False, f"{Path(py).name} cannot import {probe}: {why}"
    return True, f"ready ({py})"

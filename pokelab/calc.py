"""Python side of js/calc_tool.js (@smogon/calc): matchup matrices and stats.

Damage calcs are a PRE-FILTER signal only (prefilter.py). They never decide a
team's value; battles do.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
JS = HERE / "js"


def available() -> bool:
    return (JS / "node_modules" / "@smogon" / "calc").exists()


class Calc:
    def __init__(self, cfg):
        from .showdown import _node
        if not available():
            raise RuntimeError("@smogon/calc missing: run `npm install` in pokelab/js "
                               "(setup does this)")
        self.proc = subprocess.Popen([_node(cfg), str(JS / "calc_tool.js")], cwd=str(JS),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, bufsize=1)
        import atexit
        atexit.register(self.close)

    def call(self, **req) -> dict:
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("calc_tool.js exited")
        out = json.loads(line)
        if "error" in out:
            raise RuntimeError(out["error"])
        return out

    def matrix(self, team: list[dict], threats: list[dict], champions: bool = False) -> dict:
        return self.call(op="matrix", team=team, threats=threats, champions=champions)

    def duel(self, team: list[dict], threats: list[dict], champions: bool = False) -> dict:
        """Best move each way per (team mon, threat) with range and calc description."""
        return self.call(op="duel", team=team, threats=threats, champions=champions)

    def stats(self, sets: list[dict], champions: bool = False) -> list[dict | None]:
        return self.call(op="stats", sets=sets, champions=champions)["stats"]

    def close(self):
        if self.proc.poll() is not None:
            return
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

"""Python side of js/teams_tool.js: one node process, many requests.

    with ShowdownTools(cfg) as sd:
        sets = sd.import_text(export)
        problems = sd.validate("gen9ou", sets)     # None when legal

Requests are answered in order over a pipe, so this is not thread-safe; give
each thread its own instance.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


class ShowdownTools:
    def __init__(self, cfg):
        from .showdown import _node, built
        ps_root = cfg.path_of("server.ps_root")
        if not built(ps_root):
            raise RuntimeError(f"Showdown at {ps_root} is not built (no dist/)")
        self.proc = subprocess.Popen(
            [_node(cfg), str(HERE / "js" / "teams_tool.js"), str(ps_root)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=10)
            except Exception:
                self.proc.kill()

    def call(self, **req) -> dict:
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("teams_tool.js exited")
        reply = json.loads(line)
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return reply

    # convenience wrappers ------------------------------------------------
    def import_text(self, text: str) -> list[dict]:
        return self.call(op="import", text=text)["sets"]

    def export(self, sets: list[dict]) -> str:
        return self.call(op="export", sets=sets)["text"]

    def pack(self, sets: list[dict]) -> str:
        return self.call(op="pack", sets=sets)["packed"]

    def validate(self, fmt: str, sets: list[dict]) -> list[str] | None:
        return self.call(op="validate", format=fmt, sets=sets)["problems"]

    def names(self, fmt: str, kind: str, ids: list[str]) -> dict[str, str | None]:
        return self.call(op="names", format=fmt, kind=kind, ids=list(ids))["names"]

    def species(self, fmt: str, names: list[str]) -> dict[str, dict | None]:
        return self.call(op="species", format=fmt, names=list(names))["species"]

    def moves(self, fmt: str, names: list[str]) -> dict[str, dict | None]:
        return self.call(op="moves", format=fmt, names=list(names))["moves"]

    def rules(self, fmt: str) -> set[str]:
        return set(self.call(op="rules", format=fmt)["rules"])

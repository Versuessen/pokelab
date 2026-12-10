"""Browser control panel — the no-WSLg fallback.

Windows can always reach a port inside WSL over localhost (that direction of
the forwarding works), so serving a page from WSL and opening it in the Windows
browser sidesteps WSLg entirely. Stdlib only; no extra dependencies.

    ./start-pokelab.sh --web        then open http://localhost:8770
"""
from __future__ import annotations

import json
import threading
import time
import traceback
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import config as cfgmod
from . import db, doctor, meta, report, teams as teamlib
from .server import ShowdownServer, free_port, port_open

ROOT = Path(__file__).resolve().parent.parent


class State:
    def __init__(self):
        self.cfg = cfgmod.load()
        self.log: deque[str] = deque(maxlen=600)
        self.server: ShowdownServer | None = None
        self.runner = None
        self.busy = ""
        self.progress = {"done": 0, "total": 0, "wr": 0.0, "n": 0, "eta_s": 0,
                         "rate_per_s": 0.0}
        self.lock = threading.Lock()

    def say(self, msg) -> None:
        line = str(msg).rstrip()
        if line:
            self.log.append(f"{time.strftime('%H:%M:%S')}  {line}")

    def bg(self, name, fn):
        if self.busy:
            self.say(f"busy with {self.busy}; ignoring {name}")
            return
        def wrap():
            self.busy = name
            self.say(f"--- {name} started ---")
            try:
                fn()
            except Exception as exc:
                self.say(f"!! {name} failed: {exc}")
                for l in traceback.format_exc(limit=5).splitlines():
                    self.say("   " + l)
            finally:
                self.say(f"--- {name} finished ---")
                self.busy = ""
        threading.Thread(target=wrap, daemon=True).start()


S = State()


# ---------------------------------------------------------------- actions
def a_start_server():
    host = S.cfg.get("server.host")
    port = int(S.cfg.get("server.port"))
    if port_open(host, port):
        S.say(f"server already listening on {host}:{port}")
        return
    newp = free_port(host, port)
    if newp != port:
        S.say(f"port {port} busy -> {newp}")
        S.cfg.set("server.port", newp)
        S.cfg.save()
        port = newp
    from .server import server_from_cfg
    S.server = server_from_cfg(S.cfg, log=S.say)
    S.server.start()


def a_stop_server():
    if S.server:
        S.server.stop()
        S.say("server stopped")
    else:
        S.say("no server owned by this session")


def a_smoke():
    import asyncio
    from .scripted import smoke_test
    ok = asyncio.run(smoke_test(S.cfg, log=S.say))
    S.say("smoke test PASSED" if ok else "!! smoke test failed")


def a_validate():
    fmt = S.cfg["battle_format"]
    pool = []
    mine = S.cfg.path_of("teams.mine")
    if mine.exists() and mine.is_file():
        pool.append(teamlib.load_team(mine, "mine"))
    pool += teamlib.load_dir(ROOT / "teams" / "meta" / fmt, "meta")
    bad = 0
    for t in pool:
        ok, msg = teamlib.validate(t, fmt, S.cfg.path_of("server.ps_root"))
        bad += (not ok)
        S.say(f"  {'VALID  ' if ok else 'INVALID'} {t.label}"
              + ("" if ok else f"  {msg[:90]}"))
    S.say(f"{len(pool)} teams, {bad} invalid")


def a_gen_meta(n: int):
    fmt = S.cfg["battle_format"]
    dest = ROOT / "teams" / "meta" / fmt
    meta.build_library(fmt, n, dest, seed=int(S.cfg.get("seed", 7)), log=S.say)
    S.cfg.set("teams.meta_dir", str(dest.relative_to(ROOT)))
    S.cfg.save()


def a_save_team(text: str, name: str):
    fmt = S.cfg["battle_format"]
    dest = ROOT / "teams" / "mine" / fmt / f"{name or 'v1'}.txt"
    t = teamlib.team_from_text(text, name or "v1", dest)
    S.cfg.set("teams.mine", str(dest.relative_to(ROOT)))
    S.cfg.save()
    S.say(f"saved {t.label} ({', '.join(t.species)})")


def a_run():
    from .runner import BatchRunner
    from .telemetry import ingest_pending
    if S.cfg.get("server.auto_start") and not port_open(
            S.cfg.get("server.host"), int(S.cfg.get("server.port"))):
        a_start_server()
    S.runner = BatchRunner(S.cfg, log=S.say,
                           on_progress=lambda d: S.progress.update(d))
    S.runner.run()
    con = db.connect(S.cfg.path_of("storage.db"))
    ingest_pending(S.cfg, con, log=S.say)
    try:
        md, html = report.build(S.cfg, run_id=S.runner.run_id, log=S.say)
        S.say(f"report: {html.name}")
    except Exception as exc:
        S.say(f"report skipped: {exc}")
    try:
        from . import datasheet
        datasheet.build(S.cfg, S.runner.run_id, log=S.say)
    except Exception as exc:
        S.say(f"datasheet skipped: {exc}")


def a_stop_run():
    if S.runner:
        S.runner.stop()
        S.say("stop requested — finishing current shard")


def a_datasheet():
    from . import datasheet
    from .telemetry import ingest_pending
    con = db.connect(S.cfg.path_of("storage.db"))
    ingest_pending(S.cfg, con, log=S.say)
    for f in datasheet.build(S.cfg, S.cfg.run_id, log=S.say):
        S.say(f"  {f.name}")


def a_report():
    from .telemetry import ingest_pending
    con = db.connect(S.cfg.path_of("storage.db"))
    ingest_pending(S.cfg, con, log=S.say)
    md, html = report.build(S.cfg, log=S.say)
    S.say(f"report: {html.name}")


# ---------------------------------------------------------------- http
from .webpage import PAGE


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if path == "/api/status":
            checks = [{"name": c.name, "ok": c.ok, "detail": c.detail}
                      for c in doctor.all_checks(S.cfg)]
            cal = {}
            try:
                con = db.connect(S.cfg.path_of("storage.db"))
                lb = db.leaderboard(con, 15)
                for r in con.execute("SELECT my_engine, opp_engine, sec_per_battle "
                                     "FROM calibration ORDER BY id"):
                    cal[f"{r['my_engine']}|{r['opp_engine']}"] = r["sec_per_battle"]
            except Exception:
                lb = []
            rp = S.cfg.path_of("storage.reports")
            reports = []
            if rp.exists():
                reports = sorted((p.name for p in rp.glob("*.html")), reverse=True)[:10]
                for d in sorted(rp.glob("datasheet-*"), reverse=True)[:6]:
                    if d.is_dir():
                        reports.append(f"{d.name}/datasheet.md")
            from . import browser as tb
            from .server import port_open
            from .stats import wilson
            fmt = S.cfg["battle_format"]
            prog = dict(S.progress)
            if prog.get("n"):
                lo, hi = wilson(int(prog["wr"] * prog["n"]), int(prog["n"]))
                prog["ci"] = f"{lo*100:.0f}–{hi*100:.0f}%"
            mine_dir = ROOT / "teams" / "mine" / fmt
            my_teams = sorted(p.stem for p in mine_dir.glob("*.txt")) \
                if mine_dir.exists() else []
            cur_mine = Path(S.cfg.get("teams.mine") or "").stem
            return self._send(200, json.dumps({
                "busy": S.busy, "log": list(S.log), "doctor": checks,
                "progress": prog, "leaderboard": lb, "reports": reports,
                "battle_format": fmt,
                "battles_per_matchup": S.cfg.get("batch.battles_per_matchup"),
                "server_up": port_open(S.cfg.get("server.host"),
                                       int(S.cfg.get("server.port"))),
                "formats": tb.formats_available(),
                "catalog": tb.load_catalog(S.cfg),
                "installed": sorted(tb.installed(S.cfg, fmt)),
                "local_teams": tb.local_teams(S.cfg, fmt),
                "my_teams": my_teams, "my_team": cur_mine,
                "calibration": cal,
            }))
        if path.startswith("/reports/"):
            rel = unquote(path[len("/reports/"):]).lstrip("/")
            base = S.cfg.path_of("storage.reports").resolve()
            f = (base / rel).resolve()
            if not str(f).startswith(str(base)):
                return self._send(404, "not found", "text/plain")
            if f.exists() and f.suffix in (".html", ".md", ".csv", ".json"):
                ctype = ("text/html; charset=utf-8" if f.suffix == ".html"
                         else "text/plain; charset=utf-8")
                return self._send(200, f.read_bytes(), ctype)
            return self._send(404, "not found", "text/plain")
        return self._send(404, "not found", "text/plain")

    def do_POST(self):
        if urlparse(self.path).path != "/api/action":
            return self._send(404, "not found", "text/plain")
        n = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            body = {}
        a = body.get("action", "")

        if a == "run":
            S.cfg.set("battle_format", body.get("fmt") or "gen9ou")
            S.cfg.set("batch.battles_per_matchup", int(body.get("n") or 200))
            S.cfg.set("engines.my_seat", body.get("me") or "scripted")
            S.cfg.set("engines.opp_seat", body.get("op") or "scripted")
            if body.get("workers"):
                S.cfg.set("batch.workers", int(body["workers"]))
            if body.get("stms"):
                S.cfg.set("engines.foulplay.search_time_ms", int(body["stms"]))
            if body.get("myteam"):
                S.cfg.set("teams.mine",
                          f"teams/mine/{S.cfg['battle_format']}/{body['myteam']}.txt")
            S.cfg.set("teams.meta_dir", f"teams/meta/{S.cfg['battle_format']}")
            S.cfg.save()
            S.bg("run", a_run)
        elif a == "save_team":
            S.bg("save team", lambda: a_save_team(body.get("text", ""), body.get("name", "v1")))
        elif a == "gen_meta":
            S.cfg.set("battle_format", body.get("fmt") or "gen9ou")
            S.bg("generate meta teams", lambda: a_gen_meta(int(body.get("n") or 12)))
        elif a == "set_format":
            S.cfg.set("battle_format", body.get("fmt") or "gen9ou")
            S.cfg.set("teams.meta_dir", f"teams/meta/{S.cfg['battle_format']}")
            S.cfg.save()
        elif a == "refresh_catalog":
            from . import browser as tb
            S.bg("refresh catalog",
                 lambda: tb.refresh(S.cfg, [body.get("fmt")] if body.get("fmt") else None,
                                    log=S.say))
        elif a == "install":
            from . import browser as tb
            S.bg("install team", lambda: tb.install(S.cfg, body.get("id",""), log=S.say))
        elif a == "uninstall":
            from . import browser as tb
            tid = body.get("id", "")
            def _rm():
                for t in tb.local_teams(S.cfg, body.get("fmt") or S.cfg["battle_format"]):
                    f = ROOT / "teams" / "meta" / (body.get("fmt") or S.cfg["battle_format"]) / f"{t['stem']}.txt"
                    if tid in f.read_text(errors="ignore")[:200]:
                        tb.uninstall(S.cfg, body.get("fmt") or S.cfg["battle_format"],
                                     t["stem"], log=S.say)
            S.bg("remove team", _rm)
        elif a == "uninstall_local":
            from . import browser as tb
            tb.uninstall(S.cfg, body.get("fmt") or S.cfg["battle_format"],
                         body.get("stem",""), log=S.say)
        elif a == "add_url":
            from . import browser as tb
            S.bg("add paste", lambda: tb.install(
                S.cfg, tb.add_by_url(S.cfg, body.get("url",""),
                                     body.get("fmt") or "gen9ou", log=S.say)["id"],
                log=S.say))
        elif a == "fetch_paste":
            from . import teams as tl
            S.bg("fetch paste",
                 lambda: S.say("PASTE>>> " + tl.fetch_pokepaste(body.get("url",""))))
        elif a == "validate":
            S.bg("validate teams", a_validate)
        elif a == "start_server":
            S.bg("start server", a_start_server)
        elif a == "stop_server":
            a_stop_server()
        elif a == "smoke":
            S.bg("smoke test", a_smoke)
        elif a == "report":
            S.bg("report", a_report)
        elif a == "datasheet":
            S.bg("datasheet", a_datasheet)
        elif a == "stop_run":
            a_stop_run()
        else:
            S.say(f"unknown action {a!r}")
        return self._send(200, json.dumps({"ok": True}))


def serve(port: int = 8770) -> None:
    S.say("PokéLab browser interface starting")
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("\n" + "=" * 62)
    print("  PokéLab is running.  Open this in your Windows browser:")
    print(f"      http://localhost:{port}")
    print("=" * 62 + "\n  (Ctrl-C here to stop)\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down")
        if S.server:
            S.server.stop()
        httpd.shutdown()

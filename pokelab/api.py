"""Local HTTP API for the PokeLab desktop app.

    python pokelab.py api [--port 0] [--token TOKEN] [--parent-pid PID]

* Binds 127.0.0.1 only. Every request needs the token (header
  `Authorization: Bearer <token>` or `?token=` for links the webview opens).
* Prints `POKELAB_API <port>` on stdout once listening (the app reads it).
* Exits when the parent process (the app) goes away.
* Long-running work (training, evaluation, plans, reviews, installs) runs as a
  whitelisted `pokelab.py` subprocess with its output captured: the same code
  paths as the CLI, isolated from the API process.

Nothing here talks to a public server: the API only drives the local lab.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
IS_WIN = os.name == "nt"
VERSION_FILE = ROOT / "VERSION"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")   # terminal colours from setup scripts
ALLOWED_ORIGINS = {"tauri://localhost", "http://tauri.localhost", "https://tauri.localhost",
                   "http://localhost:1420", "http://127.0.0.1:1420"}


def app_version() -> str:
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return "dev"


# ===================================================================== tasks
CONTROL = ROOT / "data" / "app" / "control"


def kill_tree(proc) -> None:
    """Kill a task and everything it started (simulator, battle bots)."""
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                           creationflags=0x08000000, timeout=20)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        try:
            proc.kill()
        except OSError:
            pass


class Task:
    def __init__(self, kind: str, argv: list[str], title: str):
        self.id = uuid.uuid4().hex[:10]
        self.kind, self.argv, self.title = kind, argv, title
        self.lines: deque[tuple[int, str]] = deque(maxlen=4000)
        self.seq = 0
        self.status = "running"
        self.code: int | None = None
        self.started = time.time()
        self.ended: float | None = None
        self.session: str | None = None
        self.outputs: list[str] = []
        self.lock = threading.Lock()
        CONTROL.mkdir(parents=True, exist_ok=True)
        self.control = CONTROL / self.id
        for k in ("pause", "resume", "quit"):
            Path(f"{self.control}.{k}").unlink(missing_ok=True)
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
                   POKELAB_CONTROL=str(self.control))
        kw = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | 0x08000000}
              if IS_WIN else {"start_new_session": True})
        self.proc = subprocess.Popen([sys.executable, str(ROOT / "pokelab.py"), *argv],
                                     cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", errors="replace", bufsize=1,
                                     **kw)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            line = ANSI.sub("", line.rstrip("\n"))
            if line.startswith("[ps]") or line.startswith("spawn subproc "):
                continue                      # server and bot-process chatter
            m = re.search(r"\bsession (\S+) created\b", line)
            if m and not self.session:
                self.session = m.group(1)
            if line.startswith("[session] paused (warm"):
                self.status = "paused"
            elif line.startswith("[session] resumed") and self.status in ("resuming", "paused"):
                self.status = "running"
            m = re.search(r"((?:/|[A-Za-z]:\\)\S+\.(?:html|md|pdf))\b", line)
            if m:
                self.outputs.append(m.group(1))
            with self.lock:
                self.seq += 1
                self.lines.append((self.seq, line))
        self.code = self.proc.wait()
        self.ended = time.time()
        if self.status in ("stopping", "pausing", "paused", "resuming"):
            self.status = "stopped"
        else:
            self.status = "done" if self.code == 0 else "failed"

    def _signal(self, kind: str) -> None:
        try:
            Path(f"{self.control}.{kind}").write_text(str(time.time()), "utf-8")
        except OSError:
            pass

    def pause(self):
        """Stop battling now; the process waits warm and resumes instantly."""
        if self.proc.poll() is not None or self.status not in ("running", "resuming"):
            return
        self.status = "pausing"
        self._signal("pause")

    def resume(self):
        if self.proc.poll() is not None or self.status not in ("paused", "pausing"):
            return
        self.status = "resuming"
        self._signal("resume")

    def stop(self):
        if self.proc.poll() is not None:
            return
        self.status = "stopping"
        self._signal("quit")              # works without a console (Windows)
        if not IS_WIN:
            try:
                os.killpg(self.proc.pid, signal.SIGINT)
            except OSError:
                pass

        def hard():
            time.sleep(30)
            if self.proc.poll() is None:
                kill_tree(self.proc)
        threading.Thread(target=hard, daemon=True).start()

    def as_dict(self, since: int = 0, tail: int = 400) -> dict:
        with self.lock:
            lines = [(s, l) for s, l in self.lines if s > since][-tail:]
        return {"id": self.id, "kind": self.kind, "title": self.title, "argv": self.argv,
                "status": self.status, "code": self.code, "started": self.started,
                "ended": self.ended, "session": self.session, "outputs": self.outputs,
                "seq": self.seq, "lines": lines}


def _opt(args: list, flag: str, value) -> None:
    if value not in (None, "", False):
        args += [flag] if value is True else [flag, str(value)]


def _safe_rel(p: str | None, base: str = "") -> str | None:
    """A path inside the PokeLab folder (relative or absolute), else ValueError."""
    if not p:
        return None
    full = (ROOT / p).resolve() if not Path(p).is_absolute() else Path(p).resolve()
    if base:
        root = (ROOT / base).resolve()
        if root not in full.parents and full != root:
            raise ValueError(f"{p} is outside {base}/")
    elif ROOT.resolve() not in full.parents:
        raise ValueError(f"{p} is outside the PokéLab folder")
    return str(full)


def build_argv(kind: str, p: dict) -> tuple[list[str], str]:
    """Whitelisted task kinds -> pokelab.py argument lists."""
    a: list[str] = []
    if kind == "train":
        mode = p.get("mode", "optimize")
        if mode not in ("optimize", "build", "novel"):
            raise ValueError("mode must be optimize, build or novel")
        a = ["train", "--mode", mode]
        _opt(a, "--team", _safe_rel(p.get("team")))
        _opt(a, "--constraints", _safe_rel(p.get("constraints")))
        _opt(a, "--budget", p.get("budget"))
        _opt(a, "--battles", p.get("battles"))
        _opt(a, "--name", p.get("name"))
        return a, f"Train ({mode})"
    if kind in ("resume", "confirm"):
        a = [kind, str(p["session"])]
        _opt(a, "--budget", p.get("budget"))
        _opt(a, "--battles", p.get("battles"))
        return a, f"{kind.title()} {p['session']}"
    if kind == "humanize":
        a = ["humanize"]
        if p.get("session"):
            a.append(str(p["session"]))
        _opt(a, "--team", ",".join(_safe_rel(t) for t in p.get("teams") or []) or None)
        _opt(a, "--pool", p.get("pool"))
        _opt(a, "--humanlike", p.get("humanlike"))
        _opt(a, "--ceiling", p.get("ceiling"))
        _opt(a, "--budget", p.get("budget"))
        return a, "Humanlike vs ceiling"
    if kind == "ablate":
        a = ["ablate"]
        _opt(a, "--team", _safe_rel(p.get("team")))
        _opt(a, "--budget", p.get("budget"))
        return a, "Ablation"
    if kind == "plan":
        a = ["plan"]
        _opt(a, "--team", _safe_rel(p.get("team")))
        fmt = str(p.get("format") or "")
        if fmt and re.fullmatch(r"[a-z0-9]+", fmt):
            _opt(a, "--format", fmt)
        _opt(a, "--pilot", p.get("pilot"))
        return a, "Build game plan"
    if kind == "collect":
        a = ["plan", "collect"]
        _opt(a, "--team", _safe_rel(p.get("team")))
        _opt(a, "--budget", p.get("budget") or "1h")
        return a, "Collect plan data"
    if kind == "review":
        src = str(p.get("source") or "")
        if not re.match(r"https://replay\.pokemonshowdown\.com/", src):
            if "://" in src:   # only finished, public replays; never a live battle
                raise ValueError("review takes a replay.pokemonshowdown.com link or a saved log")
            src = _safe_rel(src) or ""
        a = ["review", src]
        _opt(a, "--team", _safe_rel(p.get("team")))
        _opt(a, "--player", p.get("player"))
        _opt(a, "--no-engine", bool(p.get("no_engine")))
        return a, "Replay review"
    if kind == "component":
        name = str(p.get("name"))
        from .components import ORDER
        if name not in ORDER:
            raise ValueError(f"unknown component {name}")
        return ["components", "install", name], f"Install {name}"
    if kind == "auto":
        from .appapi import auto_spec
        return ["auto", "--spec", str(auto_spec(p))], "Training"
    if kind == "build-field":
        return ["build-field"], "Build opponent field"
    if kind == "calibrate":
        a = ["calibrate", "--engine", str(p.get("engine") or "scripted")]
        _opt(a, "--vs", p.get("vs"))
        _opt(a, "--n", p.get("n") or 10)
        return a, "Calibrate engine speed"
    raise ValueError(f"unknown task kind {kind!r}")


# ===================================================================== views
def _cfg():
    from . import config as cfgmod
    return cfgmod.load(None)


def status_view() -> dict:
    from .components import status as comp_status
    from .server import port_open
    cfg = _cfg()
    return {"version": app_version(), "root": str(ROOT), "platform": sys.platform,
            "python": sys.version.split()[0], "format": cfg["battle_format"],
            "components": comp_status(cfg),
            "server_running": port_open(cfg.get("server.host"), int(cfg.get("server.port"))),
            "evaluation": cfg.get("evaluation") or {},
            "seats": {"my": cfg.get("engines.my_seat"), "opp": cfg.get("engines.opp_seat")},
            "team": str(cfg.path_of("teams.mine"))}


def sessions_view() -> list[dict]:
    from . import db
    cfg = _cfg()
    con = db.connect(cfg.path_of("storage.db"))
    rows = con.execute(
        "SELECT s.session_id, s.mode, s.status, s.format, s.used_s, s.budget_s, "
        "s.budget_battles, s.created_at, s.updated_at, s.name, (SELECT COUNT(*) FROM battles b "
        "WHERE b.run_id=s.session_id) n FROM sessions s ORDER BY s.created_at DESC LIMIT 200"
    ).fetchall()
    return [_mark_stale(dict(r)) for r in rows]


def _mark_stale(d: dict, max_age_s: float = 900) -> dict:
    """A 'running' session not updated for 15 min: its process was killed or
    crashed (app closed, computer slept). Resume continues it."""
    from datetime import datetime, timezone
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(d["updated_at"])).total_seconds()
    except (KeyError, TypeError, ValueError):
        age = 0
    if d.get("status") == "running":
        sid = d.get("session_id") or d.get("id")
        cur = CURRENT
        mine = [t for t in (cur.tasks.values() if cur is not None else [])
                if t.session == sid or (sid and sid in t.argv)]
        owned = any(t.proc.poll() is None for t in mine)
        # Its process ended here (stopped, crashed): interrupted now. Not run by this app
        # (closed, restarted): interrupted after 5 min without news.
        if age > max_age_s or (cur is not None and not owned and (mine or age > 300)):
            d["status"] = "stale"
    return d


def _leader_estimates(s) -> list[dict]:
    """Best-so-far teams with CIs, per mode."""
    from .seqstats import weighted_estimate
    mode, st = s.row["mode"], s.state
    out = []
    try:
        _, w = s.opponents(False)
    except Exception:  # noqa: BLE001
        w = {}
    if mode == "optimize":
        for label, key in (("incumbent", st.get("incumbent")), ("original", s.row.get("original_key"))):
            if key:
                e = weighted_estimate(s.records(key), w) if w else None
                out.append({"label": label, "key": key, "estimate": e})
    elif mode in ("build", "novel"):
        if st.get("final_result"):
            for t in st["final_result"]:
                out.append({"label": "/".join(t["niche"]), "key": t["key"],
                            "estimate": t["estimate"], "fresh": True})
        else:
            for niche, key in list((st.get("archive") or {}).items())[:8]:
                out.append({"label": niche, "key": key, "fresh": False,
                            "estimate": weighted_estimate(s.records(key), w) if w else None})
    elif mode == "humanize":
        from .humanize import team_result
        for t in st.get("teams", []):
            r = team_result(s, t["key"])
            r.pop("pairs", None)
            out.append({"label": t["label"], "key": t["key"], "humanize": r})
    return out


def _heatmap(s, max_rows: int = 12, max_cols: int = 24) -> dict:
    rows = s.con.execute(
        "SELECT j.candidate_key c, b.matchup_id m, COUNT(*) n FROM battles b JOIN session_jobs j "
        "ON j.job_id=b.job_id WHERE j.session_id=? GROUP BY c, m", (s.id,)).fetchall()
    by_c: dict[str, int] = {}
    by_m: dict[str, int] = {}
    for r in rows:
        by_c[r["c"]] = by_c.get(r["c"], 0) + r["n"]
        by_m[r["m"]] = by_m.get(r["m"], 0) + r["n"]
    cands = sorted(by_c, key=lambda k: -by_c[k])[:max_rows]
    opps = sorted(by_m, key=lambda k: -by_m[k])[:max_cols]
    cell = {(r["c"], r["m"]): r["n"] for r in rows}
    return {"rows": cands, "cols": opps,
            "cells": [[cell.get((c, m), 0) for m in opps] for c in cands],
            "row_totals": [by_c[c] for c in cands], "total": sum(by_c.values())}


def _rate(s) -> dict:
    rows = [r[0] for r in s.con.execute(
        "SELECT created_at FROM battles WHERE run_id=? ORDER BY created_at DESC LIMIT 300",
        (s.id,))]
    if len(rows) < 2:
        return {"per_min": None}
    from datetime import datetime
    t1, t0 = datetime.fromisoformat(rows[0]), datetime.fromisoformat(rows[-1])
    span = max((t1 - t0).total_seconds(), 1.0)
    return {"per_min": round(len(rows) / span * 60, 2), "window": len(rows)}


def _value_of_time(leaders: list[dict], rate: dict, share_hint: float = 0.3) -> list[dict]:
    """How much the leader's interval would narrow with more time (CI half-width
    shrinks as 1/sqrt(n)). Assumes the leader keeps ~30 % of new battles."""
    per_min = rate.get("per_min")
    if not per_min:
        return []
    est = next((l["estimate"] for l in leaders if l.get("estimate")), None)
    if not est:
        return []
    mean, lo, hi, n = est
    hw = (hi - lo) / 2
    out = []
    for minutes in (15, 30, 60, 120):
        n2 = n + share_hint * per_min * minutes
        out.append({"minutes": minutes, "battles": round(per_min * minutes),
                    "halfwidth_now": round(hw * 100, 1),
                    "halfwidth_then": round(hw * (n / n2) ** 0.5 * 100, 1)})
    return out


def session_view(sid: str) -> dict:
    from . import session as sm
    cfg = _cfg()
    s = sm.Session.open(cfg, sid, log=lambda m: None)
    r = _mark_stale(dict(s.row))
    r.pop("config_json", None)
    leaders = _leader_estimates(s)
    rate = _rate(s)
    return {"row": r, "battles": s.battles_played(), "status_text": sm.status_text(cfg, sid),
            "leaders": leaders, "heatmap": _heatmap(s), "rate": rate,
            "more_time": _value_of_time(leaders, rate),
            "state": {k: v for k, v in s.state.items()
                      if k in ("phase", "gen", "sweep", "slot", "rho", "teams", "pool",
                               "humanlike", "ceiling", "constraints", "swaps_accepted")}}


def teams_view() -> list[dict]:
    cfg = _cfg()
    mine = cfg.path_of("teams.mine")
    out = []
    for p in sorted((ROOT / "teams").rglob("*.txt")):
        if "fields" in p.parts:
            continue
        out.append({"path": str(p.relative_to(ROOT)), "name": p.stem,
                    "folder": str(p.parent.relative_to(ROOT)), "mine": p.resolve() == mine.resolve(),
                    "mtime": p.stat().st_mtime})
    return out


def validate_team(export: str, constraints: str | None) -> dict:
    from .constraints import Constraints
    from .roles import DexCache, mon_roles
    from .sdtools import ShowdownTools
    from .strategy.vs import normalize_export
    cfg = _cfg()
    c = Constraints.load(_safe_rel(constraints)) if constraints else Constraints.from_dict({})
    fmt = c.format or cfg["battle_format"]
    u = None
    try:
        from . import usage as usage_mod
        u = usage_mod.load(fmt, int(cfg.get("usage.cutoff") or 1500), log=lambda m: None)
    except Exception:  # noqa: BLE001
        pass
    with ShowdownTools(cfg) as sd:
        sets = sd.import_text(export)
        probs = sd.validate(fmt, sets) or []
        dex = DexCache(sd, fmt)
        mons = [{"species": x["species"], "item": x.get("item"), "ability": x.get("ability"),
                 "tera": x.get("teraType"), "moves": x.get("moves"),
                 "roles": sorted(mon_roles(x, dex))} for x in sets]
        violations = c.check(sets, dex, u) if constraints else []
        clean = sd.export(sets)
    return {"format": fmt, "legal": not probs, "problems": probs, "mons": mons,
            "violations": violations, "export": normalize_export(clean)}


def plan_view(team: str | None) -> dict:
    from .strategy.vs import load, plan_path_for_export
    cfg = _cfg()
    tp = Path(_safe_rel(team)) if team else cfg.path_of("teams.mine")
    pp = plan_path_for_export(tp.read_text(encoding="utf-8"))
    if not pp.exists():
        return {"built": False, "team": str(tp)}
    plan = load(pp)
    rep = cfg.path_of("storage.reports")
    base = f"plan-{plan['team_key']}"
    return {"built": True, "team": str(tp), "team_key": plan["team_key"],
            "built_at": plan["built_at"], "data": plan["data"], "identity": plan["identity"],
            "rules": {k: plan["rules"][k] for k in ("q", "tested", "summary")},
            "survivors": len(plan["rules"]["survivors"]),
            "reports": {k: str(rep / f) for k, f in (("plan", f"{base}.html"),
                                                    ("cheatsheet", f"{base}-cheatsheet.html"),
                                                    ("markdown", f"{base}.md"))
                        if (rep / f).exists()}}


def vs_view(team: str | None, six: str) -> dict:
    from .strategy import vs as V
    cfg = _cfg()
    tp = Path(_safe_rel(team)) if team else cfg.path_of("teams.mine")
    pp = V.plan_path_for_export(tp.read_text(encoding="utf-8"))
    if not pp.exists():
        raise FileNotFoundError("no game plan built for this team yet")
    res = V.lookup(V.load(pp), six)
    res["text"] = V.text(res)
    return res


def reports_view() -> list[dict]:
    cfg = _cfg()
    d = cfg.path_of("storage.reports")
    if not d.exists():
        return []
    return [{"name": p.name, "path": str(p), "mtime": p.stat().st_mtime, "size": p.stat().st_size}
            for p in sorted(d.iterdir(), key=lambda p: -p.stat().st_mtime)
            if p.suffix in (".html", ".md", ".pdf")]


SETTINGS = {
    "battle_format": "battle_format", "my_seat": "engines.my_seat",
    "opp_seat": "engines.opp_seat", "workers": "batch.workers",
    "pool": "evaluation.pool", "humanlike": "evaluation.humanlike",
    "ceiling": "evaluation.ceiling", "objective": "optimize.objective",
    "team": "teams.mine", "usage_cutoff": "usage.cutoff",
}


def settings_view() -> dict:
    cfg = _cfg()
    from . import pools as pl
    return {"values": {k: cfg.get(v) for k, v in SETTINGS.items()},
            "pools": pl.available(),
            "constraints": sorted(str(p.relative_to(ROOT))
                                  for p in (ROOT / "config" / "constraints").glob("*.yaml"))}


def save_settings(values: dict) -> dict:
    from .engines import parse_policy
    cfg = _cfg()
    for k, v in values.items():
        if k not in SETTINGS:
            raise ValueError(f"unknown setting {k}")
        if k in ("my_seat", "opp_seat", "humanlike", "ceiling") and v:
            parse_policy(v)
        if k == "workers":
            v = max(1, min(16, int(v)))
        cfg.set(SETTINGS[k], v)
    cfg.save()
    return settings_view()


# ===================================================================== server
CURRENT = None      # the running API (for routes that start or stop tasks)


class API:
    def __init__(self, token: str):
        global CURRENT
        self.token = token
        self.tasks: dict[str, Task] = {}
        CURRENT = self

    def start_task(self, kind: str, params: dict) -> dict:
        argv, title = build_argv(kind, params)
        t = Task(kind, argv, title)
        self.tasks[t.id] = t
        return t.as_dict()


def make_handler(api: API):
    class H(BaseHTTPRequestHandler):
        server_version = "PokeLab"

        def log_message(self, *a):  # quiet
            pass

        def _cors(self):
            origin = self.headers.get("Origin")
            if origin in ALLOWED_ORIGINS:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")

        def _send(self, code: int, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _authed(self, q) -> bool:
            h = self.headers.get("Authorization", "")
            tok = h[7:] if h.startswith("Bearer ") else (q.get("token") or [""])[0]
            return secrets.compare_digest(tok, api.token)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_PUT(self):
            self._route("PUT")

        def do_DELETE(self):
            self._route("DELETE")

        def _route(self, method: str):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if not self._authed(q):
                return self._send(401, {"error": "missing or wrong token"})
            arg = lambda k, d=None: (q.get(k) or [d])[0]
            path = u.path.rstrip("/")
            try:
                from .appapi import route as app_route
                r = app_route(method, path, q, self._body)
                if r is not None:
                    return self._send(*r)
                if method == "GET" and path == "/api/health":
                    return self._send(200, {"ok": True, "version": app_version()})
                if method == "GET" and path == "/api/status":
                    return self._send(200, status_view())
                if method == "GET" and path == "/api/sessions":
                    return self._send(200, sessions_view())
                m = re.fullmatch(r"/api/sessions/([\w.-]+)", path)
                if method == "GET" and m:
                    return self._send(200, session_view(m.group(1)))
                m = re.fullmatch(r"/api/sessions/([\w.-]+)/candidates/(\w+)", path)
                if method == "GET" and m:
                    from . import session as sm
                    s = sm.Session.open(_cfg(), m.group(1), log=lambda x: None)
                    return self._send(200, {"export": s.candidate_export(m.group(2))})
                if method == "GET" and path == "/api/tasks":
                    return self._send(200, [t.as_dict(tail=0) for t in api.tasks.values()])
                if method == "POST" and path == "/api/tasks":
                    b = self._body()
                    return self._send(200, api.start_task(b.get("kind", ""), b.get("params") or {}))
                m = re.fullmatch(r"/api/tasks/(\w+)", path)
                if method == "GET" and m and m.group(1) in api.tasks:
                    return self._send(200, api.tasks[m.group(1)].as_dict(int(arg("since", 0))))
                m = re.fullmatch(r"/api/tasks/(\w+)/(pause|resume)", path)
                if method == "POST" and m and m.group(1) in api.tasks:
                    getattr(api.tasks[m.group(1)], m.group(2))()
                    return self._send(200, api.tasks[m.group(1)].as_dict(tail=0))
                m = re.fullmatch(r"/api/tasks/(\w+)/stop", path)
                if method == "POST" and m and m.group(1) in api.tasks:
                    api.tasks[m.group(1)].stop()
                    return self._send(200, api.tasks[m.group(1)].as_dict(tail=0))
                if method == "GET" and path == "/api/teams":
                    return self._send(200, teams_view())
                if method == "GET" and path == "/api/team":
                    p = Path(_safe_rel(arg("path"), "teams"))
                    return self._send(200, {"path": arg("path"), "text": p.read_text("utf-8")})
                if method == "PUT" and path == "/api/team":
                    b = self._body()
                    p = Path(_safe_rel(b["path"], "teams"))
                    if p.suffix != ".txt":
                        raise ValueError("team files end in .txt")
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(b["text"].rstrip() + "\n", encoding="utf-8")
                    return self._send(200, {"saved": str(p.relative_to(ROOT))})
                if method == "POST" and path == "/api/team/validate":
                    b = self._body()
                    return self._send(200, validate_team(b["text"], b.get("constraints")))
                if method == "GET" and path == "/api/settings":
                    return self._send(200, settings_view())
                if method == "PUT" and path == "/api/settings":
                    return self._send(200, save_settings(self._body()))
                if method == "GET" and path == "/api/plan":
                    return self._send(200, plan_view(arg("team")))
                if method == "GET" and path == "/api/plan/vs":
                    return self._send(200, vs_view(arg("team"), arg("six", "")))
                if method == "GET" and path == "/api/reports":
                    return self._send(200, reports_view())
                if method == "GET" and path == "/api/pools":
                    from . import pools as pl
                    return self._send(200, [pl.load(n).as_dict() for n in pl.available()])
                if method == "GET" and path == "/api/constraints":
                    p = Path(_safe_rel(arg("path"), "config/constraints"))
                    return self._send(200, {"path": arg("path"), "text": p.read_text("utf-8")})
                if method == "PUT" and path == "/api/constraints":
                    b = self._body()
                    p = Path(_safe_rel(b["path"], "config/constraints"))
                    if p.suffix != ".yaml":
                        raise ValueError("constraint files end in .yaml")
                    import yaml
                    from .constraints import Constraints
                    Constraints.from_dict(yaml.safe_load(b["text"]) or {})     # validate first
                    p.write_text(b["text"], encoding="utf-8")
                    return self._send(200, {"saved": str(p.relative_to(ROOT))})
                m = re.fullmatch(r"/api/doc/([\w-]+)", path)
                if method == "GET" and m:
                    from .report import _html
                    p = ROOT / "docs" / f"{m.group(1)}.md"
                    if not p.is_file():
                        return self._send(404, {"error": "no such document"})
                    return self._send(200, _html(p.read_text("utf-8"), m.group(1)).encode(),
                                      "text/html; charset=utf-8")
                m = re.fullmatch(r"/files/(reports|docs|icons)/(.+)", path)
                if method == "GET" and m:
                    base = m.group(1)
                    root = {"reports": lambda: _cfg().path_of("storage.reports"),
                            "docs": lambda: ROOT / "docs",
                            "icons": lambda: ROOT / "data" / "icons"}[base]().resolve()
                    p = (root / unquote(m.group(2))).resolve()
                    if root not in p.parents or not p.is_file():
                        return self._send(404, {"error": "not found"})
                    ctype = {".html": "text/html; charset=utf-8", ".md": "text/markdown; charset=utf-8",
                             ".pdf": "application/pdf", ".png": "image/png"}.get(
                        p.suffix, "application/octet-stream")
                    return self._send(200, p.read_bytes(), ctype)
                return self._send(404, {"error": f"no route {method} {path}"})
            except (ValueError, KeyError, FileNotFoundError) as e:
                return self._send(400, {"error": str(e)})
            except Exception as e:  # noqa: BLE001
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})
    return H


def _watch_parent(pid: int, server):
    def alive(p: int) -> bool:
        if IS_WIN:
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, p)  # QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(h)
            return code.value == 259                                   # STILL_ACTIVE
        try:
            os.kill(p, 0)
            return True
        except OSError:
            return False
    while True:
        time.sleep(2)
        if not alive(pid):
            server.shutdown()
            return


def serve(cfg, argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="pokelab api")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--token", default=os.environ.get("POKELAB_API_TOKEN") or "")
    ap.add_argument("--parent-pid", type=int, default=0)
    a = ap.parse_args(argv)
    token = a.token or secrets.token_urlsafe(24)
    api = API(token)
    httpd = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(api))
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    print(f"POKELAB_API {port}", flush=True)
    from . import bootstrap
    bootstrap.start()             # zero setup: install/refresh components in the background
    if not a.token:
        print(f"token: {token}", flush=True)
    if a.parent_pid:
        threading.Thread(target=_watch_parent, args=(a.parent_pid, httpd), daemon=True).start()
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        for t in api.tasks.values():
            t.stop()
        # Stop any Showdown server this process started indirectly via tasks.
    return 0

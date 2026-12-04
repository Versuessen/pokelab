"""Routes for the desktop app's end-user screens (formats, team builder,
library, trainings, my teams). Mounted by api.py; the expert routes there stay
for the command line and the advanced views."""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MYTEAMS = ROOT / "data" / "app" / "myteams"
SPECS = ROOT / "data" / "app" / "specs"


def _cfg():
    from . import config as cfgmod
    return cfgmod.load(None)


def _list(q, k) -> list[str]:
    out = []
    for v in q.get(k) or []:
        out += [x for x in v.split(",") if x.strip()]
    return out


# ------------------------------------------------------------------- formats
def formats_view() -> dict:
    from . import appdata
    fs = [f for f in appdata.formats() if f["status"] != "random"]
    return {"formats": fs}


# ------------------------------------------------------------------ trainings
def auto_spec(params: dict) -> Path:
    """Validate an auto-train request from the app and write its spec file."""
    from . import appdata
    fmt = str(params.get("format") or "")
    meta = appdata.format_meta(fmt)
    if meta["status"] != "ready":
        raise ValueError(f"{meta['name']} can't be trained yet")
    sets = params.get("sets") or []
    if not isinstance(sets, list) or len(sets) > int(meta.get("maxTeamSize") or 6):
        raise ValueError("too many Pokémon for this format")
    clean = []
    for s in sets:
        if not s or not s.get("species"):
            clean.append(None)
            continue
        c = {k: s[k] for k in ("species", "item", "ability", "moves", "nature", "evs", "ivs",
                               "teraType", "level", "name", "gender") if s.get(k) not in (None, "", [])}
        clean.append(c)
    locks = {str(int(k)): v for k, v in (params.get("locks") or {}).items()
             if v in ("species", "set")}
    opp = params.get("opponents") or {"kind": "meta"}
    if opp.get("kind") not in ("meta", "teams"):
        raise ValueError("opponents must be the meta or chosen teams")
    keys = [k for k in opp.get("keys") or [] if re.fullmatch(r"[0-9a-f]{16}", str(k))]
    budget = params.get("budget_s")
    budget = None if budget in (None, "", 0) else max(300.0, min(float(budget), 7 * 86400.0))
    spec = {"format": fmt, "sets": clean, "locks": locks,
            "opponents": {"kind": opp["kind"], "keys": keys} if keys else {"kind": "meta"},
            "budget_s": budget, "name": str(params.get("name") or "")[:80]}
    SPECS.mkdir(parents=True, exist_ok=True)
    p = SPECS / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}.json"
    p.write_text(json.dumps(spec, indent=1), "utf-8")
    return p


def _sets(export: str) -> list[dict]:
    from . import appdata
    try:
        return appdata.import_text(export) if export else []
    except Exception:
        return []


def trainings_view() -> list[dict]:
    from . import db
    from .api import _mark_stale
    cfg = _cfg()
    con = db.connect(cfg.path_of("storage.db"))
    rows = con.execute(
        "SELECT session_id, name, status, format, created_at, updated_at, used_s, budget_s, "
        "state_json FROM sessions WHERE mode='auto' ORDER BY created_at DESC LIMIT 100").fetchall()
    out = []
    for r in rows:
        d = _mark_stale(dict(r))
        st = json.loads(d.pop("state_json") or "{}")
        res = st.get("result") or {}
        best = st.get("champion") or st.get("incumbent")
        export = ""
        if best:
            row = con.execute("SELECT export FROM session_candidates WHERE session_id=? AND key=?",
                              (d["session_id"], best)).fetchone()
            export = row[0] if row else ""
        d.update(format_name=st.get("format_name") or d["format"],
                 species=[l.split(" @ ")[0].split(" (")[0].strip()
                          for l in export.split("\n\n") if l.strip()][:6] if export else [],
                 phase=st.get("phase"), result=res or None,
                 estimate=(res.get("champion_estimate") if res else None))
        out.append(d)
    return out


def training_view(sid: str, since_event: int = 0) -> dict:
    from . import appdata, autotrain
    from . import session as sm
    from .api import _mark_stale, _rate
    from .seqstats import weighted_estimate
    cfg = _cfg()
    s = sm.Session.open(cfg, sid, log=lambda m: None)
    if s.row["mode"] != "auto":
        raise ValueError("not an auto-train session")
    st = s.state
    fmt = s.row["format"]
    best = st.get("champion") or st.get("incumbent")
    _, w = s.opponents(False)
    best_sets = _sets(s.candidate_export(best)) if best else []
    start_sets = _sets(st.get("filled") or "")
    input_sets = _sets(s.candidate_export(st["input_key"])) if st.get("input_key") else []
    try:
        stats = appdata.stats(fmt, best_sets)
    except Exception:
        stats = []
    est = weighted_estimate(s.records(best), w) if best else None
    events = []
    for e in s.con.execute("SELECT id, at, kind, payload_json FROM session_events WHERE "
                           "session_id=? AND id>? ORDER BY id DESC LIMIT 400", (sid, since_event)):
        p = json.loads(e["payload_json"] or "{}")
        if e["kind"] in ("accept", "reject", "pruned", "challenge", "slot", "route_end",
                         "route_duel", "result", "remeasure", "blame", "created"):
            events.append({"id": e["id"], "at": e["at"], "kind": e["kind"], **_brief(e["kind"], p)})
    tested = s.con.execute("SELECT COUNT(*) FROM session_candidates WHERE session_id=?",
                           (sid,)).fetchone()[0]
    accepted = [dict(r) for r in s.con.execute(
        "SELECT change, created_at FROM session_candidates WHERE session_id=? AND status='accepted' "
        "ORDER BY created_at", (sid,))]
    row = _mark_stale(dict(s.row))
    row.pop("config_json", None)
    row.pop("state_json", None)
    row.pop("rng_state", None)
    f = None
    try:
        from . import field as fieldmod
        fl = fieldmod.load(cfg, s.row["field_id"])
        f = {"teams": len(fl.teams), "holdout": len(fl.split(True)), "source": fl.share_source,
             "knowledge": st.get("knowledge")}
    except Exception:
        pass
    return {"session": row, "format_name": st.get("format_name") or fmt,
            "progress": autotrain.progress(s), "phase": st.get("phase"),
            "battles": s.battles_played(), "rate": _rate(s),
            "best": {"key": best, "sets": best_sets, "stats": stats, "estimate": est},
            "start_sets": start_sets, "input_sets": input_sets,
            "locks": st.get("locks") or {}, "result": st.get("result"),
            "routes": st.get("routes") or [], "tested": tested, "accepted": accepted,
            "events": events, "field": f}


def _brief(kind: str, p: dict) -> dict:
    """The parts of an optimizer event the Advanced view shows."""
    keep = ("change", "decision", "pairs", "cand_only_wins", "inc_only_wins", "slot", "species",
            "neighbours", "species_swaps", "explore", "p_best", "p_beats_incumbent", "route",
            "estimate", "challenger_only_wins", "champion_only_wins", "llr", "sweep",
            "champion_estimate", "input_estimate", "illegal_dropped")
    return {k: p[k] for k in keep if k in p}


def training_team_export(sid: str) -> dict:
    from . import session as sm
    s = sm.Session.open(_cfg(), sid, log=lambda m: None)
    best = s.state.get("champion") or s.state.get("incumbent")
    return {"export": s.candidate_export(best) if best else ""}


# --------------------------------------------------------------------- my teams
def myteams_list(fmt: str | None = None) -> list[dict]:
    MYTEAMS.mkdir(parents=True, exist_ok=True)
    out = []
    for p in sorted(MYTEAMS.glob("*.json"), key=lambda p: -p.stat().st_mtime):
        try:
            d = json.loads(p.read_text("utf-8"))
        except Exception:
            continue
        if fmt and d.get("format") != fmt:
            continue
        out.append({"id": p.stem, **d})
    return out


def myteam_save(body: dict) -> dict:
    MYTEAMS.mkdir(parents=True, exist_ok=True)
    tid = str(body.get("id") or uuid.uuid4().hex[:10])
    if not re.fullmatch(r"[0-9a-zA-Z_-]{1,40}", tid):
        raise ValueError("bad team id")
    d = {"name": str(body.get("name") or "My team")[:80], "format": str(body.get("format") or ""),
         "sets": body.get("sets") or [], "locks": body.get("locks") or {},
         "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    (MYTEAMS / f"{tid}.json").write_text(json.dumps(d), "utf-8")
    return {"id": tid, **d}


def myteam_delete(tid: str) -> dict:
    if not re.fullmatch(r"[0-9a-zA-Z_-]{1,40}", tid):
        raise ValueError("bad team id")
    (MYTEAMS / f"{tid}.json").unlink(missing_ok=True)
    return {"deleted": tid}


# ---------------------------------------------------------------------- router
def route(method: str, path: str, q: dict, body) -> tuple[int, object] | None:
    """Returns (status, payload) for app routes, or None if not ours.
    `body` is a callable returning the parsed JSON body."""
    from . import appdata, bootstrap, library
    arg = lambda k, d=None: (q.get(k) or [d])[0]
    if method == "GET" and path == "/api/setup":
        return 200, bootstrap.state()
    if method == "POST" and path == "/api/setup/retry":
        return 200, bootstrap.start(force=True)
    if method == "GET" and path == "/api/formats":
        return 200, formats_view()
    if method == "GET" and path == "/api/iconmap":
        return 200, {**appdata.icon_map(), "ready": appdata.icons_ready(),
                     "dir": str(appdata.ICON_DIR)}
    if method == "GET" and path == "/api/pool":
        return 200, appdata.pool(arg("format"))
    if method == "GET" and path == "/api/movepool":
        return 200, {"moves": appdata.movepool(arg("format"), arg("species"))}
    if method == "POST" and path == "/api/stats":
        b = body()
        return 200, {"stats": appdata.stats(b["format"], b.get("sets") or [])}
    if method == "POST" and path == "/api/validate":
        b = body()
        return 200, {"problems": appdata.validate(b["format"], b.get("sets") or [])}
    if method == "POST" and path == "/api/import":
        return 200, {"sets": appdata.import_text(body().get("text") or "")}
    if method == "POST" and path == "/api/export":
        return 200, {"text": appdata.export(body().get("sets") or [])}
    if method == "GET" and path == "/api/library":
        fmt = arg("format")
        ens = library.ensure(fmt)
        res = library.search(fmt, sort=arg("sort", "played"), days=int(arg("days", 30)),
                             species=_list(q, "species"), moves=_list(q, "moves"),
                             items=_list(q, "items"), source=arg("source", ""),
                             limit=int(arg("limit", 60)), offset=int(arg("offset", 0)))
        if ens.get("status") == "running":          # a crawl is starting or under way
            res["crawl"] = {**res["crawl"], "status": "running"}
        return 200, res
    if method == "GET" and path == "/api/library/facets":
        return 200, {"values": library.facets(arg("format"), arg("kind", "species"))}
    m = re.fullmatch(r"/api/library/team/([0-9a-f]{16})", path)
    if method == "GET" and m:
        return 200, library.team(m.group(1))
    if method == "POST" and path == "/api/library/refresh":
        return 200, library.ensure(arg("format"), force=True)
    if method == "GET" and path == "/api/trainings":
        return 200, trainings_view()
    m = re.fullmatch(r"/api/trainings/([\w.-]+)", path)
    if method == "GET" and m:
        return 200, training_view(m.group(1), int(arg("since", 0)))
    m = re.fullmatch(r"/api/trainings/([\w.-]+)/export", path)
    if method == "GET" and m:
        return 200, training_team_export(m.group(1))
    if method == "GET" and path == "/api/myteams":
        return 200, myteams_list(arg("format"))
    if method == "PUT" and path == "/api/myteams":
        return 200, myteam_save(body())
    m = re.fullmatch(r"/api/myteams/([\w-]+)", path)
    if method == "DELETE" and m:
        return 200, myteam_delete(m.group(1))
    return None

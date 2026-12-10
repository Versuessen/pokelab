"""Routes for the desktop app's end-user screens (formats, team builder,
library, trainings, my teams). Mounted by api.py; the expert routes there stay
for the command line and the advanced views."""
from __future__ import annotations

import json
import os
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
    if meta["status"] not in ("ready", "other"):
        raise ValueError(f"{meta['name']} can't be trained (only singles and doubles formats can)")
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
    from .autotrain import clean_settings
    settings = clean_settings(params.get("settings"))
    budget = params.get("budget_s")
    budget = None if budget in (None, "", 0) else max(300.0, min(float(budget), 7 * 86400.0))
    spec = {"format": fmt, "sets": clean, "locks": locks,
            "opponents": {"kind": opp["kind"], "keys": keys} if keys else {"kind": "meta"},
            "budget_s": budget, "name": str(params.get("name") or "")[:80], "settings": settings,
            "bots": params.get("bots") if params.get("bots") in ("fast", "smart", "mix") else "fast"}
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
        d["team_name"] = _LAST_NAMES.get(d["session_id"]) or ((
            _team_name(d["format"], _sets(export), st.get("game_type")) or {}).get("name") if export else None)
        d.update(format_name=st.get("format_name") or d["format"],
                 species=[l.split(" @ ")[0].split(" (")[0].strip()
                          for l in export.split("\n\n") if l.strip()][:6] if export else [],
                 phase=st.get("phase"), result=res or None,
                 estimate=(res.get("champion_estimate") if res else None))
        out.append(d)
    return out


def log_client_error(b: dict) -> dict:
    """A crash in the app window, appended to data/logs/ui-errors.log (kept small)."""
    import datetime
    from pathlib import Path
    d = Path(__file__).resolve().parent.parent / "data" / "logs"
    d.mkdir(parents=True, exist_ok=True)
    p = d / "ui-errors.log"
    if p.exists() and p.stat().st_size > 512_000:
        p.replace(d / "ui-errors.old.log")
    fields = {k: str(b.get(k) or "")[:4000] for k in ("kind", "screen", "message", "stack", "component", "agent")}
    with p.open("a", encoding="utf-8") as f:
        f.write(f"--- {datetime.datetime.now().isoformat(timespec='seconds')} {fields['kind']} "
                f"screen={fields['screen']}\n{fields['message']}\n{fields['stack']}\n{fields['component']}\n"
                f"{fields['agent']}\n")
    return {"logged": str(p)}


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
    from .autotrain import clean_settings
    return {"session": row, "format_name": st.get("format_name") or fmt,
            "settings": clean_settings(s.params.get("settings")),
            "game_type": st.get("game_type"),
            "bots": _bots_of(s.row.get("opp_engine")),
            "team_name": _remember_name(sid, _team_name(fmt, best_sets or start_sets, st.get("game_type"),
                                                        _evidence(s, best))),
            "presence": _presence_info(s, best, best_sets, w, st.get("game_type")),
            "progress": autotrain.progress(s), "phase": st.get("phase"),
            "battles": s.battles_played(), "rate": _rate(s),
            "best": {"key": best, "sets": best_sets, "stats": stats, "estimate": est},
            "start_sets": start_sets, "input_sets": input_sets,
            "locks": st.get("locks") or {}, "result": st.get("result"),
            "bring": ({"plan": st.get("bring_plan"), "pick": (st.get("bring") or {}).get("pick"),
                       "leads": (st.get("bring") or {}).get("leads")} if st.get("bring_plan") else None),
            "routes": st.get("routes") or [], "tested": tested, "accepted": accepted,
            "search": _search_view(s, w),
            "phase_plan": autotrain.phase_plan(s),
            "events": events, "field": f}


_search_cache: dict = {}


def _search_view(s, w: dict) -> dict | None:
    """What the search is deciding right now, with its numbers.

    screen: the versions of one Pokémon being compared. Each gets a share of
    battles by Thompson sampling; P(best) is the chance it is the best of them,
    P(beats current) the chance its true win rate is above the current team's.
    It moves on to a head-to-head when one version reaches P(best) >= stop, or
    gives up on the slot when P(beats current) < prune.
    challenge: the best version and the current team play the same opponents
    in pairs; only pairs with different results count. A sequential test (SPRT)
    adds up the evidence (LLR) after every pair and keeps the change when the
    LLR reaches the upper bound, rejects it at the lower bound."""
    from . import autotrain
    from .seqstats import prob_best, prob_greater
    st = s.state
    ph = st.get("phase")
    if ph not in ("screen", "challenge", "route_duel"):
        return None
    ck = (s.id, ph, st.get("step"), s.battles_played() // 10)
    if ck in _search_cache:
        return _search_cache[ck]
    try:
        m = autotrain.AutoMode(s)
    except Exception:
        return None
    p, out = m.p, {"phase": ph}
    try:
        if ph == "screen":
            neigh = st.get("neighbours") or []
            recs = {k: s.records(k, ("screen",)) for k in neigh}
            kw = m.obj_kw()
            ready = all(sum(r.n for r in recs[k].values()) >= int(p["screen_min_per_cand"]) for k in neigh)
            pb = prob_best(recs, w, s.rng, draws=300, **kw) if ready and neigh else {}
            inc = s.records(st["incumbent"])
            rows = []
            for k in neigh:
                n = sum(r.n for r in recs[k].values())
                wins = sum(r.wins for r in recs[k].values())
                rows.append({"change": m._change(k), "battles": n, "wins": round(wins, 1),
                             "p_best": round(pb.get(k, 0.0), 3) if pb else None})
            best = max(pb, key=pb.get) if pb else None
            if best:
                out["p_beats_current"] = round(prob_greater(recs[best], inc, w, s.rng, draws=300, **kw), 3)
            rows.sort(key=lambda r: -(r["p_best"] or 0) * 1000 - r["battles"])
            sl = m._slot()
            sets = _sets(s.candidate_export(st["incumbent"]))
            out.update(slot=sl, species=sets[sl]["species"] if sl < len(sets) else None,
                       versions=rows, used=st.get("screen_used", 0),
                       budget=max(int(p["screen_battles_per_slot"]),
                                  int(p.get("screen_battles_per_neighbour", 0)) * len(neigh)),
                       min_each=int(p["screen_min_per_cand"]),
                       stop_at=float(p["screen_stop_prob"]), prune_below=float(p["prune_prob"]),
                       sweep=st.get("sweep", 0), sweeps=int(p.get("sweeps") or 0))
        else:
            test = m._sprt() if ph == "challenge" else None
            if ph == "challenge":
                pairs, ca, cb = m.challenge_counts()
                change = m._change(st["challenger"])
            else:
                pairs, ca, cb = m._duel_counts(st["challenger"], st["champion"])
                change = "the rebuilt team against the best team"
                test = m._sprt()
            out.update(change=change, pairs=pairs, cand_only=ca, current_only=cb,
                       llr=round(test.llr(ca, cb), 3), lower=round(test.lower, 3),
                       upper=round(test.upper, 3), alpha=test.alpha, beta=test.beta,
                       delta1=test.delta1, base=round(test.base, 3), max_pairs=test.max_pairs)
    except Exception as e:
        out["error"] = str(e)[:200]
    if len(_search_cache) > 100:
        _search_cache.clear()
    _search_cache[ck] = out
    return out


WEATHER_WORDS = {"Drizzle": "Rain", "Drought": "Sun", "Sand Stream": "Sand", "Snow Warning": "Snow",
                 "Orichalcum Pulse": "Sun", "Rain Dance": "Rain", "Sunny Day": "Sun",
                 "Sandstorm": "Sand", "Snowscape": "Snow", "Trick Room": "Trick Room"}
_presence_cache: dict = {}


def _archetype_word(r: dict | None) -> str | None:
    """'Rain', 'Trick Room' or the Pokémon a team is built around."""
    if not r or not r.get("name"):
        return None
    if r.get("role") == "Setter" and r.get("signature") in WEATHER_WORDS:
        return WEATHER_WORDS[r["signature"]]
    return r.get("species")


def _presence_info(s, best: str | None, best_sets: list[dict], weights: dict, game_type) -> dict:
    """Extra lines for the Discord status: which Pokémon is being tuned, the
    matchup that hurts most, and the team's most valuable Pokémon so far.
    Recomputed every 25 battles (cheap, but not every poll)."""
    if not best:
        return {}
    from . import teamname
    n = s.battles_played()
    ck = (s.id, best, n // 25)
    if ck in _presence_cache:
        return _presence_cache[ck]
    out: dict = {"opponents": len(weights)}
    st = s.state
    if st.get("phase") in ("slot_start", "screen", "challenge") and best_sets:
        i = int(st.get("slot", 0))
        if 0 <= i < len(best_sets):
            out["tuning"] = best_sets[i].get("species")
    try:
        recs = s.records(best)
        teams, _ = s.opponents(False)
        groups: dict[str, list[int]] = {}
        for oid, r in recs.items():
            t = teams.get(oid)
            if not t or not r.n:
                continue
            word = _archetype_word(teamname.team_name(s.row["format"], _sets(t.export), game_type))
            if word:
                g = groups.setdefault(word, [0, 0])
                g[0] += r.wins
                g[1] += r.n
        worst = min(((w / max(1, n_), k) for k, (w, n_) in groups.items() if n_ >= 20), default=None)
        if worst and worst[0] < 0.5:
            out["struggling"] = worst[1]
    except Exception:
        pass
    try:
        rows = s.con.execute(
            "SELECT m.species, COUNT(*) n, AVG(m.kos) k, AVG(m.dmg_dealt_pct) d FROM mon_battle m "
            "JOIN battles b ON b.battle_id=m.battle_id JOIN session_jobs j ON j.job_id=b.job_id "
            "WHERE j.session_id=? AND j.candidate_key=? AND m.side='me' AND m.brought=1 "
            "GROUP BY m.species", (s.id, best)).fetchall()
        scored = [((r["k"] or 0) + (r["d"] or 0) / 150, r["species"]) for r in rows if r["n"] >= 30]
        if scored:
            out["mvp"] = max(scored)[1]
    except Exception:
        pass
    if len(_presence_cache) > 200:
        _presence_cache.clear()
    _presence_cache[ck] = out
    return out


def _bots_of(policy) -> str:
    m = re.search(r"brain=(\w+)", str(policy or ""))
    return m.group(1) if m else "fast"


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


def apply_settings(sid: str, body: dict) -> dict:
    """Save new training settings for a training. A running training is paused
    and resumed with them; a finished one continues from its best team when
    `continue` is set; a paused one uses them when it is continued."""
    import threading
    from . import api as apimod
    from . import session as sm
    from .autotrain import clean_settings
    levels = clean_settings(body.get("levels"))
    want_continue = bool(body.get("continue"))
    cur = apimod.CURRENT
    live = [t for t in (cur.tasks.values() if cur else [])
            if (t.session == sid or sid in t.argv) and t.alive()]

    def write() -> bool:
        s = sm.Session.open(_cfg(), sid, log=lambda m: None)
        if s.row["mode"] != "auto":
            raise ValueError("not an auto-train session")
        conf = json.loads(s.row["config_json"])
        conf.setdefault("params", {})["settings"] = levels
        reopen = s.state.get("phase") == "finished" and want_continue
        if reopen:
            s.state["phase"] = "reopen"
        s.save(status="paused" if (reopen or live) else s.row["status"], config_json=json.dumps(conf))
        return reopen

    def restart():
        for t in live:
            t.stop()
        deadline = time.time() + 240
        while any(t.alive() for t in live) and time.time() < deadline:
            time.sleep(1)
        write()
        if cur:
            cur.start_task("resume", {"session": sid, "budget": "6h", "now": True})

    if live:
        threading.Thread(target=restart, name=f"settings-{sid}", daemon=True).start()
        return {"applied": "restarting", "settings": levels}
    reopened = write()
    if (reopened or want_continue) and cur:
        t = cur.start_task("resume", {"session": sid, "budget": "6h"})
        return {"applied": "continuing", "task": t, "settings": levels}
    return {"applied": "saved", "settings": levels}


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
    names = {}
    for t in out:
        f = t.get("format") or ""
        if f not in names:
            try:
                from . import appdata
                names[f] = appdata.format_meta(f)["name"]
            except Exception:  # noqa: BLE001  (unknown or retired format: show its id)
                names[f] = f
        t["format_name"] = names[f]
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
EXPORTS = Path(__file__).resolve().parent.parent / "exports"


def pokepaste_upload(text: str, title: str = "", notes: str = "") -> str:
    """Upload a team to pokepast.es (only when the user presses the button) and
    return its link. The site answers a form post with a redirect to the paste."""
    import urllib.error
    import urllib.parse
    import urllib.request
    if not text.strip():
        raise ValueError("the team is empty")
    data = urllib.parse.urlencode({"paste": text.replace("\r\n", "\n").replace("\n", "\r\n"),
                                   "title": title[:100], "author": "", "notes": notes[:500]}).encode()

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request("https://pokepast.es/create", data=data, method="POST",
                                 headers={"User-Agent": "PokeLab (local team lab)",
                                          "Content-Type": "application/x-www-form-urlencoded"})
    try:
        r = opener.open(req, timeout=20)
        loc = r.headers.get("Location") or r.geturl()
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location")
        if not loc:
            raise ValueError(f"PokéPaste answered {e.code}") from None
    except OSError as e:
        raise ValueError(f"PokéPaste could not be reached: {e}") from None
    if not loc:
        raise ValueError("PokéPaste did not return a link")
    return urllib.parse.urljoin("https://pokepast.es/", loc)


def support_file(client: dict | None = None) -> dict:
    """A zip for asking for help: logs, settings, versions, self-check style
    diagnostics and recent task output. No teams and no battle data."""
    import platform
    import sys
    import zipfile
    from . import api as apimod
    from . import doctor
    root = Path(__file__).resolve().parent.parent
    EXPORTS.mkdir(parents=True, exist_ok=True)
    p = EXPORTS / f"PokeLab-support-{time.strftime('%Y%m%d-%H%M%S')}.zip"

    def tail(path: Path, n: int = 400_000) -> bytes:
        try:
            b = path.read_bytes()
            return b[-n:]
        except OSError:
            return b""
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", "PokéLab support file: logs, settings, versions and diagnostics.\n"
                                 "It contains no teams and no battle data.\n")
        info = [f"PokéLab {apimod.app_version()}", f"platform: {platform.platform()}",
                f"python: {sys.version.split()[0]}", f"cores: {os.cpu_count()}", ""]
        try:
            info.append(doctor.diagnostics_text(_cfg()))
        except Exception as e:
            info.append(f"diagnostics failed: {e}")
        z.writestr("diagnostics.txt", "\n".join(info))
        for f in sorted((root / "data" / "logs").glob("*.log")):
            z.writestr(f"logs/{f.name}", tail(f))
        for rel in ("config/current.yaml", "data/app/settings.json"):
            if (root / rel).exists():
                z.writestr(rel, tail(root / rel))
        cur = apimod.CURRENT
        if cur is not None:
            for t in sorted(cur.tasks.values(), key=lambda t: t.started)[-8:]:
                d = t.as_dict(tail=600)
                z.writestr(f"tasks/{t.id}-{t.kind}.txt", "\n".join(
                    [f"{d['title']} · {d['status']} · code {d['code']}", " ".join(d["argv"][:2]), ""]
                    + [l for _, l in d["lines"]]))
        try:
            from . import db
            con = db.connect(_cfg().path_of("storage.db"))
            rows = con.execute("SELECT session_id, mode, format, status, created_at, used_s FROM sessions "
                               "ORDER BY created_at DESC LIMIT 30").fetchall()
            z.writestr("trainings.txt", "\n".join(" | ".join(str(x) for x in tuple(r)) for r in rows))
            con.close()
        except Exception:
            pass
        if client:
            z.writestr("app.json", json.dumps(client, indent=1, default=str)[:400_000])
    return {"path": str(p), "folder": str(EXPORTS), "name": p.name}


def save_export(name: str, text: str | None = None, b64: str | None = None) -> dict:
    """Write an exported file into the PokéLab folder's exports/ (pictures, sheets)."""
    import base64
    import re as _re
    safe = _re.sub(r"[^\w .()-]", "_", name).strip()[:120] or "export"
    if not _re.search(r"\.(png|txt|html|json)$", safe, _re.I):
        raise ValueError("unsupported file type")
    EXPORTS.mkdir(parents=True, exist_ok=True)
    p = EXPORTS / safe
    if b64 is not None:
        p.write_bytes(base64.b64decode(b64.split(",", 1)[-1]))
    else:
        p.write_text(text or "", "utf-8")
    return {"path": str(p), "folder": str(EXPORTS)}


def _team_name(fmt: str, sets: list[dict], game_type=None, evidence=None) -> dict | None:
    from . import teamname
    try:
        return teamname.team_name(fmt, sets, game_type, evidence=evidence) if sets else None
    except Exception:
        return None


_evidence_cache: dict = {}
_LAST_NAMES: dict[str, str] = {}      # the name the training screen showed, reused by the list


def _remember_name(sid: str, r: dict | None) -> dict | None:
    if r and r.get("name"):
        _LAST_NAMES[sid] = r["name"]
    return r


def _evidence(s, cand: str | None) -> dict | None:
    """Per base species, from the battles this team version played: how often it
    was brought, its impact (KOs + damage) and how often it Mega Evolved.
    None until 40 battles, so early names do not swing on noise."""
    if not cand:
        return None
    n_all = s.battles_played()
    ck = (s.id, cand, n_all // 50)
    if ck in _evidence_cache:
        return _evidence_cache[ck]
    out = None
    try:
        rows = s.con.execute(
            "SELECT m.species, COUNT(*) n, SUM(m.brought) br, AVG(m.kos) k, AVG(m.dmg_dealt_pct) d "
            "FROM mon_battle m JOIN battles b ON b.battle_id=m.battle_id JOIN session_jobs j "
            "ON j.job_id=b.job_id WHERE j.session_id=? AND j.candidate_key=? AND m.side='me' "
            "GROUP BY m.species", (s.id, cand)).fetchall()
        total = s.con.execute(
            "SELECT COUNT(*) FROM battles b JOIN session_jobs j ON j.job_id=b.job_id "
            "WHERE j.session_id=? AND j.candidate_key=?", (s.id, cand)).fetchone()[0]
        if total >= 40:
            out = {}
            for r in rows:
                sp = r["species"] or ""
                base = sp.split("-Mega")[0].split("-")[0] if "-Mega" in sp else sp.split("-")[0]
                e = out.setdefault(base, {"brought": 0.0, "impact": 0.0, "mega": 0, "_n": 0})
                if "-Mega" in sp:
                    e["mega"] += int(r["n"])
                e["brought"] += (r["br"] or 0) / total
                e["impact"] += ((r["k"] or 0) + (r["d"] or 0) / 150) * r["n"]
                e["_n"] += r["n"]
            for e in out.values():
                e["impact"] = round(e["impact"] / max(1, e.pop("_n")), 2)
                e["brought"] = round(min(1.0, e["brought"]), 2)
    except Exception:
        out = None
    if len(_evidence_cache) > 200:
        _evidence_cache.clear()
    _evidence_cache[ck] = out
    return out


def route(method: str, path: str, q: dict, body) -> tuple[int, object] | None:
    """Returns (status, payload) for app routes, or None if not ours.
    `body` is a callable returning the parsed JSON body."""
    from . import appdata, bootstrap, library, teamname
    arg = lambda k, d=None: (q.get(k) or [d])[0]
    if method == "GET" and path == "/api/setup":
        return 200, bootstrap.state()
    if method == "POST" and path == "/api/setup/retry":
        return 200, bootstrap.start(force=True)
    if method == "GET" and path == "/api/formats":
        return 200, formats_view()
    if method == "GET" and path == "/api/meta":
        days = max(1, min(365, int(arg("days", "30") or 30)))
        fmt = arg("format", "")
        out = library.meta_overview(fmt, days=days)
        try:
            if appdata.format_meta(fmt).get("tera") is False:      # e.g. Champions: no Terastallization
                for v in out["sets"].values():
                    v["tera"] = []
        except Exception:  # noqa: BLE001
            pass
        return 200, out
    if path.startswith("/api/legality"):
        from . import legality
        if method == "GET" and path == "/api/legality":
            return 200, legality.status()
        b = body() or {}
        if method == "POST" and path == "/api/legality/check":
            legality.check_async(force=True)
            return 200, {**legality.summary(), "checking": True}
        if method == "POST" and path == "/api/legality/repair":
            return 200, legality.repair(str(b.get("kind")), str(b.get("id")))
        if method == "POST" and path == "/api/legality/dismiss":
            return 200, legality.dismiss(str(b.get("kind")), str(b.get("id")))
    if method == "POST" and path == "/api/client-error":
        return 200, log_client_error(body() or {})
    if method == "GET" and path == "/api/iconmap":
        appdata.ensure_icons_async()
        ready = appdata.icons_ready()
        ver = int((appdata.ICON_DIR / appdata.ICON_SHEET).stat().st_mtime) if ready else 0
        return 200, {**appdata.icon_map(), "ready": ready, "version": ver,
                     "error": None if ready else appdata.ICON_STATE["error"],
                     "downloading": appdata.ICON_STATE["running"]}
    if method == "GET" and path.startswith("/api/icon-sheet/"):
        import base64
        name = path.rsplit("/", 1)[1]
        return 200, {"name": name, "png": base64.b64encode(appdata.icon_sheet(name)).decode("ascii")}
    if method == "POST" and path == "/api/icons/retry":
        appdata.ICON_STATE["tried_at"] = 0
        appdata.ensure_icons_async()
        return 200, {"started": True}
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
    if method == "POST" and path == "/api/export/pokepaste":
        b = body()
        return 200, {"url": pokepaste_upload(b.get("text") or "", b.get("title") or "",
                                             b.get("notes") or "")}
    if method == "POST" and path == "/api/support-file":
        return 200, support_file(body())
    if method == "POST" and path == "/api/export/save":
        b = body()
        return 200, save_export(b.get("name") or "", b.get("text"), b.get("base64"))
    if method == "POST" and path == "/api/team-name":
        b = body()
        sets = b.get("sets") or appdata.import_text(b.get("text") or "")
        return 200, teamname.team_name(b["format"], sets, b.get("game_type"))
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
        else:
            teamname.name_library_async(fmt)        # names for new meta teams (skips named ones)
        try:
            names = teamname.library_names(fmt, [t["team_key"] for t in res["teams"]])
            for t in res["teams"]:
                t["name"] = names.get(t["team_key"])
        except Exception:
            pass
        return 200, res
    if method == "GET" and path == "/api/library/facets":
        return 200, {"values": library.facets(arg("format"), arg("kind", "species"))}
    m = re.fullmatch(r"/api/library/team/([0-9a-f]{16})", path)
    if method == "GET" and m:
        return 200, library.team(m.group(1))
    if method == "POST" and path == "/api/library/refresh":
        return 200, library.ensure(arg("format"), force=True)
    if method == "GET" and path == "/api/training-settings":
        from .autotrain import SETTINGS
        return 200, {"settings": SETTINGS}
    m = re.fullmatch(r"/api/trainings/([\w.-]+)/settings", path)
    if method == "POST" and m:
        return 200, apply_settings(m.group(1), body())
    if method == "GET" and path == "/api/trainings":
        return 200, trainings_view()
    m = re.fullmatch(r"/api/trainings/([\w.-]+)", path)
    if method == "GET" and m:
        return 200, training_view(m.group(1), int(arg("since", 0)))
    m = re.fullmatch(r"/api/trainings/([\w.-]+)/behaviour", path)
    if method == "GET" and m:
        from . import behaviour, session as sm
        sid = m.group(1)
        s = sm.Session.open(_cfg(), sid, log=lambda x: None)
        return 200, behaviour.compare(_cfg(), sid, s.row["format"])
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

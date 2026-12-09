"""Regulation watch: are my saved and trained teams still legal?

Showdown changes formats (a new regulation, a ban, a retired format). After every
simulator update, and whenever a team changed, each saved team (My teams) and the
best team of every training is validated again. Results are cached in
data/app/legality.json, keyed by a hash of format + team, so an unchanged team is
not re-checked until Showdown changes. Repair builds a legal copy as a new My
team, changing as little as possible; the original is never touched.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "app" / "legality.json"
_lock = threading.Lock()
_running = threading.Event()

# Problems that only mean "this saved team is not finished yet", not "the rules changed".
UNFINISHED = re.compile(r"at least \d+ Pok|has no moves|must bring|must have at least|team is empty",
                        re.IGNORECASE)


def _cfg():
    from . import config as cfgmod
    return cfgmod.load(None)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def load_cache() -> dict:
    try:
        d = json.loads(CACHE.read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(d: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE.with_suffix(".part")
    tmp.write_text(json.dumps(d, indent=1), "utf-8")
    tmp.replace(CACHE)


# ------------------------------------------------------------------- the teams
def items() -> list[dict]:
    """Every team to watch: {key, kind, id, name, format, sets | export}."""
    from . import appapi, db
    out = []
    for t in appapi.myteams_list():
        sets = [s for s in t.get("sets") or [] if s and s.get("species")]
        if sets and t.get("format"):
            out.append({"key": f"team:{t['id']}", "kind": "team", "id": t["id"], "name": t.get("name") or "My team",
                        "format": t["format"], "sets": sets})
    cfg = _cfg()
    con = db.connect(cfg.path_of("storage.db"))
    try:
        for r in con.execute("SELECT session_id, name, format, status, state_json FROM sessions "
                             "WHERE mode='auto' ORDER BY created_at DESC LIMIT 100"):
            st = json.loads(r["state_json"] or "{}")
            best = st.get("champion") or st.get("incumbent")
            if not best:
                continue
            row = con.execute("SELECT export FROM session_candidates WHERE session_id=? AND key=?",
                              (r["session_id"], best)).fetchone()
            if row and row[0]:
                out.append({"key": f"training:{r['session_id']}", "kind": "training", "id": r["session_id"],
                            "name": st.get("format_name") or r["format"], "format": r["format"],
                            "export": row[0], "status": r["status"]})
    finally:
        con.close()
    return out


def _hash(it: dict) -> str:
    body = it.get("export") or json.dumps(it.get("sets"), sort_keys=True)
    return hashlib.sha1(f"{it['format']}\n{body}".encode("utf-8")).hexdigest()[:16]


def problems_of(it: dict, known_formats: set[str]) -> list[str]:
    from . import appdata
    if it["format"] not in known_formats:
        return ["This format is no longer on Showdown."]
    sets = it.get("sets")
    if sets is None:
        sets = appdata.call(op="import", text=it["export"])["sets"]
    probs = appdata.call(op="validate", format=it["format"], sets=sets)["problems"] or []
    return [p for p in probs if not UNFINISHED.search(p)]


# --------------------------------------------------------------------- checking
def check(force: bool = False, log=lambda m: None) -> dict:
    """Validate every watched team that changed, or all of them after a Showdown update."""
    from . import appdata
    with _lock:
        _running.set()
        try:
            commit = appdata.showdown_commit()
            fmts = appdata.formats()
            known = {f["id"] for f in fmts}
            names = {f["id"]: f.get("name") or f["id"] for f in fmts}
            cache = load_cache()
            old = cache.get("items") or {}
            new = {}
            for it in items():
                h = _hash(it)
                prev = old.get(it["key"])
                if prev and not force and prev.get("hash") == h and prev.get("commit") == commit:
                    new[it["key"]] = {**prev, "name": it["name"]}
                    continue
                try:
                    probs = problems_of(it, known)
                except Exception as exc:  # noqa: BLE001  (one bad team must not stop the rest)
                    log(f"[legality] could not check {it['key']}: {exc}")
                    continue
                was_legal = bool(prev and prev.get("legal"))
                new[it["key"]] = {
                    "kind": it["kind"], "id": it["id"], "name": it["name"], "format": it["format"],
                    "format_name": names.get(it["format"], it["format"]),
                    "legal": not probs, "problems": probs[:6], "hash": h, "commit": commit,
                    "checked_at": _now(),
                    # legal before under an older Showdown, illegal now: the rules changed
                    "changed": bool(probs) and was_legal and prev.get("commit") != commit,
                    "dismissed": bool(prev and prev.get("dismissed") and prev.get("hash") == h and probs),
                }
            cache = {"commit": commit, "checked_at": _now(), "items": new}
            _save_cache(cache)
            bad = [v for v in new.values() if not v["legal"]]
            if bad:
                log(f"[legality] {len(bad)} team(s) are not legal in their format any more")
            return summary(cache)
        finally:
            _running.clear()


def check_async(force: bool = False) -> None:
    if _running.is_set():
        return
    threading.Thread(target=lambda: _safe(check, force), daemon=True, name="legality").start()


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception:  # noqa: BLE001  (background: the next call retries)
        pass


def summary(cache: dict | None = None) -> dict:
    cache = cache if cache is not None else load_cache()
    bad = [{k: v.get(k) for k in ("kind", "id", "name", "format", "format_name", "problems", "changed", "dismissed")}
           for v in (cache.get("items") or {}).values() if not v.get("legal")]
    bad.sort(key=lambda v: (v["dismissed"], not v["changed"], v["kind"], v["name"]))
    return {"checked_at": cache.get("checked_at"), "commit": cache.get("commit"),
            "checking": _running.is_set(), "illegal": bad,
            "notice": [b for b in bad if not b["dismissed"]]}


def status(fresh_after_s: float = 6 * 3600) -> dict:
    """Cached results; starts a check in the background when Showdown changed,
    nothing was checked yet, or the last check is old."""
    from . import appdata
    cache = load_cache()
    stale = True
    try:
        last = time.mktime(time.strptime(cache.get("checked_at", ""), "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
        stale = cache.get("commit") != appdata.showdown_commit() or time.time() - last > fresh_after_s
    except (ValueError, OverflowError):
        pass
    if stale:
        check_async()
    return summary(cache)


def dismiss(kind: str, tid: str) -> dict:
    with _lock:
        cache = load_cache()
        it = (cache.get("items") or {}).get(f"{kind}:{tid}")
        if it:
            it["dismissed"] = True
            _save_cache(cache)
    return summary()


# ----------------------------------------------------------------------- repair
def repair(kind: str, tid: str) -> dict:
    """A legal copy of the team as a new My team: illegal Pokémon are replaced,
    illegal moves, items and abilities re-chosen; everything legal is kept."""
    from . import appapi, appdata
    from .autotrain import Knowledge
    from .sdtools import ShowdownTools
    it = next((x for x in items() if x["kind"] == kind and x["id"] == tid), None)
    if it is None:
        raise ValueError("team not found")
    fmt = it["format"]
    if fmt not in {f["id"] for f in appdata.formats()}:
        raise ValueError("This format is no longer on Showdown. Start a new training in a current format "
                         "with this team as the starting point.")
    cfg = _cfg()
    with ShowdownTools(cfg) as sd:
        sets = it.get("sets") or sd.import_text(it["export"])
        K = Knowledge(cfg, fmt, sd, log=lambda m: None)
        size = int(K.meta.get("maxTeamSize") or 6)
        keep, dropped = [], []
        for s in sets:
            s = dict(s)
            if s.get("species") not in K.species:
                dropped.append(s.get("species"))
                continue
            keep.append(s)
        probs = sd.validate(fmt, keep) if keep else ["empty"]
        if probs:
            keep = K.repair([dict(x) for x in keep])
        target = min(size, len(sets))
        rng = random.Random(f"repair:{kind}:{tid}")
        team = K.fill_team(keep, target, rng) if len(keep) < target else keep
        team = K.repair(team)
        export_sets = team
    changes = _changes(sets, export_sets, dropped)
    saved = appapi.myteam_save({"name": f"{it['name']} (legal)"[:80], "format": fmt, "sets": export_sets})
    dismiss(kind, tid)              # repaired: off the notice (the original keeps its badge)
    check_async()
    return {"team": saved, "changes": changes}


def _changes(before: list[dict], after: list[dict], dropped: list[str]) -> list[str]:
    kept = {s.get("species") for s in before}
    added = [s["species"] for s in after if s.get("species") not in kept]
    out = []
    for i, sp in enumerate(x for x in dropped if x):
        out.append(f"{sp} is not allowed: replaced by {added[i]}" if i < len(added) else f"{sp} is not allowed: removed")
    out += [f"added {sp}" for sp in added[len([x for x in dropped if x]):]]
    by = {s.get("species"): s for s in before}
    for s in after:
        b = by.get(s.get("species"))
        if b is None:
            continue
        if (b.get("item") or "") != (s.get("item") or ""):
            out.append(f"{s['species']}: item {b.get('item') or 'none'} → {s.get('item') or 'none'}")
        if (b.get("ability") or "") != (s.get("ability") or ""):
            out.append(f"{s['species']}: ability {b.get('ability') or 'none'} → {s.get('ability') or 'none'}")
        gone = [m for m in b.get("moves") or [] if m not in (s.get("moves") or [])]
        if gone:
            out.append(f"{s['species']}: replaced {', '.join(gone)}")
    return out or ["only small fixes (sets completed to be legal)"]

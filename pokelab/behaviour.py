"""How human do the bots play? Behaviour of players (public replays) next to the
bots of a training (its own battle logs), measured the same way from the logs.

Per side of a battle:
  switches   voluntary switches per turn (switches before the end-of-turn
             upkeep; replacements after a knock-out are not counted)
  protect    share of moves that are Protect-like
  status     share of moves that do no damage (setup, hazards, Tailwind...)
  gimmick    turn of the first Mega Evolution / Terastallization, if any
  turns      length of the game in turns
The similarity is the mean over metrics of 1 - |bots - players| / max(bots, players).
"""
from __future__ import annotations

import json
import re
import statistics
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "app" / "behaviour"
PROTECT = {"protect", "detect", "spikyshield", "kingsshield", "banefulbunker", "silktrap",
           "burningbulwark", "obstruct", "maxguard", "wideguard", "quickguard"}
HUMAN_REPLAYS = 40
_running: set[str] = set()
_lock = threading.Lock()


def toid(s) -> str:
    return "".join(c for c in str(s).lower() if c.isalnum())


_CATS: dict[str, str] = {}


def _category(mid: str) -> str:
    if not _CATS:
        from poke_env.data import GenData
        for k, v in GenData.from_gen(9).moves.items():
            _CATS[k] = str(v.get("category", "")).lower()
    return _CATS.get(mid, "")


def side_stats(log) -> dict[str, dict]:
    """{"p1": {...}, "p2": {...}} raw counts from one battle log (text or list of lines)."""
    if isinstance(log, list):
        log = "\n".join(log)
    out = {s: {"turns": 0, "switches": 0, "moves": 0, "protect": 0, "status": 0, "gimmick_turn": None}
           for s in ("p1", "p2")}
    turn, after_upkeep = 0, False
    for line in log.splitlines():
        parts = line.split("|")
        if len(parts) < 2:
            continue
        tag = parts[1]
        if tag == "turn":
            turn, after_upkeep = int(parts[2]) if parts[2].isdigit() else turn + 1, False
        elif tag == "upkeep":
            after_upkeep = True
        elif tag == "switch" and turn >= 1 and not after_upkeep:
            side = parts[2][:2]
            if side in out:
                out[side]["switches"] += 1
        elif tag == "move" and len(parts) > 3:
            side = parts[2][:2]
            if side not in out or "[from]" in line:
                continue
            mid = toid(parts[3])
            o = out[side]
            o["moves"] += 1
            if mid in PROTECT:
                o["protect"] += 1
            elif _category(mid) == "status":
                o["status"] += 1
        elif tag in ("-mega", "-terastallize"):
            side = parts[2][:2]
            if side in out and out[side]["gimmick_turn"] is None:
                out[side]["gimmick_turn"] = turn
    for o in out.values():
        o["turns"] = turn
    return out


def profile(sides: list[dict]) -> dict:
    """Averages over a list of per-side counts."""
    if not sides:
        return {}
    turns = sum(s["turns"] for s in sides) or 1
    moves = sum(s["moves"] for s in sides) or 1
    g = [s["gimmick_turn"] for s in sides if s["gimmick_turn"] is not None]
    return {"n": len(sides),
            "switches": round(sum(s["switches"] for s in sides) / turns, 3),
            "protect": round(sum(s["protect"] for s in sides) / moves, 3),
            "status": round(sum(s["status"] for s in sides) / moves, 3),
            "gimmick_turn": round(statistics.mean(g), 2) if g else None,
            "gimmick_share": round(len(g) / len(sides), 3),
            "turns": round(statistics.mean(s["turns"] for s in sides), 2)}


METRICS = ("switches", "protect", "status", "gimmick_turn", "gimmick_share", "turns")


def similarity(bots: dict, people: dict) -> float | None:
    parts = []
    for k in METRICS:
        a, b = bots.get(k), people.get(k)
        if a is None or b is None or max(a, b) <= 0:
            continue
        parts.append(1 - abs(a - b) / max(a, b))
    return round(sum(parts) / len(parts), 3) if parts else None


# --------------------------------------------------------------------- sources
def human_profile(fmt: str, get=None, max_age_s: float = 7 * 86400) -> dict:
    """Players' profile from recent public replays of the format (cached a week)."""
    from . import library
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"players-{fmt}.json"
    if p.exists() and time.time() - p.stat().st_mtime < max_age_s:
        return json.loads(p.read_text("utf-8"))
    get = get or (lambda rid: library._get_json(f"https://replay.pokemonshowdown.com/{rid}.json"))
    con = library.connect()
    try:
        ids = [r[0] for r in con.execute("SELECT id FROM replays WHERE format=? AND ok=1 ORDER BY uploadtime DESC "
                                         "LIMIT ?", (fmt, HUMAN_REPLAYS))]
    finally:
        con.close()
    sides = []
    for rid in ids:
        try:
            sides += list(side_stats(get(rid).get("log") or "").values())
        except Exception:  # noqa: BLE001
            continue
        time.sleep(0.2)
    out = {**profile(sides), "replays": len(sides) // 2}
    if sides:
        p.write_text(json.dumps(out), "utf-8")
    return out


def bot_profile(cfg, sid: str, limit: int = 120) -> dict:
    from . import db
    con = db.connect(cfg.path_of("storage.db"))
    try:
        rows = con.execute("SELECT b.log_path FROM battles b JOIN session_jobs j ON j.job_id=b.job_id "
                           "WHERE j.session_id=? AND b.log_path IS NOT NULL ORDER BY b.rowid DESC LIMIT ?",
                           (sid, limit)).fetchall()
    finally:
        con.close()
    sides = []
    for r in rows:
        try:
            d = json.loads(Path(r[0]).read_text("utf-8"))
            sides += list(side_stats(d.get("log") or "").values())
        except (OSError, ValueError):
            continue
    return {**profile(sides), "battles": len(sides) // 2}


def compare(cfg, sid: str, fmt: str) -> dict:
    """Cached per training; computed in the background (the replays take a while)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"training-{sid}.json"
    if p.exists():
        return json.loads(p.read_text("utf-8"))
    with _lock:
        if sid in _running:
            return {"status": "working"}
        _running.add(sid)

    def run():
        try:
            bots, people = bot_profile(cfg, sid), human_profile(fmt)
            out = {"status": "done", "bots": bots, "players": people,
                   "similarity": similarity(bots, people) if bots.get("n") and people.get("n") else None}
            p.write_text(json.dumps(out), "utf-8")
        except Exception as exc:  # noqa: BLE001
            p.with_suffix(".err").write_text(str(exc), "utf-8")
        finally:
            with _lock:
                _running.discard(sid)
    threading.Thread(target=run, daemon=True, name="behaviour").start()
    return {"status": "working"}

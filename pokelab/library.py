"""Team library: teams people actually play, per format.

Sources, all public:
- Showdown's replay archive (replay.pokemonshowdown.com): every saved replay
  shows both full teams at team preview, plus each move, item, ability, Tera
  type and Mega Stone revealed during the battle. Formats with open team sheets
  (VGC, Champions VGC) carry the complete sets.
- Sample teams (the pkmn teams API: Smogon sample-team threads), complete sets.
- Tournament teams for VGC formats (Limitless, play.limitlesstcg.com): every
  player's open team sheet (Pokémon, item, ability, moves, nature) with their
  record and placing. Matched to Showdown formats by regulation ("Reg M-D").

Showdown has no public list of every team ever played; only replays that
players saved are public. The library says so in the app, and every detail
not seen in a replay is marked as filled in.

The crawler is polite (one request at a time, a pause between requests,
incremental: it stops at replays it already has).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "library.sqlite"
SEARCH = "https://replay.pokemonshowdown.com/search.json"
REPLAY = "https://replay.pokemonshowdown.com/{id}.json"
PAUSE_S = 0.35
TARGET_REPLAYS = 400          # first index per format; grows with every refresh
REFRESH_S = 3 * 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS replays (id TEXT PRIMARY KEY, format TEXT, uploadtime INTEGER,
  rating INTEGER, ok INTEGER);
CREATE TABLE IF NOT EXISTS appear (replay_id TEXT, side TEXT, team_key TEXT, player TEXT,
  won INTEGER, rating INTEGER, uploadtime INTEGER, PRIMARY KEY (replay_id, side));
CREATE INDEX IF NOT EXISTS appear_team ON appear(team_key, uploadtime);
CREATE TABLE IF NOT EXISTS teams (team_key TEXT PRIMARY KEY, format TEXT, species TEXT,
  source TEXT, name TEXT, author TEXT, sets TEXT, first_seen INTEGER, last_seen INTEGER);
CREATE INDEX IF NOT EXISTS teams_format ON teams(format);
CREATE TABLE IF NOT EXISTS obs (team_key TEXT, species TEXT, kind TEXT, value TEXT, n INTEGER,
  PRIMARY KEY (team_key, species, kind, value));
CREATE INDEX IF NOT EXISTS obs_value ON obs(kind, value);
CREATE TABLE IF NOT EXISTS crawl (format TEXT PRIMARY KEY, newest INTEGER, oldest INTEGER,
  last_run INTEGER, replays INTEGER, samples_at INTEGER, status TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS sources (format TEXT, source TEXT, at INTEGER, PRIMARY KEY (format, source));
CREATE TABLE IF NOT EXISTS tournaments (id TEXT PRIMARY KEY, format TEXT, name TEXT, date INTEGER,
  players INTEGER, teams INTEGER);
CREATE TABLE IF NOT EXISTS results (team_key TEXT, tournament TEXT, player TEXT, placing INTEGER,
  wins INTEGER, losses INTEGER, ties INTEGER, PRIMARY KEY (tournament, player));
"""
LIMITLESS = "https://play.limitlesstcg.com/api"
TOURNAMENTS_PER_RUN = 40
TOURNAMENT_REFRESH_S = 12 * 3600


def toid(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    _migrate(con)
    return con


def _migrate(con: sqlite3.Connection) -> None:
    """One-time fixes of rows written by older versions (tracked by user_version)."""
    v = con.execute("PRAGMA user_version").fetchone()[0]
    if v < 1:
        # tournament team names: plain letters (NFKC) and no "#None" placing
        for key, name in con.execute("SELECT team_key, name FROM teams WHERE name IS NOT NULL "
                                     "AND source LIKE '%tournament%'").fetchall():
            new = unicodedata.normalize("NFKC", name).replace(", #None", "")
            if new != name:
                con.execute("UPDATE teams SET name=? WHERE team_key=?", (new, key))
        for tid, name in con.execute("SELECT id, name FROM tournaments").fetchall():
            new = unicodedata.normalize("NFKC", name or "")
            if new != name:
                con.execute("UPDATE tournaments SET name=? WHERE id=?", (new, tid))
        con.execute("PRAGMA user_version=1")
        con.commit()


def team_key(fmt: str, species: list[str]) -> str:
    ids = sorted(toid(s) for s in species)
    return hashlib.sha1((fmt + ":" + ",".join(ids)).encode()).hexdigest()[:16]


# --------------------------------------------------------------------- parse
def _details_species(details: str) -> str:
    return details.split(",")[0].strip()


def parse_log(log: str) -> dict:
    """Both teams of one finished battle and what each revealed.

    Returns {"winner": name|None, "sides": {"p1": {"player", "species": [...],
    "revealed": {species: {"move"|"item"|"ability"|"tera": Counter}},
    "packed": str|None}}}.
    """
    sides: dict[str, dict] = {}
    nick: dict[str, str] = {}             # "p1: Nick" -> team species
    mega: set[str] = set()                # mons that Mega Evolved (their ability changed)
    winner = None

    def side(s: str) -> dict:
        return sides.setdefault(s, {"player": "", "species": [], "revealed": defaultdict(
            lambda: defaultdict(Counter)), "packed": None})

    def owner(ident: str) -> tuple[str, str] | None:
        m = re.match(r"(p\d)[a-d]?: (.*)", ident.strip())
        if not m:
            return None
        sp = nick.get(f"{m.group(1)}: {m.group(2)}")
        return (m.group(1), sp) if sp else None

    def note(ident: str, kind: str, value: str) -> None:
        o = owner(ident)
        if o and kind == "ability" and o in mega:
            return                       # a Mega forme's ability, not the set's
        if o and value:
            side(o[0])["revealed"][o[1]][kind][value.strip()] += 1

    for line in log.split("\n"):
        if not line.startswith("|"):
            continue
        p = line.split("|")[1:]
        tag = p[0] if p else ""
        tags = {}
        for x in p:                       # "[from] item: Life Orb", "[from]move: Sleep Talk"
            m = re.match(r"(\[\w+\])\s*(.*)", x)
            if m:
                tags[m.group(1)] = m.group(2)
        if tag == "player" and len(p) >= 3 and p[2]:
            side(p[1])["player"] = p[2]
        elif tag == "poke" and len(p) >= 3:
            side(p[1])["species"].append(_details_species(p[2]))
        elif tag == "showteam" and len(p) >= 3:
            side(p[1])["packed"] = "|".join(p[2:])
        elif tag in ("switch", "drag", "replace") and len(p) >= 3:
            m = re.match(r"(p\d)[a-d]?: (.*)", p[1])
            if not m:
                continue
            sd, nm = m.group(1), m.group(2)
            sp = _details_species(p[2])
            team = side(sd)["species"]
            key = f"{sd}: {nm}"
            if key in nick:
                continue
            if sp in team:
                nick[key] = sp
                continue
            # team preview hides some formes ("Urshifu-*") or shows the base forme
            base = sp.split("-")[0]
            for i, t in enumerate(team):
                if t.endswith("-*") and t[:-2] == base:
                    team[i] = sp
                    nick[key] = sp
                    break
                if t.split("-")[0] == base:
                    nick[key] = t
                    break
            else:
                if not team:                 # no team preview in this format
                    team.append(sp)
                    nick[key] = sp
        elif tag == "move" and len(p) >= 3:
            if "[from]" in tags or p[2] == "Struggle":
                continue
            note(p[1], "move", p[2])
        elif tag == "-item" and len(p) >= 3:
            if "[from]" in tags and tags["[from]"].startswith("move:"):
                continue                     # Trick, Thief, ...: not the original item
            note(p[1], "item", p[2])
        elif tag == "-enditem" and len(p) >= 3:
            note(p[1], "item", p[2])
        elif tag == "-mega" and len(p) >= 4:
            note(p[1], "item", p[3])
            o = owner(p[1])
            if o:
                mega.add(o)
        elif tag == "detailschange" and len(p) >= 3 and "-Mega" in p[2]:
            o = owner(p[1])
            if o:
                mega.add(o)
        elif tag in ("-start", "-activate", "-end") and len(p) >= 3 and re.match(r"(ability|item): ", p[2]):
            kind, value = p[2].split(": ", 1)
            if not tags.get("[of]"):
                note(p[1], kind, value)
        elif tag == "-ability" and len(p) >= 3:
            src = tags.get("[from]", "")
            if src.startswith("ability: Trace") and tags.get("[of]"):
                note(p[1], "ability", "Trace")      # p1 traced p[2] from [of]
                note(tags["[of]"], "ability", p[2])
            elif src and not src.startswith("ability:"):
                continue                            # Skill Swap, Entrainment, ...
            else:
                note(p[1], "ability", p[2])
        elif tag == "-terastallize" and len(p) >= 3:
            note(p[1], "tera", p[2])
        elif tag == "win" and len(p) >= 2:
            winner = p[1]
        if tag not in ("move",):
            for k, kind in (("[from]", None),):
                src = tags.get(k, "")
                m = re.match(r"(item|ability): (.+)", src)
                if m and tag not in ("-item", "-ability", "-enditem"):
                    holder = tags.get("[of]") or (p[1] if len(p) > 1 else "")
                    note(holder, m.group(1), m.group(2))
    return {"winner": winner, "sides": sides}


# ---------------------------------------------------------------------- HTTP
def _get_json(url: str, timeout: float = 30):
    req = urllib.request.Request(url, headers={"User-Agent": "PokeLab (local team lab)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _search_page(fmt: str, before: int | None) -> list[dict]:
    q = {"format": fmt}
    if before:
        q["before"] = str(before)
    return _get_json(SEARCH + "?" + urllib.parse.urlencode(q)) or []


# --------------------------------------------------------------------- store
def _unpack(packed: str) -> list[dict] | None:
    try:
        from . import appdata
        return appdata.call(op="unpack", packed=packed)["sets"] or None
    except Exception:
        return None


def _store_sets_obs(con, key: str, sets: list[dict]) -> None:
    for s in sets:
        sp = s.get("species") or s.get("name")
        rows = [("move", m) for m in s.get("moves") or []]
        rows += [(k, s.get(f)) for k, f in (("item", "item"), ("ability", "ability"),
                                             ("tera", "teraType")) if s.get(f)]
        for kind, value in rows:
            con.execute("INSERT INTO obs VALUES (?,?,?,?,1) ON CONFLICT(team_key, species, kind, "
                        "value) DO NOTHING", (key, sp, kind, value))


def store_replay(con, fmt: str, meta: dict, log: str) -> int:
    """Parse one replay into the library. Returns the number of teams stored."""
    parsed = parse_log(log)
    up, rating = int(meta.get("uploadtime") or 0), meta.get("rating")
    n = 0
    for sd, info in parsed["sides"].items():
        species = [s for s in info["species"] if s and not s.endswith("-*")]
        if len(species) < 1:
            continue
        key = team_key(fmt, species)
        sets = _unpack(info["packed"]) if info["packed"] else None
        con.execute(
            "INSERT INTO teams (team_key, format, species, source, sets, first_seen, last_seen) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(team_key) DO UPDATE SET "
            "last_seen=max(last_seen, excluded.last_seen), first_seen=min(first_seen, "
            "excluded.first_seen), sets=coalesce(teams.sets, excluded.sets)",
            (key, fmt, json.dumps(sorted(species)), "replay",
             json.dumps(sets) if sets else None, up, up))
        won = None if not parsed["winner"] else int(parsed["winner"] == info["player"])
        con.execute("INSERT OR IGNORE INTO appear VALUES (?,?,?,?,?,?,?)",
                    (meta["id"], sd, key, info["player"], won, rating, up))
        for sp, kinds in info["revealed"].items():
            for kind, cnt in kinds.items():
                for value, c in cnt.items():
                    con.execute(
                        "INSERT INTO obs VALUES (?,?,?,?,1) ON CONFLICT(team_key, species, kind, "
                        "value) DO UPDATE SET n = n + 1", (key, sp, kind, value))
        if sets:
            _store_sets_obs(con, key, sets)
        n += 1
    con.execute("INSERT OR REPLACE INTO replays VALUES (?,?,?,?,1)",
                (meta["id"], fmt, up, rating))
    return n


def store_samples(con, fmt: str, log=print) -> int:
    from .usage import fetch_sample_teams
    try:
        teams, _ = fetch_sample_teams(fmt, log=log)
    except Exception as exc:
        log(f"[library] sample teams unavailable for {fmt} ({exc})")
        return 0
    n = 0
    now = int(time.time())
    for t in teams:
        sets = t.get("data") or []
        species = [s.get("species") or s.get("name") for s in sets if s.get("species") or s.get("name")]
        if not species:
            continue
        key = team_key(fmt, species)
        con.execute(
            "INSERT INTO teams (team_key, format, species, source, name, author, sets, first_seen, "
            "last_seen) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(team_key) DO UPDATE SET "
            "name=coalesce(teams.name, excluded.name), author=coalesce(teams.author, "
            "excluded.author), sets=coalesce(excluded.sets, teams.sets), source=CASE WHEN "
            "teams.source='replay' THEN 'replay+sample' ELSE teams.source END",
            (key, fmt, json.dumps(sorted(species)), "sample", t.get("name") or "Sample team",
             t.get("author") or "", json.dumps(sets), now, now))
        _store_sets_obs(con, key, sets)
        n += 1
    return n


# --------------------------------------------------------------- tournaments
def regulation_tag(text: str) -> str | None:
    """'Reg M-D' / 'M-D' / 'Champions-MD' / 'SVI' -> 'M-D' / 'I' (None if absent)."""
    import unicodedata
    t = unicodedata.normalize("NFKC", text or "").upper()
    m = re.fullmatch(r"SV([A-Z])", t.strip())
    if m:
        return m.group(1)
    m = re.fullmatch(r"([A-Z])-([A-Z])", t.strip())
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"REG(?:ULATION)?\.?\s*(?:SET\s*)?([A-Z])\s*-?\s*([A-Z])?\b", t)
    if m:
        return f"{m.group(1)}-{m.group(2)}" if m.group(2) else m.group(1)
    m = re.search(r"(?<![A-Z])([A-Z])-([A-Z])(?![A-Z])", t)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"CHAMPIONS\W*([A-Z])-?([A-Z])\b", t)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    return None


def format_regulation(fmt_name: str) -> str | None:
    m = re.search(r"Reg(?:ulation)?\s+([A-Z])(?:-([A-Z]))?", fmt_name or "")
    if not m:
        return None
    return f"{m.group(1)}-{m.group(2)}" if m.group(2) else m.group(1)


def _limitless_set(d: dict) -> dict:
    s = {"species": d.get("name") or d.get("id"), "moves": [m for m in d.get("attacks") or [] if m]}
    for k, f in (("item", "item"), ("ability", "ability"), ("nature", "nature"), ("tera", "teraType")):
        v = d.get(k)
        if v:
            s[f] = " ".join(w[:1].upper() + w[1:] for w in str(v).split(" ")) if k == "ability" else v
    return s


def store_tournaments(con, fmt: str, fmt_name: str, log=print, get=None,
                      max_tournaments: int = TOURNAMENTS_PER_RUN) -> int:
    """Import open team sheets of recent VGC tournaments of this regulation."""
    tag = format_regulation(fmt_name)
    if not tag or "VGC" not in (fmt_name or "").upper():
        return 0
    get = get or _get_json
    try:
        tours = get(f"{LIMITLESS}/tournaments?game=VGC&limit=500") or []
    except Exception as exc:
        log(f"[library] tournament list unavailable ({exc})")
        return 0
    mine = [t for t in tours if (regulation_tag(t.get("format") or "") == tag or
                                 (t.get("format") in ("CUSTOM", None) and regulation_tag(t.get("name") or "") == tag))
            and int(t.get("players") or 0) >= 8]
    n = 0
    for t in mine[:max_tournaments]:
        if con.execute("SELECT 1 FROM tournaments WHERE id=? AND format=?", (t["id"], fmt)).fetchone():
            continue
        try:
            rows = get(f"{LIMITLESS}/tournaments/{t['id']}/standings") or []
        except Exception as exc:
            log(f"[library] {t.get('name')}: {exc}")
            continue
        try:
            date = int(__import__("datetime").datetime.fromisoformat(
                str(t.get("date")).replace("Z", "+00:00")).timestamp())
        except Exception:
            date = int(time.time())
        import unicodedata
        tname = unicodedata.normalize("NFKC", t.get("name") or "tournament").strip()
        teams = 0
        for r in rows:
            deck = r.get("decklist")
            if not isinstance(deck, list) or not deck:
                continue
            sets = [_limitless_set(d) for d in deck if isinstance(d, dict) and (d.get("name") or d.get("id"))]
            species = [x["species"] for x in sets]
            if len(species) < 2:
                continue
            key = team_key(fmt, species)
            rec = r.get("record") or {}
            con.execute(
                "INSERT INTO teams (team_key, format, species, source, name, author, sets, first_seen, "
                "last_seen) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(team_key) DO UPDATE SET "
                "sets=coalesce(teams.sets, excluded.sets), last_seen=max(teams.last_seen, excluded.last_seen), "
                "name=coalesce(teams.name, excluded.name), author=coalesce(teams.author, excluded.author), "
                "source=CASE WHEN teams.source LIKE '%tournament%' THEN teams.source "
                "ELSE teams.source || '+tournament' END",
                (key, fmt, json.dumps(sorted(species)), "tournament",
                 f"{r.get('name') or r.get('player')}: {rec.get('wins', 0)}-{rec.get('losses', 0)}"
                 + (f", #{r['placing']}" if str(r.get("placing") or "").isdigit() else "") + f" at {tname}",
                 r.get("player") or "", json.dumps(sets),
                 date, date))
            con.execute("INSERT OR REPLACE INTO results VALUES (?,?,?,?,?,?,?)",
                        (key, t["id"], r.get("player") or r.get("name"), r.get("placing"),
                         rec.get("wins", 0), rec.get("losses", 0), rec.get("ties", 0)))
            con.execute("INSERT OR IGNORE INTO appear VALUES (?,?,?,?,?,?,?)",
                        (f"lt:{t['id']}:{r.get('player')}", "t", key, r.get("player"), None, None, date))
            _store_sets_obs(con, key, sets)
            teams += 1
        con.execute("INSERT OR REPLACE INTO tournaments VALUES (?,?,?,?,?,?)",
                    (t["id"], fmt, tname, date, t.get("players"), teams))
        con.commit()
        n += teams
        time.sleep(PAUSE_S)
    if n:
        log(f"[library] {n} tournament teams for {fmt} (regulation {tag})")
    return n


def _source_due(con, fmt: str, source: str, every_s: float) -> bool:
    r = con.execute("SELECT at FROM sources WHERE format=? AND source=?", (fmt, source)).fetchone()
    return not r or time.time() - (r[0] or 0) > every_s


def _source_done(con, fmt: str, source: str) -> None:
    con.execute("INSERT OR REPLACE INTO sources VALUES (?,?,?)", (fmt, source, int(time.time())))
    con.commit()


# --------------------------------------------------------------------- crawl
def crawl_active(fmt: str, within_s: float = 90) -> bool:
    """True while some process (the app's library or a training) is reading
    replays of this format: it touches a heartbeat after every replay."""
    con = connect()
    try:
        return not _source_due(con, fmt, "crawl-heartbeat", within_s)
    finally:
        con.close()


_crawling: dict[str, threading.Thread] = {}
_status_lock = threading.Lock()


def _set_status(con, fmt: str, **kw) -> None:
    row = con.execute("SELECT * FROM crawl WHERE format=?", (fmt,)).fetchone()
    cur = dict(row) if row else {"format": fmt, "newest": 0, "oldest": 0, "last_run": 0,
                                 "replays": 0, "samples_at": 0, "status": "", "error": None}
    cur.update(kw)
    con.execute("INSERT OR REPLACE INTO crawl VALUES (:format,:newest,:oldest,:last_run,:replays,"
                ":samples_at,:status,:error)", cur)
    con.commit()


def crawl(fmt: str, target: int = TARGET_REPLAYS, log=print, stop: threading.Event | None = None,
          fetch=None) -> int:
    """Add new replays (newest first, stopping at known ones), then older ones
    until the format has `target` replays. Returns replays added."""
    fetch = fetch or (lambda rid: _get_json(REPLAY.format(id=rid)))
    con = connect()
    added = 0
    try:
        _set_status(con, fmt, status="running", error=None)
        _source_done(con, fmt, "crawl-heartbeat")
        row = con.execute("SELECT samples_at FROM crawl WHERE format=?", (fmt,)).fetchone()
        if not row or not row["samples_at"] or time.time() - row["samples_at"] > 86400:
            store_samples(con, fmt, log=log)
            _set_status(con, fmt, samples_at=int(time.time()))
        if _source_due(con, fmt, "tournaments", TOURNAMENT_REFRESH_S):
            try:
                from . import appdata
                name = appdata.format_meta(fmt)["name"]
            except Exception:
                name = ""
            store_tournaments(con, fmt, name, log=log)
            _source_done(con, fmt, "tournaments")

        def have(rid):
            return con.execute("SELECT 1 FROM replays WHERE id=?", (rid,)).fetchone()

        def count():
            return con.execute("SELECT COUNT(*) FROM replays WHERE format=?", (fmt,)).fetchone()[0]

        start_count = count()

        def take(page) -> tuple[int, bool]:
            nonlocal added
            hit_known = False
            for meta in page:
                if stop is not None and stop.is_set():
                    return added, True
                if start_count < target <= count():   # first index of a format: stop at the target
                    return added, True
                if meta.get("private") or meta.get("password"):
                    continue
                if have(meta["id"]):
                    hit_known = True
                    continue
                try:
                    data = fetch(meta["id"])
                    store_replay(con, fmt, {**meta, **{k: data.get(k) for k in ("uploadtime", "rating")
                                                       if data.get(k)}}, data.get("log") or "")
                    added += 1
                except Exception as exc:
                    con.execute("INSERT OR REPLACE INTO replays VALUES (?,?,?,?,0)",
                                (meta["id"], fmt, int(meta.get("uploadtime") or 0), meta.get("rating")))
                    log(f"[library] {meta['id']}: {exc}")
                con.commit()
                n = count()
                _set_status(con, fmt, replays=n)
                _source_done(con, fmt, "crawl-heartbeat")
                if added % 10 == 0:
                    log(f"[library] read {min(n, target)} of {target} replays")
                time.sleep(PAUSE_S)
            return added, hit_known

        # 1) newest replays until we reach ones we already have
        before = None
        for _ in range(20):
            page = _search_page(fmt, before)
            if not page:
                break
            _, known = take(page)
            if known or (stop is not None and stop.is_set()) or start_count < target <= count():
                break
            before = min(int(m["uploadtime"]) for m in page)
            time.sleep(PAUSE_S)
        # 2) older replays until the target size
        oldest = con.execute("SELECT MIN(uploadtime) FROM replays WHERE format=?", (fmt,)).fetchone()[0]
        while count() < target and oldest and not (stop is not None and stop.is_set()):
            page = _search_page(fmt, oldest)
            if not page:
                break
            take(page)
            new_oldest = min(int(m["uploadtime"]) for m in page)
            if new_oldest >= oldest:
                break
            oldest = new_oldest
            time.sleep(PAUSE_S)
        rng = con.execute("SELECT MIN(uploadtime), MAX(uploadtime) FROM replays WHERE format=?",
                          (fmt,)).fetchone()
        _set_status(con, fmt, status="done", last_run=int(time.time()), replays=count(),
                    oldest=rng[0] or 0, newest=rng[1] or 0)
        con.execute("DELETE FROM sources WHERE format=? AND source='crawl-heartbeat'", (fmt,))
        con.commit()
    except Exception as exc:
        _set_status(con, fmt, status="failed", error=str(exc)[:300], last_run=int(time.time()))
        con.execute("DELETE FROM sources WHERE format=? AND source='crawl-heartbeat'", (fmt,))
        con.commit()
        log(f"[library] crawl {fmt} failed: {exc}")
    finally:
        con.close()
    return added


def ensure(fmt: str, log=print, force: bool = False) -> dict:
    """Start a background refresh when the format's index is missing or old."""
    st = crawl_status(fmt)
    with _status_lock:
        t = _crawling.get(fmt)
        if (t and t.is_alive()) or crawl_active(fmt):      # here, or in a training's process
            return {**st, "status": "running"}
        if st.get("status") == "running" and time.time() - int(st.get("last_run") or 0) > 3600:
            st["status"] = "interrupted"          # a crawl in a process that ended
        stale = not st.get("last_run") or time.time() - st["last_run"] > REFRESH_S
        if force or stale:
            t = threading.Thread(target=crawl, args=(fmt,), kwargs={"log": log},
                                 name=f"library-{fmt}", daemon=True)
            _crawling[fmt] = t
            t.start()
            return {**st, "status": "running"}
    return st


def crawl_status(fmt: str) -> dict:
    con = connect()
    try:
        row = con.execute("SELECT * FROM crawl WHERE format=?", (fmt,)).fetchone()
        return dict(row) if row else {"format": fmt, "status": "never", "replays": 0}
    finally:
        con.close()


# --------------------------------------------------------------------- query
SORTS = {
    "played": "n DESC, last_seen DESC",
    "popular": "n_window DESC, n DESC",
    "rating": "max_rating DESC, n DESC",
    "recent": "last_seen DESC",
    "winrate": "(CAST(wins AS REAL) + 1) / (decided + 2) DESC, n DESC",
}


def search(fmt: str, sort: str = "played", days: int = 30, species: list[str] = (),
           moves: list[str] = (), items: list[str] = (), source: str = "", limit: int = 60,
           offset: int = 0) -> dict:
    con = connect()
    try:
        since = int(time.time()) - int(days or 30) * 86400
        where, args = ["t.format = ?"], [since, fmt]
        for sp in species or ():
            where.append("t.species LIKE ?")
            args.append(f'%"{sp}"%')
        for kind, vals in (("move", moves), ("item", items)):
            for v in vals or ():
                where.append("EXISTS (SELECT 1 FROM obs o WHERE o.team_key=t.team_key AND "
                             "o.kind=? AND o.value=?)")
                args += [kind, v]
        if source in ("sample", "replay", "tournament"):
            where.append(f"t.source LIKE '%{source}%'")
        order = SORTS.get(sort, SORTS["played"])
        sql = f"""
          SELECT t.*, COUNT(a.replay_id) n,
                 SUM(CASE WHEN a.uploadtime >= ? THEN 1 ELSE 0 END) n_window,
                 SUM(CASE WHEN a.won = 1 THEN 1 ELSE 0 END) wins,
                 SUM(CASE WHEN a.won IS NOT NULL THEN 1 ELSE 0 END) decided,
                 MAX(a.rating) max_rating
          FROM teams t LEFT JOIN appear a ON a.team_key = t.team_key
          WHERE {' AND '.join(where)}
          GROUP BY t.team_key ORDER BY {order} LIMIT ? OFFSET ?"""
        rows = con.execute(sql, args + [int(limit), int(offset)]).fetchall()
        total = con.execute(f"SELECT COUNT(*) FROM teams t WHERE {' AND '.join(where)}",
                            args[1:]).fetchone()[0]
        out = []
        for r in rows:
            d = dict(r)
            d["species"] = json.loads(d["species"])
            d["complete"] = bool(d.pop("sets"))
            out.append(d)
        return {"teams": out, "total": total, "crawl": crawl_status(fmt)}
    finally:
        con.close()


def facets(fmt: str, kind: str, limit: int = 400) -> list[dict]:
    """Values seen in this format's library (for filter pickers), most common first."""
    con = connect()
    try:
        if kind == "species":
            c = Counter()
            for (sp,) in con.execute("SELECT species FROM teams WHERE format=?", (fmt,)):
                c.update(json.loads(sp))
            return [{"value": k, "n": n} for k, n in c.most_common(limit)]
        rows = con.execute(
            "SELECT o.value, COUNT(DISTINCT o.team_key) n FROM obs o JOIN teams t ON "
            "t.team_key=o.team_key WHERE t.format=? AND o.kind=? GROUP BY o.value "
            "ORDER BY n DESC LIMIT ?", (fmt, kind, limit)).fetchall()
        return [{"value": r[0], "n": r[1]} for r in rows]
    finally:
        con.close()


def species_observations(fmt: str, species: str) -> dict[str, Counter]:
    """How a species is played across the whole format library (replays only
    see what was revealed; sample teams add full sets)."""
    con = connect()
    try:
        out: dict[str, Counter] = defaultdict(Counter)
        for kind, value, n in con.execute(
                "SELECT o.kind, o.value, SUM(o.n) FROM obs o JOIN teams t ON t.team_key=o.team_key "
                "WHERE t.format=? AND o.species=? GROUP BY o.kind, o.value", (fmt, species)):
            out[kind][value] += n
        return out
    finally:
        con.close()


def team(key: str) -> dict:
    con = connect()
    try:
        r = con.execute("SELECT * FROM teams WHERE team_key=?", (key,)).fetchone()
        if not r:
            raise KeyError(f"no library team {key}")
        d = dict(r)
        d["species"] = json.loads(d["species"])
        d["sets"] = json.loads(d["sets"]) if d["sets"] else None
        rev: dict = defaultdict(lambda: defaultdict(dict))
        for o in con.execute("SELECT species, kind, value, n FROM obs WHERE team_key=?", (key,)):
            rev[o["species"]][o["kind"]][o["value"]] = o["n"]
        d["revealed"] = {k: dict(v) for k, v in rev.items()}
        stats = con.execute(
            "SELECT COUNT(*) n, SUM(won=1) wins, SUM(won IS NOT NULL) decided, MAX(rating) max_rating, "
            "MAX(uploadtime) last FROM appear WHERE team_key=? AND replay_id NOT LIKE 'lt:%'",
            (key,)).fetchone()
        d.update(dict(stats))
        d["replays"] = [x[0] for x in con.execute(
            "SELECT replay_id FROM appear WHERE team_key=? AND replay_id NOT LIKE 'lt:%' "
            "ORDER BY uploadtime DESC LIMIT 5", (key,))]
        d["tournaments"] = [dict(x) for x in con.execute(
            "SELECT r.player, r.placing, r.wins, r.losses, r.ties, t.name, t.players, t.date FROM results r "
            "JOIN tournaments t ON t.id=r.tournament WHERE r.team_key=? ORDER BY t.date DESC LIMIT 8", (key,))]
        return d
    finally:
        con.close()

"""Engine x format x mechanic capability matrix, filled by PLAYING, not reading.

v13 had `MECHANIC_GAP = {"gen6": "Mega", "gen7": "Z", "gen8": "Dynamax"}`.
That was wrong in both directions: gen8 OU bans Dynamax (no gap), gen 9
Champions has Megas (unflagged gap), and it never checked whether an engine
uses Tera in gen 9 at all.

Now:
1. The simulator says which mechanics a format has (showdown.format_info).
2. `probe()` plays a few short battles of engine-vs-scripted and looks for the
   mechanic's protocol event (|-terastallize|, |-mega|, |-zpower|, |-start|..
   Dynamax) coming from the engine's side.
3. Runs warn when an engine was never seen using a mechanic its format has.

"not_used" means "not observed in N battles". It is evidence, not proof: an
engine can implement Tera and simply decline to use it in 4 games. The report
says exactly that.
"""
from __future__ import annotations

import copy
import time
from datetime import datetime, timezone

from .showdown import MECHANIC_LABEL, format_info

EVENT = {"tera": "|-terastallize|", "mega": "|-mega|", "zmove": "|-zpower|",
         "dynamax": "Dynamax"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def lookup(con, engine: str, fmt: str) -> dict[str, dict]:
    """Capabilities for a policy string: the exact policy's probe wins, else the
    engine's (e.g. metamon:Abra falls back to probes of metamon)."""
    out: dict[str, dict] = {}
    keys = [engine]
    base = engine.split("@")[0].split(":")[0]
    if base != engine:
        keys.insert(0, base)            # base first, exact policy overrides
    for key in keys:
        rows = con.execute("SELECT * FROM capabilities WHERE engine=? AND battle_format=?",
                           (key, fmt)).fetchall()
        out.update({r["mechanic"]: dict(r) for r in rows})
    return out


def run_warnings(cfg, con, engines: list[str]) -> list[str]:
    """Human-readable warnings for the configured format and seats."""
    fmt = cfg["battle_format"]
    info = format_info(cfg, fmt, con)
    out: list[str] = []
    if not info.exists:
        return [f"{fmt} is not a format on this Showdown server"]
    if info.game_type not in ("singles", "doubles"):
        out.append(f"{fmt} is {info.game_type}; PokéLab trains singles and doubles. Results "
                   "may not be meaningful.")
    elif info.game_type == "doubles" and any(e.split(":")[0].split("@")[0] in ("foulplay", "metamon")
                                              for e in engines):
        out.append("foul-play and Metamon play singles only; use the heuristic bots "
                   "(scripted/subproc) for doubles.")
    for engine in dict.fromkeys(engines):
        caps = lookup(con, engine, fmt)
        for mech in info.active_mechanics:
            label = MECHANIC_LABEL[mech]
            c = caps.get(mech)
            if c is None:
                out.append(f"{engine}: {label} support in {fmt} is UNPROBED. "
                           f"Run `pokelab probe-caps --engine {engine}`.")
            elif c["status"] != "used":
                out.append(f"{engine}: never used {label} in {c['battles']} probe "
                           f"battles of {fmt} ({c['status']}). Results are indicative only.")
    return out


def _probe_format(fmt: str, mech: str, info) -> str:
    """Formats with item-gated mechanics probe in the matching custom game, so
    the probe team does not have to be ladder-legal (we only care whether the
    engine USES the mechanic). Tera is probed in the real format."""
    if mech == "tera":
        return fmt
    prefix = f"gen{info.gen}" + ("champions" if info.mod == "champions" else "")
    return f"{prefix}customgame"


def _probe_team(cfg, fmt: str, mech: str, info) -> str | None:
    """A team that can use the mechanic."""
    from . import teams as teamlib
    if mech == "tera":
        metas = teamlib.load_dir(cfg.path_of("teams.meta_dir"), "meta")
        if metas:
            return metas[0].export
        mine = cfg.path_of("teams.mine")
        return teamlib.load_team(mine).export if mine.is_file() else None
    if mech == "zmove":
        return ("Snorlax @ Normalium Z\nAbility: Thick Fat\nEVs: 4 HP\nHardy Nature\n"
                "- Body Slam\n- Double-Edge\n")
    if mech == "dynamax":
        return ("Snorlax @ Leftovers\nAbility: Thick Fat\nEVs: 4 HP\nHardy Nature\n"
                "- Body Slam\n- Double-Edge\n")
    ex = info.mechanics.get("mega_example")
    if mech == "mega" and isinstance(ex, dict):
        # A custom game has no team rules, so a 1-mon team holding a legal
        # stone is enough to see whether the engine ever Mega Evolves.
        return (f"{ex['species']} @ {ex['item']}\nAbility: {ex['ability']}\n"
                "EVs: 4 HP\nHardy Nature\n- Protect\n- Tackle\n")
    return None


def _real_format_team(cfg, fmt: str, mech: str) -> str | None:
    """A team from teams/meta/<fmt>/ that carries the mechanic's item."""
    import re
    from . import teams as teamlib
    pat = {"mega": r"@ [A-Za-z]+ite( [XY])?$", "zmove": r"@ [A-Za-z]+ium Z$"}.get(mech)
    if pat is None:
        return None
    from pathlib import Path
    d = Path(cfg.path_of("teams.meta_dir")).parent / fmt
    for t in teamlib.load_dir(d, "meta"):
        if re.search(pat, t.export, re.M):
            return t.export
    return None


def count_uses(lines, mech: str, side: str) -> int:
    """How often `side` (p1/p2) used the mechanic in a protocol log."""
    tag = f"|{side}a:"
    n = 0
    for line in lines:
        if tag not in line:
            continue
        if mech == "dynamax":
            n += int(line.startswith("|-start|") and "Dynamax" in line)
        else:
            n += int(line.startswith(EVENT[mech]))
    return n


def probe(cfg, engine: str, fmt: str | None = None, battles: int = 6, log=print,
          con=None) -> dict[str, dict]:
    """Play `battles` engine-vs-scripted games per mechanic and record usage."""
    from . import db, teams as teamlib
    from .battlelog import ServerLogWatcher
    from .runner import BatchRunner
    from .showdown import commit

    fmt = fmt or cfg["battle_format"]
    con = con or db.connect(cfg.path_of("storage.db"))
    info = format_info(cfg, fmt, con)
    results: dict[str, dict] = {}
    if not info.exists:
        raise RuntimeError(f"{fmt} is not a format on this server")
    for mech in ("tera", "mega", "zmove", "dynamax"):
        if not info.mechanics.get(mech):
            continue
        pfmt = _probe_format(fmt, mech, info)
        team_text = _probe_team(cfg, fmt, mech, info)
        real = _real_format_team(cfg, fmt, mech)
        if real is not None:
            # Prefer a real, legal team in the real format when one exists.
            pfmt, team_text = fmt, real
        status, uses, n, note = "unsupported", 0, 0, ""
        from .engines import metamon_agent_format
        base = engine.split("@")[0].split(":")[0]
        mm_map = metamon_agent_format(fmt) if base == "metamon" else None
        if base == "metamon" and mm_map is None:
            note = "Metamon only plays gen1-9 OU/UU/NU/Ubers"
        elif team_text is None:
            status, note = "n/a", "no probe team available for this mechanic"
        else:
            sub = copy.deepcopy(cfg.raw)
            from .config import Config
            c = Config(sub, None)
            c.set("battle_format", pfmt)
            c.set("engines.my_seat", engine)
            c.set("engines.opp_seat", "scripted")
            if pfmt != fmt:
                # foul-play needs real usage stats; a custom game has none.
                c.set("engines.foulplay.smogon_stats_format", fmt)
            c.set("batch.battles_per_matchup", battles)
            c.set("batch.shard_size", battles)
            c.set("batch.workers", 1)
            c.set("run_id_override", f"probe-{engine}-{pfmt}-{mech}-{int(time.time())}")
            c.set("run_name", c.raw["run_id_override"])
            from pathlib import Path
            tmp = Path(cfg.path_of("storage.db")).parent / "probe_teams"
            tmp.mkdir(parents=True, exist_ok=True)
            tp = tmp / f"{engine}_{mech}.txt"
            tp.write_text(team_text)
            team = teamlib.load_team(tp, f"probe_{mech}")
            try:
                r = BatchRunner(c, log=log, kind="probe", skip_preflight=True,
                                mine=team, metas=[team])
                r.run()
                rows = con.execute(
                    "SELECT log_path, my_side FROM battles WHERE run_id=? AND source='server_log'",
                    (c.run_id,)).fetchall()
                from .battlelog import read
                n = len(rows)
                for row in rows:
                    b = read(row["log_path"])
                    if b is None:
                        continue
                    uses += count_uses(b.log, mech, row["my_side"])
                status = "used" if uses else ("not_used" if n else "crashed")
                if not n:
                    note = "no battle completed"
            except Exception as exc:
                status, note = "crashed", str(exc)[:300]
        con.execute(
            "INSERT OR REPLACE INTO capabilities (engine, engine_detail, battle_format, "
            "mechanic, status, battles, uses, note, probed_at, ps_commit) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (engine, engine_detail(cfg, engine), fmt, mech, status, n, uses, note, _now(),
             commit(cfg.path_of("server.ps_root"))))
        results[mech] = {"status": status, "battles": n, "uses": uses, "note": note,
                         "probe_format": pfmt}
        log(f"[caps] {engine} / {fmt} / {MECHANIC_LABEL[mech]}: {status} "
            f"({uses} uses in {n} battles{', ' + note if note else ''})")
    if not results:
        log(f"[caps] {fmt} has no special mechanics (Tera/Mega/Z/Dynamax) to probe")
    return results


def engine_detail(cfg, engine: str) -> str:
    """Short identity of an engine configuration, for provenance."""
    if ":" in engine or "@" in engine:
        return engine                       # a policy string is its own identity
    if engine == "metamon":
        mm = cfg.get("engines.metamon") or {}
        return f"metamon:{mm.get('agent', 'Kakuna')}@{mm.get('checkpoint') or 'default'}" \
               f",T={mm.get('temperature', 1.0)}"
    if engine == "foulplay":
        fp = cfg.get("engines.foulplay") or {}
        return f"foulplay:{fp.get('search_time_ms')}ms,x{fp.get('search_parallelism')}," \
               f"feature={fp.get('engine_feature') or '?'}"
    if engine in ("scripted", "subproc"):
        return f"{engine}:{cfg.get(f'engines.{engine}.kind', 'heuristic')}"
    return engine

"""Parse Showdown protocol logs into per-battle and per-Pokemon telemetry."""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

HP_RE = re.compile(r"^(\d+)(?:/(\d+))?")


def lines_from_server_log(path: Path) -> tuple[list[str], str | None]:
    data = json.loads(Path(path).read_text(errors="ignore"))
    log = data.get("log") or []
    seed = None
    for entry in data.get("inputLog") or []:
        if isinstance(entry, str) and entry.startswith(">start"):
            try:
                seed = json.dumps(json.loads(entry[len(">start"):]).get("seed"))
            except Exception:
                pass
    return log, seed


def lines_from_replay(path: Path) -> tuple[list[str], None]:
    txt = Path(path).read_text(errors="ignore")
    return [ln for ln in txt.split("\n") if ln.startswith("|")], None


def _hp_pct(token: str) -> float:
    if not token or token.startswith("0 fnt"):
        return 0.0
    m = HP_RE.match(token)
    if not m:
        return 0.0
    cur = int(m.group(1))
    mx = int(m.group(2)) if m.group(2) else 100
    return 100.0 * cur / max(mx, 1)


@dataclass
class MonState:
    species: str
    hp: float = 100.0
    turns_active: int = 0
    switch_ins: int = 0
    dmg_dealt: float = 0.0
    dmg_taken: float = 0.0
    kos: int = 0
    fainted: bool = False
    faint_turn: int | None = None
    killer: str | None = None
    killer_move: str | None = None
    status: str | None = None
    status_turns: int = 0
    tera: bool = False


@dataclass
class Parsed:
    turns: int = 0
    winner: str | None = None
    p1: str | None = None
    p2: str | None = None
    leads: dict = field(default_factory=dict)
    mons: dict = field(default_factory=lambda: {"p1": {}, "p2": {}})
    hazards: dict = field(default_factory=lambda: {"p1": set(), "p2": set()})
    hazard_turns: dict = field(default_factory=lambda: {"p1": 0, "p2": 0})


def parse(log: list[str]) -> Parsed:
    """Singles and doubles: the active Pokémon are tracked per field position
    ("p1a", "p1b"), so damage, faints and KOs in doubles land on the right one."""
    st = Parsed()
    active: dict[str, str] = {}          # position ("p1a") -> species
    last_attacker: tuple[str, str] | None = None
    last_move: str | None = None

    def side_of(ref: str) -> str:
        return ref[:2]

    def pos_of(ref: str) -> str:
        return ref.split(":", 1)[0].strip()

    def name_of(ref: str) -> str:
        return ref.split(":", 1)[1].strip() if ":" in ref else ref

    def mon(side: str, species: str) -> MonState:
        return st.mons[side].setdefault(species, MonState(species))

    for raw in log:
        if not raw.startswith("|"):
            continue
        parts = raw.split("|")
        if len(parts) < 2:
            continue
        tag = parts[1]
        try:
            if tag == "player" and len(parts) > 3:
                if parts[2] in ("p1", "p2"):
                    setattr(st, parts[2], parts[3])

            elif tag == "turn":
                st.turns = int(parts[2])
                for side in ("p1", "p2"):
                    if st.hazards[side]:
                        st.hazard_turns[side] += 1
                for pos, sp in active.items():
                    m = mon(pos[:2], sp)
                    m.turns_active += 1
                    if m.status:
                        m.status_turns += 1

            elif tag in ("switch", "drag"):
                ref, details = parts[2], parts[3]
                hp = parts[4] if len(parts) > 4 else "100/100"
                side, species = side_of(ref), details.split(",")[0]
                active[pos_of(ref)] = species
                m = mon(side, species)
                m.switch_ins += 1
                m.hp = _hp_pct(hp)
                st.leads.setdefault(side, species)

            elif tag == "move":
                ref = parts[2]
                side = side_of(ref)
                last_attacker = (side, active.get(pos_of(ref), name_of(ref)))
                last_move = parts[3] if len(parts) > 3 else None

            elif tag == "-damage":
                ref, hp = parts[2], parts[3]
                side = side_of(ref)
                species = active.get(pos_of(ref), name_of(ref))
                m = mon(side, species)
                new = _hp_pct(hp)
                delta = max(m.hp - new, 0.0)
                m.hp = new
                m.dmg_taken += delta
                src = next((p for p in parts if p.startswith("[from]")), None)
                if src is None and last_attacker and last_attacker[0] != side:
                    mon(*last_attacker).dmg_dealt += delta
                    m.killer, m.killer_move = last_attacker[1], last_move

            elif tag == "-heal":
                side = side_of(parts[2])
                mon(side, active.get(pos_of(parts[2]), name_of(parts[2]))).hp = _hp_pct(parts[3])

            elif tag == "-status":
                side = side_of(parts[2])
                mon(side, active.get(pos_of(parts[2]), name_of(parts[2]))).status = parts[3]

            elif tag == "-curestatus":
                side = side_of(parts[2])
                mon(side, active.get(pos_of(parts[2]), name_of(parts[2]))).status = None

            elif tag == "-terastallize":
                side = side_of(parts[2])
                mon(side, active.get(pos_of(parts[2]), name_of(parts[2]))).tera = True

            elif tag == "-sidestart" and len(parts) > 3:
                st.hazards[parts[2][:2]].add(parts[3].split(":")[-1].strip())

            elif tag == "-sideend" and len(parts) > 3:
                st.hazards[parts[2][:2]].discard(parts[3].split(":")[-1].strip())

            elif tag == "faint":
                side = side_of(parts[2])
                species = active.get(pos_of(parts[2]))
                if species:
                    m = mon(side, species)
                    m.fainted, m.faint_turn, m.hp = True, st.turns, 0.0
                    if last_attacker and last_attacker[0] != side:
                        mon(*last_attacker).kos += 1

            elif tag == "win":
                st.winner = parts[2].strip()
        except (IndexError, ValueError):
            continue
    return st


def ingest_one(con: sqlite3.Connection, battle_id: str, my_username: str,
               log: list[str], seed: str | None = None) -> bool:
    st = parse(log)
    if st.p1 is None and st.p2 is None:
        return False
    my_side = "p1" if st.p1 == my_username else "p2"
    opp_side = "p2" if my_side == "p1" else "p1"
    won = None if st.winner is None else int(st.winner == my_username)
    my_left = sum(1 for m in st.mons[my_side].values() if not m.fainted)
    opp_left = sum(1 for m in st.mons[opp_side].values() if not m.fainted)

    con.execute(
        "UPDATE battles SET turns=?, seed=COALESCE(?,seed), my_lead=?, opp_lead=?, "
        "won=COALESCE(won,?), my_remaining=?, opp_remaining=?, "
        "end_reason=CASE WHEN ? IS NULL THEN 'unknown' ELSE 'win' END, ingested=1 "
        "WHERE battle_id=?",
        (st.turns, seed, st.leads.get(my_side), st.leads.get(opp_side), won,
         my_left, opp_left, won, battle_id))

    for side, label in ((my_side, "me"), (opp_side, "opp")):
        for slot, (species, m) in enumerate(st.mons[side].items(), start=1):
            con.execute(
                "INSERT OR REPLACE INTO mon_battle VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (battle_id, label, species, slot, 1, m.turns_active, m.switch_ins,
                 round(m.dmg_dealt, 2), round(m.dmg_taken, 2), m.kos, int(m.fainted),
                 m.faint_turn, m.killer, m.killer_move, round(m.hp, 2),
                 m.status_turns, int(m.tera)))
    return True


def _team_slots(team: tuple) -> dict[str, int]:
    """Map species (and base species) to its 1-based team slot."""
    slots: dict[str, int] = {}
    for i, s in enumerate(team or (), start=1):
        if not isinstance(s, dict):
            continue
        sp = str(s.get("species") or s.get("name") or "")
        if sp:
            slots.setdefault(sp, i)
            slots.setdefault(sp.split("-")[0], i)
    return slots


def record_server_battle(con: sqlite3.Connection, b, *, run_id: str, matchup_id: str,
                         my_username: str, my_engine: str = "", opp_engine: str = "",
                         my_team_id: str = "", opp_team_id: str = "",
                         shard: int | None = None, job_id: str | None = None) -> bool:
    """Insert ONE battle (from a Showdown server log) plus its per-mon rows.

    Returns False if the battle was already recorded (idempotent: resuming or
    re-scanning never double-counts).
    """
    my_side = b.side_of(my_username)
    if my_side is None:
        return False
    opp_side = "p2" if my_side == "p1" else "p1"
    st = parse(list(b.log))
    won = b.won_by(my_username)
    my_left = sum(1 for m in st.mons[my_side].values() if not m.fainted)
    opp_left = sum(1 for m in st.mons[opp_side].values() if not m.fainted)
    team_size = {"p1": len(b.p1_team) or 6, "p2": len(b.p2_team) or 6}
    # Mons that never appeared are alive; count them.
    my_left += max(team_size[my_side] - len(st.mons[my_side]), 0)
    opp_left += max(team_size[opp_side] - len(st.mons[opp_side]), 0)

    cur = con.execute(
        "INSERT OR IGNORE INTO battles (battle_id, run_id, matchup_id, won, turns, "
        "my_remaining, opp_remaining, my_lead, opp_lead, end_reason, seed, log_path, "
        "my_username, created_at, ingested, room_id, format, p1, p2, my_side, end_type, "
        "source, my_engine, opp_engine, my_team_id, opp_team_id, shard, job_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,?, 'server_log', ?,?,?,?,?,?)",
        (b.battle_id, run_id, matchup_id, won, b.turns or st.turns, my_left, opp_left,
         st.leads.get(my_side), st.leads.get(opp_side),
         "tie" if won is None else ("win" if won else "loss"), b.seed, str(b.path),
         my_username, datetime_now(), b.room_id, b.format, b.p1, b.p2, my_side,
         b.end_type, my_engine, opp_engine, my_team_id, opp_team_id, shard, job_id))
    if cur.rowcount == 0:
        return False

    teams = {"p1": b.p1_team, "p2": b.p2_team}
    for side, label in ((my_side, "me"), (opp_side, "opp")):
        slots = _team_slots(teams[side])
        seen = set()
        for order, (species, m) in enumerate(st.mons[side].items(), start=1):
            slot = slots.get(species) or slots.get(species.split("-")[0]) or order
            seen.add(slot)
            con.execute(
                "INSERT OR REPLACE INTO mon_battle VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (b.battle_id, label, species, slot, 1, m.turns_active, m.switch_ins,
                 round(m.dmg_dealt, 2), round(m.dmg_taken, 2), m.kos, int(m.fainted),
                 m.faint_turn, m.killer, m.killer_move, round(m.hp, 2),
                 m.status_turns, int(m.tera)))
        # Never-revealed team members: brought, never switched in, unharmed.
        for s in teams[side] or ():
            if not isinstance(s, dict):
                continue
            sp = str(s.get("species") or s.get("name") or "")
            slot = slots.get(sp)
            if not sp or slot in seen:
                continue
            seen.add(slot)
            con.execute(
                "INSERT OR IGNORE INTO mon_battle VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (b.battle_id, label, sp, slot, 1, 0, 0, 0.0, 0.0, 0, 0, None,
                 None, None, 100.0, 0, 0))
    return True


def ingest_recorded(cfg, con: sqlite3.Connection, log=print) -> int:
    """Attribute spectated battle logs to runs via the seat map.

    The recorder does not know which matchup a battle belongs to; the runner
    registers every username it spawns, so we resolve it from the log's
    |player| lines.
    """
    from .recorder import players_of

    d = cfg.path_of("storage.battlelogs")
    if not d.exists():
        return 0
    seats = {r["username"]: dict(r)
             for r in con.execute("SELECT * FROM seat_map").fetchall()}
    if not seats:
        return 0

    added = 0
    for f in sorted(d.glob("battle-*.log")):
        bid = f.stem
        row = con.execute("SELECT ingested FROM battles WHERE battle_id=?",
                          (bid,)).fetchone()
        if row and row["ingested"]:
            continue
        try:
            lines = [l for l in f.read_text(errors="ignore").split("\n")
                     if l.startswith("|")]
        except Exception:
            continue
        p1, p2 = players_of(lines)
        seat = seats.get(p1 or "") or seats.get(p2 or "")
        if not seat:
            continue
        me_name = p1 if (p1 in seats and seats[p1]["is_me"]) else (
            p2 if (p2 in seats and seats[p2]["is_me"]) else (p1 or p2))
        con.execute(
            "INSERT OR IGNORE INTO battles (battle_id,run_id,matchup_id,"
            "my_username,log_path,created_at,ingested) VALUES (?,?,?,?,?,?,0)",
            (bid, seat["run_id"], seat["matchup_id"], me_name, str(f),
             datetime_now()))
        try:
            if ingest_one(con, bid, me_name or "", lines):
                added += 1
        except Exception as exc:
            log(f"[ingest] {bid}: {exc}")
    if added:
        log(f"[ingest] {added} spectated battle(s) with full telemetry")
    return added


def datetime_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ingest_pending(cfg, con: sqlite3.Connection, log=print) -> int:
    """Match un-ingested battles to their log files and parse them."""
    ingest_recorded(cfg, con, log=log)

    ps_logs = cfg.path_of("server.ps_root") / "logs"
    replays = cfg.path_of("storage.replays")
    recorded = cfg.path_of("storage.battlelogs")

    index: dict[str, tuple[Path, str]] = {}
    n_server = n_replay = 0
    if ps_logs.exists():
        # PS names vary (.log.json, .log, plain). Index every battle-* artefact
        # and key it by every plausible tag spelling.
        for p in ps_logs.rglob("battle-*"):
            if not p.is_file():
                continue
            n_server += 1
            for key in {p.name, p.name.replace(".log.json", ""),
                        p.name.replace(".log", ""), p.stem,
                        p.stem.replace(".log", "")}:
                index.setdefault(key, (p, "server"))
    if recorded.exists():
        for p in recorded.glob("battle-*.log"):
            n_server += 1
            index.setdefault(p.stem, (p, "replay"))
    if replays.exists():
        for p in replays.rglob("*"):
            if not p.is_file():
                continue
            n_replay += 1
            for key in {p.name, p.stem, p.stem.replace(".log", "")}:
                index.setdefault(key, (p, "replay"))
            # poke-env prefixes replays with the account name; also index the
            # embedded battle tag so 'user_battle-gen9ou-3' still matches.
            m = re.search(r"(battle-[a-z0-9]+-\d+)", p.name)
            if m:
                index.setdefault(m.group(1), (p, "replay"))
    log(f"[ingest] {n_server} server log file(s), {n_replay} replay file(s), "
        f"{len(index)} index keys")

    rows = con.execute(
        "SELECT battle_id, my_username, log_path FROM battles WHERE ingested=0").fetchall()
    done = 0
    missing: list[str] = []
    for r in rows:
        bid, user, stored = r["battle_id"], r["my_username"], r["log_path"]
        hit = None
        if stored and Path(stored).exists():
            hit = (Path(stored), "server")
        elif bid in index:
            hit = index[bid]
        if not hit:
            missing.append(bid)
            continue
        path, kind = hit
        try:
            lines, seed = (lines_from_server_log(path) if kind == "server"
                           else lines_from_replay(path))
            if ingest_one(con, bid, user or "", lines, seed):
                done += 1
        except Exception as exc:
            log(f"[ingest] {bid}: {exc}")
    log(f"ingested {done}/{len(rows)} pending battles")
    if missing:
        log(f"[ingest] {len(missing)} battle(s) had no matching log file, "
            f"e.g. {', '.join(missing[:3])}")
        log("[ingest] win/loss is still recorded; only per-Pokemon telemetry is "
            "missing. Check that Showdown is writing battle logs:")
        log(f"[ingest]   ls {ps_logs}")
        log("[ingest] If empty, run:  python pokelab.py --probe-logs")
    return done

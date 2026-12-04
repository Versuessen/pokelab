"""Per-battle features from Showdown server logs (the single source of truth).

One row per battle of a given team, from that team's point of view:
  my_team / opp_team   species as the server stored the teams
  my_lead / opp_lead   first switch-ins (doubles: the pair, "A + B")
  my_faint / opp_faint {species: turn it fainted}
  my_tera / opp_tera   {species, turn, type} or None
  turns, won
plus the pilot (my seat policy), opponent policy and opponent archetype (from
the field the opponent team came from). Rows are cached in `strategy_features`
and keyed by battle_id, so rebuilding a plan only parses new battles.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..battlelog import read as read_log, to_id

FEATURES_VERSION = 2   # 2: doubles leads are the pair; older rows are re-parsed

SCHEMA = """
CREATE TABLE IF NOT EXISTS strategy_features (
  battle_id TEXT PRIMARY KEY, team_key TEXT, pilot TEXT, opp_policy TEXT,
  matchup_id TEXT, opp_archetype TEXT, won INTEGER, turns INTEGER, data_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_sfeat_team ON strategy_features(team_key);
"""


def _canon(species: str, team: list[str]) -> str:
    """Map an in-battle species/forme to the team's own species name."""
    sid = to_id(species)
    for sp in team:
        if to_id(sp) == sid:
            return sp
    base = to_id(species.split("-")[0])
    for sp in team:
        if to_id(sp.split("-")[0]) == base:
            return sp
    return species


def extract(log: list[str] | tuple, my_side: str, p1_team: list[str], p2_team: list[str],
            winner_side: str | None) -> dict:
    """Features of one battle from `my_side`'s point of view."""
    teams = {"p1": list(p1_team), "p2": list(p2_team)}
    name2sp: dict[str, dict[str, str]] = {"p1": {}, "p2": {}}
    lead_all: dict[str, list[str]] = {"p1": [], "p2": []}
    faint = {"p1": {}, "p2": {}}
    tera = {"p1": None, "p2": None}
    preview = {"p1": [], "p2": []}
    turn = 0
    for line in log:
        parts = line.split("|")
        if len(parts) < 2:
            continue
        tag = parts[1]
        if tag == "poke" and len(parts) > 3:
            preview[parts[2]].append(parts[3].split(",")[0].replace("-*", ""))
        elif tag in ("switch", "drag", "replace") and len(parts) > 3:
            side, name = parts[2][:2], parts[2].split(": ", 1)[-1]
            sp = _canon(parts[3].split(",")[0], teams[side] or preview[side])
            name2sp[side].setdefault(name, sp)
            if turn == 0 and sp not in lead_all[side]:
                lead_all[side].append(sp)     # doubles: both mons sent out before turn 1
        elif tag == "turn":
            try:
                turn = int(parts[2])
            except (IndexError, ValueError):
                pass
        elif tag == "faint" and len(parts) > 2:
            side, name = parts[2][:2], parts[2].split(": ", 1)[-1]
            sp = name2sp[side].get(name, name)
            faint[side].setdefault(sp, turn)
        elif tag == "-terastallize" and len(parts) > 3:
            side, name = parts[2][:2], parts[2].split(": ", 1)[-1]
            if tera[side] is None:
                tera[side] = {"species": name2sp[side].get(name, name), "turn": turn,
                              "type": parts[3]}
    opp = "p2" if my_side == "p1" else "p1"
    lead = {k: (" + ".join(sorted(v)) if len(v) > 1 else (v[0] if v else None))
            for k, v in lead_all.items()}
    return {"v": FEATURES_VERSION,
            "my_team": teams[my_side] or preview[my_side],
            "opp_team": teams[opp] or preview[opp],
            "my_lead": lead[my_side], "opp_lead": lead[opp],
            "my_faint": faint[my_side], "opp_faint": faint[opp],
            "my_tera": tera[my_side], "opp_tera": tera[opp],
            "turns": turn,
            "won": None if winner_side is None else int(winner_side == my_side)}


def lead_options(fs: list[dict], team: list[str]) -> list[str]:
    """Singles: each team member. Doubles: also every lead pair seen ("A + B")."""
    seen = sorted({f["my_lead"] for f in fs if f["my_lead"] and f["my_lead"] not in team})
    return list(team) + seen


def alive_at(f: dict, species: str, t: int) -> bool | None:
    """Was `species` (mine) alive at the start of turn t? None if the battle
    ended before turn t (the question doesn't apply)."""
    if f["turns"] < t:
        return None
    ft = f["my_faint"].get(species)
    return ft is None or ft >= t


def _archetypes(con) -> dict[str, str]:
    out = {}
    try:
        for r in con.execute("SELECT path, archetype FROM field_teams"):
            if r[0]:
                out[Path(r[0]).stem] = r[1] or "unknown"
    except Exception:  # noqa: BLE001  (no fields table yet)
        pass
    return out


def refresh(con, team_key: str, log=print) -> int:
    """Parse any not-yet-featurised battles of this team. Returns rows added."""
    con.executescript(SCHEMA)
    have = {r[0] for r in con.execute(
        "SELECT battle_id FROM strategy_features WHERE team_key=? "
        "AND json_extract(data_json, '$.v') >= ?", (team_key, FEATURES_VERSION))}
    rows = con.execute(
        "SELECT battle_id, log_path, my_side, won, matchup_id, my_engine, opp_engine "
        "FROM battles WHERE my_team_id=? AND log_path IS NOT NULL", (team_key,)).fetchall()
    arch = _archetypes(con)
    added = 0
    for r in rows:
        if r[0] in have:
            continue
        sb = read_log(Path(r[1]))
        if sb is None:
            continue
        side = r[2] or "p1"
        win_side = (sb.side_of(sb.winner) if sb.winner else None)
        f = extract(sb.log, side, [x.get("species", "") for x in sb.p1_team],
                    [x.get("species", "") for x in sb.p2_team], win_side)
        if f["won"] is None and r[3] is not None:
            f["won"] = int(r[3])
        if f["won"] is None:
            continue                         # ties / unfinished: no outcome to learn from
        con.execute("INSERT OR REPLACE INTO strategy_features VALUES (?,?,?,?,?,?,?,?,?)",
                    (r[0], team_key, r[5] or "", r[6] or "", r[4] or "",
                     arch.get(r[4] or "", "unknown"), f["won"], f["turns"], json.dumps(f)))
        added += 1
    con.commit()
    if added:
        log(f"[plan] parsed {added} new battle(s) of {team_key}")
    return added


def load(con, team_key: str, pilots: list[str] | None = None) -> list[dict]:
    con.executescript(SCHEMA)
    q = "SELECT * FROM strategy_features WHERE team_key=?"
    args: list = [team_key]
    if pilots:
        q += f" AND pilot IN ({','.join('?' * len(pilots))})"
        args += pilots
    out = []
    for r in con.execute(q, args):
        f = json.loads(r["data_json"])
        f.update(battle_id=r["battle_id"], pilot=r["pilot"], opp_policy=r["opp_policy"],
                 matchup_id=r["matchup_id"], opp_archetype=r["opp_archetype"])
        out.append(f)
    return out


def pilot_counts(con, team_key: str) -> dict[str, int]:
    con.executescript(SCHEMA)
    return {r[0]: r[1] for r in con.execute(
        "SELECT pilot, COUNT(*) FROM strategy_features WHERE team_key=? GROUP BY pilot",
        (team_key,))}

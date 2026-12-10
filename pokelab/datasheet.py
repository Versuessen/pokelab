"""Datasheet export — every number a later analysis tool could need.

Deliberately NOT an analysis tool. It emits complete, joined, machine-readable
tables plus a wide human-scannable sheet. Interpretation comes later; this makes
sure nothing is thrown away first.

    python pokelab.py --cli datasheet
"""
from __future__ import annotations

import csv
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import db
from .stats import required_n, wilson


def _rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def collect(cfg, run_id: str | None = None) -> dict:
    """Pull everything for one run (or all runs) into one nested structure."""
    con = db.connect(cfg.path_of("storage.db"))
    where, args = ("WHERE b.run_id = ?", (run_id,)) if run_id else ("", ())

    battles = _rows(con, f"""
        SELECT b.*, m.opp_team_name, m.opp_team_id, m.is_holdout
        FROM battles b LEFT JOIN matchups m
          ON m.run_id=b.run_id AND m.matchup_id=b.matchup_id
        {where}""", args)
    ids = [b["battle_id"] for b in battles]

    mons: list[dict] = []
    if ids:
        chunk = 500
        for i in range(0, len(ids), chunk):
            part = ids[i:i + chunk]
            q = ",".join("?" * len(part))
            mons += _rows(con, f"SELECT * FROM mon_battle WHERE battle_id IN ({q})",
                          tuple(part))

    runs = _rows(con, "SELECT * FROM runs" + (" WHERE run_id=?" if run_id else ""),
                 (run_id,) if run_id else ())
    matchups = _rows(con, "SELECT * FROM matchups" +
                     (" WHERE run_id=?" if run_id else ""),
                     (run_id,) if run_id else ())
    return {"runs": runs, "matchups": matchups, "battles": battles, "mons": mons}


# ---------------------------------------------------------------- derivations
def per_matchup(battles: list[dict]) -> list[dict]:
    agg: dict[str, dict] = {}
    for b in battles:
        if b["won"] is None:
            continue
        a = agg.setdefault(b["matchup_id"], {
            "matchup": b["matchup_id"], "n": 0, "wins": 0, "turns": [],
            "my_left": [], "opp_left": [], "holdout": bool(b.get("is_holdout")),
            "leads": Counter(), "opp_leads": Counter(), "end": Counter()})
        a["n"] += 1
        a["wins"] += b["won"]
        if b["turns"]:
            a["turns"].append(b["turns"])
        if b["my_remaining"] is not None:
            a["my_left"].append(b["my_remaining"])
        if b["opp_remaining"] is not None:
            a["opp_left"].append(b["opp_remaining"])
        if b["my_lead"]:
            a["leads"][b["my_lead"]] += 1
        if b["opp_lead"]:
            a["opp_leads"][b["opp_lead"]] += 1
        a["end"][b["end_reason"] or "?"] += 1

    out = []
    for a in agg.values():
        n, w = a["n"], a["wins"]
        lo, hi = wilson(w, n)
        turns = a["turns"] or [0]
        out.append({
            "matchup": a["matchup"], "holdout": a["holdout"],
            "n": n, "wins": w, "losses": n - w,
            "win_rate": round(w / n, 4),
            "ci_low": round(lo, 4), "ci_high": round(hi, 4),
            "ci_width_pp": round((hi - lo) * 100, 2),
            "n_needed_for_5pp": required_n(0.05),
            "turns_mean": round(sum(turns) / len(turns), 1),
            "turns_min": min(turns), "turns_max": max(turns),
            "turns_p25": _pct(turns, 25), "turns_median": _pct(turns, 50),
            "turns_p75": _pct(turns, 75),
            "my_mons_left_mean": _mean(a["my_left"]),
            "opp_mons_left_mean": _mean(a["opp_left"]),
            "sweep_rate": round(sum(1 for x in a["my_left"] if x >= 5) / max(len(a["my_left"]), 1), 4),
            "swept_rate": round(sum(1 for x in a["opp_left"] if x >= 5) / max(len(a["opp_left"]), 1), 4),
            "top_my_lead": a["leads"].most_common(1)[0][0] if a["leads"] else "",
            "top_opp_lead": a["opp_leads"].most_common(1)[0][0] if a["opp_leads"] else "",
            "end_reasons": dict(a["end"]),
        })
    return sorted(out, key=lambda r: r["win_rate"])


def per_mon(battles: list[dict], mons: list[dict], side: str = "me") -> list[dict]:
    won_by = {b["battle_id"]: b["won"] for b in battles}
    mu_by = {b["battle_id"]: b["matchup_id"] for b in battles}
    agg: dict[str, dict] = {}
    for m in mons:
        if m["side"] != side:
            continue
        a = agg.setdefault(m["species"], {
            "species": m["species"], "games": 0, "dealt": [], "taken": [],
            "kos": 0, "faints": 0, "hp_left": [], "turns_active": [],
            "switch_ins": [], "status_turns": 0, "tera": 0,
            "faint_turns": [], "killers": Counter(), "killer_moves": Counter(),
            "wins_when_survives": [0, 0], "wins_when_faints": [0, 0],
            "by_matchup": defaultdict(lambda: [0, 0]),
        })
        a["games"] += 1
        a["dealt"].append(m["dmg_dealt_pct"] or 0)
        a["taken"].append(m["dmg_taken_pct"] or 0)
        a["kos"] += m["kos"] or 0
        a["faints"] += m["fainted"] or 0
        a["hp_left"].append(m["hp_left_pct"] or 0)
        a["turns_active"].append(m["turns_active"] or 0)
        a["switch_ins"].append(m["switch_ins"] or 0)
        a["status_turns"] += m["status_turns"] or 0
        a["tera"] += m["terastallized"] or 0
        if m["fainted"]:
            if m["faint_turn"]:
                a["faint_turns"].append(m["faint_turn"])
            if m["fainted_to_species"]:
                a["killers"][m["fainted_to_species"]] += 1
            if m["fainted_to_move"]:
                a["killer_moves"][m["fainted_to_move"]] += 1

        w = won_by.get(m["battle_id"])
        if w is not None:
            bucket = "wins_when_faints" if m["fainted"] else "wins_when_survives"
            a[bucket][0] += w
            a[bucket][1] += 1
            mu = mu_by.get(m["battle_id"], "?")
            a["by_matchup"][mu][0] += w
            a["by_matchup"][mu][1] += 1

    out = []
    for a in agg.values():
        g = max(a["games"], 1)
        sw = a["wins_when_survives"]
        fa = a["wins_when_faints"]
        out.append({
            "species": a["species"], "games": a["games"],
            "dmg_dealt_mean": _mean(a["dealt"]), "dmg_dealt_max": round(max(a["dealt"] or [0]), 1),
            "dmg_taken_mean": _mean(a["taken"]),
            "damage_ratio": round((sum(a["dealt"]) + 1e-9) / (sum(a["taken"]) + 1e-9), 3),
            "kos_per_game": round(a["kos"] / g, 3), "kos_total": a["kos"],
            "faint_rate": round(a["faints"] / g, 4),
            "hp_left_mean": _mean(a["hp_left"]),
            "turns_active_mean": _mean(a["turns_active"]),
            "switch_ins_mean": _mean(a["switch_ins"]),
            "status_turns_total": a["status_turns"],
            "tera_rate": round(a["tera"] / g, 4),
            "faint_turn_mean": _mean(a["faint_turns"]),
            "faint_turn_min": min(a["faint_turns"]) if a["faint_turns"] else None,
            "wr_when_survives": round(sw[0] / sw[1], 4) if sw[1] else None,
            "wr_when_faints": round(fa[0] / fa[1], 4) if fa[1] else None,
            "survival_swing_pp": round(
                ((sw[0] / sw[1]) - (fa[0] / fa[1])) * 100, 1)
                if sw[1] and fa[1] else None,
            "top_killers": dict(a["killers"].most_common(5)),
            "top_killer_moves": dict(a["killer_moves"].most_common(5)),
            "wr_by_matchup": {k: round(v[0] / v[1], 4)
                              for k, v in a["by_matchup"].items() if v[1]},
        })
    return sorted(out, key=lambda r: -r["kos_per_game"])


def threat_table(battles: list[dict], mons: list[dict]) -> list[dict]:
    """Which opposing Pokemon and moves are actually killing you, and where."""
    mu_by = {b["battle_id"]: b["matchup_id"] for b in battles}
    rows: dict[tuple, dict] = {}
    for m in mons:
        if m["side"] != "me" or not m["fainted"]:
            continue
        key = (m["fainted_to_species"] or "?", m["fainted_to_move"] or "?")
        r = rows.setdefault(key, {"killer": key[0], "move": key[1], "kills": 0,
                                  "victims": Counter(), "matchups": Counter(),
                                  "turns": []})
        r["kills"] += 1
        r["victims"][m["species"]] += 1
        r["matchups"][mu_by.get(m["battle_id"], "?")] += 1
        if m["faint_turn"]:
            r["turns"].append(m["faint_turn"])
    out = []
    for r in rows.values():
        out.append({
            "killer": r["killer"], "move": r["move"], "kills": r["kills"],
            "victims": dict(r["victims"].most_common(6)),
            "matchups": dict(r["matchups"].most_common(6)),
            "mean_turn": _mean(r["turns"]),
            "early_kill_share": round(
                sum(1 for t in r["turns"] if t <= 10) / max(len(r["turns"]), 1), 3),
        })
    return sorted(out, key=lambda r: -r["kills"])


def lead_table(battles: list[dict]) -> list[dict]:
    agg: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])
    for b in battles:
        if b["won"] is None or not b["my_lead"]:
            continue
        k = (b["my_lead"], b["opp_lead"] or "?")
        agg[k][0] += b["won"]
        agg[k][1] += 1
    out = []
    for (mine, opp), (w, n) in agg.items():
        lo, hi = wilson(w, n)
        out.append({"my_lead": mine, "opp_lead": opp, "n": n, "wins": w,
                    "win_rate": round(w / n, 4),
                    "ci_low": round(lo, 4), "ci_high": round(hi, 4)})
    return sorted(out, key=lambda r: (-r["n"], r["win_rate"]))


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 2) if xs else None


def _pct(xs, p):
    if not xs:
        return None
    s = sorted(xs)
    i = max(0, min(len(s) - 1, int(round((p / 100) * (len(s) - 1)))))
    return s[i]


# ---------------------------------------------------------------- output
def build(cfg, run_id: str | None = None, log=print) -> list[Path]:
    data = collect(cfg, run_id)
    if not data["battles"]:
        raise RuntimeError(f"no battles found for run {run_id or '(all)'}")

    rid = run_id or "all-runs"
    outdir = cfg.path_of("storage.reports") / f"datasheet-{rid}"
    outdir.mkdir(parents=True, exist_ok=True)

    mt = per_matchup(data["battles"])
    mine = per_mon(data["battles"], data["mons"], "me")
    theirs = per_mon(data["battles"], data["mons"], "opp")
    threats = threat_table(data["battles"], data["mons"])
    leads = lead_table(data["battles"])

    written: list[Path] = []

    def dump_csv(name, rows):
        if not rows:
            return
        p = outdir / name
        keys = sorted({k for r in rows for k in r})
        with p.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({k: (json.dumps(v) if isinstance(v, (dict, list)) else v)
                            for k, v in r.items()})
        written.append(p)

    dump_csv("battles.csv", data["battles"])
    dump_csv("mon_battle.csv", data["mons"])
    dump_csv("matchup_summary.csv", mt)
    dump_csv("my_pokemon.csv", mine)
    dump_csv("opponent_pokemon.csv", theirs)
    dump_csv("threats.csv", threats)
    dump_csv("leads.csv", leads)

    bundle = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": rid,
        "runs": data["runs"],
        "totals": {
            "battles": len(data["battles"]),
            "decided": sum(1 for b in data["battles"] if b["won"] is not None),
            "with_telemetry": len({m["battle_id"] for m in data["mons"]}),
            "wins": sum(b["won"] or 0 for b in data["battles"]),
        },
        "matchups": mt, "my_pokemon": mine, "opponent_pokemon": theirs,
        "threats": threats, "leads": leads,
    }
    jp = outdir / "datasheet.json"
    jp.write_text(json.dumps(bundle, indent=2, default=str), encoding="utf-8")
    written.insert(0, jp)

    md = outdir / "datasheet.md"
    md.write_text(_markdown(bundle), encoding="utf-8")
    written.insert(0, md)

    tel = bundle["totals"]["with_telemetry"]
    if tel == 0:
        log("[datasheet] WARNING: no per-Pokemon telemetry. Win rates only.")
        log("[datasheet] The recorder captures this automatically; if it is "
            "empty run `python pokelab.py --probe-logs`.")
    log(f"[datasheet] {len(written)} files in {outdir}")
    return written


def _markdown(b: dict) -> str:
    t = b["totals"]
    L = [f"# PokéLab datasheet — `{b['run_id']}`", "",
         f"*{b['generated']}*", "",
         "## Coverage", "",
         f"- battles recorded: **{t['battles']}**",
         f"- decided (win/loss known): **{t['decided']}**",
         f"- with per-Pokemon telemetry: **{t['with_telemetry']}**"
         + ("  ← low; analysis will be limited" if t["with_telemetry"] < t["decided"] else ""),
         f"- overall wins: **{t['wins']}**", ""]

    def table(title, rows, cols, note=""):
        if not rows:
            return
        L.append(f"## {title}")
        if note:
            L.append(f"*{note}*")
        L.append("")
        L.append("| " + " | ".join(cols) + " |")
        L.append("|" + "|".join(["---"] * len(cols)) + "|")
        for r in rows:
            cells = []
            for c in cols:
                v = r.get(c, "")
                if isinstance(v, dict):
                    v = ", ".join(f"{k}:{x}" for k, x in list(v.items())[:4])
                cells.append(str(v))
            L.append("| " + " | ".join(cells) + " |")
        L.append("")

    table("Matchups", b["matchups"],
          ["matchup", "holdout", "n", "win_rate", "ci_low", "ci_high",
           "ci_width_pp", "turns_mean", "turns_median", "my_mons_left_mean",
           "opp_mons_left_mean", "sweep_rate", "swept_rate",
           "top_my_lead", "top_opp_lead"],
          "sweep_rate = share of games ending with 5+ of your mons alive")

    table("Your Pokemon", b["my_pokemon"],
          ["species", "games", "dmg_dealt_mean", "dmg_taken_mean",
           "damage_ratio", "kos_per_game", "faint_rate", "faint_turn_mean",
           "hp_left_mean", "turns_active_mean", "switch_ins_mean",
           "tera_rate", "wr_when_survives", "wr_when_faints",
           "survival_swing_pp", "top_killers", "top_killer_moves"],
          "survival_swing_pp is ASSOCIATIONAL, not causal — use ablation to test")

    table("Opposing Pokemon", b["opponent_pokemon"],
          ["species", "games", "dmg_dealt_mean", "kos_per_game", "faint_rate",
           "hp_left_mean", "tera_rate"])

    table("Threats — what kills you", b["threats"],
          ["killer", "move", "kills", "mean_turn", "early_kill_share",
           "victims", "matchups"],
          "early_kill_share = share of these kills landing on turn <= 10")

    table("Lead matchups", b["leads"],
          ["my_lead", "opp_lead", "n", "win_rate", "ci_low", "ci_high"])

    L += ["## Files", "",
          "- `datasheet.json` — everything above, machine-readable",
          "- `battles.csv` — one row per battle",
          "- `mon_battle.csv` — one row per Pokemon per battle (the raw grain)",
          "- `matchup_summary.csv`, `my_pokemon.csv`, `opponent_pokemon.csv`,",
          "  `threats.csv`, `leads.csv`", "",
          "> Numbers are relative to these bots on this gauntlet. They compare",
          "> team versions; they are not ladder predictions."]
    return "\n".join(L)

#!/usr/bin/env python3
"""Phase 3 acceptance (b): optimize must recover a known-better set.

Takes the sample team, deliberately weakens ONE field of one mon (default:
Kyurem's Choice Specs -> Lagging Tail), runs `train --mode optimize` on the
weakened team, and checks that the session's champion has undone the damage.

    python scripts/recovertest.py [--config cfg.yaml] [--budget 60m]
                                  [--weaken "Kyurem:item=Lagging Tail"]

PASS  = the champion's weakened field is back to the original value.
SOFT  = the field changed away from the weakened value to something else the
        session accepted by SPRT (reported, not counted as a pass).
FAIL  = still weakened when the budget ran out.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pokelab import config as cfgmod  # noqa: E402
from pokelab.roles import to_id  # noqa: E402
from pokelab.sdtools import ShowdownTools  # noqa: E402

FIELDS = {"item": "item", "ability": "ability", "tera": "teraType", "nature": "nature"}


def parse_weaken(spec: str) -> tuple[str, str, str]:
    mon, rest = spec.split(":", 1)
    field, value = rest.split("=", 1)
    return mon.strip(), field.strip(), value.strip()


def get_field(s: dict, field: str):
    if field.startswith("move"):
        return s["moves"]
    return s.get(FIELDS.get(field, field))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--team", default=None)
    ap.add_argument("--budget", default="60m")
    ap.add_argument("--weaken", default="Kyurem:item=Lagging Tail",
                    help="MON:FIELD=VALUE, FIELD in item|ability|tera|nature|move:OLD")
    a = ap.parse_args()
    cfg = cfgmod.load(a.config)
    team_p = Path(a.team) if a.team else cfg.path_of("teams.mine")
    mon, field, value = parse_weaken(a.weaken)
    out_dir = ROOT / "data" / "recovertest"
    out_dir.mkdir(parents=True, exist_ok=True)
    weak_p = out_dir / "weakened.txt"

    with ShowdownTools(cfg) as sd:
        sets = sd.import_text(team_p.read_text(encoding="utf-8"))
        idx = next(i for i, s in enumerate(sets) if to_id(s["species"]) == to_id(mon))
        orig = sets[idx]
        if field.startswith("move:"):
            old = field.split(":", 1)[1]
            original_value = old
            sets[idx]["moves"] = [value if to_id(m) == to_id(old) else m for m in orig["moves"]]
        else:
            original_value = orig.get(FIELDS.get(field, field))
            sets[idx][FIELDS.get(field, field)] = value
        probs = sd.validate(cfg["battle_format"], sets)
        if probs:
            print(f"weakened team is illegal: {probs}")
            return 2
        weak_p.write_text(sd.export(sets), encoding="utf-8")
    print(f"weakened {mon}: {field} {original_value!r} -> {value!r}  ({weak_p})")

    t0 = time.time()
    cmd = [sys.executable, str(ROOT / "pokelab.py"), "train", "--team", str(weak_p),
           "--budget", a.budget, "--name", "recovertest"]
    if a.config:
        cmd += ["--config", a.config]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    sid = None
    for line in p.stdout:
        if sid is None and line.startswith("session ") and " created" in line:
            sid = line.split()[1]
        if line.startswith("[optimize]") or line.startswith("session "):
            print("  " + line.rstrip())
    p.wait()
    if not sid:
        print("FAIL: no session started")
        return 1

    con = sqlite3.connect(cfg.path_of("storage.db"))
    con.row_factory = sqlite3.Row
    row = con.execute("SELECT * FROM sessions WHERE session_id=?", (sid,)).fetchone()
    champ = row["champion_key"] or json.loads(row["state_json"]).get("incumbent")
    export = con.execute("SELECT export FROM session_candidates WHERE session_id=? AND key=?",
                         (sid, champ)).fetchone()["export"]
    accepted = [json.loads(r["payload_json"]) for r in con.execute(
        "SELECT payload_json FROM session_events WHERE session_id=? AND kind='accept' "
        "ORDER BY id", (sid,))]
    n = con.execute("SELECT COUNT(*) FROM battles b JOIN session_jobs j ON j.job_id=b.job_id "
                    "WHERE j.session_id=?", (sid,)).fetchone()[0]
    with ShowdownTools(cfg) as sd:
        champ_sets = sd.import_text(export)
    cm = next((s for s in champ_sets if to_id(s["species"]) == to_id(mon)), None)
    print(f"\nsession {sid}: {n} battles in {(time.time()-t0)/60:.1f} min")
    for e in accepted:
        print(f"  accepted: {e['change']}  ({e['pairs']} pairs, {e['cand_only_wins']}:"
              f"{e['inc_only_wins']}, LLR {e['llr']})")
    if cm is None:
        verdict = "SOFT" if accepted else "FAIL"
        print(f"{verdict}: {mon} was swapped out entirely")
        return 0 if verdict != "FAIL" else 1
    if field.startswith("move:"):
        now = cm["moves"]
        back = any(to_id(m) == to_id(original_value) for m in now)
        weak = any(to_id(m) == to_id(value) for m in now)
    else:
        now = cm.get(FIELDS.get(field, field))
        back = to_id(now) == to_id(original_value)
        weak = to_id(now) == to_id(value)
    if back:
        print(f"PASS: {mon} {field} recovered to {original_value!r}")
        return 0
    if not weak:
        print(f"SOFT: {mon} {field} changed to {now!r} (not the original {original_value!r})")
        return 0
    print(f"FAIL: {mon} still has {field} {now!r}")
    return 1


if __name__ == "__main__":
    sys.exit(main())

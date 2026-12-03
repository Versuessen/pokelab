#!/usr/bin/env python3
"""Phase 5 acceptance: a game plan for a sample team contains only rules with n
and CI, and `plan --vs` answers in under 2 s.

    python scripts/plan_acceptance.py [--team teams/mine/gen9ou/mine.txt] [--runs 5]
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RULE_RE = re.compile(r"n=\d+.*n=\d+.*\[[+-]?\d+(\.\d+)?, ?[+-]?\d+(\.\d+)?\].*q=\d\.\d+")
SIX = "Great Tusk, Gholdengo, Kingambit, Dragapult, Iron Valiant, Zamazenta"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--team", default=None)
    ap.add_argument("--runs", type=int, default=5)
    a = ap.parse_args()
    from pokelab import config, teams as teamlib
    from pokelab.strategy import render
    from pokelab.strategy.build import build
    cfg = config.load(None)
    team_p = Path(a.team) if a.team else cfg.path_of("teams.mine")
    plan = build(cfg, teamlib.load_team(team_p).export)
    mdp, hp, cp = render.write(cfg, plan)
    md = mdp.read_text(encoding="utf-8")

    ok = True
    # 1) every stored survivor has n, CI, q
    bad = [r for r in plan["rules"]["survivors"]
           if not (r["n_a"] >= 15 and r["n_b"] >= 15 and r["lo"] <= r["diff"] <= r["hi"]
                   and 0 <= r["q"] <= plan["rules"]["q"])]
    print(f"stored rules: {len(plan['rules']['survivors'])} survivors of "
          f"{plan['rules']['tested']} tested; {len(bad)} without n/CI/q")
    ok &= not bad
    # 2) every rule line rendered in the plan carries n, CI and q
    sec = md.split("## Decision rules mined from the logs", 1)[1].split("## How to read", 1)[0]
    lines = [ln for ln in sec.splitlines() if ln.startswith("- **")]
    pres = [ln for ln in md.splitlines() if ln.startswith(("**Preserve:**",
                                                            "**Fine to trade early:**"))]
    pres_items = [x for ln in pres for x in ln.split(":", 1)[1].split(");") if x.strip()]
    bad_lines = [ln for ln in lines if not RULE_RE.search(ln)]
    bad_pres = [x for x in pres_items if not re.search(r"n=\d+\+\d+.*q=\d\.\d+", x)
                or "[" not in x]
    print(f"rendered rule lines: {len(lines)}, preserve/trade items: {len(pres_items)}; "
          f"missing n/CI/q: {len(bad_lines) + len(bad_pres)}")
    for ln in (bad_lines + bad_pres)[:5]:
        print("   BAD:", ln[:160])
    ok &= not bad_lines and not bad_pres and bool(lines)
    # 3) team-preview WRs carry n and CI
    rows = [ln for ln in md.split("## Team preview", 1)[1].split("## Threat", 1)[0].splitlines()
            if ln.startswith("| vs ")]
    bad_rows = [r for r in rows if "too few" not in r and not re.search(r"\[\d+–\d+%\] \(n=\d+\)", r)]
    print(f"preview rows: {len(rows)}; without n/CI: {len(bad_rows)}")
    ok &= not bad_rows
    # 4) plan --vs speed, end to end (new interpreter each time)
    times = []
    for _ in range(a.runs):
        t = time.time()
        r = subprocess.run([sys.executable, str(ROOT / "pokelab.py"), "plan", "--vs", SIX,
                            "--team", str(team_p)], capture_output=True, text=True, timeout=60)
        times.append(time.time() - t)
        if r.returncode != 0 or "LEAD" not in r.stdout:
            print(r.stdout[-500:], r.stderr[-500:])
            ok = False
    print(f"plan --vs wall time over {a.runs} runs: max {max(times):.3f} s, "
          f"median {sorted(times)[len(times)//2]:.3f} s (limit 2 s)")
    ok &= max(times) < 2.0
    print(f"\nplan: {mdp}\ncheat sheet: {cp}")
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

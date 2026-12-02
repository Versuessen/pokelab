#!/usr/bin/env python3
"""Round-robin: play every team against every other team.

PokeLab's normal run is one-vs-many (your team against the gauntlet). A true
round robin is N of those runs, each with a different team in the "mine" slot
and itself excluded from the opponent pool. This script drives that, then
prints a cross-table.

    cd ~/pokelab && source .venv/bin/activate

    # see the plan and the cost, play nothing
    python scripts/roundrobin.py --dry-run

    # cheap sanity pass
    python scripts/roundrobin.py --battles 20 --me scripted --opp scripted

    # the real thing
    python scripts/roundrobin.py --battles 300 --me foulplay --opp foulplay
"""
from __future__ import annotations

import argparse
import copy
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pokelab import config as cfgmod          # noqa: E402
from pokelab import db, report, teams as teamlib  # noqa: E402


def human(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds/60:.0f}m"
    return f"{seconds/3600:.1f}h"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", default=None, help="battle format (default: from config)")
    ap.add_argument("--battles", type=int, default=100, help="battles per pairing")
    ap.add_argument("--me", default=None, help="engine for the team being tested")
    ap.add_argument("--opp", default=None, help="engine for its opponents")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--dir", default=None, help="team folder (default teams/meta/<format>)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, play nothing")
    ap.add_argument("--tag", default="rr", help="run-name prefix")
    args = ap.parse_args()

    base = cfgmod.load()
    fmt = args.format or base["battle_format"]
    me = args.me or base.get("engines.my_seat")
    opp = args.opp or base.get("engines.opp_seat")
    team_dir = Path(args.dir) if args.dir else (ROOT / "teams" / "meta" / fmt)

    pool = teamlib.load_dir(team_dir, "meta")
    if len(pool) < 2:
        print(f"Need at least 2 teams in {team_dir}, found {len(pool)}.")
        return 1

    n_pairs = len(pool) * (len(pool) - 1)
    total = n_pairs * args.battles
    workers = args.workers or int(base.get("batch.workers", 2))
    from pokelab.calibrate import estimate_seconds
    eta, src = estimate_seconds(db.connect(base.path_of("storage.db")), me, opp, total,
                                workers, fmt)

    print(f"\nRound robin · {fmt}")
    print(f"  teams        : {len(pool)}")
    for t in pool:
        print(f"                 {t.path.stem:<24} {t.team_id}  {', '.join(t.species)}")
    print(f"  seats        : {me} (tested) vs {opp} (field)")
    print(f"  pairings     : {n_pairs} ordered  ({len(pool)*(len(pool)-1)//2} unique)")
    print(f"  battles each : {args.battles}")
    print(f"  TOTAL        : {total:,} battles")
    print(f"  estimate     : {human(eta) if eta is not None else '?'} across "
          f"{workers} workers [{src}]\n")

    if args.dry_run:
        print("dry run — nothing played.")
        return 0

    # Validate everything up front. A bad team file 40 minutes in is the worst
    # possible time to find out.
    print("validating...")
    bad = 0
    for t in pool:
        ok, msg = teamlib.validate(t, fmt, base.path_of("server.ps_root"))
        if not ok:
            print(f"  INVALID {t.path.stem}: {msg[:100]}")
            bad += 1
    if bad:
        print(f"{bad} invalid team(s); fix them first.")
        return 1
    print("  all valid\n")

    from pokelab.runner import BatchRunner
    from pokelab.telemetry import ingest_pending

    started = time.time()
    for i, subject in enumerate(pool, 1):
        stem = subject.path.stem
        cfg = cfgmod.Config(copy.deepcopy(base.raw))   # deep copy: nested dicts are shared otherwise
        cfg.set("battle_format", fmt)
        cfg.set("teams.mine", str(subject.path))
        cfg.set("teams.meta_dir", str(team_dir))
        cfg.set("teams.meta_exclude", [stem])          # don't play itself
        cfg.set("engines.my_seat", me)
        cfg.set("engines.opp_seat", opp)
        cfg.set("batch.battles_per_matchup", args.battles)
        cfg.set("batch.workers", workers)
        cfg.set("run_name", f"{args.tag}-{stem}")
        cfg.set("run_id_override", f"{args.tag}-{fmt}-{stem}-{me}v{opp}")

        print(f"[{i}/{len(pool)}] {stem} vs {len(pool)-1} others "
              f"({args.battles} each)")
        try:
            r = BatchRunner(cfg, log=lambda m: print("   ", m))
            r.run()
            con = db.connect(cfg.path_of("storage.db"))
            ingest_pending(cfg, con, log=lambda m: None)
            report.build(cfg, cfg.run_id, log=lambda m: None)
        except KeyboardInterrupt:
            print("\ninterrupted — re-run to resume where it stopped")
            return 130
        except Exception as exc:
            print(f"    !! {stem} failed: {exc}")

    print(f"\nfinished in {human(time.time()-started)}")
    cross_table(base, fmt, me, opp, args.tag, pool)
    return 0


def cross_table(base, fmt, me, opp, tag, pool) -> None:
    """Win rate of each row-team against each column-team."""
    from pokelab.stats import wilson

    con = db.connect(base.path_of("storage.db"))
    names = [t.path.stem for t in pool]
    short = {n: n[:10] for n in names}

    grid: dict[tuple[str, str], tuple[int, int]] = {}
    for subject in names:
        rid = f"{tag}-{fmt}-{subject}-{me}v{opp}"
        rows = con.execute(
            "SELECT matchup_id, COUNT(*) n, COALESCE(SUM(won),0) w "
            "FROM battles WHERE run_id=? AND won IS NOT NULL GROUP BY 1", (rid,)).fetchall()
        for r in rows:
            grid[(subject, r["matchup_id"])] = (int(r["w"]), int(r["n"]))

    w = 12
    print("\nCross-table — row team's win rate vs column team")
    print(" " * w + "".join(f"{short[n]:>12}" for n in names) + f"{'OVERALL':>12}")
    standings = []
    for row in names:
        cells, tw, tn = "", 0, 0
        for col in names:
            if row == col:
                cells += f"{'—':>12}"
                continue
            wins, n = grid.get((row, col), (0, 0))
            tw += wins
            tn += n
            cells += f"{(wins/n*100):>11.1f}%" if n else f"{'·':>12}"
        overall = (tw / tn * 100) if tn else 0.0
        standings.append((overall, row, tw, tn))
        print(f"{short[row]:<{w}}{cells}{overall:>11.1f}%")

    print("\nStandings")
    for rank, (pct, name, tw, tn) in enumerate(sorted(standings, reverse=True), 1):
        lo, hi = wilson(tw, tn) if tn else (0, 0)
        print(f"  {rank}. {name:<24} {pct:5.1f}%  [{lo*100:.1f}–{hi*100:.1f}]  n={tn}")
    print("\nNote: these are win rates against THIS field with THESE bots.")
    print("A team that beats the field here has not been shown to beat the ladder.")


if __name__ == "__main__":
    sys.exit(main())

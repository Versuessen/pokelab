"""Headless CLI: pokelab.py --cli <command>."""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from . import config as cfgmod
from . import db, meta, report, teams as teamlib
from .runner import BatchRunner
from .server import ShowdownServer
from .telemetry import ingest_pending


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="pokelab --cli")
    ap.add_argument("command", choices=[
        "run", "analyze", "report", "teams", "metateams", "smoke",
        "calibrate", "leaderboard", "serve", "datasheet"])
    ap.add_argument("--config", default=None)
    ap.add_argument("--format", default=None)
    ap.add_argument("--n", type=int, default=20)
    args = ap.parse_args(argv)

    cfg = cfgmod.load(args.config)
    if args.format:
        cfg.set("battle_format", args.format)
    cmd = args.command

    if cmd == "serve":
        srv = ShowdownServer(cfg.path_of("server.ps_root"), cfg.get("server.host"),
                             int(cfg.get("server.port")))
        if not srv.start():
            return 1
        print("server running; Ctrl-C to stop")
        try:
            while True:
                import time
                time.sleep(1)
        except KeyboardInterrupt:
            srv.stop()
        return 0

    if cmd == "teams":
        fmt = cfg["battle_format"]
        rows, bad = [], 0
        mine_p = cfg.path_of("teams.mine")
        pool = []
        if mine_p.exists() and mine_p.is_file():
            pool.append(teamlib.load_team(mine_p, "mine"))
        pool += teamlib.load_dir(cfg.path_of("teams.meta_dir"), "meta")
        for t in pool:
            ok, msg = teamlib.validate(t, fmt, cfg.path_of("server.ps_root"))
            bad += (not ok)
            rows.append((t.label, "VALID" if ok else "INVALID", msg))
        w = max((len(r[0]) for r in rows), default=10)
        for label, status, msg in rows:
            print(f"{label:<{w}}  {status:<8} {'' if status=='VALID' else msg[:80]}")
        print(f"\n{len(rows)} teams, {bad} invalid")
        return 1 if bad else 0

    if cmd == "metateams":
        fmt = cfg["battle_format"]
        dest = Path(cfg.path_of("teams.meta_dir"))
        meta.build_library(fmt, args.n, dest, seed=int(cfg.get("seed", 7)))
        return 0

    if cmd == "smoke":
        from .scripted import smoke_test
        return 0 if asyncio.run(smoke_test(cfg)) else 1

    if cmd == "calibrate":
        from .scripted import calibrate
        asyncio.run(calibrate(cfg, n=args.n))
        return 0

    if cmd == "run":
        srv = None
        if cfg.get("server.auto_start"):
            srv = ShowdownServer(cfg.path_of("server.ps_root"), cfg.get("server.host"),
                                 int(cfg.get("server.port")))
            if not srv.start():
                return 1
        try:
            r = BatchRunner(cfg)
            r.run()
            con = db.connect(cfg.path_of("storage.db"))
            ingest_pending(cfg, con)
            report.build(cfg)
        finally:
            if srv:
                srv.stop()
        return 0

    if cmd == "analyze":
        con = db.connect(cfg.path_of("storage.db"))
        ingest_pending(cfg, con)
        return 0

    if cmd == "datasheet":
        from . import datasheet
        con = db.connect(cfg.path_of("storage.db"))
        ingest_pending(cfg, con)
        files = datasheet.build(cfg, cfg.run_id if cfg.raw.get("run_id_override") else None)
        for f in files:
            print(" ", f)
        return 0

    if cmd == "report":
        con = db.connect(cfg.path_of("storage.db"))
        ingest_pending(cfg, con)
        md, html = report.build(cfg)
        print(md)
        return 0

    if cmd == "leaderboard":
        con = db.connect(cfg.path_of("storage.db"))
        rows = db.leaderboard(con)
        if not rows:
            print("no runs yet")
            return 0
        print(f"{'run':<34}{'team':<14}{'n':>7}{'wr%':>8}  seats")
        for r in rows:
            print(f"{r['run_name'][:33]:<34}{(r['my_team_id'] or '')[:13]:<14}"
                  f"{r['n']:>7}{r['wr'] or 0:>8.1f}  "
                  f"{r['my_engine']} vs {r['opp_engine']}")
        return 0

    return 1

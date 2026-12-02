"""Headless CLI.

    python pokelab.py <command> [options]          (new style)
    python pokelab.py --cli <command> [options]    (v13 style, still works)

The UIs call the same functions as these commands.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from . import config as cfgmod
from . import db, meta, report, teams as teamlib

COMMANDS = ["run", "analyze", "report", "teams", "metateams", "smoke", "calibrate",
            "leaderboard", "serve", "datasheet", "probe-caps", "probe-metamon",
            "formats", "caps", "build-field", "field", "candidates"]


def _server(cfg, need: bool = True):
    """Start the server if auto_start is on and it is not running. Returns it."""
    from .server import port_open, server_from_cfg
    if port_open(cfg.get("server.host"), int(cfg.get("server.port"))):
        return None
    if not need or not cfg.get("server.auto_start"):
        return None
    srv = server_from_cfg(cfg)
    if not srv.start():
        raise SystemExit(1)
    return srv


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pokelab")
    ap.add_argument("command", choices=COMMANDS)
    ap.add_argument("--config", default=None)
    ap.add_argument("--format", default=None)
    ap.add_argument("--n", type=int, default=None,
                    help="count: teams for metateams, battles for calibrate/probe-caps")
    ap.add_argument("--engine", default=None, help="engine for calibrate / probe-caps")
    ap.add_argument("--vs", default=None, help="opponent engine for calibrate (default: same)")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--holdout", type=float, default=0.25, help="hold-out fraction (build-field)")
    ap.add_argument("--cutoff", type=int, default=None, help="usage rating cutoff (default 1500)")
    ap.add_argument("--id", default="latest", help="field id (field)")
    ap.add_argument("--species", default=None, help="species (candidates)")
    return ap


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    cfg = cfgmod.load(args.config)
    if args.format:
        cfg.set("battle_format", args.format)
    cmd = args.command

    if cmd == "serve":
        from .server import server_from_cfg
        srv = server_from_cfg(cfg)
        if not srv.start():
            return 1
        print("server running; Ctrl-C to stop")
        try:
            while True:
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
        meta.build_library(fmt, args.n or 20, dest, seed=int(cfg.get("seed", 7)))
        return 0

    if cmd == "formats":
        from .showdown import format_info, list_formats
        con = db.connect(cfg.path_of("storage.db"))
        rows = list_formats(cfg, con=con)
        if args.json:
            print(json.dumps(rows))
            return 0
        for r in rows:
            print(f"{r['id']:<34} {r['name']}")
        info = format_info(cfg, cfg["battle_format"], con)
        print(f"\n{len(rows)} singles formats. Current: {info.id} (mod {info.mod}, "
              f"mechanics: {', '.join(info.active_mechanics) or 'none'})")
        return 0

    if cmd == "smoke":
        import asyncio
        from .scripted import smoke_test
        srv = _server(cfg)
        try:
            return 0 if asyncio.run(smoke_test(cfg)) else 1
        finally:
            if srv:
                srv.stop()

    if cmd == "calibrate":
        from .calibrate import calibrate
        engine = args.engine or cfg.get("engines.my_seat")
        srv = _server(cfg)
        try:
            row = calibrate(cfg, engine, args.vs, battles=args.n or 10,
                            workers=args.workers or int(cfg.get("batch.workers") or 1))
        finally:
            if srv:
                srv.stop()
        if args.json:
            print(json.dumps(row))
        return 0

    if cmd == "probe-caps":
        from .capabilities import probe
        from .engines import ENGINE_INFO, engine_available
        engine = args.engine or cfg.get("engines.my_seat")
        engines = ([e for e in ENGINE_INFO if engine_available(e, cfg)[0]]
                   if engine == "all" else [engine])
        srv = _server(cfg)
        res = {}
        try:
            for e in engines:
                res[e] = probe(cfg, e, cfg["battle_format"], battles=args.n or 6)
        finally:
            if srv:
                srv.stop()
        if args.json:
            print(json.dumps(res))
        return 0

    if cmd == "caps":
        con = db.connect(cfg.path_of("storage.db"))
        rows = con.execute("SELECT * FROM capabilities ORDER BY battle_format, engine, "
                           "mechanic").fetchall()
        if not rows:
            print("no capability probes yet: pokelab probe-caps --engine <name>")
        for r in rows:
            print(f"{r['battle_format']:<18} {r['engine']:<9} {r['mechanic']:<8} "
                  f"{r['status']:<10} {r['uses']}/{r['battles']} battles  {r['probed_at']}"
                  f"  {r['note'] or ''}")
        return 0

    if cmd == "build-field":
        from . import field as fieldmod
        f = fieldmod.build(cfg, cfg["battle_format"], n_synth=args.n or 40,
                           seed=args.seed if args.seed is not None else int(cfg.get("seed", 7)),
                           holdout_frac=args.holdout, cutoff=args.cutoff)
        out = cfg.path_of("storage.reports") / f"field-{f.field_id}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(fieldmod.report_md(f))
        print(fieldmod.report_md(f))
        print(f"field {f.field_id} saved; report {out}")
        print("use it:  teams: {field: latest}  in config/current.yaml (or the field id)")
        return 0

    if cmd == "field":
        from . import field as fieldmod
        f = fieldmod.load(cfg, args.id)
        print(json.dumps({"field_id": f.field_id, "shares": f.shares}) if args.json
              else fieldmod.report_md(f))
        return 0

    if cmd == "candidates":
        from . import usage as usage_mod
        from .sdtools import ShowdownTools
        from .synth import set_candidates
        if not args.species:
            print("--species is required")
            return 2
        u = usage_mod.load(cfg["battle_format"], args.cutoff or int(cfg.get("meta.cutoff", 1500)))
        with ShowdownTools(cfg) as sd:
            c = set_candidates(u, sd, args.species)
        if args.json:
            print(json.dumps(c))
            return 0
        print(f"{args.species} in {u.key}: usage {c['usage']*100:.1f}%")
        for k in ("items", "abilities", "moves", "tera_types", "spreads", "teammates"):
            print(f"  {k:<10} " + ", ".join(f"{n} {p*100:.0f}%" for n, p in c[k]))
        return 0

    if cmd == "probe-metamon":
        from .metamon_probe import probe_metamon
        return probe_metamon(cfg, as_json=args.json)

    if cmd == "run":
        from .runner import BatchRunner
        from .telemetry import ingest_pending
        srv = _server(cfg)
        try:
            r = BatchRunner(cfg)
            res = r.run()
            con = db.connect(cfg.path_of("storage.db"))
            ingest_pending(cfg, con)
            if res.get("n"):
                report.build(cfg, run_id=r.run_id)
        finally:
            if srv:
                srv.stop()
        return 0

    if cmd == "analyze":
        from .telemetry import ingest_pending
        con = db.connect(cfg.path_of("storage.db"))
        ingest_pending(cfg, con)
        return 0

    if cmd == "datasheet":
        from . import datasheet
        from .telemetry import ingest_pending
        con = db.connect(cfg.path_of("storage.db"))
        ingest_pending(cfg, con)
        files = datasheet.build(cfg, cfg.run_id if cfg.raw.get("run_id_override") else None)
        for f in files:
            print(" ", f)
        return 0

    if cmd == "report":
        from .telemetry import ingest_pending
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
        from .stats import wilson
        print(f"{'run':<34}{'team':<14}{'n':>7}{'wr%':>8}  {'95% CI':<13} seats")
        for r in rows:
            lo, hi = wilson(int(r["wins"]), int(r["n"]))
            print(f"{r['run_name'][:33]:<34}{(r['my_team_id'] or '')[:13]:<14}"
                  f"{r['n']:>7}{r['wr'] or 0:>8.1f}  [{lo*100:4.1f}-{hi*100:4.1f}]  "
                  f"{r['my_engine']} vs {r['opp_engine']}")
        return 0

    return 1

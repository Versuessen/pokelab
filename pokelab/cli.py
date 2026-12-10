"""Headless CLI.

    python pokelab.py <command> [options]          (new style)
    python pokelab.py --cli <command> [options]    (v13 style, still works)

The UIs call the same functions as these commands.
"""
from __future__ import annotations

import argparse
import os
import json
import re
import time
from pathlib import Path

from . import config as cfgmod
from . import db, meta, report, teams as teamlib

COMMANDS = ["run", "analyze", "report", "teams", "export", "check-team", "metateams", "smoke", "calibrate",
            "leaderboard", "serve", "datasheet", "probe-caps", "probe-metamon",
            "formats", "caps", "build-field", "field", "candidates",
            "train", "resume", "sessions", "status", "confirm", "ablate", "sprt-sim",
            "humanize", "pools", "plan", "review", "components", "api", "auto", "selfcheck"]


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
    ap.add_argument("--mode", default="optimize", help="train mode: optimize | build | novel")
    ap.add_argument("--key", default=None, help="candidate key (export)")
    ap.add_argument("--out", default=None, help="output file (export)")
    ap.add_argument("--budget", default=None, help="time budget, e.g. 2h, 90m (train/resume)")
    ap.add_argument("--battles", type=int, default=None, help="battle budget (train/resume)")
    ap.add_argument("--name", default="", help="session name")
    ap.add_argument("--team", default=None, help="team file (default teams.mine)")
    ap.add_argument("--filler", default="replacement", choices=["replacement", "dead"])
    ap.add_argument("--constraints", default=None, help="constraint YAML (train --mode build)")
    ap.add_argument("--pool", default=None, help="opponent pool (config/pools/<name>.yaml)")
    ap.add_argument("--pilot", default=None,
                    help="plan: which battles to learn from (auto|humanlike|all|<policy>)")
    ap.add_argument("--q", default=None, help="plan: false discovery rate (default 0.10)")
    ap.add_argument("--player", default=None, help="review: your name in the replay")
    ap.add_argument("--no-engine", action="store_true",
                    help="review: skip the engine-disagreement pass")
    ap.add_argument("--humanlike", default=None, help="my-seat policy for the humanlike arm")
    ap.add_argument("--ceiling", default=None, help="my-seat policy for the ceiling arm")
    ap.add_argument("--remeasure", action="store_true",
                    help="on resume: start a new epoch and re-measure the incumbent")
    ap.add_argument("session", nargs="?", default=None, help="session id (resume/status/confirm)")
    return ap


def _raw_config(argv: list[str]):
    """--config from a raw argument list (commands that take free-form args)."""
    path = None
    if "--config" in argv:
        i = argv.index("--config")
        path = argv[i + 1] if i + 1 < len(argv) else None
        argv = argv[:i] + argv[i + 2:]
    return cfgmod.load(path), argv


def main(argv: list[str]) -> int:
    if argv[:1] == ["components"]:
        from .components import main as comp_main
        cfg, rest = _raw_config(argv[1:])
        return comp_main(cfg, rest)
    if argv[:1] == ["auto"]:
        from .autotrain import cli_main
        cfg, rest = _raw_config(argv[1:])
        return cli_main(cfg, rest)
    if argv[:1] == ["api"]:
        from .api import serve
        cfg, rest = _raw_config(argv[1:])
        return serve(cfg, rest)
    args = build_parser().parse_args(argv)
    from . import control
    control.watch()                      # pause/quit files from the app (no console needed)
    cfg = cfgmod.load(args.config)
    if os.environ.get("POKELAB_CORES") and args.command in ("resume", "train", "confirm"):
        cfg.set("batch.workers", max(1, min(16, int(os.environ["POKELAB_CORES"]))))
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

    if cmd == "export":
        from . import session as sm
        if not args.session or not args.key:
            print("usage: pokelab.py export <session-id> --key <candidate> [--out team.txt]")
            return 2
        sess = sm.Session.open(cfg, args.session, log=lambda m: None)
        text = sess.candidate_export(args.key)
        if args.out:
            Path(args.out).write_text(text.rstrip() + "\n", encoding="utf-8")
            print(f"wrote {args.out}")
        else:
            print(text)
        return 0

    if cmd == "check-team":
        # Legality + constraint check of one team file, with reasons.
        from .constraints import Constraints
        from .roles import DexCache, mon_roles
        from .sdtools import ShowdownTools
        team_p = Path(args.team) if args.team else cfg.path_of("teams.mine")
        c = Constraints.load(args.constraints) if args.constraints else Constraints.from_dict({})
        fmt = c.format or cfg["battle_format"]
        u = None
        try:
            from . import usage as usage_mod
            u = usage_mod.load(fmt, int(args.cutoff or 1500), log=lambda m: None)
        except Exception as e:  # noqa: BLE001
            print(f"(no usage stats: {e}; usage-based constraints skipped)")
        with ShowdownTools(cfg) as sd:
            sets = sd.import_text(team_p.read_text(encoding="utf-8"))
            probs = sd.validate(fmt, sets)
            dex = DexCache(sd, fmt)
            print(f"{team_p} in {fmt}:")
            print("  legal" if not probs else "  ILLEGAL:\n    " + "\n    ".join(probs))
            for x in sets:
                print(f"  {x['species']:<22} {', '.join(sorted(mon_roles(x, dex))) or '-'}")
            v = c.check(sets, dex, u)
            if args.constraints:
                print("  constraints OK" if not v else "  constraint violations:\n    "
                      + "\n    ".join(v))
        return 1 if (probs or v) else 0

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

    if cmd == "selfcheck":
        from .selfcheck import main as selfcheck
        return selfcheck(cfg)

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

    if cmd == "plan":
        team_p = Path(args.team) if args.team else cfg.path_of("teams.mine")
        export = teamlib.load_team(team_p).export
        if args.session == "collect":
            from . import session as sm
            from .humanize import start_collect
            srv = _server(cfg)
            try:
                sess = start_collect(cfg, export, pilot=args.humanlike, pool=args.pool,
                                     budget_s=sm.parse_budget(args.budget),
                                     budget_battles=args.battles)
                print(f"collecting battles for {team_p.name} with {sess.state['pilot']} "
                      f"(session {sess.id}); Ctrl-C stops after the current jobs")
                sess.run()
                print(f"{sess.battles_played()} battles played. Build the plan:  "
                      f"python pokelab.py plan" + (f" --team {args.team}" if args.team else ""))
            finally:
                if srv:
                    srv.stop()
            return 0
        from .strategy.build import build
        from .strategy import render
        plan = build(cfg, export, pilot=args.pilot or "auto", q=float(args.q or 0.10))
        mdp, hp, cp = render.write(cfg, plan)
        print(f"game plan:   {mdp}\n             {hp}\ncheat sheet: {cp}\n"
              f"matchup lookup:  python pokelab.py plan --vs \"six species\""
              + (f" --team {args.team}" if args.team else ""))
        return 0

    if cmd == "review":
        if not args.session:
            print("usage: pokelab review <replay URL | file> [--player NAME] [--team FILE] "
                  "[--no-engine]")
            return 2
        from .strategy import review as rv
        from .strategy.vs import load, plan_path_for_export
        team_p = Path(args.team) if args.team else cfg.path_of("teams.mine")
        pp = plan_path_for_export(team_p.read_text(encoding="utf-8"))
        if not pp.exists():
            print(f"no game plan for {team_p.name} yet: run `pokelab plan` first")
            return 2
        plan = load(pp)
        try:
            res = rv.review(cfg, args.session, plan, player=args.player,
                            engine=not args.no_engine)
        except rv.ReviewError as e:
            print(f"review refused: {e}")
            return 2
        md = rv.markdown(res, plan)
        from .report import _html
        outdir = cfg.path_of("storage.reports")
        outdir.mkdir(parents=True, exist_ok=True)
        stem = "review-" + re.sub(r"[^A-Za-z0-9_-]+", "_", res["replay"])[:60]
        (outdir / f"{stem}.md").write_text(md, encoding="utf-8")
        (outdir / f"{stem}.html").write_text(_html(md, stem), encoding="utf-8")
        print(md)
        print(f"\nreview written: {outdir / (stem + '.md')}")
        return 0

    if cmd == "pools":
        from . import pools as pl
        for name in pl.available():
            try:
                p = pl.load(name)
            except pl.PoolError as e:
                print(f"{name}: INVALID: {e}")
                continue
            print(f"{p.ident}  (weights {p.weights_basis})")
            if p.description:
                print("  " + p.description.replace("\n", "\n  "))
            for m in p.members:
                g = f"  ~{m.gxe*100:.0f}% GXE" if m.gxe else ""
                print(f"  {m.weight*100:5.1f}%  {str(m.policy):<28} {m.name}{g}")
                if m.note:
                    print(f"          {m.note}")
            print()
        ev = cfg.get("evaluation") or {}
        print(f"evaluation: pool={ev.get('pool')} humanlike={ev.get('humanlike')} "
              f"ceiling={ev.get('ceiling')}")
        return 0

    if cmd in ("train", "resume", "confirm", "ablate", "humanize"):
        return _session_cmd(cfg, args)

    if cmd == "sessions":
        con = db.connect(cfg.path_of("storage.db"))
        rows = con.execute("SELECT session_id, mode, status, format, used_s, budget_s, updated_at, "
                           "(SELECT COUNT(*) FROM battles b WHERE b.run_id=s.session_id) n "
                           "FROM sessions s ORDER BY created_at DESC LIMIT 30").fetchall()
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        for r in rows:
            st = r["status"]
            try:
                age = (now - datetime.fromisoformat(r["updated_at"])).total_seconds()
            except (TypeError, ValueError):
                age = 0
            if st == "running" and age > 900:
                st = "stale"          # process gone (killed/crashed): `resume` continues it
            print(f"{r['session_id']:<40} {r['mode']:<9} {st:<8} {r['format']:<16} "
                  f"{(r['used_s'] or 0)/60:6.1f} min  {r['n']:>6} battles")
        if not rows:
            print("no sessions yet: pokelab train --mode optimize --budget 1h")
        elif any(r["status"] == "running" for r in rows):
            print("\n'stale' = no update for 15+ min (process killed or crashed); "
                  "continue with: pokelab resume <id>")
        return 0

    if cmd == "status":
        from .session import status_text
        if not args.session:
            print("usage: pokelab status <session-id>")
            return 2
        print(status_text(cfg, args.session))
        return 0

    if cmd == "sprt-sim":
        import random as _r
        from .seqstats import SPRT, simulate_sprt
        from .session import DEFAULTS
        c = {**DEFAULTS["sprt"], **((cfg.get("optimize") or {}).get("session", {}) or {}).get("sprt", {})}
        rng = _r.Random(1)
        w = [rng.random() for _ in range(40)]
        base = [min(0.95, max(0.05, rng.gauss(0.5, 0.15))) for _ in w]
        print(f"paired SPRT, alpha={c['alpha']} beta={c['beta']} max_pairs={c['max_pairs']}, "
              "40 heterogeneous opponents (simulated)")
        print(f"{'delta1':>7} {'FPR':>6} {'power':>6} {'pairs|H0':>9} {'pairs|H1':>9}")
        for d1 in (0.03, 0.05, 0.08, 0.10):
            t = SPRT(delta1=d1, alpha=c["alpha"], beta=c["beta"], max_pairs=c["max_pairs"])
            a = simulate_sprt(t, base, base, w, sims=args.n or 600, seed=1)
            b = simulate_sprt(t, [min(.99, x + d1) for x in base], base, w,
                              sims=args.n or 600, seed=2)
            print(f"{d1:>7.2f} {a['accept_rate']:>6.3f} {b['accept_rate']:>6.3f} "
                  f"{a['asn_pairs']:>9.0f} {b['asn_pairs']:>9.0f}")
        print("one pair = 2 battles. FPR = chance a no-better change is accepted.")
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

    if cmd == "report" and args.session:
        from . import session as sm
        sess = sm.Session.open(cfg, args.session, log=lambda m: None)
        if sess.row["mode"] != "humanize":
            print(sm.status_text(cfg, sess.id))
            return 0
        from .humanize import write_report
        mdp, hp = write_report(cfg, sess)
        print(mdp.read_text(encoding="utf-8"))
        print(f"\nreport written: {mdp}\n                {hp}")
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


def _session_cmd(cfg, args) -> int:
    import signal
    from . import session as sm
    srv = _server(cfg)
    sess = None
    try:
        if args.command == "train":
            if args.mode in ("build", "novel"):
                import yaml
                cons = {}
                if args.constraints:
                    from .constraints import Constraints
                    Constraints.load(args.constraints)          # validate early
                    cons = yaml.safe_load(Path(args.constraints).read_text()) or {}
                    if cons.get("format") and cons["format"] != cfg["battle_format"]:
                        cfg.set("battle_format", cons["format"])
                elif args.mode == "build":
                    print("--mode build needs --constraints <file.yaml> "
                          "(see config/constraints/rain_example.yaml)")
                    return 2
                if not cfg.get("teams.field"):
                    cfg.set("teams.field", "latest")
                sess = sm.Session.create(cfg, args.mode, name=args.name,
                                         budget_s=sm.parse_budget(args.budget),
                                         budget_battles=args.battles,
                                         state={"phase": "init", "constraints": cons})
                from . import field as fieldmod
                sess.state["archetype_shares"] = fieldmod.load(cfg, sess.row["field_id"]).shares
                sess.save()
                res = sess.run()
                print(sm.status_text(cfg, sess.id))
                if res["status"] == "paused":
                    print(f"\nresume with:  python pokelab.py resume {sess.id} --budget 1h")
                return 0
            if args.mode != "optimize":
                print(f"unknown mode {args.mode!r}: optimize | build | novel")
                return 2
            team_p = Path(args.team) if args.team else cfg.path_of("teams.mine")
            team = teamlib.load_team(team_p, "mine")
            ok, msg = teamlib.validate(team, cfg["battle_format"], cfg.path_of("server.ps_root"))
            if not ok:
                print(f"your team is not legal for {cfg['battle_format']}: {msg[:300]}")
                return 1
            sess = sm.Session.create(cfg, "optimize", name=args.name,
                                     budget_s=sm.parse_budget(args.budget),
                                     budget_battles=args.battles, team_export=team.export)
            res_kw = {}
        elif args.command == "resume":
            if not args.session:
                print("usage: pokelab resume <session-id> [--budget 1h]")
                return 2
            sess = sm.Session.open(cfg, args.session)
            for d in sess.drift():
                print(f"[drift] {d}")
                if not args.remeasure:
                    print("        (continuing with the session's own field; pass "
                          "--remeasure to re-measure the incumbent first)")
            if args.remeasure:
                sess.remeasure()
            res_kw = {"extra_budget_s": sm.parse_budget(args.budget),
                      "extra_battles": args.battles}
        elif args.command == "humanize":
            from . import humanize as hz
            teams, parent, field_id = [], None, None
            if args.session:
                src = sm.Session.open(cfg, args.session, log=lambda m: None)
                teams = hz.finalists(src)
                parent, field_id = src.id, src.row["field_id"]
                if src.row["format"] != cfg["battle_format"]:
                    cfg.set("battle_format", src.row["format"])
            for t in (args.team or "").split(","):
                if t.strip():
                    tp = Path(t.strip())
                    teams.append((tp.stem, teamlib.load_team(tp).export))
            if not teams:
                print("usage: pokelab humanize <session-id> | --team a.txt,b.txt "
                      "[--pool ladder-1500] [--humanlike POLICY] [--ceiling POLICY] --budget 2h")
                return 2
            sess = hz.start_humanize(cfg, teams, pool=args.pool, humanlike=args.humanlike,
                                     ceiling=args.ceiling, parent=parent, field_id=field_id,
                                     budget_s=sm.parse_budget(args.budget),
                                     budget_battles=args.battles)
            res_kw = {}
        elif args.command == "confirm":
            if not args.session:
                print("usage: pokelab confirm <optimize-session-id> [--n per-opponent]")
                return 2
            sess = sm.start_confirmation(cfg, args.session,
                                         params={"confirm_per_opp": args.n} if args.n else None)
            res_kw = {}
        else:  # ablate
            team_p = Path(args.team) if args.team else cfg.path_of("teams.mine")
            sess = sm.start_ablation(cfg, teamlib.load_team(team_p).export, kind=args.filler,
                                     params={"ablate_per_opp": args.n} if args.n else None,
                                     budget_s=sm.parse_budget(args.budget))
            res_kw = {}
        signal.signal(signal.SIGINT, lambda *_: (print("\nstopping after current jobs "
                                                       "(Ctrl-C again to kill)"),
                                                 sess.quit(),
                                                 signal.signal(signal.SIGINT,
                                                               signal.default_int_handler)))
        from . import control
        control.set_handlers(pause=sess.pause, resume=sess.resume, quit=sess.quit)
        control.watch()
        res = sess.run(**res_kw)
        print(sm.status_text(cfg, sess.id))
        if res["status"] == "paused":
            print(f"\nresume with:  python pokelab.py resume {sess.id} --budget 1h")
        elif sess.row["mode"] == "optimize":
            print(f"\nconfirm on the hold-out set:  python pokelab.py confirm {sess.id}")
            print(f"humanlike vs ceiling:        python pokelab.py humanize {sess.id} --budget 2h")
        elif sess.row["mode"] in ("build", "novel"):
            print(f"\nhumanlike vs ceiling for the finalists:  python pokelab.py humanize "
                  f"{sess.id} --budget 2h")
        elif sess.row["mode"] == "humanize":
            from .humanize import write_report
            mdp, _ = write_report(cfg, sess)
            print(f"\nreport: {mdp}")
        return 0
    finally:
        if srv:
            srv.stop()

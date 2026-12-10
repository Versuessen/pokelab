"""Measure what THIS machine does per engine pairing, and estimate from that.

v13 used hardcoded constants (`SEC_PER_BATTLE = {"scripted": 0.35,
"foulplay": 19.0}`) for every estimate. Those were someone else's machine.
`pokelab calibrate --engine X` plays a short real batch, records wall time and
peak memory per seat, and every estimate afterwards reads this table.
"""
from __future__ import annotations

import copy
import json
import platform
import socket
import time
from datetime import datetime, timezone

from . import db, teams as teamlib
from .capabilities import engine_detail
from .config import Config


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def calibrate(cfg, my_engine: str, opp_engine: str | None = None, battles: int = 10,
              workers: int = 1, log=print) -> dict:
    """Play `battles` battles (my_engine vs opp_engine) and store the measurement."""
    from .runner import BatchRunner
    from .showdown import commit

    opp_engine = opp_engine or my_engine
    c = Config(copy.deepcopy(cfg.raw), None)
    c.set("engines.my_seat", my_engine)
    c.set("engines.opp_seat", opp_engine)
    c.set("batch.workers", workers)
    # One shard per worker so every worker is busy for the whole measurement.
    per = max(1, battles // workers)
    metas = teamlib.load_dir(cfg.path_of("teams.meta_dir"), "meta")
    if not metas:
        raise RuntimeError("calibration needs at least one meta team (teams.meta_dir)")
    mine_p = cfg.path_of("teams.mine")
    mine = teamlib.load_team(mine_p, "mine") if mine_p.is_file() else metas[0]
    opps = (metas * workers)[:workers]
    # Distinct team files per worker so each gets its own matchup row.
    c.set("batch.battles_per_matchup", per)
    c.set("batch.shard_size", per)
    stamp = int(time.time())
    c.set("run_id_override", f"calibrate-{my_engine}-v-{opp_engine}-{stamp}")
    c.set("run_name", c.raw["run_id_override"])

    # Same opponent object reused across workers would share a matchup id;
    # wrap them with unique stems.
    from dataclasses import replace
    from pathlib import Path
    uniq = [replace(t, path=Path(f"{t.path.stem}__w{i}.txt")) for i, t in enumerate(opps)]

    log(f"calibrating {my_engine} vs {opp_engine}: {per * workers} battles, "
        f"{workers} worker(s), format {cfg['battle_format']}")
    r = BatchRunner(c, log=log, kind="calibration", skip_preflight=True,
                    mine=mine, metas=uniq)
    t0 = time.time()
    res = r.run()
    secs = time.time() - t0
    n = int(res.get("n") or 0)
    if n == 0:
        raise RuntimeError("calibration played no battles; see the log above")
    con = db.connect(cfg.path_of("storage.db"))
    rss_my = max((v for k, v in r.mem_peak.items() if k.endswith(":my")), default=None)
    rss_opp = max((v for k, v in r.mem_peak.items() if k.endswith(":opp")), default=None)
    row = {
        "my_engine": my_engine, "opp_engine": opp_engine,
        "battle_format": cfg["battle_format"], "workers": workers, "battles": n,
        "seconds": round(secs, 2),
        "sec_per_battle": round(secs * workers / n, 3),
        "battles_per_hour": round(n / secs * 3600, 1),
        "rss_my_mb": rss_my, "rss_opp_mb": rss_opp,
        "rss_total_mb": round(r.mem_total_peak, 1) if r.mem_total_peak else None,
        "host": f"{socket.gethostname()} {platform.system()} {platform.machine()}",
        "ps_commit": commit(cfg.path_of("server.ps_root")),
        "engine_detail": json.dumps({"my": engine_detail(cfg, my_engine),
                                     "opp": engine_detail(cfg, opp_engine)}),
        "measured_at": _now(),
    }
    con.execute(f"INSERT INTO calibration ({','.join(row)}) VALUES "
                f"({','.join('?' * len(row))})", tuple(row.values()))
    mem = ", ".join(f"{k} {v:.0f} MB" for k, v in sorted(r.mem_peak.items())) or "n/a"
    log(f"calibration: {n} battles in {secs:.1f}s with {workers} worker(s) = "
        f"{row['battles_per_hour']:,.0f} battles/h "
        f"({row['sec_per_battle']:.2f} s/battle/worker); peak seat RSS: {mem}; "
        f"PokéLab process tree peak {row['rss_total_mb'] or 0:.0f} MB")
    return row


def latest(con, my_engine: str, opp_engine: str, fmt: str | None = None) -> dict | None:
    q = ("SELECT * FROM calibration WHERE my_engine=? AND opp_engine=? "
         + ("AND battle_format=? " if fmt else "") + "ORDER BY id DESC LIMIT 1")
    args = (my_engine, opp_engine, fmt) if fmt else (my_engine, opp_engine)
    row = con.execute(q, args).fetchone()
    return dict(row) if row else None


def sec_per_battle(con, my_engine: str, opp_engine: str, fmt: str | None = None
                   ) -> tuple[float | None, str]:
    """Measured seconds per battle per worker, and where the number came from.

    Prefers the exact pairing; otherwise the slower of the two engines'
    self-play numbers (a battle is as slow as its slowest seat). Returns
    (None, "uncalibrated") rather than inventing a number.
    """
    for f in (fmt, None):
        row = latest(con, my_engine, opp_engine, f)
        if row:
            return row["sec_per_battle"], f"measured {row['measured_at'][:10]} ({my_engine} vs {opp_engine})"
    a = latest(con, my_engine, my_engine) or latest(con, my_engine, "scripted")
    b = latest(con, opp_engine, opp_engine) or latest(con, "scripted", opp_engine)
    if a and b:
        return max(a["sec_per_battle"], b["sec_per_battle"]), "approx. (slower seat's self-play)"
    return None, "uncalibrated - run `pokelab calibrate`"


def estimate_seconds(con, my_engine: str, opp_engine: str, battles: int, workers: int,
                     fmt: str | None = None) -> tuple[float | None, str]:
    spb, src = sec_per_battle(con, my_engine, opp_engine, fmt)
    if spb is None:
        return None, src
    return battles * spb / max(workers, 1), src

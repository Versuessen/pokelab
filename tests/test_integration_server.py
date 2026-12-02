"""Real battles on a running local server (skipped when none is up).

The §3.2 regression: scripted vs an external (subprocess) engine, in BOTH
directions, must complete instead of hanging.
"""
import copy

import pytest

from conftest import needs_server
from pokelab import db, teams as teamlib
from pokelab.config import Config
from pokelab.runner import BatchRunner


@needs_server
@pytest.mark.parametrize("my,opp", [("scripted", "subproc"), ("subproc", "scripted")])
def test_mixed_seats_complete(cfg, team_files, my, opp):
    cfg.set("engines.my_seat", my)
    cfg.set("engines.opp_seat", opp)
    cfg.set("batch.battles_per_matchup", 2)
    cfg.set("batch.shard_size", 2)
    cfg.set("batch.workers", 1)
    cfg.set("batch.timeout_per_battle_s", 120)
    cfg.set("run_id_override", f"it-{my}-{opp}")
    mine = teamlib.load_team(team_files[0], "mine")
    opp_team = teamlib.load_team(team_files[1], "meta/x")
    r = BatchRunner(cfg, log=lambda m: None, skip_preflight=True, mine=mine,
                    metas=[opp_team])
    res = r.run()
    assert res["status"] == "done" and res["n"] == 2
    con = db.connect(cfg.path_of("storage.db"))
    assert con.execute("SELECT COUNT(*) FROM mon_battle").fetchone()[0] == 24

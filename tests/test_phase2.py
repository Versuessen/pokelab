"""Phase 2: sequential statistics and resumable sessions."""
import json
import random
import time

import pytest

from conftest import FIX, needs_showdown
from pokelab import seqstats as ss
from pokelab.session import parse_budget, _rng_dump, _rng_load


# ---------------------------------------------------------------- SPRT
def _opps(n=30, seed=4):
    rng = random.Random(seed)
    w = [rng.random() for _ in range(n)]
    base = [min(0.95, max(0.05, rng.gauss(0.5, 0.18))) for _ in w]
    return w, base


@pytest.mark.parametrize("delta1", [0.05, 0.08])
def test_sprt_false_positive_rate_at_or_below_alpha(delta1):
    """Acceptance criterion: with no true difference (heterogeneous opponents,
    opponents drawn by weight), the acceptance rule fires <= alpha."""
    w, base = _opps()
    t = ss.SPRT(delta1=delta1, alpha=0.05, beta=0.2, max_pairs=1500)
    r = ss.simulate_sprt(t, base, base, w, sims=3000, seed=11)
    assert r["accept_rate"] <= 0.05, r


def test_sprt_has_power():
    w, base = _opps()
    t = ss.SPRT(delta1=0.08, alpha=0.05, beta=0.2, max_pairs=1500)
    better = [min(0.99, b + 0.08) for b in base]
    r = ss.simulate_sprt(t, better, base, w, sims=800, seed=12)
    assert r["accept_rate"] >= 0.75, r


def test_discordant_p_and_decisions():
    assert ss.discordant_p(0.5, 0.0) == pytest.approx(0.5)
    assert ss.discordant_p(0.5, 0.05) > 0.5
    t = ss.SPRT(delta1=0.05)
    assert t.decide(0, 0, 0) == "continue"
    assert t.decide(400, 200, 600) == "accept"
    assert t.decide(200, 400, 600) == "reject"
    assert ss.SPRT(max_pairs=10).decide(5, 5, 10) == "truncated"


def test_pair_counts():
    assert ss.pair_counts([1, 0, 1, 1], [0, 0, 1]) == (3, 1, 0)


# ---------------------------------------------------------------- objectives
def test_cvar_and_objectives():
    rates = {"a": 0.9, "b": 0.5, "c": 0.1}
    w = {"a": 0.45, "b": 0.45, "c": 0.10}
    assert ss.cvar(rates, w, 0.1) == pytest.approx(0.1)
    assert ss.cvar(rates, w, 0.2) == pytest.approx(0.3)      # half c, half b
    mean = 0.45 * 0.9 + 0.45 * 0.5 + 0.1 * 0.1
    assert ss.objective_value(rates, w, "mean") == pytest.approx(mean)
    assert ss.objective_value(rates, w, "worst") == pytest.approx(0.1)
    assert ss.objective_value(rates, w, "mean-cvar", lam=0.5) == pytest.approx(
        mean - 0.5 * (mean - 0.1))


def test_thompson_prefers_better_arm():
    rng = random.Random(1)
    w = {"x": 1.0, "y": 1.0}
    good = {"x": ss.Record(40, 50), "y": ss.Record(40, 50)}
    bad = {"x": ss.Record(10, 50), "y": ss.Record(10, 50)}
    pb = ss.prob_best({"good": good, "bad": bad}, w, rng, draws=300)
    assert pb["good"] > 0.99
    # a clearly dominated arm is (almost) never measured again
    picks = [ss.top_two_thompson({"good": good, "bad": bad}, w, rng) for _ in range(200)]
    assert picks.count("good") > 190
    # two equally uncertain arms share measurements (top-two: leader vs challenger)
    picks = [ss.top_two_thompson({"a": good, "b": dict(good)}, w, rng) for _ in range(400)]
    assert 0.35 < picks.count("a") / 400 < 0.65


def test_estimates():
    w = {"x": 0.5, "y": 0.5}
    a = {"x": ss.Record(8, 10), "y": ss.Record(6, 10)}
    b = {"x": ss.Record(5, 10), "y": ss.Record(5, 10)}
    m, lo, hi, n = ss.weighted_estimate(a, w)
    assert m == pytest.approx(0.7) and lo < 0.7 < hi and n == 20
    d, dlo, dhi = ss.paired_delta(a, b, w)
    assert d == pytest.approx(0.2) and dlo < 0.2 < dhi
    assert ss.battles_for_halfwidth(0.1, 100, 0.05) == 400


# ---------------------------------------------------------------- persistence bits
def test_parse_budget():
    assert parse_budget("2h") == 7200
    assert parse_budget("1h30m") == 5400
    assert parse_budget("45s") == 45
    assert parse_budget(None) is None


def test_rng_state_roundtrip():
    r = random.Random(5)
    r.random()
    s = _rng_dump(r)
    r2 = _rng_load(json.loads(json.dumps(s)))
    assert [r.random() for _ in range(5)] == [r2.random() for _ in range(5)]


# ---------------------------------------------------------------- sessions (fake engine)
@pytest.fixture
def fake_session_env(cfg, tmp_path, server_logs, team_files, monkeypatch):
    from test_runner_fake import FakeSeat, START_ORDER, CRASH_AFTER, NO_SERVER_LOGS
    from pokelab import engines, field as fieldmod, runner as runner_mod, usage as usage_mod
    from pokelab import teams as teamlib
    monkeypatch.setitem(engines.SEAT_CLASSES, "fake", FakeSeat)
    monkeypatch.setattr(runner_mod, "wait_online", lambda *a, **k: True)
    monkeypatch.setattr(runner_mod, "engine_available", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(engines, "engine_available", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(fieldmod, "ROOT", tmp_path)
    U = usage_mod._from_file("gen9ou", "2026-11", 1500, FIX / "usage_gen9ou_small.json")
    monkeypatch.setattr(usage_mod, "load", lambda *a, **k: U)
    NO_SERVER_LOGS["on"] = False
    START_ORDER.clear()
    CRASH_AFTER.clear()
    FakeSeat.battle_counter = 0
    cfg.set("server.logs_root", str(tmp_path / "ps" / "logs"))   # fake logs; real Showdown
    cfg.set("engines.my_seat", "fake")
    cfg.set("engines.opp_seat", "fake")
    cfg.set("batch.workers", 1)
    cfg.set("batch.timeout_per_battle_s", 5)
    cfg.set("batch.stall_timeout_s", 5)
    cfg.set("optimize.space_file", str(tmp_path / "nospace.yaml"))
    cfg.raw["_fixture_log"] = str(server_logs[0])
    # a 3-team field: 2 search, 1 hold-out
    teams = []
    for i, p in enumerate(team_files):
        exp = teamlib.normalize_export(p.read_text())
        teams.append(fieldmod.FieldTeam(i, p.stem, "pkmn", "balance", [], exp,
                                        weight=0.5 if i < 2 else 1.0, holdout=i == 2))
    f = fieldmod.Field("fake-field", "gen9ou", teams, {"balance": 1.0}, "test",
                       {"usage": {"key": "gen9ou-1500@2026-11"}})
    fieldmod.save(cfg, f)
    cfg.set("teams.field", "fake-field")
    cfg.set("optimize.session", {"init_battles_per_opp": 1, "job_size": 2,
                                 "screen_battles_per_slot": 8, "screen_min_per_cand": 2,
                                 "max_neighbours": 2, "sweeps": 1,
                                 "sprt": {"delta0": 0, "delta1": 0.3, "alpha": 0.05,
                                          "beta": 0.2, "max_pairs": 6}})
    mine = teamlib.load_team(team_files[0]).export
    return cfg, mine


def _decisions(cfg, sid):
    from pokelab import db
    con = db.connect(cfg.path_of("storage.db"))
    out = []
    for r in con.execute("SELECT kind, payload_json FROM session_events WHERE session_id=? "
                         "AND kind NOT IN ('created','stopped') ORDER BY id", (sid,)):
        p = json.loads(r["payload_json"])
        out.append((r["kind"], p.get("slot"), p.get("change") or p.get("species"),
                    p.get("pairs")))
    plan = [(j["purpose"], j["candidate_key"], j["matchup_id"], j["target"])
            for j in con.execute("SELECT * FROM session_jobs WHERE session_id=? "
                                 "ORDER BY created_at, rowid", (sid,))]
    return out, plan


@needs_showdown
def test_split_session_equals_single_session(fake_session_env):
    """Two half-budget sessions make exactly the same decisions as one full one
    (same seed, deterministic fake outcomes)."""
    from pokelab.session import Session
    cfg, mine = fake_session_env
    one = Session.create(cfg, "optimize", budget_battles=40, team_export=mine,
                         log=lambda m: None)
    one.run()
    two = Session.create(cfg, "optimize", budget_battles=20, team_export=mine,
                         log=lambda m: None)
    two.run()
    assert two.row["status"] == "paused"
    two = Session.open(cfg, two.id, log=lambda m: None)
    two.run(extra_battles=20)
    d1, p1 = _decisions(cfg, one.id)
    d2, p2 = _decisions(cfg, two.id)
    assert d1 == d2
    n = min(len(p1), len(p2))
    assert p1[:n] == p2[:n] and n > 5


@needs_showdown
def test_orphan_recovery_after_kill(fake_session_env):
    """Battles finished by a job whose process died are recovered from the
    server logs on resume; nothing is replayed beyond the remainder."""
    from pokelab import db
    from pokelab.session import Session
    cfg, mine = fake_session_env
    s = Session.create(cfg, "optimize", budget_battles=6, team_export=mine,
                       log=lambda m: None)
    s.run()
    con = db.connect(cfg.path_of("storage.db"))
    # Simulate a kill: forget the recorded battles of one job and mark it running.
    j = con.execute("SELECT job_id FROM session_jobs WHERE session_id=? AND status='done' "
                    "LIMIT 1", (s.id,)).fetchone()["job_id"]
    lost = con.execute("SELECT COUNT(*) FROM battles WHERE job_id=?", (j,)).fetchone()[0]
    con.execute("DELETE FROM mon_battle WHERE battle_id IN (SELECT battle_id FROM battles "
                "WHERE job_id=?)", (j,))
    con.execute("DELETE FROM battles WHERE job_id=?", (j,))
    con.execute("UPDATE session_jobs SET status='running' WHERE job_id=?", (j,))
    s2 = Session.open(cfg, s.id, log=lambda m: None)
    got = s2.recover_orphans()
    assert got == lost > 0
    assert con.execute("SELECT COUNT(*) FROM battles WHERE job_id=?", (j,)).fetchone()[0] == lost
    assert con.execute("SELECT status FROM session_jobs WHERE job_id=?", (j,)).fetchone()[0] \
        == "pending"

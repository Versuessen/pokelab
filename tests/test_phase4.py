"""Phase 4: policies, opponent pools, humanlike vs ceiling evaluation."""
import random

import pytest
import yaml

from conftest import ROOT, needs_showdown
from test_phase2 import fake_session_env  # noqa: F401  (shared fixture)
from pokelab import engines
from pokelab.engines import EngineError, parse_policy


# ---------------------------------------------------------------- policy strings
def test_policy_round_trip_and_params():
    p = parse_policy("metamon:Kakuna@temperature=0.8,checkpoint=30")
    assert (p.engine, p.agent) == ("metamon", "Kakuna")
    assert p.get("temperature") == 0.8 and p.get("checkpoint") == 30
    assert str(p) == "metamon:Kakuna@checkpoint=30,temperature=0.8"   # canonical order
    assert parse_policy(str(p)) == p
    assert str(parse_policy("scripted")) == "scripted"
    assert parse_policy("foulplay@search_time_ms=500").get("search_time_ms") == 500


@pytest.mark.parametrize("bad", ["", "nosuchengine", "metamon:Abra@temperature"])
def test_policy_rejects_garbage(bad):
    with pytest.raises(EngineError):
        parse_policy(bad)


def test_seat_opt_prefers_policy_over_config(cfg):
    spec = engines.SeatSpec("a", "", "gen9ou", 1, "challenger", "b",
                            parse_policy("metamon:Abra@temperature=1.3"))
    seat = engines.MetamonSeat(cfg, spec, ROOT / "data" / "worker_logs")
    assert seat.opt("temperature") == 1.3
    argv = seat.argv()
    assert argv[argv.index("--agent") + 1] == "Abra"
    assert argv[argv.index("--temperature") + 1] == "1.3"


# ---------------------------------------------------------------- pools
def test_shipped_pools_load_and_normalise():
    from pokelab import pools
    names = pools.available()
    assert {"ladder-1500", "ladder-1800", "stress-test"} <= set(names)
    for n in names:
        p = pools.load(n)
        assert abs(sum(m.weight for m in p.members) - 1) < 1e-9
        assert p.ident.startswith(f"{n}@v{p.version}#")
        assert pools.load(n).ident == p.ident            # stable hash


def test_pool_draws_follow_weights():
    from pokelab import pools
    p = pools.load("ladder-1500")
    rng = random.Random(1)
    n = 20000
    counts = {}
    for _ in range(n):
        m = p.draw(rng)
        counts[m.name] = counts.get(m.name, 0) + 1
    for m in p.members:
        assert abs(counts[m.name] / n - m.weight) < 0.015


@pytest.mark.parametrize("policy", ["metamon:KakunaEnsemble", "metamon:Abra@temperature=0.05",
                                    "metamon:Abra@team_preview_argmax=true"])
def test_humanlike_members_must_sample(policy):
    from pokelab import pools
    with pytest.raises(pools.PoolError):
        pools.from_dict({"name": "x", "members": [{"policy": policy, "weight": 1}]})


def test_non_humanlike_member_may_be_deterministic():
    from pokelab import pools
    p = pools.from_dict({"name": "x", "members": [
        {"policy": "metamon:KakunaEnsemble", "weight": 1, "humanlike": False}]})
    assert p.members[0].humanlike is False


def test_capability_lookup_falls_back_to_engine():
    import sqlite3
    from pokelab.capabilities import lookup
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE capabilities (engine, battle_format, mechanic, status)")
    con.execute("INSERT INTO capabilities VALUES ('metamon','gen9ou','tera','supported')")
    con.execute("INSERT INTO capabilities VALUES ('metamon','gen9ou','mega','unsupported')")
    con.execute("INSERT INTO capabilities VALUES ('metamon:Abra','gen9ou','mega','supported')")
    caps = lookup(con, "metamon:Abra", "gen9ou")
    assert caps["tera"]["status"] == "supported"          # inherited from the engine
    assert caps["mega"]["status"] == "supported"          # exact policy wins


def test_memory_cap_limits_parallel_metamon_seats(fake_session_env, monkeypatch):
    from pokelab import session as sm
    cfg, _ = fake_session_env
    s = sm.Session.create(cfg, "optimize", log=lambda m: None,
                          team_export=(ROOT / "tests/fixtures/teams/mine.txt").read_text()
                          if (ROOT / "tests/fixtures/teams/mine.txt").exists() else None)
    monkeypatch.setattr(sm, "_mem_available_mb", lambda: 4500)
    two_mm = [{"my_engine": "metamon:Abra", "opp_engine": "metamon:Kakuna"}] * 4
    one_mm = [{"my_engine": "metamon:Abra", "opp_engine": "scripted"}] * 4
    none = [{"my_engine": "scripted", "opp_engine": "scripted"}] * 4
    assert s._mem_workers(two_mm, 2) == 1      # (4500-700)/(2*1900) = 1
    assert s._mem_workers(one_mm, 2) == 2      # (4500-700)/1900 = 2
    assert s._mem_workers(none, 2) == 2
    monkeypatch.setattr(sm, "_mem_available_mb", lambda: 9000)
    assert s._mem_workers(two_mm, 2) == 2


# ---------------------------------------------------------------- humanize (fake engine)
def _fake_pool(tmp_path):
    p = tmp_path / "fakepool.yaml"
    p.write_text(yaml.safe_dump({"name": "fakepool", "version": 3, "members": [
        {"name": "soft", "policy": "fake@wr=0.5", "weight": 3},
        {"name": "hard", "policy": "fake:hard@wr=0.5", "weight": 1}]}))
    return str(p)


@needs_showdown
def test_humanize_pairs_arms_and_reports_gap(fake_session_env, tmp_path):
    from pokelab import humanize as hz
    from pokelab.session import Session, status_text
    cfg, _ = fake_session_env
    cfg.set("optimize.session", {"job_size": 2})
    teams = [("teamA", (ROOT / "tests" / "fixtures" / "teams" / f).read_text())
             for f in sorted(p.name for p in (ROOT / "tests/fixtures/teams").glob("*.txt"))[:2]]
    s = hz.start_humanize(cfg, teams, pool=_fake_pool(tmp_path),
                          humanlike="fake@wr=0.3", ceiling="fake@wr=0.85",
                          budget_battles=160, log=lambda m: None)
    s.run()
    s = Session.open(cfg, s.id, log=lambda m: None)
    # every pair group has one human and one ceiling job with the same opponent + policy
    rows = s.con.execute("SELECT pair_group g, purpose, matchup_id m, opp_engine o, my_engine me "
                         "FROM session_jobs WHERE session_id=?", (s.id,)).fetchall()
    groups = {}
    for r in rows:
        groups.setdefault(r["g"], []).append(r)
    assert groups and all(len(v) == 2 for v in groups.values())
    for v in groups.values():
        assert {x["purpose"] for x in v} == {"human", "ceiling"}
        assert len({(x["m"], x["o"]) for x in v}) == 1
        assert {x["me"] for x in v} == {"fake@wr=0.3", "fake@wr=0.85"}
    # opponents come from the hold-out split only
    holdout = set(s.opponents(True)[1])
    assert {r["m"] for r in rows} <= holdout
    for t in s.state["teams"]:
        r = hz.team_result(s, t["key"])
        assert r["human"]["n"] == r["ceiling"]["n"] > 0
        assert r["gap"]["mean"] > 0.3 and r["gap"]["lo"] > 0.05
        assert r["verdict"] == "needs precise play"
        assert set(r["human_by_policy"]) <= {"fake@wr=0.5", "fake:hard@wr=0.5"}
    txt = status_text(cfg, s.id)
    assert "fakepool@v3#" in txt and "humanlike" in txt and "ceiling" in txt
    assert "75.0%" in txt and "25.0%" in txt          # pool weights always shown
    # battles record the exact policies that played
    pols = {r[0] for r in s.con.execute(
        "SELECT DISTINCT b.my_engine FROM battles b JOIN session_jobs j ON j.job_id=b.job_id "
        "WHERE j.session_id=?", (s.id,))}
    assert pols == {"fake@wr=0.3", "fake@wr=0.85"}


@needs_showdown
def test_humanize_forgiving_when_arms_equal(fake_session_env, tmp_path):
    from pokelab import humanize as hz
    cfg, _ = fake_session_env
    cfg.set("optimize.session", {"job_size": 2, "battles_per_draw": 4})
    team = (ROOT / "tests" / "fixtures" / "teams").glob("*.txt").__next__().read_text()
    s = hz.start_humanize(cfg, [("t", team)], pool=_fake_pool(tmp_path),
                          humanlike="fake@wr=0.6", ceiling="fake@wr=0.6",
                          budget_battles=320, log=lambda m: None)
    s.run()
    r = hz.team_result(s, s.state["teams"][0]["key"])
    assert abs(r["gap"]["mean"]) < 0.17          # ~3 SD of the gap for 40 draws of 4 battles
    assert r["gap"]["lo"] < 0 < r["gap"]["hi"] or abs(r["gap"]["mean"]) < 0.05
    assert r["verdict"] in ("forgiving", "unclear (CI too wide)")


def test_paired_gap_and_wilson_basics():
    from pokelab.humanize import paired_gap, wilson
    p, lo, hi = wilson(50, 100)
    assert lo < 0.5 < hi and abs(p - 0.5) < 1e-12
    # identical differences: SD 0, but the interval must not collapse to a point
    m, lo, hi, n = paired_gap([(0.5, 1.0)] * 5 + [(0.0, 0.5)] * 5)
    assert m == pytest.approx(0.5) and n == 10
    assert lo < 0.5 < hi and hi - lo > 0.4
    # many draws: the interval narrows toward the mean and t -> z
    rng = random.Random(4)
    pairs = [(rng.random() < 0.4, rng.random() < 0.7) for _ in range(400)]
    m, lo, hi, _ = paired_gap([(float(h), float(c)) for h, c in pairs])
    assert lo < 0.3 < hi and hi - lo < 0.2


def test_symbolic_seats_resolve_and_persist(fake_session_env, tmp_path):
    from pokelab import session as sm
    cfg, _ = fake_session_env
    cfg.set("evaluation", {"pool": _fake_pool(tmp_path), "humanlike": "fake@wr=0.4",
                           "ceiling": "fake@wr=0.9"})
    s = sm.Session.create(cfg, "build", log=lambda m: None, state={"phase": "init"})
    assert s.resolve_policy("@humanlike") == "fake@wr=0.4"
    assert s.resolve_policy("@ceiling") == "fake@wr=0.9"
    assert s.resolve_policy("scripted") == "scripted"
    assert s.resolve_policy(None) is None
    drawn = {s.resolve_policy("@pool") for _ in range(60)}
    assert drawn == {"fake@wr=0.5", "fake:hard@wr=0.5"}
    assert "fakepool" in s.state["pools_used"]
    with pytest.raises(sm.SessionError):
        s.resolve_policy("@nonsense")


def test_humanize_refuses_unavailable_engines(fake_session_env, tmp_path, monkeypatch):
    from pokelab import engines, humanize as hz
    cfg, _ = fake_session_env
    monkeypatch.setattr(engines, "engine_available",
                        lambda pol, cfg: (not str(pol).startswith("fake:hard"), "not installed"))
    team = (ROOT / "tests" / "fixtures" / "teams" / "mine.txt").read_text()
    with pytest.raises(RuntimeError, match="fake:hard@wr=0.5: not installed"):
        hz.start_humanize(cfg, [("t", team)], pool=_fake_pool(tmp_path),
                          humanlike="fake@wr=0.3", ceiling="fake@wr=0.8", log=lambda m: None)

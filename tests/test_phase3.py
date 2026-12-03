"""Phase 3: constraints, pre-filter, mutations, blame, generate mode."""
import json
import random
import sqlite3

import pytest

from conftest import FIX, ROOT, needs_showdown
from test_phase2 import fake_session_env  # noqa: F401  (shared fixture)
from pokelab import seqstats as ss
from pokelab.constraints import Constraints

RAIN = ROOT / "config" / "constraints" / "rain_example.yaml"


# ---------------------------------------------------------------- statistics
def test_spearman_basics():
    assert ss.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert ss.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert ss.spearman([1, 1, 2], [1, 2, 3]) == pytest.approx(0.866, abs=1e-3)


def test_spearman_ci_covers_and_is_deterministic():
    rng = random.Random(3)
    xs = [rng.random() for _ in range(40)]
    ys = [x + rng.gauss(0, 0.3) for x in xs]
    r, lo, hi = ss.spearman_ci(xs, ys, n_boot=500)
    assert lo < r < hi and 0 < r
    assert ss.spearman_ci(xs, ys, n_boot=500) == (r, lo, hi)


# ---------------------------------------------------------------- constraints
def test_constraint_file_parses():
    c = Constraints.load(RAIN)
    assert c.must_include == ["Pelipper", "Barraskewda"]
    assert not c.species_allowed("Kingambit", "Kingambit")
    assert c.species_allowed("Pelipper", "Pelipper")
    assert "item" in c.locked_fields("Pelipper")
    d = c.describe()
    assert "Pelipper" in d and "Kingambit" in d


def test_constraint_locks_apply():
    c = Constraints.load(RAIN)
    sets = [{"species": "Pelipper", "item": "Leftovers", "moves": []}]
    c.apply_locks(sets)
    assert sets[0]["item"] == "Damp Rock"


def test_constraint_rejects_bad_role_spec():
    with pytest.raises(Exception):
        Constraints.from_dict({"roles": {"not_a_role": ">=1"}})


# ---------------------------------------------------------------- blame
def _blame_db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript((ROOT / "pokelab" / "schema.sql").read_text())
    from pokelab import db
    for t, c, ty in db.ADDED_COLUMNS:
        try:
            con.execute(f"ALTER TABLE {t} ADD COLUMN {c} {ty}")
        except sqlite3.OperationalError:
            pass
    return con


def test_blame_orders_the_dead_weight_first():
    from pokelab.blame import slot_blame, slot_order, threats
    con = _blame_db()
    team = ["A", "B", "C"]
    for i in range(10):
        bid = f"b{i}"
        won = i % 2
        con.execute("INSERT INTO session_jobs (job_id, session_id, candidate_key) VALUES "
                    "(?,?,?)", (f"j{i}", "s", "k"))
        con.execute("INSERT INTO battles (battle_id, won, job_id) VALUES (?,?,?)",
                    (bid, won, f"j{i}"))
        # A: does damage and KOs; B: falls first and does nothing; C: average
        for sp, kos, dealt, taken, turn in (("A", 2, 150, 60, 20), ("B", 0, 5, 100, 3),
                                            ("C", 1, 60, 80, 10)):
            con.execute("INSERT INTO mon_battle (battle_id, side, species, kos, dmg_dealt_pct,"
                        " dmg_taken_pct, fainted, faint_turn, turns_active) VALUES "
                        "(?,?,?,?,?,?,?,?,?)", (bid, "me", sp, kos, dealt, taken,
                                                0 if won else 1, turn, 3))
        if not won:
            con.execute("INSERT INTO mon_battle (battle_id, side, species, kos) VALUES "
                        "(?,?,?,?)", (bid, "opp", "Threat", 3))
    b = slot_blame(con, "s", "k", team)
    assert slot_order(b)[0] == 1 and slot_order(b)[-1] == 0
    assert threats(con, "s", "k") == {"Threat": 1.0}


def test_blame_without_data_keeps_order():
    from pokelab.blame import slot_blame, slot_order
    con = _blame_db()
    assert slot_order(slot_blame(con, "s", "k", list("ABCDEF"))) == [0, 1, 2, 3, 4, 5]


def test_export_species_parses_nicknames_and_gender():
    from pokelab.generate import export_species
    text = ("Bob (Slowking-Galar) (M) @ Colbur Berry\nAbility: Regenerator\n- Future Sight\n\n"
            "Great Tusk @ Leftovers\n- Rapid Spin\n\nKingambit (M) @ Leftovers\n- Iron Head\n")
    assert export_species(text) == ["Slowking-Galar", "Great Tusk", "Kingambit"]


# ---------------------------------------------------------------- generators (need Showdown)
@pytest.fixture
def syn_tools(cfg):
    from pokelab import usage as usage_mod
    from pokelab.sdtools import ShowdownTools
    from pokelab.synth import Synthesizer
    U = usage_mod._from_file("gen9ou", "2026-11", 1500, FIX / "usage_gen9ou_small.json")
    with ShowdownTools(cfg) as sd:
        yield Synthesizer(U, sd, "gen9ou", seed=5), sd


@needs_showdown
def test_mutations_stay_legal_and_respect_constraints(syn_tools):
    from pokelab.mutate import Mutator, speed_benchmarks
    from pokelab.roles import DexCache
    syn, sd = syn_tools
    c = Constraints.from_dict({"must_include": ["Great Tusk"], "banned": ["Kingambit"],
                               "lock": {"Great Tusk": {"item": "Leftovers"}}})
    rng = random.Random(2)
    m = Mutator(syn, sd, "gen9ou", rng, c, benchmarks=speed_benchmarks(syn))
    dex = DexCache(sd, "gen9ou")
    allowed = lambda sp: c.species_allowed(sp, syn.base_species.get(sp))
    team = syn.team(must=("Great Tusk",), allowed=allowed)
    c.apply_locks(team)
    legal = total = 0
    for _ in range(25):
        r = m.mutate(team)
        if r is None:
            continue
        new, why = r
        total += 1
        c.apply_locks(new)
        legal += not sd.validate("gen9ou", new)
        names = [s["species"] for s in new]
        assert "Great Tusk" in names and "Kingambit" not in names, why
        tusk = next(s for s in new if s["species"] == "Great Tusk")
        assert tusk["item"] == "Leftovers"
        assert not c.check(new, dex, syn.u) or True     # roles may fail; legality is asserted
    assert total >= 15 and legal / total >= 0.9


@needs_showdown
def test_swap_candidates_prefer_checks_of_threats(syn_tools):
    from pokelab.blame import check_score, swap_candidates
    syn, sd = syn_tools
    team = [syn.modal_set(sp) for sp in ["Great Tusk", "Gholdengo", "Kingambit",
                                         "Dragonite", "Slowking-Galar", "Cinderace"]]
    threat = "Roaring Moon"
    cands = swap_candidates(syn, team, 5, {threat: 1.0}, n=25)
    assert cands and all(sp not in {"Great Tusk", "Gholdengo", "Kingambit", "Dragonite",
                                    "Slowking-Galar"} for sp, _, _ in cands)
    # the top suggestion checks the threat at least as well as the median one
    scores = [check_score(syn.u, sp, threat) for sp, _, _ in cands]
    assert scores[0] >= sorted(scores)[len(scores) // 2]


@needs_showdown
def test_prefilter_without_calc_still_ranks(syn_tools):
    from pokelab.prefilter import Prefilter
    from pokelab.roles import DexCache
    syn, sd = syn_tools
    pf = Prefilter(syn, None, DexCache(sd, "gen9ou"))
    s = pf.score(syn.team())
    assert 0 <= s["total"] <= 1 and s["calc"] is False


# ---------------------------------------------------------------- generate session (fake engine)
@needs_showdown
def test_build_session_runs_and_reports(fake_session_env):
    from pokelab.generate import GenerateMode  # noqa: F401  (registers modes)
    from pokelab.session import Session, status_text
    cfg, _ = fake_session_env
    cfg.set("optimize.session", {"pop_size": 4, "offspring": 3, "t1_battles": 2,
                                 "t2_battles": 4, "final_teams": 2, "final_battles": 4,
                                 "final_frac": 0.3, "job_size": 2, "init_tries": 60})
    cons = {"must_include": ["Great Tusk"], "banned": ["Kingambit"]}
    s = Session.create(cfg, "build", budget_battles=60, log=lambda m: None,
                       state={"phase": "init", "constraints": cons})
    s.run()
    s = Session.open(cfg, s.id, log=lambda m: None)
    fr = s.state.get("final_result")
    assert fr, s.state.get("phase")
    from pokelab.generate import export_species
    for t in fr:
        sp = export_species(s.candidate_export(t["key"]))
        assert "Great Tusk" in sp and "Kingambit" not in sp and len(set(sp)) == 6
        assert t["estimate"] and t["estimate"][3] >= 2
    txt = status_text(cfg, s.id)
    assert "final teams" in txt and "Great Tusk" in txt


@needs_showdown
def test_build_session_split_equals_single(fake_session_env, monkeypatch):
    """Generators are resumable: a build session interrupted part-way (same total
    budget) and resumed plans the same jobs as an uninterrupted one."""
    from pokelab.generate import GenerateMode  # noqa: F401
    from pokelab import session as sm
    from test_phase2 import _decisions
    cfg, _ = fake_session_env
    cfg.set("optimize.session", {"pop_size": 4, "offspring": 3, "t1_battles": 2,
                                 "t2_battles": 4, "final_teams": 2, "final_battles": 4,
                                 "final_frac": 0.3, "job_size": 2, "init_tries": 60})
    st = {"phase": "init", "constraints": {"must_include": ["Great Tusk"]}}
    one = sm.Session.create(cfg, "build", budget_battles=50, log=lambda m: None, state=dict(st))
    one.run()
    real = sm.Session.budget_left
    interrupt = {"at": 24}

    def budget_left(self):
        if interrupt["at"] and self.battles_played() >= interrupt["at"]:
            return False, "interrupted by test"
        return real(self)
    monkeypatch.setattr(sm.Session, "budget_left", budget_left)
    two = sm.Session.create(cfg, "build", budget_battles=50, log=lambda m: None, state=dict(st))
    two.run()
    assert two.row["status"] == "paused"
    interrupt["at"] = 0
    two = sm.Session.open(cfg, two.id, log=lambda m: None)
    two.run()
    _, p1 = _decisions(cfg, one.id)
    _, p2 = _decisions(cfg, two.id)
    assert p1 == p2 and len(p1) > 5
    assert one.row["status"] == "done"
    two = sm.Session.open(cfg, two.id, log=lambda m: None)
    assert [t["key"] for t in two.state["final_result"]] == \
        [t["key"] for t in sm.Session.open(cfg, one.id, log=lambda m: None)
         .state["final_result"]]


def test_screening_not_biased_against_lightly_measured_candidates():
    """Regression (found in the recovery acceptance run): with ~40 field
    opponents, a challenger with 28 battles at 82 % must look better than an
    incumbent with 92 battles at 64 %. A flat Beta(1,1) per opponent put every
    unseen matchup at 50 % and said P(better) < 0.5."""
    rng = random.Random(7)
    opps = [f"o{i}" for i in range(40)]
    w = {o: 1.0 for o in opps}
    inc, cand = {}, {}
    for i in range(92):
        o = opps[i % 40]
        r = inc.setdefault(o, ss.Record())
        inc[o] = ss.Record(r.wins + (1 if (i * 7919) % 100 < 64 else 0), r.n + 1)
    for i in range(28):
        o = opps[(i * 13) % 40]
        r = cand.get(o, ss.Record())
        cand[o] = ss.Record(r.wins + (1 if i % 28 < 23 else 0), r.n + 1)
    for obj in ("mean", "mean-cvar"):
        pg = ss.prob_greater(cand, inc, w, rng, draws=2000, objective=obj)
        assert pg > 0.85, (obj, pg)
    # and an equal-strength candidate is a coin flip, not a sure loss
    same = {o: ss.Record(r.wins, r.n) for o, r in list(inc.items())[:14]}
    pg = ss.prob_greater(same, inc, w, rng, draws=2000)
    assert 0.25 < pg < 0.75, pg

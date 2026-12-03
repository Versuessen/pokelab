"""Phase 5: strategy engine (features, rule mining with FDR, plan --vs, review)."""
import json
import random
import subprocess
import sys
import time
from fractions import Fraction
from math import comb

import pytest

from conftest import FIX, ROOT
from pokelab.strategy import features as F
from pokelab.strategy import rules as R
from pokelab.strategy import vs as V


# ---------------------------------------------------------------- statistics
def _exact_fisher(a, b, c, d):
    r1, r2, c1 = a + b, c + d, a + c
    P = lambda x: Fraction(comb(r1, x) * comb(r2, c1 - x), comb(r1 + r2, c1))
    po = P(a)
    return float(sum(P(x) for x in range(max(0, c1 - r2), min(c1, r1) + 1) if P(x) <= po))


@pytest.mark.parametrize("t", [(3, 1, 1, 3), (10, 2, 3, 15), (0, 20, 5, 15), (50, 50, 40, 60),
                               (120, 30, 95, 55)])
def test_fisher_matches_exact_arithmetic(t):
    assert R.fisher_two_sided(*t) == pytest.approx(_exact_fisher(*t), rel=1e-9)


def test_newcombe_textbook_example():
    # Newcombe (1998) example: 56/70 vs 48/80 -> 0.2000 [0.0524, 0.3339]
    d, lo, hi = R.newcombe(56, 70, 48, 80)
    assert (round(d, 4), round(lo, 4), round(hi, 4)) == (0.2, 0.0524, 0.3339)


def test_benjamini_hochberg_known_values():
    ps = [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216]
    q, keep = R.benjamini_hochberg(ps, 0.05)
    assert keep == [True, True] + [False] * 8
    assert q[0] == pytest.approx(0.01) and q[1] == pytest.approx(0.04)
    assert all(a <= b + 1e-12 for a, b in zip(q, q[1:]))


def test_mantel_haenszel_unbiased_covering_and_calibrated():
    """Confounded strata: arm A sits where wins are likely anyway."""
    rng = random.Random(3)
    cover = fp = 0
    est = []
    for _ in range(300):
        s1, s0 = [], []
        for base, na, nb in ((0.2, 30, 120), (0.5, 80, 80), (0.8, 150, 40)):
            s1.append((sum(rng.random() < base + .1 for _ in range(na)), na,
                       sum(rng.random() < base for _ in range(nb)), nb))
            s0.append((sum(rng.random() < base for _ in range(na)), na,
                       sum(rng.random() < base for _ in range(nb)), nb))
        rd, lo, hi, _ = R.mantel_haenszel(s1)
        est.append(rd)
        cover += lo <= 0.1 <= hi
        fp += R.mantel_haenszel(s0)[3] < 0.05
    assert abs(sum(est) / len(est) - 0.1) < 0.01
    assert cover / 300 > 0.92
    assert fp / 300 < 0.08


# ---------------------------------------------------------------- features
def test_extract_from_fixture_log():
    from pokelab.battlelog import read
    sb = read(FIX / "serverlogs" / "gen9ou-1.log.json")
    f = F.extract(sb.log, "p1", [x["species"] for x in sb.p1_team],
                  [x["species"] for x in sb.p2_team], sb.side_of(sb.winner))
    assert f["won"] == 1 and f["turns"] == sb.turns
    assert f["my_lead"] in f["my_team"] and f["opp_lead"] in f["opp_team"]
    assert "Slowking-Galar" in f["my_faint"]           # nickname 'Slowking' -> team species
    t = f["my_faint"]["Slowking-Galar"]
    assert F.alive_at(f, "Slowking-Galar", t) is True   # alive at the start of its faint turn
    assert F.alive_at(f, "Slowking-Galar", t + 1) is False
    assert F.alive_at(f, "Slowking-Galar", f["turns"] + 1) is None


def test_extract_tera_and_forme_mapping():
    log = ["|poke|p1|Ogerpon-Wellspring, F|", "|poke|p2|Gholdengo|", "|start",
           "|switch|p1a: Ogerpon|Ogerpon-Wellspring, F|100/100",
           "|switch|p2a: Gholdengo|Gholdengo|100/100", "|turn|1", "|turn|2",
           "|-terastallize|p1a: Ogerpon|Water", "|detailschange|p1a: Ogerpon|"
           "Ogerpon-Wellspring-Tera, F", "|faint|p2a: Gholdengo", "|win|me"]
    f = F.extract(log, "p1", ["Ogerpon-Wellspring"], ["Gholdengo"], "p1")
    assert f["my_tera"] == {"species": "Ogerpon-Wellspring", "turn": 2, "type": "Water"}
    assert f["opp_faint"] == {"Gholdengo": 2} and f["won"] == 1


# ---------------------------------------------------------------- mining
def _synth_feats(n, rng, tera_effect=0.0, alive_effect=0.0):
    team = ["A", "B", "C", "D", "E", "F"]
    out = []
    for _ in range(n):
        tera_early = rng.random() < 0.5
        lead = rng.choice(team)
        p = 0.6 - (tera_effect if tera_early else 0)
        won = int(rng.random() < p)
        faint = {}
        for sp in team:
            if rng.random() < (0.3 if won else 0.6):
                faint[sp] = rng.randint(2, 25)
        if alive_effect and "A" in faint and faint["A"] < 10 and won and \
                rng.random() < alive_effect:
            won = 0
        out.append({"my_team": team, "opp_team": ["X", "Y"], "my_lead": lead,
                    "opp_lead": "X", "my_faint": faint,
                    "opp_faint": {f"o{i}": rng.randint(2, 25) for i in range(rng.randint(0, 6))},
                    "my_tera": ({"species": rng.choice(team), "turn": 3, "type": "Fire"}
                                if tera_early else None),
                    "opp_tera": None, "turns": 30, "won": won, "opp_archetype": "balance"})
    return out, team


def test_mining_finds_a_planted_effect():
    feats, team = _synth_feats(3000, random.Random(1), tera_effect=0.12)
    rules = R.mine(feats, team, [], q=0.10)
    hit = [r for r in rules if r.survives and r.text == "Tera by turn 5" and r.scope == "all battles"]
    assert hit and hit[0].diff < -0.08 and hit[0].lo < hit[0].diff < hit[0].hi


def test_mining_controls_false_discoveries_on_null_data():
    """Synthetic battles with NO real effect of any rule: species are exchangeable,
    Tera and leads are independent of the outcome. Every family is null, so at
    q = 0.10 at most ~10 % of datasets may yield any discovery. (Regression: with
    material-DIFFERENCE strata, every dataset produced ~35 'alive' discoveries.)"""
    any_disc = total = 0
    for seed in range(10):
        feats, team = _synth_feats(1500, random.Random(100 + seed))
        rules = R.mine(feats, team, [], q=0.10)
        s = sum(r.survives for r in rules)
        total += s
        any_disc += s > 0
    assert any_disc <= 2 and total <= 4


def test_every_rule_carries_n_ci_and_q():
    feats, team = _synth_feats(2000, random.Random(5), tera_effect=0.1)
    for r in R.mine(feats, team, [], q=0.10):
        assert r.n_a >= R.MIN_ARM and r.n_b >= R.MIN_ARM
        assert r.lo <= r.diff <= r.hi and 0 <= r.q <= 1
        s = r.sentence()
        assert f"n={r.n_a}" in s and f"n={r.n_b}" in s and "[" in s and "q=" in s


# ---------------------------------------------------------------- plan --vs
def _fake_plan():
    rng = random.Random(2)
    team = ["Kingambit", "Great Tusk", "Zapdos", "Kyurem", "Cinderace", "Slowking-Galar"]
    pool = ["Gholdengo", "Dragapult", "Iron Valiant", "Zamazenta", "Great Tusk", "Corviknight",
            "Darkrai", "Ogerpon-Wellspring"]
    battles = [[rng.sample(pool, 6), rng.choice(team), int(rng.random() < 0.6), "balance"]
               for _ in range(600)]
    ans = {"answers": [{"species": "Kingambit", "score": 5, "why": "survives a hit and OHKOs",
                        "mine": {"move": "Sucker Punch", "min": 104, "max": 123, "desc": ""},
                        "theirs": None, "my_speed": 165, "ko": 3, "kod": 1}], "speed": 421,
           "threat": "Dragapult", "set": {}}
    return {"team_key": "fake", "team": team, "built_at": "now", "format": "gen9ou",
            "data": {"label": "test", "battles": 600}, "battles": battles,
            "digest": {sp: {"usage": .1, "items": [["Choice Scarf", .3], ["Leftovers", .2]],
                            "abilities": [], "tera_types": [], "moves": [["U-turn", .7]]}
                       for sp in pool},
            "answers_cache": {"Dragapult": ans},
            "rules": {"survivors": [{"family": "tera", "scope": "vs teams with Dragapult",
                                     "text": "Tera on Kyurem", "text_b": "Tera on another mon",
                                     "n_a": 60, "w_a": 30, "n_b": 170, "w_b": 130, "wr_a": .5,
                                     "wr_b": .76, "diff": -.26, "lo": -.4, "hi": -.1,
                                     "q": .03, "subjects": ["Kyurem", "Dragapult"],
                                     "adjusted": ""}]}}


def test_parse_six_handles_paste_nicknames_typos_and_formes():
    known = ["Great Tusk", "Gholdengo", "Zamazenta", "Ogerpon-Wellspring", "Dragapult"]
    six, miss = V.parse_six("Tusky (Great Tusk) @ Booster Energy\nAbility: Protosynthesis\n"
                            "- Rapid Spin\n\nGholdngo / Zamazenta-* , ogerpon-wellspring; "
                            "Dragapult (M), Missingno", known)
    assert six == ["Great Tusk", "Gholdengo", "Zamazenta", "Ogerpon-Wellspring", "Dragapult",
                   "Missingno"]
    assert miss == ["Missingno"]


def test_vs_lookup_contents():
    res = V.lookup(_fake_plan(), "Dragapult, Gholdengo, Iron Valiant, Zamazenta, Darkrai, "
                                 "Corviknight")
    assert res["similar"]["battles"] >= 40 and res["similar"]["k"] in (1, 2, 3)
    assert res["lead_ranking"]
    for sp, v in res["lead_ranking"]:
        assert v["n"] >= 8 and v["lo"] <= v["wr"] <= v["hi"]
    drag = next(o for o in res["opponents"] if o["species"] == "Dragapult")
    assert drag["answers"][0]["species"] == "Kingambit" and drag["speed"] == 421
    assert res["rules"] and res["rules"][0]["text"] == "Tera on Kyurem"
    txt = V.text(res)
    assert "Scarf 30%" in txt and "not an in-battle assistant" in txt


def test_vs_normalisation_matches_teams_module():
    from pokelab.teams import normalize_export
    for p in (FIX / "teams").glob("*.txt"):
        t = p.read_text()
        assert V.normalize_export(t) == normalize_export(t)
        assert V.normalize_export(t.replace("\n", "\r\n") + "\n# note\n") == normalize_export(t)


def test_plan_vs_is_fast_and_offline(tmp_path):
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(_fake_plan()))
    code = ("import sys, time; t=time.time(); sys.argv=['pokelab.py','plan','--vs',"
            "'Dragapult, Gholdengo, Zamazenta, Darkrai, Corviknight, Iron Valiant',"
            f"'--plan',r'{p}'];\n"
            "import runpy\n"
            "try:\n runpy.run_path(r'" + str(ROOT / "pokelab.py") + "', run_name='__main__')\n"
            "except SystemExit as e: code=e.code\n"
            "bad=[m for m in ('socket','http.client','urllib.request','websockets','poke_env',"
            "'requests') if m in sys.modules]\n"
            "print('BAD', bad, 'CODE', code)")
    t = time.time()
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       cwd=str(ROOT), timeout=30)
    wall = time.time() - t
    assert "LEAD" in r.stdout and "BAD [] CODE 0" in r.stdout, r.stdout + r.stderr
    assert wall < 2.0, wall


# ---------------------------------------------------------------- review
def test_review_refuses_live_and_unfinished():
    from pokelab.strategy import review as rv
    with pytest.raises(rv.ReviewError, match="replay.pokemonshowdown.com"):
        rv.fetch("https://play.pokemonshowdown.com/battle-gen9ou-1")
    with pytest.raises(rv.ReviewError, match="only finished games"):
        rv.normalise({"log": "|player|p1|a|\n|turn|1\n|move|p1a: X|Tackle|"})


def test_review_divergence_flags_plan_rules(tmp_path):
    from pokelab.strategy import review as rv
    plan = _fake_plan()
    plan["rules"]["survivors"].append(
        {"family": "alive", "scope": "all battles", "text": "Kingambit alive at turn 10",
         "text_b": "Kingambit already down", "n_a": 400, "w_a": 300, "n_b": 200, "w_b": 100,
         "wr_a": .75, "wr_b": .5, "diff": .12, "lo": .05, "hi": .2, "q": .01,
         "subjects": ["Kingambit"], "adjusted": "at equal material"})
    f = {"my_team": plan["team"], "opp_team": ["Dragapult", "Gholdengo", "Zamazenta",
                                               "Darkrai", "Corviknight", "Iron Valiant"],
         "my_lead": "Zapdos", "opp_lead": "Dragapult", "my_faint": {"Kingambit": 4},
         "opp_faint": {}, "my_tera": {"species": "Kyurem", "turn": 7, "type": "Ice"},
         "opp_tera": None, "turns": 30, "won": 0}
    notes = rv.divergence(plan, f)
    kinds = {n["kind"] for n in notes if n["severity"] == "high"}
    assert {"tera", "preserve"} <= kinds
    assert any("Lost Kingambit on turn 4" in n["text"] for n in notes)


def test_review_side_detection_and_normalise_server_log():
    from pokelab.battlelog import read
    from pokelab.strategy import review as rv
    d = json.loads((FIX / "serverlogs" / "gen9ou-1.log.json").read_text())
    rep = rv.normalise(d)
    assert rep["formatid"] == "gen9ou" and len(rep["players"]) == 2
    sb = read(FIX / "serverlogs" / "gen9ou-1.log.json")
    plan = {"team": [x["species"] for x in sb.p1_team]}
    assert rv._side(rep, plan, None) == "p1"
    assert rv._side(rep, plan, sb.p2) == "p2"

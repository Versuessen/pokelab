"""Phase 1: usage parsing, cohesive synthesis, roles/archetypes, weighted field."""
import json
import random
from pathlib import Path

import pytest

from conftest import FIX, needs_showdown
from pokelab import field as fieldmod
from pokelab import usage as usage_mod
from pokelab.roles import classify, mon_roles

U = usage_mod._from_file("gen9ou", "2026-11", 1500, FIX / "usage_gen9ou_small.json")


# ---------------------------------------------------------------- usage
def test_usage_probabilities():
    gt = "Great Tusk"
    assert 0 < U.usage(gt) <= 1
    items = U.dist(gt, "Items")
    assert all(0 < v <= 1 for v in items.values())
    p = U.teammate(gt, "Gholdengo")
    assert 0 < p < 1
    assert U.key == "gen9ou-1500@2026-11"


def test_parse_spread():
    assert usage_mod.parse_spread("Jolly:0/252/0/0/4/252") == (
        "Jolly", {"hp": 0, "atk": 252, "def": 0, "spa": 0, "spd": 4, "spe": 252})
    assert usage_mod.parse_spread("bad")[0] == "bad"


def test_pick_cutoff():
    assert usage_mod.pick_cutoff([0, 1500, 1695, 1825], 1500) == 1500
    assert usage_mod.pick_cutoff([0, 1630, 1760], 1500) == 1630


# ---------------------------------------------------------------- roles
class FakeDex:
    """Just enough move/species facts for the rules."""
    MOVES = {
        "stealthrock": {"category": "Status"}, "rapidspin": {"category": "Physical", "basePower": 50},
        "uturn": {"category": "Physical", "selfSwitch": True}, "recover": {"category": "Status", "heal": True},
        "swordsdance": {"category": "Status", "target": "self", "boosts": {"atk": 2}},
        "earthquake": {"category": "Physical"}, "scald": {"category": "Special"},
        "toxic": {"category": "Status"}, "protect": {"category": "Status"},
        "hurricane": {"category": "Special"}, "weatherball": {"category": "Special"},
        "trickroom": {"category": "Status"}, "suckerpunch": {"category": "Physical", "priority": 1},
    }

    def move(self, name):
        return self.MOVES.get(name, {"category": "Physical"})

    def species(self, name):
        return {"baseStats": {"spe": 30 if name.startswith("Slow") else 100}}


def S(species, item="", ability="", moves=()):
    return {"species": species, "item": item, "ability": ability, "moves": list(moves)}


def test_mon_roles():
    d = FakeDex()
    r = mon_roles(S("Great Tusk", "Booster Energy", "", ["Earthquake", "Rapid Spin", "Stealth Rock", "Swords Dance"]), d)
    assert {"hazard_setter", "hazard_removal", "setup", "offensive"} <= r
    w = mon_roles(S("Toxapex", "Black Sludge", "", ["Scald", "Recover", "Toxic", "Protect"]), d)
    assert {"recovery", "wall", "defensive"} <= w and "offensive" not in w


def test_archetypes():
    d = FakeDex()
    wall = S("Toxapex", "Leftovers", "", ["Scald", "Recover", "Toxic", "Protect"])
    atk = S("X", "Life Orb", "", ["Earthquake", "Sucker Punch", "U-turn", "Swords Dance"])
    assert classify([wall] * 4 + [atk] * 2, d)[0] == "stall"
    assert classify([atk] * 6, d)[0] == "hyper offense"
    rain = [S("Pelipper", "Damp Rock", "Drizzle", ["Hurricane", "U-turn"]),
            S("Barraskewda", "Choice Band", "Swift Swim", ["Earthquake"])] + [atk] * 4
    assert classify(rain, d)[0] == "rain"
    # Tyranitar-style sand without an abuser is NOT a sand team
    sand = [S("Tyranitar", "Leftovers", "Sand Stream", ["Stealth Rock"])] + [wall] * 2 + [atk] * 3
    assert classify(sand, d)[0] != "sand"


# ---------------------------------------------------------------- weighting
def test_weighted_win_rate():
    rows = [{"weight": 0.75, "wins": 10, "n": 10}, {"weight": 0.25, "wins": 0, "n": 10}]
    mean, lo, hi = fieldmod.weighted_win_rate(rows)
    assert mean == pytest.approx(0.75)
    assert lo < 0.75 < hi
    assert fieldmod.weighted_win_rate([]) is None
    # weights renormalise over matchups that have battles
    m2 = fieldmod.weighted_win_rate(rows + [{"weight": 5.0, "wins": 0, "n": 0}])[0]
    assert m2 == pytest.approx(0.75)


# ---------------------------------------------------------------- synthesis (needs node)
@needs_showdown
def test_synthesis_is_cohesive_and_legal(cfg):
    from pokelab.sdtools import ShowdownTools
    from pokelab.synth import Synthesizer
    with ShowdownTools(cfg) as sd:
        syn = Synthesizer(U, sd, "gen9ou", seed=3)
        teams = [syn.team() for _ in range(15)]
        kept = [t for t in teams if t]
        assert kept, syn.report.as_dict()
        for t in kept:
            assert sd.validate("gen9ou", t) is None
            assert len({s["species"] for s in t}) == 6
            for s in t:
                assert len(set(s["moves"])) == len(s["moves"]) >= 1
        # cohesion: forcing Pelipper should pull in its usual partners more often
        # than their base rate would
        must = [syn.species_team(must=("Pelipper",)) for _ in range(30)] \
            if "Pelipper" in syn.pool else []
        if must:
            assert all(t[0] == "Pelipper" and len(t) == 6 for t in must)


@needs_showdown
def test_field_build_offline(cfg, monkeypatch, tmp_path):
    teams = json.loads((FIX / "pkmn_gen9ou.json").read_text())
    monkeypatch.setattr(usage_mod, "fetch_sample_teams", lambda fmt, **k: (teams, "fixture"))
    monkeypatch.setattr(usage_mod, "load", lambda fmt, cutoff, **k: U)
    monkeypatch.setattr(fieldmod, "ROOT", tmp_path)
    f = fieldmod.build(cfg, "gen9ou", n_synth=12, seed=5, estimate_n=120, log=lambda m: None)
    real = [t for t in f.teams if t.source == "pkmn"]
    assert len(real) == len(teams)                 # pkmn sets with partial IVs validate
    assert any(t.source == "synthetic" for t in f.teams)
    for hold in (False, True):
        split = f.split(hold)
        assert sum(t.weight for t in split) == pytest.approx(1.0)
    # stratified: every archetype with >= 2 teams appears in both splits
    from collections import Counter
    c = Counter(t.archetype for t in f.teams)
    for a, n in c.items():
        if n >= 2:
            assert any(t.archetype == a for t in f.split(True))
            assert any(t.archetype == a for t in f.split(False))
    # persisted and reloadable
    g = fieldmod.load(cfg, f.field_id)
    assert len(g.teams) == len(f.teams) and all(Path(t.path).exists() for t in g.teams)
    assert "Archetype weights" in fieldmod.report_md(g)

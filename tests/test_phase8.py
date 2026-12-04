"""v2.2: doubles, reward and training settings, tournament teams."""
from __future__ import annotations

import pytest

from pokelab import autotrain as A
from pokelab import library as L
from pokelab.seqstats import pair_counts
from pokelab.telemetry import parse


# ------------------------------------------------------------------- settings
def test_default_settings_reproduce_plain_training():
    p = A.settings_params(None)
    assert p["sprt"]["delta1"] == pytest.approx(0.05) and p["sprt"]["alpha"] == pytest.approx(0.05)
    assert p["sprt"]["max_pairs"] == 1500
    assert p["routes_without_gain"] == 2 and p["objective"] == "mean"
    assert p["meta_alpha"] == 1.0 and p["keep_margin"] == 0
    assert p["reward"] == {"win": 1.0, "margin": 0.0, "speed": 0.0}


def test_settings_move_the_right_knobs():
    lo = A.settings_params({"certainty": 0, "sensitivity": 0, "patience": 0, "explore": 0})
    hi = A.settings_params({"certainty": 10, "sensitivity": 10, "patience": 10, "explore": 10})
    assert lo["sprt"]["alpha"] > 0.05 > hi["sprt"]["alpha"]
    assert lo["sprt"]["delta1"] > 0.05 > hi["sprt"]["delta1"]
    assert hi["sprt"]["max_pairs"] > 1500
    assert lo["routes_without_gain"] < 2 < hi["routes_without_gain"]
    assert lo["explore_neighbours"] == 0 < hi["explore_neighbours"]
    assert A.settings_params({"robust": 6})["objective"] == "mean-cvar"
    assert A.settings_params({"keep": 4})["keep_margin"] == pytest.approx(0.04)


def test_settings_are_clamped_and_win_never_zero():
    c = A.clean_settings({"win": 0, "margin": 99, "bogus": 3})
    assert c["win"] == 1 and c["margin"] == 10 and "bogus" not in c
    keys = [s["key"] for s in A.SETTINGS]
    assert len(keys) == len(set(keys)) and all(s["info"] and s["up"] and s["down"] for s in A.SETTINGS)


def test_battle_reward():
    plain = {"win": 1.0, "margin": 0.0, "speed": 0.0}
    assert A.battle_reward(1, 30, 1, 0, plain, 6, False) == 1.0
    assert A.battle_reward(0, 30, 0, 3, plain, 6, False) == 0.0
    clean = {"win": 1.0, "margin": 0.5, "speed": 0.0}
    assert A.battle_reward(1, 30, 4, 0, clean, 4, True) > A.battle_reward(1, 30, 1, 0, clean, 4, True)
    assert A.battle_reward(0, 30, 0, 1, clean, 4, True) > A.battle_reward(0, 30, 0, 4, clean, 4, True)
    fast = {"win": 1.0, "margin": 0.0, "speed": 0.5}
    assert A.battle_reward(1, 5, 1, 0, fast, 4, True) > A.battle_reward(1, 18, 1, 0, fast, 4, True)
    for args in ((1, 1, 6, 0), (0, 99, 0, 6)):
        assert 0.0 <= A.battle_reward(*args, {"win": 0.1, "margin": 0.5, "speed": 0.5}, 6, False) <= 1.0


def test_pair_counts_is_a_sign_test_for_scores():
    assert pair_counts([1, 0, 1, 0], [0, 0, 1, 1]) == (4, 1, 1)          # unchanged for win/loss
    assert pair_counts([0.9, 0.5, 0.2], [0.8, 0.5, 0.3]) == (3, 1, 1)    # ties ignored


def test_species_of_export():
    t = "Chompy (Garchomp) (M) @ Life Orb\nAbility: Rough Skin\n\nRotom-Wash @ Leftovers\n\nKyogre (F)\n"
    assert A.species_of_export(t) == ["Garchomp", "Rotom-Wash", "Kyogre"]


# --------------------------------------------------------------------- doubles
def test_doubles_telemetry_credits_the_right_pokemon():
    log = """|player|p1|me|
|player|p2|you|
|switch|p1a: Chomp|Garchomp, L50|100/100
|switch|p1b: Incin|Incineroar, L50|100/100
|switch|p2a: Rotom|Rotom-Wash, L50|100/100
|switch|p2b: Tran|Heatran, L50|100/100
|turn|1
|move|p1a: Chomp|Earthquake|p2b: Tran|[spread] p2b,p1b
|-damage|p2b: Tran|0 fnt
|-damage|p1b: Incin|60/100
|faint|p2b: Tran
|move|p2a: Rotom|Hydro Pump|p1b: Incin
|-damage|p1b: Incin|0 fnt
|faint|p1b: Incin
|win|me""".split("\n")
    st = parse(log)
    assert st.mons["p2"]["Heatran"].fainted and not st.mons["p2"]["Rotom-Wash"].fainted
    assert st.mons["p1"]["Incineroar"].fainted and not st.mons["p1"]["Garchomp"].fainted
    assert st.mons["p1"]["Garchomp"].kos == 1 and st.mons["p2"]["Rotom-Wash"].kos == 1


def test_doubles_damage_model_respects_immunities_and_spread():
    from poke_env.battle import Move, Pokemon
    from pokelab.engine_shims.doubles import damage_frac

    class B:
        weather = {}
    chomp = Pokemon(gen=9, species="garchomp")
    rotom = Pokemon(gen=9, species="rotomwash")
    rotom._ability = "levitate"
    tran = Pokemon(gen=9, species="heatran")
    eq = Move("earthquake", 9)
    assert damage_frac(chomp, eq, rotom, B(), True) == 0.0                 # Levitate
    single = damage_frac(chomp, eq, tran, B(), True, spread_targets=1)
    spread = damage_frac(chomp, eq, tran, B(), True, spread_targets=2)
    assert single > 1.0 and spread == pytest.approx(single * 0.75)       # 4x, spread 0.75


# --------------------------------------------------------------- tournaments
@pytest.mark.parametrize("text,tag", [
    ("M-C", "M-C"), ("SVI", "I"), ("Amyverse VGC Arena Reg. M-D Special", "M-D"),
    ("🍋Sitrus-Series🍋|Champions-MD|#85", "M-D"), ("𝗡𝗲𝗺𝗲 𝗪𝗲𝗲𝗸𝗹𝘆 𝗠-𝐃 𝗧𝗼𝘂𝗿", "M-D"),
    ("VGC Gemeinde Showdown #15", None)])
def test_regulation_tags(text, tag):
    assert L.regulation_tag(text) == tag


def test_tournament_import(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "DB", tmp_path / "lib.sqlite")
    monkeypatch.setattr(L, "PAUSE_S", 0)
    deck = [{"name": n, "item": "Sitrus Berry", "ability": "intimidate", "attacks": ["Fake Out", "Protect"],
             "nature": "Careful"} for n in ("Incineroar", "Garchomp", "Rillaboom", "Gholdengo")]

    def get(url):
        if url.endswith("limit=500"):
            return [{"id": "t1", "name": "Weekly Reg M-D", "format": "CUSTOM", "players": 16,
                     "date": "2026-12-01T00:00:00.000Z"},
                    {"id": "t2", "name": "Old Reg M-C", "format": "M-C", "players": 30, "date": "2026-11-01T00:00:00Z"}]
        assert url.endswith("/t1/standings")
        return [{"name": "Ash", "player": "ash", "placing": 1, "record": {"wins": 6, "losses": 0},
                 "decklist": deck}]
    con = L.connect()
    assert L.store_tournaments(con, "fmt", "[Gen 9 Champions] VGC 2026 Reg M-D", log=lambda *_: None, get=get) == 1
    assert L.store_tournaments(con, "fmt", "[Gen 9 Champions] VGC 2026 Reg M-D", log=lambda *_: None, get=get) == 0
    r = L.search("fmt", source="tournament")
    assert r["total"] == 1 and r["teams"][0]["complete"]
    d = L.team(r["teams"][0]["team_key"])
    assert d["tournaments"][0]["wins"] == 6 and d["sets"][0]["ability"] == "Intimidate"
    assert L.search("fmt", moves=["Fake Out"])["total"] == 1
    assert L.store_tournaments(con, "gen9ou", "[Gen 9] OU", get=get) == 0     # not VGC


def test_doubles_lead_is_the_pair():
    from pokelab.strategy.features import extract, lead_options
    log = ["|gametype|doubles", "|poke|p1|Incineroar, L50", "|poke|p1|Garchomp, L50",
           "|switch|p1a: Incineroar|Incineroar, L50|100/100",
           "|switch|p1b: Garchomp|Garchomp, L50|100/100",
           "|switch|p2a: Rillaboom|Rillaboom, L50|100/100",
           "|turn|1", "|switch|p1a: Sneasler|Sneasler, L50|100/100", "|win|A"]
    f = extract(log, "p1", ["Incineroar", "Garchomp", "Sneasler"], ["Rillaboom"], "p1")
    assert f["my_lead"] == "Garchomp + Incineroar"
    assert f["opp_lead"] == "Rillaboom"
    opts = lead_options([f], ["Incineroar", "Garchomp", "Sneasler"])
    assert "Garchomp + Incineroar" in opts and "Sneasler" in opts

"""v2.3: bring N of 6 (team preview choices) and regulation watch."""
from __future__ import annotations

import json
import types

import pytest

from pokelab import bring as B


@pytest.fixture(scope="module")
def chart():
    return B.type_chart()


def mon(sp, types_, spe, moves):
    return {"species": sp, "types": types_, "spe": spe, "move_ids": [B.toid(m[0]) for m in moves],
            "moves": [{"name": m[0], "type": m[1], "category": m[2], "basePower": m[3]} for m in moves]}


def test_options_prefer_the_right_matchups(chart):
    mine = [mon("Arcanine", ["Fire"], 95, [("Flare Blitz", "Fire", "Physical", 120)]),
            mon("Vaporeon", ["Water"], 65, [("Scald", "Water", "Special", 80)]),
            mon("Venusaur", ["Grass", "Poison"], 80, [("Giga Drain", "Grass", "Special", 75)]),
            mon("Incineroar", ["Fire", "Dark"], 60, [("Fake Out", "Normal", "Physical", 40),
                                                     ("Flare Blitz", "Fire", "Physical", 120)]),
            mon("Snorlax", ["Normal"], 30, [("Body Slam", "Normal", "Physical", 85)]),
            mon("Abomasnow", ["Grass", "Ice"], 60, [("Blizzard", "Ice", "Special", 110)])]
    grass = [{"types": ["Grass"], "spe": 70} for _ in range(6)]
    opts = B.options(mine, grass, pick=4, leads=2, chart=chart, top=5)
    assert len(opts) == 5 and all(len(o["bring"]) == 4 and len(o["lead"]) == 2 for o in opts)
    assert {"Arcanine", "Incineroar"} <= set(opts[0]["bring"])           # fire beats grass
    assert "Vaporeon" not in opts[0]["bring"]
    assert len({tuple(o["lead"]) + tuple(sorted(o["bring"])) for o in opts}) == 5   # all different
    singles = B.options(mine, grass, pick=3, leads=1, chart=chart, top=3)
    assert all(len(o["bring"]) == 3 and len(o["lead"]) == 1 for o in singles)


def test_order_string_puts_leads_first_then_bring_then_bench():
    team = ["Incineroar", "Garchomp", "Rillaboom", "Gholdengo", "Sneasler", "Amoonguss"]
    assert B.order_string(team, ["Gholdengo", "Amoonguss", "Incineroar", "Garchomp"],
                          ["Incineroar", "Amoonguss"]) == "164235"
    assert B.order_string(team, ["Garchomp", "Sneasler", "Rillaboom"], ["Sneasler"]) == "523146"


def test_nearest_plan_needs_a_similar_opponent_and_an_adopted_choice():
    plan = [{"opp_species": list("ABCDEF"), "adopted": True, "bring": ["x"], "lead": ["x"]},
            {"opp_species": list("UVWXYZ"), "adopted": False}]
    assert B.nearest_plan(plan, list("ABCDXY"))["bring"] == ["x"]       # 4 of 6 shared
    assert B.nearest_plan(plan, list("ABCXYZ")) is None                  # only 3 shared with A..F
    assert B.nearest_plan(plan, list("UVWXYZ")) is None                  # bot's own choice there


def test_policy_and_test_helpers():
    assert B.with_preview("subproc", "341256") == "subproc@preview=341256"
    assert B.with_preview("scripted@x=1", "12") == "scripted@x=1,preview=12"
    from pokelab.engines import parse_policy
    assert str(parse_policy("subproc@preview=341256").get("preview")) == "341256"
    assert B.one_sided_p(30, 40, 15, 40) < 0.01
    assert B.one_sided_p(15, 40, 30, 40) > 0.99
    assert B.one_sided_p(0, 0, 5, 10) == 1.0


def test_bot_follows_a_forced_team_order():
    from pokelab.engine_shims.heuristic_player import GimmickHeuristicsPlayer
    mons = [types.SimpleNamespace() for _ in range(6)]
    battle = types.SimpleNamespace(team={f"p1: {i}": m for i, m in enumerate(mons)}, max_team_size=4)
    p = GimmickHeuristicsPlayer.__new__(GimmickHeuristicsPlayer)
    p.forced_preview = "341256"
    assert p._forced_order(battle) == "/team 341256"
    assert [getattr(m, "_selected_in_teampreview", False) for m in mons] == [True, True, True, True, False, False]
    p.forced_preview = "1123"                       # not a full permutation: ignored
    assert p._forced_order(battle) is None


# --------------------------------------------------------------- regulation watch
@pytest.fixture
def watch(tmp_path, monkeypatch):
    from pokelab import appdata, legality as LG
    monkeypatch.setattr(LG, "CACHE", tmp_path / "legality.json")
    state = {"commit": "c1", "banned": set(), "teams": []}
    monkeypatch.setattr(appdata, "showdown_commit", lambda cfg=None: state["commit"])
    monkeypatch.setattr(appdata, "formats", lambda refresh=False: [{"id": "gen9ou", "name": "[Gen 9] OU"}])

    def call(**req):
        if req["op"] == "validate":
            probs = [f"{s['species']} is banned." for s in req["sets"] if s["species"] in state["banned"]]
            if len(req["sets"]) < 6:
                probs.append("You must bring at least 6 Pokémon (your team has 2).")
            return {"problems": probs}
        raise AssertionError(req)
    monkeypatch.setattr(appdata, "call", call)
    monkeypatch.setattr(LG, "items", lambda: [dict(t) for t in state["teams"]])
    return LG, state


def test_teams_that_become_illegal_are_reported(watch):
    LG, state = watch
    state["teams"] = [{"key": "team:a", "kind": "team", "id": "a", "name": "Rain", "format": "gen9ou",
                       "sets": [{"species": "Pelipper"}, {"species": "Barraskewda"}]},
                      {"key": "team:b", "kind": "team", "id": "b", "name": "Old", "format": "gen8ou",
                       "sets": [{"species": "Dragapult"}]}]
    s = LG.check()
    assert [x["id"] for x in s["illegal"]] == ["b"]             # unfinished team is not "illegal"
    assert s["illegal"][0]["problems"] == ["This format is no longer on Showdown."]
    state["commit"], state["banned"] = "c2", {"Barraskewda"}   # Showdown update bans something
    s = LG.check()
    a = next(x for x in s["illegal"] if x["id"] == "a")
    assert a["changed"] and a["problems"] == ["Barraskewda is banned."]
    LG.dismiss("team", "a")
    s = LG.summary()
    assert [x["id"] for x in s["notice"]] == ["b"] and len(s["illegal"]) == 2


def test_unchanged_teams_are_not_validated_again(watch, monkeypatch):
    LG, state = watch
    from pokelab import appdata
    state["teams"] = [{"key": "team:a", "kind": "team", "id": "a", "name": "A", "format": "gen9ou",
                       "sets": [{"species": "Pelipper"}]}]
    LG.check()
    calls = []
    monkeypatch.setattr(appdata, "call", lambda **r: calls.append(r) or {"problems": []})
    LG.check()
    assert calls == []
    state["commit"] = "c3"
    LG.check()
    assert len(calls) == 1
    assert json.loads(LG.CACHE.read_text())["commit"] == "c3"

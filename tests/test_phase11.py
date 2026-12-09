"""v2.4: Smogon blend, meta overview, VGCPastes, best-of-3 matches, bots, behaviour."""
from __future__ import annotations

import json
import time

import pytest

from pokelab import library as L
from pokelab import usage as U


def test_blend_mixes_smogon_and_library():
    s = U.UsageStats("f", "2026-11", 1630, 1000, {
        "A": {"usage": 0.5, "Abilities": {"x": 100}, "Moves": {"m1": 100, "m2": 50},
              "Spreads": {"Jolly:0/252/0/0/4/252": 100}}})
    lib = U.UsageStats("f", "library", 0, 50, {
        "A": {"usage": 0.3, "Abilities": {"x": 10, "y": 10}, "Moves": {"m3": 10}},
        "B": {"usage": 0.2, "Abilities": {"z": 5}}})
    b = U.blend(s, lib, 0.6)
    assert b.usage("A") == pytest.approx(0.42)
    assert b.dist("A", "Abilities") == pytest.approx({"x": 0.8, "y": 0.2})
    assert b.dist("A", "Moves")["m3"] == pytest.approx(0.2)      # only the library saw m3
    assert b.usage("B") == pytest.approx(0.2)                    # only the library knows B
    assert b.data["A"]["Spreads"]                                # spreads from Smogon
    assert U.smogon_weight("2026-11", "2026-12") == 0.6
    assert U.smogon_weight("2026-06", "2026-12") == 0.2


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "DB", tmp_path / "library.sqlite")
    return L


def test_meta_overview_usage_trend_sets_and_cores(lib):
    con = lib.connect()
    now = 2_000_000_000
    for i in range(60):
        recent = i < 30
        t = now - (2 if recent else 15) * 86400
        species = ["Garchomp", "Heatran"] + (["Rillaboom"] if recent else ["Amoonguss"])
        key = f"k{i}"
        con.execute("INSERT INTO teams (team_key, format, species, source) VALUES (?,?,?,?)",
                    (key, "f", json.dumps(species), "replay"))
        con.execute("INSERT INTO appear VALUES (?,?,?,?,?,?,?)", (f"r{i}", "p1", key, "x", i % 2, None, t))
        con.execute("INSERT INTO obs VALUES (?,?,?,?,1)", (key, "Garchomp", "item", "Life Orb" if i % 3 else "Choice Scarf"))
        con.execute("INSERT INTO obs VALUES (?,?,?,?,1)", (key, "Garchomp", "move", "Earthquake"))
    con.commit()
    d = lib.meta_overview("f", days=30, now=now)
    assert d["appearances"] == 60 and d["trend_ok"]
    by = {s["name"]: s for s in d["species"]}
    assert by["Garchomp"]["usage"] == 1.0 and by["Garchomp"]["winrate"] == 0.5
    assert by["Rillaboom"]["trend"] == pytest.approx(1.0) and by["Amoonguss"]["trend"] == pytest.approx(-1.0)
    assert [x["name"] for x in d["rising"]] == ["Rillaboom"]
    assert d["sets"]["Garchomp"]["items"][0] == ["Life Orb", pytest.approx(0.667, abs=0.01)]
    assert d["sets"]["Garchomp"]["moves"] == [["Earthquake", 1.0]]
    assert d["cores"] == []          # on every team: never "together more often than chance"


SHEET = ""","VGCPastes Repository (Champions M-D)"
,,
Team ID,Team Description,,Full Name,,1,,,2,,,3,,,4,,,5,,,6,,,,Pokepaste,EVs,Extracted paste?,Replica Status,Replica Code,Date Shared,Tournament / Event,Rank,Link to Source,Report / Video,Other Links,Owner,,Pokemon Text for Copypasta
MD2,Ana's Rain,,Ana B,,,,,,,,,,,,,,,,,,,,,https://pokepast.es/abc123,Yes,Owner's,✔,X,6 Dec 2026,Neme Weekly,Top 8,-,-,-,ana,,Pelipper,Barraskewda
MD1,No paste,,Bo,,,,,,,,,,,,,,,,,,,,,-,,,,,1 Dec 2026,-,-
"""
HTML = 'items.push({name: "Champions M-D", pageUrl: "https:\\/\\/x\\/htmlview\\/sheet?headers\\x3dtrue&gid=111", gid: "111"});' \
       'items.push({name: "SV Regulation I", pageUrl: "https:\\/\\/x\\/sheet?gid=222", gid: "222"});'


def test_vgcpastes_tabs_rows_and_import(lib):
    tabs = lib.paste_tabs(HTML)
    assert tabs == [("Champions M-D", "111"), ("SV Regulation I", "222")]
    assert lib.pick_paste_tabs(tabs, "gen9championsvgc2026regmd", "[Gen 9 Champions] VGC 2026 Reg M-D") == [("Champions M-D", "111")]
    assert lib.pick_paste_tabs(tabs, "gen9vgc2025regi", "[Gen 9] VGC 2025 Reg I") == [("SV Regulation I", "222")]
    rows = lib.parse_paste_sheet(SHEET)
    assert len(rows) == 1 and rows[0]["url"] == "https://pokepast.es/abc123" and rows[0]["rank"] == "Top 8"
    pages = {"htmlview": HTML, "gid=111": SHEET, "abc123/raw": "Pelipper @ Damp Rock\n\nBarraskewda @ Choice Band"}
    get = lambda url: next(v for k, v in pages.items() if k in url)
    parse = lambda text: [{"species": b.split(" @ ")[0]} for b in text.split("\n\n")]
    con = lib.connect()
    old = lib.PAUSE_S
    lib.PAUSE_S = 0
    try:
        n = lib.store_pastes(con, "gen9championsvgc2026regmd", "[Gen 9 Champions] VGC 2026 Reg M-D",
                             log=lambda m: None, get=get, parse=parse)
        again = lib.store_pastes(con, "gen9championsvgc2026regmd", "[Gen 9 Champions] VGC 2026 Reg M-D",
                                 log=lambda m: None, get=get, parse=parse)
    finally:
        lib.PAUSE_S = old
    assert (n, again) == (1, 0)
    t = con.execute("SELECT name, source, author FROM teams").fetchone()
    assert t["source"] == "paste" and t["name"] == "Ana's Rain (Neme Weekly, Top 8)"


def test_best_of_3_matches_are_tagged(lib):
    assert lib.is_match("|j|a\n|gametype|doubles\n|raw|<div>Best of = 3</div>")
    assert not lib.is_match("|j|a\n|rated|\n|raw|Best of = 3")
    assert not lib.is_match("|j|a\n|gametype|singles")


def test_bots_choice_reaches_both_seats():
    from pokelab import config
    from pokelab.autotrain import apply_bots
    cfg = config.load(None)
    cfg.set("engines.my_seat", "subproc")
    cfg.set("engines.opp_seat", "scripted@x=1")
    apply_bots(cfg, "smart")
    assert cfg.get("engines.my_seat") == "subproc@brain=smart"
    assert cfg.get("engines.opp_seat") == "scripted@x=1,brain=smart"
    apply_bots(cfg, "fast")
    assert cfg.get("engines.my_seat") == "subproc@brain=smart"     # unchanged


def test_mix_is_half_and_stable():
    import types
    from pokelab.engine_shims.smart import use_smart
    p = types.SimpleNamespace(brain="mix")
    tags = [types.SimpleNamespace(battle_tag=f"battle-x-{i}") for i in range(400)]
    share = sum(use_smart(p, b) for b in tags) / len(tags)
    assert 0.4 < share < 0.6
    assert use_smart(p, tags[0]) == use_smart(p, tags[0])
    assert not use_smart(types.SimpleNamespace(brain="fast"), tags[0])


LOG = """|player|p1|A
|player|p2|B
|start
|switch|p1a: Garchomp|Garchomp, L50|100/100
|switch|p2a: Heatran|Heatran, L50|100/100
|turn|1
|switch|p1a: Rotom|Rotom-Wash, L50|100/100
|move|p2a: Heatran|Protect|p2a: Heatran
|upkeep
|turn|2
|-mega|p2a: Heatran|Heatran|Heatranite
|move|p1a: Rotom|Hydro Pump|p2a: Heatran
|move|p2a: Heatran|Stealth Rock|p1a: Rotom
|-damage|p2a: Heatran|0 fnt
|faint|p2a: Heatran
|upkeep
|switch|p2a: Amoonguss|Amoonguss, L50|100/100
|turn|3
|win|A
"""


def test_behaviour_counts_and_similarity():
    from pokelab import behaviour as B
    s = B.side_stats(LOG)
    assert s["p1"]["switches"] == 1                       # the replacement after the faint is not counted
    assert s["p2"]["switches"] == 0
    assert (s["p2"]["moves"], s["p2"]["protect"], s["p2"]["status"]) == (2, 1, 1)
    assert s["p2"]["gimmick_turn"] == 2 and s["p1"]["turns"] == 3
    prof = B.profile(list(s.values()))
    assert prof["n"] == 2 and prof["switches"] == pytest.approx(1 / 6, abs=1e-3)
    assert B.similarity(prof, prof) == 1.0
    assert B.similarity({"turns": 5}, {"turns": 10}) == 0.5

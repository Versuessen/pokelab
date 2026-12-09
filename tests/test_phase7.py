"""v2.1: zero-setup app data, team library, auto-train."""
from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

import pytest

from conftest import needs_showdown
from pokelab import appdata, bootstrap, components as C, library as L

LOG = """|player|p1|Alice|1|1300
|player|p2|Bob|2|1250
|poke|p1|Garchomp, L50, M|
|poke|p1|Heatran, L50, M|
|poke|p1|Urshifu-*, L50, M|
|poke|p2|Rotom-Wash, L50|
|poke|p2|Gholdengo, L50|
|poke|p2|Corviknight, L50, F|
|teampreview|3
|switch|p1a: Chompy|Garchomp, L50, M|100/100
|switch|p2a: Rotom-Wash|Rotom-Wash, L50|100/100
|move|p1a: Chompy|Earthquake|p2a: Rotom-Wash
|-immune|p2a: Rotom-Wash|[from] ability: Levitate
|-damage|p1a: Chompy|90/100|[from] item: Life Orb
|move|p2a: Rotom-Wash|Trick|p1a: Chompy
|-item|p1a: Chompy|Choice Scarf|[from] move: Trick
|-damage|p2a: Rotom-Wash|80/100|[from] item: Rocky Helmet|[of] p1a: Chompy
|switch|p1a: Urshifu|Urshifu-Rapid-Strike, L50, M|100/100
|move|p1a: Urshifu|Surging Strikes|p2a: Rotom-Wash
|move|p1a: Urshifu|Sleep Talk|p1a: Urshifu
|move|p1a: Urshifu|Close Combat|p2a: Rotom-Wash|[from]move: Sleep Talk
|switch|p1a: Heatran|Heatran, L50, M|100/100
|-start|p1a: Heatran|ability: Flash Fire
|detailschange|p1a: Heatran|Heatran-Mega, L50, M
|-mega|p1a: Heatran|Heatran|Heatranite
|-ability|p1a: Heatran|Water Compaction|boost
|-terastallize|p2a: Rotom-Wash|Steel
|win|Alice
"""


# -------------------------------------------------------------- replay parsing
def test_parse_log_reads_teams_and_revealed_sets():
    r = L.parse_log(LOG)
    assert r["winner"] == "Alice"
    p1, p2 = r["sides"]["p1"], r["sides"]["p2"]
    assert p1["player"] == "Alice"
    assert p1["species"] == ["Garchomp", "Heatran", "Urshifu-Rapid-Strike"]   # wildcard resolved
    chomp = p1["revealed"]["Garchomp"]
    assert chomp["move"]["Earthquake"] == 1
    assert "Life Orb" in chomp["item"] and "Rocky Helmet" in chomp["item"]
    assert "Choice Scarf" not in chomp["item"]                 # Trick: not its own item
    ursh = p1["revealed"]["Urshifu-Rapid-Strike"]["move"]
    assert "Close Combat" not in ursh                           # called by Sleep Talk
    heat = p1["revealed"]["Heatran"]
    assert dict(heat["ability"]) == {"Flash Fire": 1}           # Mega's ability ignored
    assert heat["item"]["Heatranite"] == 1
    assert p2["revealed"]["Rotom-Wash"]["ability"]["Levitate"] == 1
    assert p2["revealed"]["Rotom-Wash"]["tera"]["Steel"] == 1


@pytest.fixture
def libdb(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "DB", tmp_path / "library.sqlite")
    monkeypatch.setattr(L, "store_samples", lambda con, fmt, log=print: 0)
    monkeypatch.setattr(L, "PAUSE_S", 0)
    return tmp_path


def _fake_search(pages):
    def search(fmt, before):
        for p in pages:
            if not before or (p and max(m["uploadtime"] for m in p) < before):
                return p
        return []
    return search


def test_crawl_is_incremental_and_search_sorts(libdb, monkeypatch):
    pages = [[{"id": f"x-{i}", "uploadtime": 2_000_000_000 - i, "rating": 1100 + i} for i in range(3)],
             [{"id": f"x-{i}", "uploadtime": 2_000_000_000 - i, "rating": 1100} for i in range(3, 5)]]
    monkeypatch.setattr(L, "_search_page", _fake_search(pages))
    fetched = []

    def fetch(rid):
        fetched.append(rid)
        return {"log": LOG, "uploadtime": 2_000_000_000, "rating": 1200}
    assert L.crawl("gen9test", target=5, fetch=fetch, log=lambda *_: None) == 5
    assert L.crawl("gen9test", target=5, fetch=fetch, log=lambda *_: None) == 0   # nothing new
    assert len(fetched) == 5
    res = L.search("gen9test", sort="played")
    assert res["total"] == 2                       # the same two teams in every replay
    assert res["teams"][0]["n"] == 5
    assert L.search("gen9test", items=["Life Orb"])["total"] == 1
    assert L.search("gen9test", species=["Gholdengo"])["total"] == 1
    assert L.search("gen9test", moves=["Surging Strikes"])["total"] == 1
    sp = {f["value"] for f in L.facets("gen9test", "species")}
    assert {"Garchomp", "Rotom-Wash"} <= sp
    winner = [t for t in res["teams"] if "Garchomp" in t["species"]][0]
    assert winner["wins"] == 5 and winner["decided"] == 5


def test_first_crawl_stops_at_target_then_refresh_adds_new(libdb, monkeypatch):
    many = [[{"id": f"y-{p}-{i}", "uploadtime": 2_000_000_000 - p * 100 - i} for i in range(50)] for p in range(5)]
    monkeypatch.setattr(L, "_search_page", _fake_search(many))
    fetched = []
    fetch = lambda rid: fetched.append(rid) or {"log": LOG}
    assert L.crawl("gen9big", target=30, fetch=fetch, log=lambda *_: None) == 30   # not all 250 newest
    newer = [[{"id": f"z-{i}", "uploadtime": 2_100_000_000 - i} for i in range(3)]] + many
    monkeypatch.setattr(L, "_search_page", _fake_search(newer))
    # refresh: the 3 new ones plus the rest of the page the first crawl stopped in, no older pages
    assert L.crawl("gen9big", target=30, fetch=fetch, log=lambda *_: None) == 23


def test_private_replays_are_skipped(libdb, monkeypatch):
    monkeypatch.setattr(L, "_search_page", _fake_search([[{"id": "p-1", "uploadtime": 5, "private": 1}]]))
    assert L.crawl("gen9test", target=1, fetch=lambda rid: pytest.fail("fetched a private replay"),
                   log=lambda *_: None) == 0


def test_library_usage_for_brand_new_formats(libdb, monkeypatch):
    from pokelab.autotrain import library_usage
    pages = [[{"id": f"u-{i}", "uploadtime": 100 + i} for i in range(20)]]
    monkeypatch.setattr(L, "_search_page", _fake_search(pages))
    logs = []
    for i in range(20):
        logs.append(LOG.replace("Gholdengo", f"Gholdengo{i}") if i % 2 else LOG)
    it = iter(logs)
    L.crawl("gen9new", target=20, fetch=lambda rid: {"log": next(it)}, log=lambda *_: None)
    u = library_usage("gen9new", min_teams=3)
    assert u is not None and u.month == "library"
    assert u.usage("Garchomp") == pytest.approx(0.5)          # on one of the two teams per replay
    assert u.dist("Garchomp", "Items").get("lifeorb", 0) > 0
    assert 0 < sum(u.dist("Garchomp", "Moves").values()) <= 4
    assert u.teammate("Garchomp", "Heatran") == pytest.approx(1.0)


# ---------------------------------------------------------------------- icons
def test_icon_index_parsing_and_rule():
    js = "var BattlePokemonIconIndexes={\negg:1032+1,\npikachubelle:1032+2,\nraichumegax:1320+110\n};"
    idx = appdata.parse_icon_index(js)
    assert idx == {"egg": 1033, "pikachubelle": 1034, "raichumegax": 1430}
    assert appdata.species_icon("raichumegax", 26, idx) == 1430      # special forme
    assert appdata.species_icon("garchomp", 445, idx) == 445          # dex number
    assert appdata.species_icon("fakemon", -5, idx) == 0              # unknown -> missingno


def test_format_classification():
    assert appdata.classify({"name": "[Gen 9 Champions] BSS Reg M-D", "gameType": "singles"}) == "ready"
    assert appdata.classify({"name": "[Gen 9 Champions] VGC 2026 Reg M-D", "gameType": "doubles"}) == "ready"
    assert appdata.classify({"name": "[Gen 9] 2v2 Doubles", "gameType": "doubles"}) == "ready"
    assert appdata.classify({"name": "[Gen 6] Triples", "gameType": "triples"}) == "unsupported"
    assert appdata.classify({"name": "[Gen 9] Multi Random", "gameType": "multi"}) == "unsupported"
    assert appdata.classify({"name": "[Gen 9] Random Battle", "gameType": "singles", "random": True}) == "random"


# ------------------------------------------------------------------- bootstrap
def test_bootstrap_installs_only_whats_missing(monkeypatch):
    calls = []
    monkeypatch.setattr(C, "resolve_node", lambda cfg: "/usr/bin/node")
    monkeypatch.setattr(C, "_status_showdown", lambda cfg: C.Status("showdown", "", True, "x", True))
    monkeypatch.setattr(C, "apply_showdown_update", lambda cfg, log: None)
    monkeypatch.setattr(C, "_ps_root", lambda cfg: Path(__file__).parent)   # has no dist/
    monkeypatch.setattr(C, "latest_showdown_commit", lambda: "a" * 40)
    monkeypatch.setattr(C, "install_showdown", lambda cfg, log, ref=None: calls.append(("showdown", ref)))
    monkeypatch.setattr(C, "_status_calc", lambda cfg: C.Status("calc", "", False, "", False))
    monkeypatch.setattr(C, "install_calc", lambda cfg, log: calls.append(("calc",)))
    monkeypatch.setattr(appdata, "ensure_icons", lambda log=print: (_ for _ in ()).throw(OSError("offline")))
    monkeypatch.setattr(appdata, "formats", lambda: [{"status": "ready"}])
    monkeypatch.setattr(appdata, "reset", lambda: None)
    monkeypatch.setattr(bootstrap, "_check_update", lambda: None)
    bootstrap._state.update(phase="idle")
    bootstrap.start(force=True)
    bootstrap._thread.join(10)
    st = bootstrap.state()
    assert st["phase"] == "ready", st
    assert ("showdown", "a" * 40) in calls and ("calc",) in calls
    assert {s["name"]: s["status"] for s in st["steps"]}["icons"] == "skipped"   # never blocks


def test_showdown_update_switches_and_keeps_running_build_until_then(tmp_path, monkeypatch):
    root = tmp_path / "pokemon-showdown"
    (root / "dist").mkdir(parents=True)
    (root / "old.txt").write_text("old")
    monkeypatch.setattr(C, "_ps_root", lambda cfg: root)
    assert C.apply_showdown_update(None, lambda *_: None) is None          # nothing prepared
    nxt = tmp_path / "pokemon-showdown.next"
    (nxt / "dist").mkdir(parents=True)
    (nxt / C.COMMIT_FILE).write_text("b" * 40)
    (nxt / ".pokelab-ready").write_text("b" * 40)
    assert C.apply_showdown_update(None, lambda *_: None) == "b" * 40
    assert not (root / "old.txt").exists() and (root / "dist").exists()
    assert not nxt.exists() and not (tmp_path / "pokemon-showdown.prev").exists()


# --------------------------------------------------------------- app requests
def test_auto_spec_validates_requests(monkeypatch, tmp_path):
    from pokelab import appapi
    monkeypatch.setattr(appapi, "SPECS", tmp_path)
    monkeypatch.setattr(appdata, "format_meta", lambda f: {
        "gen9ou": {"status": "ready", "maxTeamSize": 6, "name": "OU"},
        "gen9vgc": {"status": "unsupported", "maxTeamSize": 6, "name": "Triples"}}[f])
    p = appapi.auto_spec({"format": "gen9ou", "sets": [{"species": "Garchomp", "evil": 1}, None],
                          "locks": {"0": "species", "1": "bogus"}, "budget_s": 10,
                          "opponents": {"kind": "teams", "keys": ["0123456789abcdef", "../x"]}})
    spec = json.loads(p.read_text())
    assert spec["sets"] == [{"species": "Garchomp"}, None]
    assert spec["locks"] == {"0": "species"}
    assert spec["budget_s"] == 300                       # clamped to the minimum
    assert spec["opponents"] == {"kind": "teams", "keys": ["0123456789abcdef"]}
    with pytest.raises(ValueError):
        appapi.auto_spec({"format": "gen9vgc"})          # triples/multi: not trainable
    with pytest.raises(ValueError):
        appapi.auto_spec({"format": "gen9ou", "opponents": {"kind": "ladder"}})


def test_auto_task_goes_through_the_whitelist(monkeypatch, tmp_path):
    from pokelab import api as A, appapi
    monkeypatch.setattr(appapi, "SPECS", tmp_path)
    monkeypatch.setattr(appdata, "format_meta", lambda f: {"status": "ready", "maxTeamSize": 6, "name": f})
    argv, title = A.build_argv("auto", {"format": "gen9ou", "sets": []})
    assert argv[:2] == ["auto", "--spec"] and Path(argv[2]).parent == tmp_path


# ---------------------------------------------------- auto-train with Showdown
@needs_showdown
def test_knowledge_completes_and_explores_legally(cfg):
    from pokelab.autotrain import Knowledge
    from pokelab.sdtools import ShowdownTools
    cfg.set("battle_format", "gen9ou")
    with ShowdownTools(cfg) as sd:
        K = Knowledge.__new__(Knowledge)
        K.cfg, K.fmt, K.sd, K.log = cfg, "gen9ou", sd, lambda *_: None
        K.pool = appdata.pool("gen9ou")
        K.meta = K.pool["format"]
        K.species = {s["name"]: s for s in K.pool["species"]}
        K.items = {i["name"]: i for i in K.pool["items"]}
        K.rules = sd.rules("gen9ou")
        K.item_clause = False
        K.statpoints = False
        K.per_stat, K.ev_total = 252, 510
        K._movepools = {}
        K.usage, K.usage_source = None, "rules only"
        team = K.fill_team([{"species": "Garchomp"}, {"species": "Corviknight", "moves": ["Roost"]}],
                           6, random.Random(1))
        assert len(team) == 6 and not sd.validate("gen9ou", team)
        assert team[1]["species"] == "Corviknight" and "Roost" in team[1]["moves"]
        assert all(len(s["moves"]) == 4 and s["item"] and s["ability"] for s in team)
        n1 = K.explore(team, 0, sweep=0, n=8)
        n2 = K.explore(team, 0, sweep=1, n=8)
        assert n1 and n2 and {w for _, w in n1} != {w for _, w in n2}       # rotates
        kinds = " ".join(w for _, w in K.explore(team, 1, sweep=0, n=400))
        for k in ("ability", "move", "item", "spread"):
            assert k in kinds
    appdata.reset()


@needs_showdown
def test_champions_spreads_use_stat_points(cfg):
    from pokelab.autotrain import Knowledge
    K = Knowledge.__new__(Knowledge)
    K.species = {"Garchomp": {"baseStats": {"hp": 108, "atk": 130, "def": 95, "spa": 80, "spd": 85, "spe": 102}}}
    K.statpoints, K.per_stat, K.ev_total = True, 32, 66
    for nature, evs, _ in K.spreads("Garchomp", "physical"):
        assert max(evs.values()) <= 32 and sum(evs.values()) <= 66

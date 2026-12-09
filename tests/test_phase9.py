"""v2.2 bug-fix pass: icons through the API, window error log, library clean-ups."""
from __future__ import annotations

import base64
import sqlite3

import pytest

from pokelab import appapi, appdata, library as L

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40 + b"IEND\xaeB`\x82"


@pytest.fixture
def icondir(tmp_path, monkeypatch):
    monkeypatch.setattr(appdata, "ICON_DIR", tmp_path / "icons")
    monkeypatch.setattr(appdata, "APP_DIR", tmp_path / "app")
    monkeypatch.setattr(appdata, "ICON_STATE", {"error": None, "tried_at": 0.0, "running": False})
    return tmp_path / "icons"


def test_icon_download_is_all_or_nothing(icondir, monkeypatch):
    def broken(url, timeout=60):
        if url.endswith("itemicons-sheet.png"):
            return PNG[:20]                                   # cut off mid-download
        return PNG if url.endswith(".png") else b"BattlePokemonIconIndexes={egg:1};"
    monkeypatch.setattr(appdata, "_get", broken)
    with pytest.raises(ValueError):
        appdata.ensure_icons(log=lambda m: None)
    assert not appdata.icons_ready()
    assert not (icondir / appdata.ICON_SHEET).exists()          # nothing half-written
    assert "incomplete" in appdata.ICON_STATE["error"]

    monkeypatch.setattr(appdata, "_get", lambda url, timeout=60: PNG if url.endswith(".png")
                        else b"BattlePokemonIconIndexes={egg:1};")
    appdata.ensure_icons(log=lambda m: None)
    assert appdata.icons_ready() and appdata.ICON_STATE["error"] is None


def test_icon_sheets_are_served_through_the_api(icondir, monkeypatch):
    icondir.mkdir(parents=True)
    for n in (appdata.ICON_SHEET, appdata.ITEM_SHEET):
        (icondir / n).write_bytes(PNG)
    (icondir / "icon-index.json").write_text("{}")
    monkeypatch.setattr(appdata, "icon_map", lambda: {"species": {"garchomp": 445}, "items": {}})
    st, m = appapi.route("GET", "/api/iconmap", {}, lambda: None)
    assert st == 200 and m["ready"] and m["version"] > 0 and "dir" not in m
    st, r = appapi.route("GET", f"/api/icon-sheet/{appdata.ICON_SHEET}", {}, lambda: None)
    assert base64.b64decode(r["png"]) == PNG
    with pytest.raises(ValueError):                               # only the two sheets, no paths
        appapi.route("GET", "/api/icon-sheet/..%2Fsecret.png", {}, lambda: None)


def test_failed_icons_are_retried_in_the_background(icondir, monkeypatch):
    calls = []
    monkeypatch.setattr(appdata, "ensure_icons", lambda log=None: calls.append(1))
    appdata.ensure_icons_async(min_gap_s=0)
    import time
    for _ in range(50):
        if calls:
            break
        time.sleep(0.02)
    assert calls == [1]
    appdata.ICON_STATE["tried_at"] = time.time()
    appdata.ensure_icons_async(min_gap_s=600)                     # too soon: no new attempt
    time.sleep(0.05)
    assert calls == [1]


def test_window_errors_are_logged(tmp_path, monkeypatch):
    import pokelab.appapi as A
    monkeypatch.setattr(A, "__file__", str(tmp_path / "pokelab" / "appapi.py"))
    st, r = A.route("POST", "/api/client-error", {}, lambda: {
        "kind": "screen", "screen": "training", "message": "x is undefined", "stack": "at Training"})
    assert st == 200
    text = (tmp_path / "data" / "logs" / "ui-errors.log").read_text("utf-8")
    assert "screen=training" in text and "x is undefined" in text


def test_old_tournament_names_are_cleaned_once(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "DB", tmp_path / "library.sqlite")
    con = L.connect()
    con.execute("PRAGMA user_version=0")
    con.execute("INSERT INTO teams (team_key, format, species, source, name) VALUES "
                "('k1','f','[]','replay+tournament','Kaze: 1-1, #None at 𝗡𝗲𝗺𝗲 𝗪𝗲𝗲𝗸𝗹𝘆')")
    con.commit()
    con.close()
    con = L.connect()
    name = con.execute("SELECT name FROM teams WHERE team_key='k1'").fetchone()[0]
    assert name == "Kaze: 1-1 at Neme Weekly"
    assert con.execute("PRAGMA user_version").fetchone()[0] >= 1


def test_battle_formes_from_replays_become_team_species():
    from pokelab.autotrain import Knowledge
    K = Knowledge.__new__(Knowledge)
    K.species = {n: {"baseSpecies": n.split("-")[0]} for n in ("Metagross", "Charizard", "Groudon", "Rotom-Wash")}
    K.pool = {"items": [
        {"name": "Metagrossite", "megaStone": ["Metagross"]},
        {"name": "Charizardite X", "megaStone": ["Charizard"]},
        {"name": "Charizardite Y", "megaStone": ["Charizard"]},
        {"name": "Red Orb", "megaStone": ["Groudon"]},
    ]}
    assert K.team_forme("Metagross-Mega") == ("Metagross", "Metagrossite")
    assert K.team_forme("Charizard-Mega-Y") == ("Charizard", "Charizardite Y")
    assert K.team_forme("Charizard-Mega-X") == ("Charizard", "Charizardite X")
    assert K.team_forme("Groudon-Primal") == ("Groudon", "Red Orb")
    assert K.team_forme("Rotom-Wash-Mega") == (None, None)       # no stone in this format
    assert K.team_forme("Pikachu-Mega") == (None, None)          # not legal at all

"""Export / packed round trips, checked against Showdown's own CLI when present."""
import json
import subprocess

import pytest

from pokelab import teams as teamlib
from conftest import PS_ROOT, needs_showdown


def test_normalize_strips_trailing_space_and_comments():
    raw = "# pokelab: meta\nGreat Tusk @ Leftovers  \r\nAbility: Protosynthesis  \n- Rapid Spin  \n\n\n"
    out = teamlib.normalize_export(raw)
    assert out == "Great Tusk @ Leftovers\nAbility: Protosynthesis\n- Rapid Spin\n"


def test_species_of_handles_nickname_and_gender():
    exp = "Tusky (Great Tusk) (M) @ Leftovers\n- Rapid Spin\n\nGholdengo @ Air Balloon\n- Recover\n"
    assert teamlib.species_of(exp) == ("Great Tusk", "Gholdengo")


def test_load_team_is_content_hashed(team_files, tmp_path):
    t1 = teamlib.load_team(team_files[0])
    p = tmp_path / "copy.txt"
    p.write_text(team_files[0].read_text() + "\n\n   \n")     # whitespace only
    assert teamlib.load_team(p).team_id == t1.team_id
    assert len(t1.species) == 6


def _node(cmd, text, *args):
    r = subprocess.run(["node", "pokemon-showdown", cmd, *args], cwd=str(PS_ROOT),
                       input=text, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@needs_showdown
def test_pack_matches_showdown(team_files):
    """Both packers (poke-env and the fallback) must agree with Showdown."""
    for f in team_files:
        exp = teamlib.normalize_export(f.read_text())
        want = json.loads(_node("json-team", _node("pack-team", exp)))
        for packed in (teamlib.pack(exp), teamlib._pack_fallback(exp)):
            got = json.loads(_node("json-team", packed))
            for a, b in zip(got, want):
                for key in ("species", "item", "ability", "moves", "nature", "evs", "teraType"):
                    assert a.get(key) == b.get(key), (f.name, key, a.get(key), b.get(key))


@needs_showdown
def test_export_json_roundtrip_is_lossless(team_files):
    for f in team_files:
        exp = teamlib.normalize_export(f.read_text())
        again = teamlib.normalize_export(_node("export-team", _node("json-team", exp)))
        assert again == exp, f.name


@needs_showdown
def test_validate_cached(team_files):
    t = teamlib.load_team(team_files[0])
    teamlib._VALIDATION_CACHE.clear()
    ok, msg = teamlib.validate(t, "gen9ou", PS_ROOT)
    assert ok, msg
    assert len(teamlib._VALIDATION_CACHE) == 1
    assert teamlib.validate(t, "gen9ou", PS_ROOT) == (ok, msg)

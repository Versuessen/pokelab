"""Small pure functions: feature mapping, Metamon formats, capability counting, config."""
from pokelab.capabilities import count_uses
from pokelab.config import Config
from pokelab.engines import foulplay_required_feature, metamon_gen_tier


def test_foulplay_feature():
    # gen9 WITHOUT tera was v13's silent bug: the right feature is terastallization
    assert foulplay_required_feature("gen9ou") == "terastallization"
    assert foulplay_required_feature("gen9championsou") == "champions"
    assert foulplay_required_feature("gen4ou") == "gen4"


def test_metamon_formats():
    assert metamon_gen_tier("gen9ou") == (9, "ou")
    assert metamon_gen_tier("gen1ubers") == (1, "ubers")
    assert metamon_gen_tier("gen9championsou") is None
    assert metamon_gen_tier("gen9ru") is None


def test_count_uses():
    log = ["|-terastallize|p1a: Great Tusk|Ground", "|-terastallize|p2a: Gholdengo|Fairy",
           "|-mega|p2a: Abomasnow|Abomasnow|Abomasite",
           "|-start|p1a: Snorlax|Dynamax", "|move|p1a: Great Tusk|Rapid Spin|p2a: X"]
    assert count_uses(log, "tera", "p1") == 1
    assert count_uses(log, "mega", "p2") == 1 and count_uses(log, "mega", "p1") == 0
    assert count_uses(log, "dynamax", "p1") == 1


def test_scratch_config_never_writes(tmp_path, monkeypatch):
    import pokelab.config as c
    monkeypatch.setattr(c, "ROOT", tmp_path)
    cfg = Config({"a": 1}, None)
    assert cfg.save() is None
    assert not (tmp_path / "config").exists()
    out = cfg.save(tmp_path / "x.yaml")
    assert out and out.exists()

"""v2.5 pre: team names for Discord status (strategy-aware namer)."""
from __future__ import annotations

import pytest

from pokelab import appdata, teamname

T={}
T['inc']='''Incineroar @ Sitrus Berry
Ability: Intimidate
- Fake Out
- Parting Shot
- Flare Blitz
- Knock Off

Flutter Mane @ Booster Energy
Ability: Protosynthesis
- Moonblast
- Shadow Ball
- Icy Wind
- Protect

Landorus-Therian @ Life Orb
Ability: Intimidate
- Stomping Tantrum
- Rock Slide
- U-turn
- Protect

Ogerpon-Hearthflame @ Hearthflame Mask
Ability: Mold Breaker
- Ivy Cudgel
- Follow Me
- Horn Leech
- Spiky Shield

Raging Bolt @ Choice Specs
Ability: Protosynthesis
- Thunderclap
- Draco Meteor
- Electroweb
- Thunderbolt

Urshifu-Rapid-Strike @ Focus Sash
Ability: Unseen Fist
- Surging Strikes
- Close Combat
- Aqua Jet
- Detect'''
T['rilla']='''Rillaboom @ Miracle Seed
Ability: Grassy Surge
- Fake Out
- Grassy Glide
- Wood Hammer
- U-turn

Chi-Yu @ Choice Specs
Ability: Beads of Ruin
- Heat Wave
- Dark Pulse
- Overheat
- Snarl

Amoonguss @ Rocky Helmet
Ability: Regenerator
- Rage Powder
- Spore
- Pollen Puff
- Protect

Tornadus @ Covert Cloak
Ability: Prankster
- Tailwind
- Bleakwind Storm
- Taunt
- Protect'''
T['kang']='''Kangaskhan @ Kangaskhanite
Ability: Scrappy
- Fake Out
- Double-Edge
- Sucker Punch
- Protect

Incineroar @ Sitrus Berry
Ability: Intimidate
- Fake Out
- Parting Shot
- Flare Blitz
- Knock Off

Garchomp @ Life Orb
Ability: Rough Skin
- Earthquake
- Dragon Claw
- Rock Slide
- Protect'''
T['tr']='''Hatterene @ Focus Sash
Ability: Magic Bounce
- Trick Room
- Expanding Force
- Dazzling Gleam
- Protect

Indeedee-F @ Psychic Seed
Ability: Psychic Surge
- Follow Me
- Helping Hand
- Psychic
- Protect

Torkoal @ Charcoal
Ability: Drought
- Eruption
- Heat Wave
- Earth Power
- Protect

Ursaluna @ Flame Orb
Ability: Guts
- Facade
- Headlong Rush
- Earthquake
- Protect'''
T['rain']='''Pelipper @ Damp Rock
Ability: Drizzle
- Hurricane
- Weather Ball
- Tailwind
- Protect

Barraskewda @ Choice Band
Ability: Swift Swim
- Liquidation
- Close Combat
- Aqua Jet
- Psychic Fangs

Archaludon @ Assault Vest
Ability: Stamina
- Electro Shot
- Draco Meteor
- Flash Cannon
- Body Press'''
T['ou']='''Great Tusk @ Booster Energy
Ability: Protosynthesis
- Rapid Spin
- Headlong Rush
- Ice Spinner
- Bulk Up

Kingambit @ Leftovers
Ability: Supreme Overlord
- Swords Dance
- Kowtow Cleave
- Sucker Punch
- Iron Head

Gholdengo @ Choice Scarf
Ability: Good as Gold
- Make It Rain
- Shadow Ball
- Trick
- Nasty Plot

Dragapult @ Heavy-Duty Boots
Ability: Infiltrator
- Dragon Darts
- U-turn
- Will-O-Wisp
- Hex

Ting-Lu @ Leftovers
Ability: Vessel of Ruin
- Stealth Rock
- Spikes
- Ruination
- Whirlwind'''


EXPECT = {
    "inc": ("gen9vgc2025regh", "Incineroar Fake Out Pivot"),
    "rilla": ("gen9vgc2025regh", "Rillaboom Grassy Glide Pivot"),
    "kang": ("gen9championsvgc2026regmd", "Mega Kangaskhan Parental Bond Sweeper"),
    "tr": ("gen9vgc2025regh", "Hatterene Trick Room Setter"),
    "rain": ("gen9vgc2025regh", "Pelipper Drizzle Setter"),
    "ou": ("gen9ou", "Kingambit Supreme Overlord Sweeper"),
}


@pytest.mark.parametrize("key", sorted(EXPECT))
def test_team_names(key):
    fmt, want = EXPECT[key]
    r = teamname.team_name(fmt, appdata.import_text(T[key]), use_meta=False)
    assert r["name"] == want


def test_amoonguss_redirector_with_sweepers():
    team = appdata.import_text("""Amoonguss @ Rocky Helmet
Ability: Regenerator
- Rage Powder
- Spore
- Pollen Puff
- Protect

Volcarona @ Leftovers
Ability: Flame Body
- Quiver Dance
- Heat Wave
- Giga Drain
- Protect

Gholdengo @ Leftovers
Ability: Good as Gold
- Nasty Plot
- Make It Rain
- Shadow Ball
- Protect""")
    assert teamname.team_name("gen9vgc2025regh", team, use_meta=False)["name"] == \
        "Amoonguss Rage Powder Redirector"


def test_meta_preference_keeps_own_set():
    facts = appdata.call(op="namefacts", format="gen9vgc2025regh",
                         sets=appdata.import_text(T["rilla"]))["facts"]
    r = teamname.name_from_facts(facts, True, prefer="Amoonguss")
    assert r["name"] == "Amoonguss Rage Powder Redirector" and r["source"] == "meta"
    # a meta hint for a Pokemon the team plainly does not build around is ignored
    r = teamname.name_from_facts(facts, True, prefer="Tornadus")
    assert r["source"] == "model"


def test_cache_and_empty():
    s = appdata.import_text(T["kang"])
    a = teamname.team_name("gen9championsvgc2026regmd", s, use_meta=False)
    assert teamname.team_name("gen9championsvgc2026regmd", s, use_meta=False) is a
    assert teamname.team_name("gen9ou", [])["name"] == ""

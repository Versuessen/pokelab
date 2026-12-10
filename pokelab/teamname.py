"""A short name for a team that says what it is trying to do.

"Incineroar Fake Out Pivot", "Mega Kangaskhan Parental Bond Sweeper",
"Amoonguss Rage Powder Redirector", "Pelipper Drizzle Setter".

The name is <key Pokémon> <signature> <role>:

1. Every Pokémon gets candidate roles from its set (moves, ability, item and
   the forme it battles as, so a Mega Stone counts as the Mega's ability).
   Each role has a score, adjusted by the team around it: a Trick Room setter
   scores higher with slow teammates, a rain setter with Swift Swim users, a
   redirector with set-up sweepers it can protect.
2. The key Pokémon is the one whose best role scores highest, plus a bonus for
   a Mega (one per team, built around) and for raw offence.
3. The signature is the word that best names how that Pokémon does its role:
   a move that only a few species learn (Wicked Blow), a move that works with
   its own ability (Grassy Glide with Grassy Surge), a defining ability
   (Parental Bond, Drizzle), or the role's own move (Fake Out, Rage Powder).

The library speeds this up and keeps names consistent with the meta: when a
team shares five of six Pokémon with downloaded meta teams, the Pokémon those
teams are built around is used as the key (its role and signature still come
from this team's own set). Names are cached by set, so re-naming a training
every few seconds costs nothing.

Heuristics, written as plain tables so they are easy to read and change.
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import Counter

SETUP_WORDS = {"atk", "spa", "spe"}
SPREAD_TARGETS = {"allAdjacentFoes", "allAdjacent"}
PIVOT_MOVES = {"uturn", "voltswitch", "flipturn", "partingshot", "teleport", "chillyreception",
               "shedtail", "batonpass"}
REDIRECT = {"ragepowder", "followme", "spotlight", "allyswitch"}
SPEED_CONTROL = {"icywind", "electroweb", "thunderwave", "scaryface", "glare", "nuzzle",
                 "bulldoze", "rocktomb", "stickyweb", "cottonspore", "stringshot"}
SUPPORT = {"helpinghand", "wideguard", "quickguard", "reflect", "lightscreen", "auroraveil",
           "coaching", "decorate", "pollenpuff", "lifedew", "healpulse", "spore", "sleeppowder",
           "willowisp", "encore", "taunt", "snarl", "faketears", "haze", "yawn"}
HAZARDS = {"stealthrock", "spikes", "toxicspikes", "stickyweb", "stoneaxe", "ceaselessedge"}
REMOVAL = {"rapidspin", "defog", "mortalspin", "tidyup", "courtchange"}
WEATHER_ABILITIES = {"Drizzle": "rain", "Drought": "sun", "Orichalcum Pulse": "sun",
                     "Desolate Land": "sun", "Primordial Sea": "rain", "Sand Stream": "sand",
                     "Snow Warning": "snow", "Sand Spit": "sand"}
WEATHER_MOVES = {"raindance": "rain", "sunnyday": "sun", "sandstorm": "sand", "snowscape": "snow",
                 "chillyreception": "snow", "hail": "snow"}
WEATHER_ABUSER_ABILITIES = {
    "rain": {"Swift Swim", "Rain Dish", "Dry Skin", "Hydration"},
    "sun": {"Chlorophyll", "Solar Power", "Protosynthesis", "Harvest", "Flower Gift"},
    "sand": {"Sand Rush", "Sand Force"},
    "snow": {"Slush Rush", "Ice Body", "Ice Face"},
}
WEATHER_ABUSER_MOVES = {"rain": {"weatherball", "electroshot", "hurricane", "thunder"},
                        "sun": {"solarbeam", "solarblade", "weatherball"},
                        "sand": {"weatherball", "shoreup"}, "snow": {"auroraveil", "blizzard"}}
TERRAIN_ABILITIES = {"Grassy Surge": "grassy", "Psychic Surge": "psychic",
                     "Electric Surge": "electric", "Misty Surge": "misty",
                     "Hadron Engine": "electric", "Seed Sower": "grassy"}
TERRAIN_MOVES = {"grassy": {"grassyglide", "floralhealing"}, "psychic": {"expandingforce"},
                 "electric": {"risingvoltage"}, "misty": {"mistyexplosion"}}
OFFENSIVE_ABILITIES = {"Parental Bond", "Huge Power", "Pure Power", "Aerilate", "Pixilate",
                       "Refrigerate", "Galvanize", "Tough Claws", "Adaptability", "Sheer Force",
                       "Unseen Fist", "Gorilla Tactics", "Sharpness", "Strong Jaw", "Iron Fist",
                       "Technician", "Skill Link", "Mold Breaker", "Protean", "Libero",
                       "Speed Boost", "Moxie", "Supreme Overlord", "Beast Boost", "Quark Drive",
                       "Protosynthesis", "Download", "Hustle", "Water Bubble", "Steelworker",
                       "Transistor", "Dragon's Maw", "Punk Rock", "Mega Launcher", "Sniper",
                       "Analytic", "Tinted Lens", "Contrary", "Unburden", "Swift Swim",
                       "Chlorophyll", "Sand Rush", "Slush Rush", "Solar Power", "Sand Force", "Guts",
                       "Toxic Boost", "Flare Boost", "Orichalcum Pulse", "Hadron Engine",
                       "Sword of Ruin", "Beads of Ruin", "Gale Wings", "Magic Guard"}
SUPPORT_ABILITIES = {"Intimidate", "Friend Guard", "Prankster", "Regenerator", "Good as Gold"}
BREAK_ITEMS = {"Choice Band", "Choice Specs", "Life Orb"}
DEFENSIVE_ITEMS = {"Leftovers", "Heavy-Duty Boots", "Rocky Helmet", "Assault Vest", "Eviolite",
                   "Black Sludge", "Sitrus Berry"}

_cache: dict[str, dict] = {}
_cache_lock = threading.Lock()


def _offense(f: dict) -> int:
    bs = f.get("baseStats") or {}
    return max(bs.get("atk", 0), bs.get("spa", 0))


def _is_setup(m: dict) -> bool:
    if m.get("category") != "Status":
        return False
    b = m.get("selfBoost") or (m.get("boosts") if m.get("target") == "self" else None) or {}
    return any(b.get(k, 0) > 0 for k in SETUP_WORDS)


def _attacks(f: dict) -> list[tuple[str, dict]]:
    return [(k, m) for k, m in (f.get("moves") or {}).items() if m.get("category") != "Status"]


def _signature_attack(f: dict) -> str | None:
    """A move few species learn (Wicked Blow, Surging Strikes), strongest first."""
    sig = [(m.get("learners") or 999, -(m.get("basePower") or 0), m["name"])
           for _, m in _attacks(f) if 0 < (m.get("learners") or 999) <= 3]
    return min(sig)[2] if sig else None


def _rare_ability(f: dict) -> bool:
    """Parental Bond, Beads of Ruin, Unseen Fist: held by very few species."""
    return 0 < (f.get("abilityHolders") or 99) <= 3


WEATHER_SPEED = {"Swift Swim": "rain", "Chlorophyll": "sun", "Sand Rush": "sand", "Slush Rush": "snow",
                 "Solar Power": "sun", "Sand Force": "sand", "Protosynthesis": "sun"}


def _synergy_move(f: dict, team: "TeamFacts") -> str | None:
    """A move that works with its own ability or the team's weather/terrain."""
    mv = f.get("moves") or {}
    terrain = TERRAIN_ABILITIES.get(f.get("ability"))
    if terrain:
        for k in TERRAIN_MOVES[terrain]:
            if k in mv:
                return mv[k]["name"]
    for w in team.weathers:
        for k in WEATHER_ABUSER_MOVES.get(w, ()):
            if k in mv and mv[k].get("category") != "Status":
                return mv[k]["name"]
    for k in ("expandingforce", "grassyglide", "risingvoltage"):
        if k in mv and any(TERRAIN_ABILITIES.get(o.get("ability")) and k in TERRAIN_MOVES[TERRAIN_ABILITIES[o.get("ability")]]
                           for o in team.facts):
            return mv[k]["name"]
    return None


def _strongest(f: dict, spread: bool = False) -> str | None:
    best = None
    for _, m in _attacks(f):
        if spread and m.get("target") not in SPREAD_TARGETS:
            continue
        bp = (m.get("basePower") or 0) * (1.0 if m.get("type") in (f.get("types") or ()) else 0.67)
        if best is None or bp > best[0]:
            best = (bp, m["name"])
    return best[1] if best else None


class TeamFacts:
    def __init__(self, facts: list[dict], doubles: bool):
        self.facts = [f for f in facts if f]
        self.doubles = doubles
        self.weathers: set[str] = set()
        for f in self.facts:
            if f.get("ability") in WEATHER_ABILITIES:
                self.weathers.add(WEATHER_ABILITIES[f["ability"]])
            for k in f.get("moves") or {}:
                if k in WEATHER_MOVES:
                    self.weathers.add(WEATHER_MOVES[k])
        self.trick_room = any("trickroom" in (f.get("moves") or {}) for f in self.facts)
        self.sweepers = sum(1 for f in self.facts if any(_is_setup(m) for m in (f.get("moves") or {}).values()))

    def abusers(self, weather: str) -> int:
        n = 0
        for f in self.facts:
            if f.get("ability") in WEATHER_ABUSER_ABILITIES.get(weather, ()):
                n += 1
            elif any(k in (f.get("moves") or {}) for k in WEATHER_ABUSER_MOVES.get(weather, ())):
                n += 1
        return n

    def slow(self, me: dict) -> int:
        return sum(1 for f in self.facts if f is not me and (f.get("baseStats") or {}).get("spe", 100) <= 60)


def roles(f: dict, team: TeamFacts) -> list[tuple[float, str, str]]:
    """(score, signature, role) candidates for one Pokémon, best first."""
    mv = f.get("moves") or {}
    ab, item = f.get("ability") or "", f.get("item") or ""
    off = _offense(f)
    d = team.doubles
    out: list[tuple[float, str, str]] = []
    sig_attack = _signature_attack(f)
    synergy = _synergy_move(f, team)

    red = [k for k in ("ragepowder", "followme") if k in mv]
    if red and d:
        out.append((7 + 1.5 * min(team.sweepers, 2) + (2 if team.trick_room else 0), mv[red[0]]["name"], "Redirector"))

    if ab in ("Shadow Tag", "Arena Trap", "Magnet Pull"):
        out.append((6, ab, "Trapper"))

    if "trickroom" in mv:
        out.append((7 + min(team.slow(f), 4), "Trick Room", "Setter"))

    if ab in WEATHER_ABILITIES:
        w = WEATHER_ABILITIES[ab]
        out.append((5 + 2 * min(team.abusers(w), 3), ab, "Setter"))
    else:
        for k, w in WEATHER_MOVES.items():
            if k in mv:
                out.append((3 + 2 * min(team.abusers(w), 3), mv[k]["name"], "Setter"))

    if "tailwind" in mv:
        out.append((5 if d else 3, "Tailwind", "Setter"))

    setup = [m for m in mv.values() if _is_setup(m)]
    weather_speed = WEATHER_SPEED.get(ab) in team.weathers
    offensive_ab = ab in OFFENSIVE_ABILITIES
    if setup or (offensive_ab and off >= 100):
        s = 5 + max(0, off - 100) / 20 + (2 if f.get("mega") and offensive_ab else 0) \
            + (2.5 if weather_speed else 0)
        if offensive_ab and (f.get("mega") or weather_speed or _rare_ability(f) or not setup):
            sig = ab
        else:
            sig = setup[0]["name"] if setup else ab
        fast = (f.get("baseStats") or {}).get("spe", 0) >= 90 or team.trick_room or weather_speed
        role = "Sweeper" if setup or f.get("mega") or fast else "Attacker"
        if team.trick_room and f.get("minSpeed") and not setup:
            role, s = "Trick Room Sweeper", s + 1.5
        out.append((s if setup or f.get("mega") or weather_speed else s - 1.5, sig, role))

    piv = [k for k in mv if k in PIVOT_MOVES]
    if piv:
        s = 4.5 + (2 if "fakeout" in mv and d else 0) + (2.5 if ab == "Intimidate" else 0) \
            + (1 if ab == "Regenerator" else 0) + (1.5 if synergy else 0)
        sig = synergy or ("Fake Out" if "fakeout" in mv and d else None) or sig_attack or mv[piv[0]]["name"]
        out.append((s, sig, "Pivot"))

    if item in BREAK_ITEMS or (off >= 110 and len(_attacks(f)) >= 3 and (offensive_ab or sig_attack)):
        s = 4 + max(0, off - 100) / 25 + (1 if item in BREAK_ITEMS else 0) + (1 if sig_attack else 0)
        sig = sig_attack or (ab if _rare_ability(f) and offensive_ab else None) or synergy \
            or (ab if ab in OFFENSIVE_ABILITIES else None) or _strongest(f) or item
        out.append((s, sig, "Wallbreaker"))
    if item == "Choice Scarf":
        out.append((3.5 + max(0, off - 100) / 20, sig_attack or _strongest(f) or "Choice Scarf", "Scarfer"))

    spread = [m for m in mv.values() if m.get("target") in SPREAD_TARGETS and (m.get("basePower") or 0) >= 60]
    if d and spread:
        s = 3.5 + max(0, off - 100) / 20 + (1 if len(spread) >= 2 else 0)
        out.append((s, synergy or _strongest(f, spread=True), "Spreader"))

    if "fakeout" in mv and d:
        out.append((3 + (1.5 if ab == "Intimidate" else 0), "Fake Out", "Support"))
    if ab == "Intimidate" and not piv:
        out.append((3, "Intimidate", "Support"))
    sc = [k for k in mv if k in SPEED_CONTROL]
    if sc:
        out.append((3, mv[sc[0]]["name"], "Speed Control"))
    hz = [k for k in mv if k in HAZARDS]
    if hz and not d:
        out.append((3.5 + 0.5 * len(hz), mv[hz[0]]["name"], "Setter"))
    rm = [k for k in mv if k in REMOVAL]
    if rm and not d:
        out.append((3, mv[rm[0]]["name"], "Remover"))
    heal = [m for m in mv.values() if m.get("heal") and m.get("category") == "Status"]
    if heal and (item in DEFENSIVE_ITEMS or ab in SUPPORT_ABILITIES) and off < 110:
        out.append((3.5, heal[0]["name"], "Wall"))
    sup = [k for k in mv if k in SUPPORT]
    if sup:
        out.append((2.5, ab if ab in ("Prankster", "Friend Guard") else mv[sup[0]]["name"], "Support"))
    strongest = sig_attack or synergy or _strongest(f)
    if strongest:
        out.append((1 + max(0, off - 80) / 30, strongest, "Attacker"))
    if not out:
        out.append((0.5, ab or item or "", "Support"))
    out.sort(key=lambda r: -r[0])
    return out


def display_species(f: dict) -> str:
    name = f.get("species") or ""
    if f.get("mega"):
        base = f.get("baseSpecies") or name.split("-")[0]
        suffix = name[len(base) + len("-Mega"):].strip("-") if name.startswith(base + "-Mega") else ""
        return f"Mega {base}" + (f" {suffix}" if suffix else "")
    return name


def sprite_id(species: str) -> str:
    """Showdown's sprite file name: 'Charizard-Mega-Y' -> 'charizard-megay'."""
    base, _, forme = (species or "").partition("-")
    tid = lambda x: "".join(c for c in x.lower() if c.isalnum())
    return tid(base) + (f"-{tid(forme)}" if forme else "")


def _centrality(f: dict, best: tuple[float, str, str], mega_bonus: float = 5.0,
                ev: dict | None = None, mean_impact: float = 0.0) -> float:
    c = best[0] + (mega_bonus if f.get("mega") else 0) + max(0, _offense(f) - 100) / 40
    if ev:
        # What the battles showed: a Pokémon that is rarely brought is not the
        # centre of the team; one that takes KOs and deals damage is.
        c -= 4 * (1 - min(1.0, ev.get("brought", 1.0)))
        c += max(-1.5, min(2.5, 2.5 * (ev.get("impact", mean_impact) - mean_impact)))
    return c


def _base_of(f: dict) -> str:
    return f.get("baseSpecies") or (f.get("species") or "").split("-")[0]


def _mega_bonuses(facts: list[dict], evidence: dict | None) -> dict[str, float]:
    """One Mega per battle: with several Mega Stones, the full bonus goes to the
    one that Mega Evolved most in the battles (or, without battles, to all)."""
    megas = [f for f in facts if f.get("mega")]
    if len(megas) <= 1 or not evidence:
        return {_base_of(f): 5.0 for f in megas}
    counts = {_base_of(f): (evidence.get(_base_of(f)) or {}).get("mega", 0) for f in megas}
    top = max(counts.values())
    if top <= 0:
        return {b: 5.0 for b in counts}
    return {b: 5.0 if n == top else 5.0 * n / top * 0.5 for b, n in counts.items()}


def archetype(team: "TeamFacts") -> str | None:
    """A one- or two-word label for the whole team: Rain, Trick Room, Hyper Offense…"""
    for w, word in (("rain", "Rain"), ("sun", "Sun"), ("sand", "Sand"), ("snow", "Snow")):
        if w in team.weathers and team.abusers(w) >= 1:
            return word
    if team.trick_room and sum(1 for f in team.facts if (f.get("baseStats") or {}).get("spe", 100) <= 60) >= 2:
        return "Trick Room"
    if team.doubles and any("tailwind" in (f.get("moves") or {}) for f in team.facts):
        fast_attackers = sum(1 for f in team.facts if _offense(f) >= 100)
        if fast_attackers >= 3:
            return "Tailwind"
    terr = {TERRAIN_ABILITIES[f["ability"]] for f in team.facts if f.get("ability") in TERRAIN_ABILITIES}
    for t in terr:
        if any(k in (f.get("moves") or {}) for f in team.facts for k in TERRAIN_MOVES[t]):
            return f"{t.title()} Terrain"
    off = sum(1 for f in team.facts if _offense(f) >= 110 and len(_attacks(f)) >= 3)
    walls = sum(1 for f in team.facts if any(m.get("heal") and m.get("category") == "Status"
                                             for m in (f.get("moves") or {}).values()))
    if not team.doubles and walls >= 3 and off <= 1:
        return "Stall"
    if off >= max(4, len(team.facts) - 1):
        return "Hyper Offense"
    if team.sweepers >= 2:
        return "Setup Offense"
    return "Balance" if walls >= 2 else "Bulky Offense" if off <= 2 else "Offense"


def name_from_facts(facts: list[dict], doubles: bool, prefer: str | None = None,
                    evidence: dict | None = None) -> dict:
    team = TeamFacts(facts, doubles)
    ranked = []
    bonus = _mega_bonuses(team.facts, evidence)
    impacts = [e.get("impact", 0) for e in (evidence or {}).values()]
    mean_impact = sum(impacts) / len(impacts) if impacts else 0.0
    for f in team.facts:
        best = roles(f, team)[0]
        ev = (evidence or {}).get(_base_of(f))
        ranked.append((_centrality(f, best, bonus.get(_base_of(f), 5.0), ev, mean_impact), f, best))
    if not ranked:
        return {"name": "", "key": None, "signature": None, "role": None, "source": "empty", "archetype": None}
    ranked.sort(key=lambda r: -r[0])
    source = "model"
    pick = ranked[0]
    if prefer:
        hit = [r for r in ranked if r[1].get("baseSpecies") == prefer or r[1].get("species") == prefer]
        # the meta's choice wins unless this team plainly builds around something else
        if hit and hit[0][0] >= ranked[0][0] - 2.5:
            pick, source = hit[0], "meta"
    _, f, (score, sig, role) = pick
    words = [display_species(f)]
    if sig and sig.lower() not in words[0].lower():
        words.append(sig)
    words.append(role)
    return {"name": " ".join(w for w in words if w), "key": f.get("baseSpecies") or f.get("species"),
            "archetype": archetype(team), "evidence": bool(evidence),
            "species": display_species(f), "sprite": sprite_id(f.get("species") or ""), "signature": sig, "role": role, "source": source,
            "ranking": [{"species": display_species(r[1]), "score": round(r[0], 2),
                         "role": f"{r[2][1]} {r[2][2]}"} for r in ranked]}


def _fingerprint(fmt: str, sets: list[dict]) -> str:
    slim = [{k: s.get(k) for k in ("species", "item", "ability", "moves")} for s in sets]
    return hashlib.sha1((fmt + json.dumps(slim, sort_keys=True)).encode()).hexdigest()


def is_doubles(fmt: str, game_type: str | None = None) -> bool:
    if game_type:
        return game_type == "doubles"
    f = fmt.lower()
    return "doubles" in f or "vgc" in f or "2v2" in f


def team_name(fmt: str, sets: list[dict], game_type: str | None = None, use_meta: bool = True,
              evidence: dict | None = None) -> dict:
    """Name a team. Cached by set; uses the library's meta teams when they match,
    and the training's battles (evidence: per base species brought share,
    impact, Mega Evolutions) when there are some."""
    sets = [s for s in sets or [] if s and s.get("species")]
    if not sets:
        return {"name": "", "key": None, "source": "empty", "archetype": None}
    fp = _fingerprint(fmt, sets) + (json.dumps(evidence, sort_keys=True) if evidence else "")
    with _cache_lock:
        if fp in _cache:
            return _cache[fp]
    from . import appdata
    facts = appdata.call(op="namefacts", format=fmt, sets=sets)["facts"]
    prefer = None
    if use_meta:
        try:
            prefer = meta_key(fmt, [s["species"] for s in sets])
        except Exception:
            prefer = None
    out = name_from_facts(facts, is_doubles(fmt, game_type), prefer, evidence)
    with _cache_lock:
        if len(_cache) > 4000:
            _cache.clear()
        _cache[fp] = out
    return out


# ------------------------------------------------------------------ meta names
def _base(sp: str) -> str:
    return (sp or "").split("-Mega")[0]


def library_sets(d: dict) -> list[dict]:
    """Sets of a library team: complete sets when known, else what replays revealed."""
    if d.get("sets"):
        return d["sets"]
    out = []
    for sp in d.get("species") or []:
        rev = (d.get("revealed") or {}).get(sp) or {}
        pick = lambda kind: max((rev.get(kind) or {}).items(), key=lambda kv: kv[1], default=(None, 0))[0]
        out.append({"species": sp, "item": pick("item") or "", "ability": pick("ability") or "",
                    "moves": sorted(rev.get("move") or {}, key=lambda m: -(rev["move"][m]))[:4]})
    return out


def name_library(fmt: str, limit: int = 300, log=lambda m: None) -> int:
    """Name the most played meta teams of a format and store the names (runs in
    the background after the library refreshes). Returns how many were named."""
    from . import library
    con = library.connect()
    try:
        con.execute("CREATE TABLE IF NOT EXISTS team_names (team_key TEXT PRIMARY KEY, format TEXT, "
                    "species TEXT, name TEXT, key_species TEXT, role TEXT, plays INTEGER, at INTEGER)")
        done = {r[0] for r in con.execute("SELECT team_key FROM team_names WHERE format=?", (fmt,))}
        rows = con.execute(
            "SELECT t.team_key, COUNT(a.replay_id) n FROM teams t LEFT JOIN appear a ON a.team_key=t.team_key "
            "WHERE t.format=? GROUP BY t.team_key ORDER BY n DESC LIMIT ?", (fmt, int(limit))).fetchall()
    finally:
        con.close()
    named = 0
    import time
    for key, plays in rows:
        if key in done:
            continue
        try:
            d = library.team(key)
            r = team_name(fmt, library_sets(d), use_meta=False)
        except Exception as e:
            log(f"[names] {key}: {e}")
            continue
        if not r.get("name"):
            continue
        con = library.connect()
        try:
            con.execute("INSERT OR REPLACE INTO team_names VALUES (?,?,?,?,?,?,?,?)",
                        (key, fmt, json.dumps(d["species"]), r["name"], r["key"], r["role"],
                         int(plays or 0), int(time.time())))
            con.commit()
        finally:
            con.close()
        named += 1
    return named


def name_library_async(fmt: str) -> None:
    threading.Thread(target=lambda: _safe(name_library, fmt), daemon=True,
                     name=f"teamnames-{fmt}").start()


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception:
        pass


def meta_key(fmt: str, species: list[str], min_shared: int = 5) -> str | None:
    """The Pokémon meta teams sharing 5+ of these Pokémon are built around."""
    from . import library
    mine = {_base(s) for s in species}
    if len(mine) < min_shared:
        return None
    con = library.connect()
    try:
        has = con.execute("SELECT name FROM sqlite_master WHERE name='team_names'").fetchone()
        if not has:
            return None
        votes: Counter = Counter()
        for sp_json, key, plays in con.execute(
                "SELECT species, key_species, plays FROM team_names WHERE format=?", (fmt,)):
            theirs = {_base(s) for s in json.loads(sp_json)}
            if len(mine & theirs) >= min_shared and _base(key) in mine:
                votes[_base(key)] += 1 + (plays or 0)
    finally:
        con.close()
    return votes.most_common(1)[0][0] if votes else None


def library_names(fmt: str, keys: list[str]) -> dict[str, str]:
    from . import library
    con = library.connect()
    try:
        if not con.execute("SELECT name FROM sqlite_master WHERE name='team_names'").fetchone():
            return {}
        q = ",".join("?" * len(keys))
        return {k: n for k, n in con.execute(
            f"SELECT team_key, name FROM team_names WHERE format=? AND team_key IN ({q})", [fmt, *keys])}
    finally:
        con.close()

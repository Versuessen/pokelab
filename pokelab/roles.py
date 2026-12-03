"""Role tagging and archetype classification. Simple, explicit, unit-tested.

Inputs are Showdown JSON sets ({species, item, ability, moves, ...}) plus
species/move facts from the installed simulator (DexCache). Rules are plain
lists so anyone can read and change them; they are heuristics, labelled as
such in every report, not ground truth.
"""
from __future__ import annotations

from collections import Counter

HAZARD_SET = {"stealthrock", "spikes", "toxicspikes", "stickyweb", "stoneaxe", "ceaselessedge"}
HAZARD_REMOVAL = {"rapidspin", "defog", "mortalspin", "tidyup", "courtchange"}
PIVOT = {"uturn", "voltswitch", "flipturn", "partingshot", "teleport", "chillyreception",
         "shedtail", "batonpass"}
SPEED_CONTROL_MOVES = {"thunderwave", "icywind", "stickyweb", "trickroom", "tailwind",
                       "electroweb", "glare", "nuzzle", "bulldoze", "rocktomb"}
CLERIC = {"healbell", "aromatherapy", "wish", "lunarblessing"}
PHAZE = {"whirlwind", "roar", "dragontail", "circlethrow", "haze", "clearsmog", "yawn"}
SCREENS = {"reflect", "lightscreen", "auroraveil"}
WEATHER_MOVES = {"raindance": "rain", "sunnyday": "sun", "sandstorm": "sand",
                 "snowscape": "snow", "chillyreception": "snow"}
WEATHER_ABILITIES = {"drizzle": "rain", "drought": "sun", "orichalcumpulse": "sun",
                     "sandstream": "sand", "snowwarning": "snow"}
WEATHER_ABUSERS = {
    "rain": {"swiftswim", "raindish", "dryskin", "hydration"},
    "sun": {"chlorophyll", "solarpower", "protosynthesis", "harvest", "leafguard"},
    "sand": {"sandrush", "sandforce", "sandveil"},
    "snow": {"slushrush", "icebody", "snowcloak"},
}
WEATHER_MOVE_ABUSERS = {"rain": {"weatherball", "electroshot", "hurricane", "thunder"},
                        "sun": {"solarbeam", "solarblade", "weatherball", "growth"},
                        "sand": {"weatherball", "shoreup"},
                        # Blizzard alone is not a snow team (Kyurem runs it anywhere)
                        "snow": {"auroraveil"}}
OFFENSIVE_ITEMS = {"choiceband", "choicespecs", "choicescarf", "lifeorb", "boosterenergy",
                   "focussash", "weaknesspolicy", "expertbelt", "loadeddice", "whiteherb",
                   "throatspray", "clearamulet"}
WALLBREAK_ITEMS = {"choiceband", "choicespecs", "lifeorb"}
DEFENSIVE_ITEMS = {"leftovers", "heavydutyboots", "rockyhelmet", "assaultvest", "eviolite",
                   "blacksludge", "covertcloak", "redcard", "shedshell"}

ARCHETYPES = ("rain", "sun", "sand", "snow", "trick room", "stall", "hyper offense",
              "balance", "bulky offense")


def to_id(s: str | None) -> str:
    return "".join(c for c in (s or "").lower() if c.isalnum())


class DexCache:
    """Memoized species/move facts from the simulator (via ShowdownTools)."""

    def __init__(self, sd, fmt: str):
        self.sd, self.fmt = sd, fmt
        self._species: dict = {}
        self._moves: dict = {}

    def species(self, name: str) -> dict:
        if name not in self._species:
            self._species.update(self.sd.species(self.fmt, [name]))
        return self._species.get(name) or {}

    def move(self, name: str) -> dict:
        if name not in self._moves:
            self._moves.update(self.sd.moves(self.fmt, [name]))
        return self._moves.get(name) or {}

    def prefetch(self, species: list[str], moves: list[str]) -> None:
        sp = [s for s in set(species) if s not in self._species]
        mv = [m for m in set(moves) if m not in self._moves]
        if sp:
            self._species.update(self.sd.species(self.fmt, sp))
        if mv:
            self._moves.update(self.sd.moves(self.fmt, mv))


def mon_roles(s: dict, dex: DexCache) -> set[str]:
    moves = {to_id(m) for m in s.get("moves") or []}
    item, ability = to_id(s.get("item")), to_id(s.get("ability"))
    infos = [dex.move(m) for m in moves]
    attacks = [m for m in infos if m and m.get("category") != "Status"]
    roles: set[str] = set()
    if moves & HAZARD_SET:
        roles.add("hazard_setter")
    if moves & HAZARD_REMOVAL:
        roles.add("hazard_removal")
    if moves & PIVOT or any(m.get("selfSwitch") for m in infos if m):
        roles.add("pivot")
    if moves & CLERIC:
        roles.add("cleric")
    if moves & PHAZE or any(m.get("forceSwitch") for m in infos if m):
        roles.add("phazer")
    if moves & SCREENS:
        roles.add("screens")
    if "trickroom" in moves:
        roles.add("trick_room")
    if any(m.get("heal") for m in infos if m) or "rest" in moves:
        roles.add("recovery")
    if any(_is_setup(m) for m in infos if m):
        roles.add("setup")
    if any((m.get("priority") or 0) > 0 for m in attacks):
        roles.add("priority")
    if item == "choicescarf" or moves & SPEED_CONTROL_MOVES:
        roles.add("speed_control")
    if item == "choicescarf":
        roles.add("scarf")
    if item in WALLBREAK_ITEMS and len(attacks) >= 3:
        roles.add("wallbreaker")
    if "recovery" in roles and len(attacks) <= 2 and "setup" not in roles:
        roles.add("wall")
    if item in OFFENSIVE_ITEMS or "setup" in roles or "wallbreaker" in roles:
        if "wall" not in roles:
            roles.add("offensive")
    if "offensive" not in roles and (item in DEFENSIVE_ITEMS or "wall" in roles):
        roles.add("defensive")
    w = WEATHER_ABILITIES.get(ability)
    if w:
        roles.add(f"weather_{w}")
    for mv, w in WEATHER_MOVES.items():
        if mv in moves:
            roles.add(f"weather_move_{w}")
    return roles


def _is_setup(m: dict) -> bool:
    """A status move that raises the user's own stats (Swords Dance, Calm Mind...)."""
    if m.get("category") != "Status":
        return False
    if m.get("target") == "self" and m.get("boosts"):
        return all(v > 0 for v in m["boosts"].values())
    sb = m.get("selfBoost") or {}
    return bool(sb) and all(v > 0 for v in sb.values())


def classify(team: list[dict], dex: DexCache) -> tuple[str, dict]:
    """(archetype, evidence). Order of rules = priority."""
    roles = [mon_roles(s, dex) for s in team]
    abilities = {to_id(s.get("ability")) for s in team}
    moves = {to_id(m) for s in team for m in s.get("moves") or []}
    count = Counter(r for rs in roles for r in rs)
    ev = {"roles": dict(count)}

    # 1. weather: rain/sun on any setter; sand/snow only with an abuser
    #    (Tyranitar or Chilly Reception alone is not a weather team).
    for w in ("rain", "sun", "sand", "snow"):
        setter = count.get(f"weather_{w}", 0) + count.get(f"weather_move_{w}", 0)
        abusers = len(abilities & WEATHER_ABUSERS[w]) + len(moves & WEATHER_MOVE_ABUSERS[w])
        if setter and (w in ("rain", "sun") or abusers):
            if w in ("rain", "sun") and count.get(f"weather_{w}", 0) == 0 and not abusers:
                continue          # a lone Rain Dance/Sunny Day without payoff
            ev["weather"] = {"setters": setter, "abusers": abusers}
            return w, ev
    # 2. trick room
    slow = sum(1 for s in team if (dex.species(s["species"]).get("baseStats") or {}).get("spe", 100) <= 50)
    if count.get("trick_room", 0) >= 2 or (count.get("trick_room", 0) >= 1 and slow >= 3):
        ev["slow"] = slow
        return "trick room", ev
    walls = count.get("wall", 0)
    offensive = count.get("offensive", 0)
    off_items = sum(1 for s in team if to_id(s.get("item")) in OFFENSIVE_ITEMS)
    # 3. stall
    if walls >= 4 or (walls >= 3 and off_items <= 1):
        return "stall", ev
    # 4. hyper offense
    sash_lead = any(to_id(s.get("item")) == "focussash" and "hazard_setter" in r
                    for s, r in zip(team, roles))
    if offensive >= 5 or (offensive >= 4 and (sash_lead or count.get("screens", 0))):
        return "hyper offense", ev
    # 5. balance vs bulky offense
    if walls >= 2 or (count.get("defensive", 0) >= 4 and offensive <= 2):
        return "balance", ev
    return "bulky offense", ev

"""A doubles brain for the heuristic bots (VGC, Champions VGC, every 2v2 format).

poke-env's stock heuristic plays doubles by running its singles logic once per
active Pokémon and opponent. It has no idea of Protect, Fake Out, spread moves,
hitting its own partner, focus fire or speed control. This module scores every
legal action of both slots (poke-env's `valid_orders`, which already include
targets and Mega/Tera/Dynamax variants) and picks the best *pair*:

  damage    expected % of the target's HP (level-scaled damage formula with
            real stats for our side and typical stats for theirs: STAB, type
            chart incl. Tera, common immunity abilities, spread 0.75x, burn,
            weather, accuracy, multi-hit), capped at the target's remaining HP,
            plus a knock-out bonus weighted by how threatening the target is
  partner   spread moves that also hit our partner cost that damage (unless the
            partner is immune or protects this turn)
  pair      both slots' damage on the same foe is added before capping (focus
            fire is rewarded, overkill is not); two switches to the same
            Pokémon and two Mega Evolutions/Tera/Dynamax are excluded
  support   Protect when threatened (less after a Protect), Fake Out on the
            first turn, Tailwind / Trick Room when they flip speed in our
            favour, Helping Hand behind a strong partner, Follow Me / Rage
            Powder for a threatened partner, setup when safe, recovery when low,
            sleep / burn / paralysis where they stick
  switching only when the current Pokémon is in clear danger and a benched one
            takes the hits much better

Imports only poke-env and the standard library (used in-process and by the
`subproc` seat).
"""
from __future__ import annotations

import itertools
import math

from poke_env.battle import MoveCategory, PokemonType

SPREAD = {"ALL_ADJACENT_FOES", "ALL_ADJACENT"}
HITS_ALLY = {"ALL_ADJACENT"}
IMMUNE_ABILITY = {
    "levitate": "GROUND", "flashfire": "FIRE", "wellbakedbody": "FIRE", "waterabsorb": "WATER",
    "stormdrain": "WATER", "dryskin": "WATER", "voltabsorb": "ELECTRIC", "lightningrod": "ELECTRIC",
    "motordrive": "ELECTRIC", "sapsipper": "GRASS", "eartheater": "GROUND",
}
SETUP = {"swordsdance", "nastyplot", "calmmind", "dragondance", "quiverdance", "bulkup",
         "shellsmash", "coil", "irondefense", "agility", "tailglow", "victorydance", "shiftgear"}
RECOVERY = {"recover", "roost", "slackoff", "softboiled", "moonlight", "synthesis", "morningsun",
            "shoreup", "strengthsap", "milkdrink", "lifedew", "junglehealing"}
REDIRECT = {"followme", "ragepowder", "spotlight"}
FAKE_OUT = {"fakeout"}
SPEED_CONTROL_TW = {"tailwind"}
TRICK_ROOM = {"trickroom"}
HELPING = {"helpinghand"}
SLEEP = {"spore", "sleeppowder", "hypnosis", "yawn", "darkvoid", "lovelykiss", "sing"}


def _id(x) -> str:
    return "".join(c for c in str(x or "").lower() if c.isalnum())


def _tname(move) -> str:
    t = getattr(move, "target", None)
    return getattr(t, "name", str(t or "")).upper()


def stat(mon, key: str, mine: bool) -> float:
    """Real stat for our Pokémon; a typical one (31 IVs, some investment) for theirs."""
    val = None
    if mine:
        st = getattr(mon, "stats", None) or {}
        val = st.get(key)
    if not val:
        base = (mon.base_stats or {}).get(key, 80)
        lvl = mon.level or 50
        if key == "hp":
            val = (2 * base + 31 + 21) * lvl / 100 + lvl + 10
        else:
            val = (2 * base + 31 + 21) * lvl / 100 + 5
    b = (mon.boosts or {}).get(key, 0) if key != "hp" else 0
    mult = (2 + b) / 2 if b >= 0 else 2 / (2 - b)
    return val * mult


def immune_by_ability(dfn, mtype: str) -> bool:
    ab = _id(getattr(dfn, "ability", None))
    if ab:
        return IMMUNE_ABILITY.get(ab) == mtype
    poss = [_id(a) for a in (getattr(dfn, "possible_abilities", None) or [])]
    return bool(poss) and all(IMMUNE_ABILITY.get(a) == mtype for a in poss)


def damage_frac(att, move, dfn, battle, att_mine: bool, spread_targets: int = 1) -> float:
    """Expected fraction of `dfn`'s max HP that `move` from `att` takes off."""
    if dfn is None or move is None:
        return 0.0
    bp = move.base_power or 0
    if bp <= 1 or move.category == MoveCategory.STATUS:
        return 0.0
    mtype = getattr(move.type, "name", str(move.type)).upper()
    if immune_by_ability(dfn, mtype):
        return 0.0
    try:
        eff = dfn.damage_multiplier(move)
    except Exception:
        eff = 1.0
    if eff == 0:
        return 0.0
    mid = move.id
    phys = move.category == MoveCategory.PHYSICAL
    if mid == "bodypress":
        a = stat(att, "def", att_mine)
    elif mid == "foulplay":
        a = stat(dfn, "atk", not att_mine)
    else:
        a = stat(att, "atk" if phys else "spa", att_mine)
    d = stat(dfn, "def" if (phys or mid in ("psyshock", "psystrike", "secretsword")) else "spd",
             not att_mine)
    lvl = att.level or 50
    dmg = ((2 * lvl / 5 + 2) * bp * a / max(d, 1)) / 50 + 2
    types = [getattr(t, "name", str(t)).upper() for t in (att.types or []) if t is not None]
    tera = getattr(att, "tera_type", None)
    if mtype in types or (getattr(att, "is_terastallized", False) and tera is not None
                          and getattr(tera, "name", "") == mtype):
        dmg *= 2.0 if _id(getattr(att, "ability", "")) == "adaptability" else 1.5
    dmg *= eff
    if spread_targets > 1 and _tname(move) in SPREAD:
        dmg *= 0.75
    if phys and getattr(att, "status", None) is not None and \
            getattr(att.status, "name", "") == "BRN" and _id(att.ability) != "guts":
        dmg *= 0.5
    w = getattr(battle, "weather", None) or {}
    wn = " ".join(getattr(k, "name", str(k)) for k in w) if isinstance(w, dict) else ""
    if "RAIN" in wn:
        dmg *= 1.5 if mtype == "WATER" else 0.5 if mtype == "FIRE" else 1
    elif "SUN" in wn:
        dmg *= 1.5 if mtype == "FIRE" else 0.5 if mtype == "WATER" else 1
    item = _id(getattr(att, "item", ""))
    if item == "lifeorb":
        dmg *= 1.3
    elif (item == "choiceband" and phys) or (item == "choicespecs" and not phys):
        dmg *= 1.5
    hits = getattr(move, "n_hit", (1, 1)) or (1, 1)
    if hits[1] > 1:
        dmg *= 3.1 if hits == (2, 5) else (hits[0] + hits[1]) / 2
    acc = move.accuracy if isinstance(move.accuracy, (int, float)) else 1.0
    acc = acc if acc <= 1 else acc / 100
    if att_mine:                           # our move into theirs: their estimated max HP
        hp = stat(dfn, "hp", False)
    else:                                  # their move into ours (or our partner): real HP
        hp = dfn.max_hp or stat(dfn, "hp", True)
    return max(0.0, dmg * 0.925 * acc / max(hp, 1))


def threat(foe, target, battle) -> float:
    """How much of `target`'s HP `foe` takes off with its best (known or likely) attack."""
    if foe is None or target is None:
        return 0.0
    moves = [m for m in (foe.moves or {}).values() if (m.base_power or 0) > 1]
    if not moves:                          # unknown set: an 80 BP STAB in its better category
        from poke_env.battle import Move
        best = 0.0
        phys = foe.base_stats.get("atk", 0) >= foe.base_stats.get("spa", 0)
        for t in foe.types or []:
            if t is None:
                continue
            for name in _stab_guess(t, phys):
                try:
                    mv = Move(name, foe._data.gen if hasattr(foe, "_data") else 9)
                except Exception:
                    continue
                best = max(best, damage_frac(foe, mv, target, battle, att_mine=False))
        return best
    return max(damage_frac(foe, m, target, battle, att_mine=False) for m in moves)


_STAB = {
    "NORMAL": ("bodyslam", "hypervoice"), "FIRE": ("flareblitz", "flamethrower"),
    "WATER": ("liquidation", "surf"), "ELECTRIC": ("wildcharge", "thunderbolt"),
    "GRASS": ("seedbomb", "energyball"), "ICE": ("icepunch", "icebeam"),
    "FIGHTING": ("closecombat", "aurasphere"), "POISON": ("poisonjab", "sludgebomb"),
    "GROUND": ("earthquake", "earthpower"), "FLYING": ("bravebird", "airslash"),
    "PSYCHIC": ("zenheadbutt", "psychic"), "BUG": ("xscissor", "bugbuzz"),
    "ROCK": ("rockslide", "powergem"), "GHOST": ("shadowclaw", "shadowball"),
    "DRAGON": ("dragonclaw", "dracometeor"), "DARK": ("knockoff", "darkpulse"),
    "STEEL": ("ironhead", "flashcannon"), "FAIRY": ("playrough", "moonblast"),
}


def _stab_guess(t, phys: bool) -> tuple:
    pair = _STAB.get(getattr(t, "name", str(t)).upper())
    if not pair:
        return ()
    return (pair[0],) if phys else (pair[1],)


def speed(mon, mine: bool, battle, side_mine: bool) -> float:
    s = stat(mon, "spe", mine)
    conds = battle.side_conditions if side_mine else battle.opponent_side_conditions
    if any("TAILWIND" in getattr(k, "name", str(k)) for k in (conds or {})):
        s *= 2
    if getattr(mon, "status", None) is not None and getattr(mon.status, "name", "") == "PAR":
        s *= 0.5
    if _id(getattr(mon, "item", "")) == "choicescarf":
        s *= 1.5
    return s


def trick_room(battle) -> bool:
    return any("TRICK_ROOM" in getattr(k, "name", str(k)) for k in (battle.fields or {}))


class Brain:
    def __init__(self, player, battle):
        self.p, self.b = player, battle
        self.me = list(battle.active_pokemon)
        self.foes = list(battle.opponent_active_pokemon)
        self.tr = trick_room(battle)
        # threat[i][j]: share of my active i's HP that foe j can take
        self.threat = [[threat(f, m, battle) if (m and f) else 0.0 for f in self.foes] for m in self.me]
        self.foe_threat = [max([threat_to(f, m, battle) for m in self.me if m] or [0.0])
                           for f in self.foes]

    # ------------------------------------------------------------- one slot
    def faster(self, i: int, j: int) -> bool:
        m, f = self.me[i], self.foes[j]
        if m is None or f is None:
            return True
        a, b = speed(m, True, self.b, True), speed(f, False, self.b, False)
        return (a < b) if self.tr else (a > b)

    def danger(self, i: int) -> float:
        m = self.me[i]
        if m is None:
            return 0.0
        return sum(self.threat[i]) / max(m.current_hp_fraction, 0.05)

    def order_info(self, i: int, order):
        """(kind, damage-by-foe dict, ally damage, base value, gimmick)."""
        mon = self.me[i]
        o = getattr(order, "order", None)
        gim = "mega" if getattr(order, "mega", False) else "tera" if getattr(order, "terastallize", False) \
            else "dmax" if getattr(order, "dynamax", False) else None
        if o is None:
            return ("pass", {}, 0.0, 0.0, None)
        from poke_env.battle import Pokemon
        if isinstance(o, Pokemon):
            return ("switch", {}, 0.0, self.switch_value(i, o), None)
        move = o
        mid = move.id
        tn = _tname(move)
        tgt = getattr(order, "move_target", 0)
        foes_alive = [j for j, f in enumerate(self.foes) if f is not None and not f.fainted]
        dmg: dict[int, float] = {}
        ally_dmg = 0.0
        if move.category != MoveCategory.STATUS and (move.base_power or 0) > 1:
            att = mon
            if gim == "tera":
                att = _TeraView(mon, self.p, self.b, i)
            if tn in SPREAD:
                n = len(foes_alive) + (1 if tn in HITS_ALLY and self.ally(i) else 0)
                for j in foes_alive:
                    dmg[j] = damage_frac(att, move, self.foes[j], self.b, True, spread_targets=n)
                if tn in HITS_ALLY and self.ally(i):
                    al = self.ally(i)
                    ally_dmg = damage_frac(att, move, al, self.b, False, spread_targets=n) \
                        if not immune_by_ability(al, getattr(move.type, "name", "").upper()) else 0.0
                    ally_dmg = min(ally_dmg, al.current_hp_fraction) * 1.2
            elif tgt in (1, 2) and self.foes[tgt - 1] is not None:
                dmg[tgt - 1] = damage_frac(att, move, self.foes[tgt - 1], self.b, True)
            elif tgt in (1, 2):
                return ("move", {}, 0.0, -0.5, gim)
            elif tgt in (-1, -2):                      # attacking our own partner
                return ("move", {}, 0.0, -1.0, gim)
            base = 0.0
            if mid in FAKE_OUT:
                if not mon.first_turn:
                    return ("move", {}, 0.0, -1.0, gim)      # fails after the first turn
                if tgt in (1, 2) and self.can_flinch(tgt - 1):
                    base += 0.35 + 0.5 * self.foe_threat[tgt - 1]
            if (move.priority or 0) > 0:
                base += 0.05
            if mid in ("uturn", "voltswitch", "flipturn", "partingshot"):
                base += 0.05
            return ("move", dmg, ally_dmg, base + self.gimmick_bonus(gim, i), gim)
        kind = "help" if mid in HELPING else "status"
        return (kind, {}, 0.0, self.status_value(i, move, tgt) + self.gimmick_bonus(gim, i), gim)

    def ally(self, i: int):
        a = self.me[1 - i]
        return a if a is not None and not a.fainted else None

    def can_flinch(self, j: int) -> bool:
        f = self.foes[j]
        if f is None:
            return False
        if any(getattr(t, "name", "") == "GHOST" for t in f.types if t is not None):
            return False
        return _id(getattr(f, "ability", "")) not in ("innerfocus", "shielddust", "armortail",
                                                      "queenlymajesty", "dazzling")

    def gimmick_bonus(self, gim, i) -> float:
        if gim == "mega":
            return 0.3                      # no downside once the holder is in
        if gim == "dmax":
            return 0.25 if self.me[i].current_hp_fraction > 0.6 else 0.0
        if gim == "tera":
            return 0.0                       # its value is in the damage it changes
        return 0.0

    def status_value(self, i: int, move, tgt: int) -> float:
        mon, mid = self.me[i], move.id
        hp = mon.current_hp_fraction
        danger = self.danger(i)
        if getattr(move, "is_protect_move", False):
            if mon.protect_counter and mon.protect_counter > 0:
                return -0.3
            threatened = danger >= 0.9
            v = 0.15 + (0.6 if threatened else 0.0)
            if self.ally(i) and any(self.partner_spread_hits(i)):
                v += 0.1
            return v
        if mid in SPEED_CONTROL_TW:
            conds = self.b.side_conditions or {}
            if any("TAILWIND" in getattr(k, "name", "") for k in conds):
                return -0.5
            slower = sum(1 for k in range(2) for j in range(2) if self.me[k] and self.foes[j]
                         and not self.faster(k, j))
            return 0.25 + 0.15 * slower
        if mid in TRICK_ROOM:
            mine = [speed(m, True, self.b, True) for m in self.b.team.values() if not m.fainted]
            theirs = [speed(f, False, self.b, False) for f in self.foes if f]
            if not mine or not theirs:
                return 0.0
            ours_slower = sum(mine) / len(mine) < sum(theirs) / len(theirs)
            if self.tr:
                return -0.6 if ours_slower else 0.5
            return 0.9 if ours_slower else -0.5
        if mid in HELPING:
            return 0.0 if self.ally(i) is not None else -0.5   # valued with the partner (pair_value)
        if mid in REDIRECT:
            al = self.ally(i)
            return 0.1 + (0.5 if al is not None and self.danger(1 - i) >= 0.9 else 0.0)
        if mid in SETUP:
            if hp > 0.7 and danger < 0.5 and sum((mon.boosts or {}).values()) < 2:
                return 0.55
            return -0.2
        if mid in RECOVERY:
            return 0.8 * (1 - hp) - 0.15 if hp < 0.55 else -0.3
        f = self.foes[tgt - 1] if tgt in (1, 2) else None
        if mid in SLEEP and f is not None:
            if f.status is not None or any(getattr(t, "name", "") == "GRASS" for t in f.types if t):
                return -0.3
            if any(x is not None and x.status is not None and getattr(x.status, "name", "") == "SLP"
                   for x in self.b.opponent_team.values()):
                return -0.3                  # sleep clause
            return 0.45 + 0.5 * self.foe_threat[tgt - 1]
        if mid == "willowisp" and f is not None:
            if f.status is not None or any(getattr(t, "name", "") == "FIRE" for t in f.types if t):
                return -0.3
            phys = f.base_stats.get("atk", 0) > f.base_stats.get("spa", 0)
            return (0.35 + 0.3 * self.foe_threat[tgt - 1]) if phys else 0.05
        if mid in ("thunderwave", "glare", "nuzzle") and f is not None:
            if f.status is not None:
                return -0.3
            return 0.2 + (0.2 if not self.faster(i, tgt - 1) else 0.0)
        if mid == "taunt" and f is not None:
            return 0.15
        if move.side_condition is not None and tgt == 0:  # screens, hazards
            return 0.2
        return 0.05

    def partner_spread_hits(self, i: int):
        al = self.me[1 - i]
        if al is None:
            return []
        out = []
        for mv in (self.b.available_moves[1 - i] or []):
            out.append(_tname(mv) in HITS_ALLY)
        return out

    def switch_value(self, i: int, mon) -> float:
        cur = self.me[i]
        if cur is None:                      # forced switch: the best bench Pokémon
            return 1.0 + self.bench_score(mon)
        danger_now = self.danger(i)
        danger_new = sum(threat(f, mon, self.b) for f in self.foes if f) / max(mon.current_hp_fraction, 0.05)
        gain = (danger_now - danger_new) * 0.4
        return gain - 0.35 if danger_now > 1.2 else -0.6

    def bench_score(self, mon) -> float:
        inc = sum(threat(f, mon, self.b) for f in self.foes if f)
        out = 0.0
        for f in self.foes:
            if f is None:
                continue
            out = max(out, max([damage_frac(mon, mv, f, self.b, True) for mv in (mon.moves or {}).values()]
                               or [0.0]))
        return out - 0.6 * inc + 0.3 * mon.current_hp_fraction

    # ------------------------------------------------------------- the pair
    def choose(self):
        from poke_env.player import DoubleBattleOrder
        valid = self.b.valid_orders
        infos = [[(o, self.order_info(i, o)) for o in valid[i]] for i in range(2)]
        # keep the candidates' list short: best by solo value
        for i in range(2):
            infos[i].sort(key=lambda x: -self.solo(i, x[1]))
            infos[i] = infos[i][:14] or [(None, ("pass", {}, 0.0, 0.0, None))]
        best, best_v = None, -math.inf
        for (o1, a), (o2, b) in itertools.product(infos[0], infos[1]):
            if o1 is not None and o2 is not None:
                if a[0] == "switch" and b[0] == "switch" and o1.order == o2.order:
                    continue
                if a[4] and a[4] == b[4]:
                    continue                 # one Mega / Tera / Dynamax per turn
            v = self.pair_value(a, b)
            if v > best_v:
                best, best_v = (o1, o2), v
        o1, o2 = best
        used = getattr(self.p, "gimmicks_used", None)
        if isinstance(used, dict):
            for o in (o1, o2):
                if getattr(o, "mega", False):
                    used["mega"] = used.get("mega", 0) + 1
                elif getattr(o, "terastallize", False):
                    used["tera"] = used.get("tera", 0) + 1
                elif getattr(o, "dynamax", False):
                    used["dynamax"] = used.get("dynamax", 0) + 1
        return DoubleBattleOrder(first_order=o1, second_order=o2) if o1 is not None and o2 is not None \
            else DoubleBattleOrder(first_order=o1 or o2)

    def solo(self, i: int, info) -> float:
        return self.pair_value(info, ("pass", {}, 0.0, 0.0, None)) if i == 0 else \
            self.pair_value(("pass", {}, 0.0, 0.0, None), info)

    def pair_value(self, a, b) -> float:
        total = {}
        for k, info in enumerate((a, b)):
            other = b if k == 0 else a
            boost = 1.5 if other[0] == "help" else 1.0        # Helping Hand behind this attack
            for j, d in info[1].items():
                total[j] = total.get(j, 0.0) + d * boost
        v = 0.0
        for j, d in total.items():
            f = self.foes[j]
            hp = f.current_hp_fraction if f is not None else 0
            v += min(d, hp)
            if d >= hp > 0:
                v += 0.45 + 0.6 * self.foe_threat[j]
        protecting = [info[0] == "status" and info[3] > 0.6 for info in (a, b)]
        for k, info in enumerate((a, b)):
            ally_hurt = info[2]
            if ally_hurt and not protecting[1 - k]:
                v -= ally_hurt
            v += info[3]
        return v


def threat_to(foe, mine, battle) -> float:
    return threat(foe, mine, battle)


class _TeraView:
    """Our Pokémon as if it had terastallized this turn (STAB from the Tera type)."""

    def __init__(self, mon, player, battle, i):
        self._m = mon
        t = getattr(mon, "tera_type", None)
        if t is None:
            try:
                req = battle.last_request or {}
                name = (req.get("active") or [{}, {}])[i].get("canTerastallize")
                t = PokemonType.from_name(name) if name else None
            except Exception:
                t = None
        self.tera_type = t
        self.is_terastallized = t is not None

    def __getattr__(self, k):
        return getattr(self._m, k)


def choose_doubles(player, battle):
    try:
        return Brain(player, battle).choose()
    except Exception:
        return player.choose_random_doubles_move(battle)

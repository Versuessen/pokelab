"""The "smart" brain: the heuristic bots, thinking one turn ahead.

Fast bots score each action on its own. The smart brain plays each of its
options against the opponent's best reply this turn:

  singles  who moves first (speed, Trick Room, Tailwind, paralysis, Choice
           Scarf, move priority); a move that knocks out before the reply
           lands is worth the whole target; a move that only lands after we
           are knocked out is worth nothing; damage we take this turn counts
           against every choice; a switch is valued by what the incoming
           Pokémon takes now and can do next turn. Status moves keep the fast
           bot's judgement, but only when the active Pokémon is not in danger.

Measured against the fast bot with the same teams on both sides (Champions BSS
Reg M-D, 480 games): 57.3% wins, same speed. In doubles, a one-turn layer on top
of the pair search (who moves first, damage taken, Protect prediction) did not
beat the fast doubles brain in any variant tried (45-50% in 160-240 games), so
doubles always use the fast brain.

`player.brain`: "smart", "mix" (smart in half of the battles, by battle tag) or
anything else (fast). Imports only poke-env and the standard library.
"""
from __future__ import annotations

import math
import zlib

try:
    from .doubles import damage_frac, speed, threat, trick_room
except ImportError:                       # loaded as a top-level module by the subproc shim
    from doubles import damage_frac, speed, threat, trick_room

PROTECT = {"protect", "detect", "spikyshield", "kingsshield", "banefulbunker", "silktrap",
           "burningbulwark", "obstruct", "maxguard"}
SETUP = {"swordsdance", "nastyplot", "calmmind", "dragondance", "quiverdance", "bulkup",
         "shellsmash", "coil", "irondefense", "agility", "tailglow", "victorydance", "shiftgear"}
RECOVERY = {"recover", "roost", "slackoff", "softboiled", "moonlight", "synthesis", "morningsun",
            "shoreup", "strengthsap", "milkdrink", "wish"}
HAZARDS = {"stealthrock", "spikes", "toxicspikes", "stickyweb"}


def use_smart(player, battle) -> bool:
    mode = str(getattr(player, "brain", "") or "").lower()
    if mode == "smart":
        return True
    if mode == "mix":
        return zlib.crc32(str(getattr(battle, "battle_tag", "")).encode()) % 2 == 0
    return False


def _first(me, opp, battle, move=None) -> bool:
    """True when our action this turn lands before the opponent's."""
    pr = getattr(move, "priority", 0) or 0
    if pr > 0:
        return True
    if pr < 0:
        return False
    a, b = speed(me, True, battle, True), speed(opp, False, battle, False)
    return (a < b) if trick_room(battle) else (a > b)


# --------------------------------------------------------------------- singles
def singles_order(player, battle, fallback):
    """The best order by one-turn lookahead, or `fallback` (the fast bot's order)."""
    me, opp = battle.active_pokemon, battle.opponent_active_pokemon
    if me is None or opp is None:
        return fallback
    my_hp, opp_hp = me.current_hp_fraction, opp.current_hp_fraction
    reply = threat(opp, me, battle)                     # their best hit on us, share of our HP
    in_danger = reply >= my_hp * 0.7
    best, best_v = None, -math.inf
    fb_move = getattr(fallback, "order", None)
    for m in battle.available_moves:
        d = damage_frac(me, m, opp, battle, att_mine=True)
        if d <= 0:                                      # status move: keep the fast bot's judgement
            v = -math.inf
            if m.id in PROTECT:
                v = -0.05 if in_danger else -0.4
            elif m.id in SETUP and reply < 0.3 * my_hp:
                v = 0.25
            elif m.id in RECOVERY and my_hp < 0.55 and reply < 0.45:
                v = 0.3
            elif m.id in HAZARDS and not battle.opponent_side_conditions and battle.turn <= 3 and not in_danger:
                v = 0.2
            elif fb_move is m and not in_danger:
                v = 0.15
            if v > best_v:
                best, best_v = m, v
            continue
        ko = d >= opp_hp
        if _first(me, opp, battle, m):
            v = opp_hp + 0.6 if ko else min(d, opp_hp) - min(reply, my_hp) - (0.5 if reply >= my_hp else 0)
        else:
            if reply >= my_hp:
                v = -my_hp - 0.5                        # knocked out before it lands
            else:
                v = min(d, opp_hp) + (0.6 if ko else 0) - reply
        if v > best_v:
            best, best_v = m, v
    for s in battle.available_switches:
        inc = threat(opp, s, battle)
        hp = s.current_hp_fraction
        nxt = 0.0
        for mv in (s.moves or {}).values():
            nxt = max(nxt, damage_frac(s, mv, opp, battle, att_mine=True))
        v = -min(inc, hp) - (0.5 if inc >= hp else 0) - 0.1 + 0.5 * (min(nxt, opp_hp) - min(threat(opp, s, battle), hp))
        if v > best_v:
            best, best_v = s, v
    if best is None:
        return fallback
    if best is fb_move:
        return fallback                                 # keeps the fast bot's gimmick flags
    return player.create_order(best)

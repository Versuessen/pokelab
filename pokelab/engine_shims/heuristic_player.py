"""poke-env's SimpleHeuristicsPlayer, patched so it uses battle gimmicks.

Measured in Phase 0: the stock heuristic NEVER terastallized (0 of 63
seat-battles) and never Mega Evolved. Two causes in poke-env 0.15:

* Tera: `_should_terastallize` needs `active.tera_type`, which poke-env only
  fills when the Pokemon has already terastallized or when the team came from
  a teambuilder object. For a team sent as text, the request JSON carries the
  type in `active[0].canTerastallize` ("Water"), but poke-env reduces that to a
  boolean, so the type is lost and the check always returns False.
* Mega / Z: the stock heuristic reads `can_mega_evolve` / `can_z_move` but
  never sets `mega=` or `z_move=` on its order.

This player fixes both with simple, explicit rules, so the cheap tier is no
longer blind to Tera types and Mega stones:

  Mega    always, the first turn the holder attacks (what nearly every human
          does; Mega Evolution has no downside once the holder is in).
  Z-Move  on the chosen damaging move when the target has >= 50% HP, or when
          this is the last Pokemon.
  Tera    poke-env's own offensive/defensive score, fed with the real Tera
          type from the request; plus "always on the last Pokemon".
  Dynamax unchanged (poke-env's rule), only where the format allows it.

At most one gimmick per order (Showdown accepts one), in that priority.

Imports only poke-env and the standard library: it is shared by the in-process
`scripted` seat and the `subproc` shim.
"""
from __future__ import annotations

import math

from poke_env.battle import MoveCategory, PokemonType
from poke_env.player import Player, SimpleHeuristicsPlayer


def request_tera_type(battle) -> PokemonType | None:
    try:
        req = battle.last_request or {}
        t = (req.get("active") or [{}])[0].get("canTerastallize")
        if isinstance(t, str) and t:
            return PokemonType.from_name(t)
    except Exception:
        pass
    return None


class GimmickHeuristicsPlayer(SimpleHeuristicsPlayer):
    """SimpleHeuristicsPlayer + working Tera, Mega and Z-Move decisions."""

    #: counters, for tests and probe output
    gimmicks_used: dict

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.gimmicks_used = {"mega": 0, "zmove": 0, "tera": 0, "dynamax": 0}

    def teampreview(self, battle):
        """Pick (and order) the team from the matchup, not at random.

        poke-env's default is a random order: in pick-3 formats (BSS) that
        brings three random Pokémon, and everywhere else it leads at random.
        Score = how well each Pokémon's own attacks hit the six it can see,
        minus how well their types hit it, plus a speed edge; the best ones
        are brought and the best leads.
        """
        forced = self._forced_order(battle)
        if forced:
            return forced
        try:
            return self._matchup_teampreview(battle)
        except Exception:
            return self.random_teampreview(battle)

    def _forced_order(self, battle):
        """A team order chosen by training (bring these, lead those), when this seat has one."""
        order = "".join(ch for ch in str(getattr(self, "forced_preview", None) or "") if ch.isdigit())
        mine = list(battle.team.values())
        if not order or not mine or sorted(order) != [str(i + 1) for i in range(len(mine))]:
            return None
        n = battle.max_team_size or len(mine)
        for ch in order[:n]:
            mine[int(ch) - 1]._selected_in_teampreview = True
        return "/team " + order

    @staticmethod
    def matchup_score(mon, opps) -> float:
        total = 0.0
        attacks = [mv for mv in (mon.moves or {}).values()
                   if mv.category != MoveCategory.STATUS and (mv.base_power or 0) > 0]
        for o in opps:
            off = max([o.damage_multiplier(mv.type) * (1.5 if mv.type in mon.types else 1.0)
                       for mv in attacks] or [1.0])
            dfn = max([mon.damage_multiplier(t) for t in o.types if t is not None] or [1.0])
            spd = 1.15 if mon.base_stats.get("spe", 0) > o.base_stats.get("spe", 0) else 0.9
            total += math.log(max(off, 0.25)) - math.log(max(dfn, 0.25)) + math.log(spd)
        return total / max(len(opps), 1)

    def _matchup_teampreview(self, battle):
        mine = list(battle.team.values())
        opps = list(battle.teampreview_opponent_team or []) or list(battle.opponent_team.values())
        if not mine or not opps:
            return self.random_teampreview(battle)
        n = battle.max_team_size or len(mine)
        doubles = "Double" in type(battle).__name__
        LEAD = {"fakeout": 0.35, "tailwind": 0.25, "trickroom": 0.25, "followme": 0.2,
                "ragepowder": 0.2, "helpinghand": 0.1, "spore": 0.2}

        def score(i):
            s = self.matchup_score(mine[i], opps)
            if doubles:
                s += sum(LEAD.get(m, 0) for m in (mine[i].moves or {}))
            return s
        order = sorted(range(len(mine)), key=lambda i: -score(i))
        for i in order[:n]:
            mine[i]._selected_in_teampreview = True
        return "/team " + "".join(str(i + 1) for i in order)

    def choose_move(self, battle):
        from poke_env.battle import DoubleBattle
        try:
            from . import smart
        except ImportError:              # loaded as a top-level module by the subproc shim
            import smart
        if isinstance(battle, DoubleBattle):          # doubles: the fast pair search (see smart.py)
            try:
                from .doubles import choose_doubles
            except ImportError:
                from doubles import choose_doubles
            return choose_doubles(self, battle)
        order = super().choose_move(battle)
        if smart.use_smart(self, battle):
            try:
                order = smart.singles_order(self, battle, order)
            except Exception:
                pass              # the fast choice is always a legal fallback
        try:
            return self._add_gimmick(battle, order)
        except Exception:
            return order          # never lose a turn to a gimmick bug

    # ------------------------------------------------------------------
    def _add_gimmick(self, battle, order):
        move = getattr(order, "order", None)
        if move is None or not hasattr(move, "base_power"):
            return order                           # switch or default
        if getattr(order, "dynamax", False):
            self.gimmicks_used["dynamax"] += 1
            return order
        active = battle.active_pokemon
        opp = battle.opponent_active_pokemon
        if active is None:
            return order
        last_mon = sum(1 for m in battle.team.values() if not m.fainted) == 1

        if battle.can_mega_evolve:
            self.gimmicks_used["mega"] += 1
            return Player.create_order(move, mega=True)

        if battle.can_z_move and move.category != MoveCategory.STATUS:
            z_ids = {m.id for m in (active.available_z_moves or [])}
            if move.id in z_ids and (last_mon or (opp and opp.current_hp_fraction >= 0.5)):
                self.gimmicks_used["zmove"] += 1
                return Player.create_order(move, z_move=True)

        if battle.can_tera and not active.is_terastallized:
            tera_type = active.tera_type or request_tera_type(battle)
            if tera_type is not None and (last_mon or self._tera_good(battle, move, tera_type)):
                self.gimmicks_used["tera"] += 1
                return Player.create_order(move, terastallize=True)
        return order

    @staticmethod
    def _tera_good(battle, move, tera_type) -> bool:
        """poke-env's rule, with the Tera type supplied explicitly."""
        from poke_env.data import GenData

        active, opp = battle.active_pokemon, battle.opponent_active_pokemon
        if opp is None:
            return False
        chart = GenData.from_gen(battle.gen).type_chart
        offensive = opp.damage_multiplier(move.type)
        if move.category != MoveCategory.STATUS and move.type == tera_type:
            offensive *= 1.5 if tera_type not in active.types else 4 / 3
        defensive_now = min(1 / (active.damage_multiplier(t) or 1 / 8) for t in opp.types)
        defensive_tera = min(1 / (t.damage_multiplier(tera_type, type_chart=chart) or 1 / 8)
                             for t in opp.types)
        return offensive * (defensive_tera / defensive_now) > 1

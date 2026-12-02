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

    def choose_move(self, battle):
        order = super().choose_move(battle)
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

"""Gimmick rules of the patched heuristic (no server needed)."""
from types import SimpleNamespace as NS

from poke_env.battle import MoveCategory, PokemonType
from poke_env.player import SingleBattleOrder

from pokelab.engine_shims.heuristic_player import GimmickHeuristicsPlayer, request_tera_type


def _move(mid="earthquake", cat=MoveCategory.PHYSICAL, typ=PokemonType.GROUND):
    return NS(id=mid, base_power=100, category=cat, type=typ)


def _battle(**kw):
    mon = NS(fainted=False)
    active = NS(is_terastallized=False, tera_type=None, types=[PokemonType.GROUND],
                available_z_moves=[], damage_multiplier=lambda t: 1)
    opp = NS(types=[PokemonType.ELECTRIC], current_hp_fraction=1.0,
             damage_multiplier=lambda t: 2 if t == PokemonType.GROUND else 1)
    base = dict(can_mega_evolve=False, can_z_move=False, can_tera=False,
                active_pokemon=active, opponent_active_pokemon=opp,
                team={"a": mon, "b": NS(fainted=False)}, gen=9, last_request={})
    base.update(kw)
    return NS(**base)


def _player():
    p = GimmickHeuristicsPlayer.__new__(GimmickHeuristicsPlayer)
    p.gimmicks_used = {"mega": 0, "zmove": 0, "tera": 0, "dynamax": 0}
    return p


def test_request_tera_type_read_from_request():
    b = _battle(last_request={"active": [{"canTerastallize": "Water"}]})
    assert request_tera_type(b) == PokemonType.WATER


def test_mega_always_when_possible():
    p, m = _player(), _move()
    out = p._add_gimmick(_battle(can_mega_evolve=True), SingleBattleOrder(m))
    assert out.mega and p.gimmicks_used["mega"] == 1


def test_switch_orders_untouched():
    p = _player()
    order = SingleBattleOrder(NS(species="x"))           # a Pokemon, not a move
    assert p._add_gimmick(_battle(can_mega_evolve=True), order) is order


def test_tera_uses_request_type_on_last_mon():
    p, m = _player(), _move()
    b = _battle(can_tera=True, team={"a": NS(fainted=False)},
                last_request={"active": [{"canTerastallize": "Ground"}]})
    assert p._add_gimmick(b, SingleBattleOrder(m)).terastallize


def test_no_tera_without_type():
    p, m = _player(), _move()
    b = _battle(can_tera=True, team={"a": NS(fainted=False)})
    assert not p._add_gimmick(b, SingleBattleOrder(m)).terastallize

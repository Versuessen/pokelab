"""In-process poke-env agents. The zero-dependency-beyond-poke-env fast path.

This is what runs when both seats are `scripted`. It is fully functional out of
the box and is what the smoke test and throughput calibration use.
"""
from __future__ import annotations

import time
import uuid


def _build_players(cfg, my_team, opp_team, kind: str):
    from poke_env import AccountConfiguration, ServerConfiguration
    from poke_env.player import (MaxBasePowerPlayer, RandomPlayer,
                                 SimpleHeuristicsPlayer)

    classes = {"random": RandomPlayer, "maxbp": MaxBasePowerPlayer,
               "heuristic": SimpleHeuristicsPlayer}
    cls = classes.get(kind, SimpleHeuristicsPlayer)

    server = ServerConfiguration(
        cfg.websocket, "https://play.pokemonshowdown.com/action.php?")
    uid = uuid.uuid4().hex[:6]
    replays = cfg.path_of("storage.replays")
    replays.mkdir(parents=True, exist_ok=True)

    common = dict(server_configuration=server,
                  battle_format=cfg["battle_format"],
                  max_concurrent_battles=1,
                  start_timer_on_battle_start=False,
                  ping_interval=30.0, ping_timeout=60.0, open_timeout=30.0)
    p1 = cls(account_configuration=AccountConfiguration(f"lab{uid}a", None),
             team=my_team.export, save_replays=str(replays), **common)
    p2 = cls(account_configuration=AccountConfiguration(f"lab{uid}b", None),
             team=opp_team.export, **common)
    return p1, p2, f"lab{uid}a"


async def run_scripted_batch(cfg, my_team, opp_team, k: int, stop_flag, log=print):
    """Play k battles, return one dict per finished battle."""
    kind = cfg.get("engines.scripted.kind", "heuristic")
    p1, p2, my_username = _build_players(cfg, my_team, opp_team, kind)
    rows = []
    t0 = time.perf_counter()
    try:
        # Chunk so a stop request lands promptly.
        remaining = k
        while remaining > 0 and not stop_flag.is_set():
            chunk = min(remaining, 5)
            await p1.battle_against(p2, n_battles=chunk)
            remaining -= chunk
        elapsed = time.perf_counter() - t0
        per = elapsed / max(k - remaining, 1)
        for tag, b in p1.battles.items():
            if not b.finished:
                continue
            rows.append({
                "battle_id": tag,
                "won": None if b.won is None else int(b.won),
                "turns": b.turn,
                "my_remaining": sum(1 for m in b.team.values() if not m.fainted),
                "opp_remaining": sum(1 for m in b.opponent_team.values() if not m.fainted),
                "end_reason": "win" if b.won is not None else "tie",
                "duration_s": round(per, 3),
                "my_username": my_username,
            })
    finally:
        for p in (p1, p2):
            try:
                await p.ps_client.stop_listening()
            except Exception:
                pass
    return rows


async def smoke_test(cfg, log=print) -> bool:
    """Two random agents complete one battle. Verifies server + poke-env."""
    from poke_env import AccountConfiguration, ServerConfiguration
    from poke_env.player import RandomPlayer

    server = ServerConfiguration(
        cfg.websocket, "https://play.pokemonshowdown.com/action.php?")
    uid = uuid.uuid4().hex[:5]
    a = RandomPlayer(account_configuration=AccountConfiguration(f"smoke{uid}a", None),
                     server_configuration=server, battle_format="gen9randombattle",
                     max_concurrent_battles=1)
    b = RandomPlayer(account_configuration=AccountConfiguration(f"smoke{uid}b", None),
                     server_configuration=server, battle_format="gen9randombattle",
                     max_concurrent_battles=1)
    try:
        await a.battle_against(b, n_battles=1)
        ok = a.n_finished_battles >= 1
        log(f"smoke test: {a.n_finished_battles} battle(s) finished, "
            f"{a.n_won_battles} won by player A")
        return ok
    finally:
        for p in (a, b):
            try:
                await p.ps_client.stop_listening()
            except Exception:
                pass


async def calibrate(cfg, n: int = 50, log=print) -> float:
    """Battles/second at the scripted tier — your plumbing ceiling."""
    from poke_env import AccountConfiguration, ServerConfiguration
    from poke_env.player import RandomPlayer

    server = ServerConfiguration(
        cfg.websocket, "https://play.pokemonshowdown.com/action.php?")
    uid = uuid.uuid4().hex[:5]
    a = RandomPlayer(account_configuration=AccountConfiguration(f"cal{uid}a", None),
                     server_configuration=server, battle_format="gen9randombattle",
                     max_concurrent_battles=0)
    b = RandomPlayer(account_configuration=AccountConfiguration(f"cal{uid}b", None),
                     server_configuration=server, battle_format="gen9randombattle",
                     max_concurrent_battles=0)
    try:
        t = time.perf_counter()
        await a.battle_against(b, n_battles=n)
        dt = time.perf_counter() - t
        rate = n / dt
        log(f"calibration: {n} battles in {dt:.1f}s = {rate:.1f}/s "
            f"= {rate*3600:,.0f}/hour (scripted tier)")
        return rate
    finally:
        for p in (a, b):
            try:
                await p.ps_client.stop_listening()
            except Exception:
                pass

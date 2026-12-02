"""A challenge loop that survives engines which are slow to re-arm.

poke-env's own `send_challenges` fires the next challenge the instant the
previous battle ends. Engines such as foul-play only start listening for a
new challenge a moment later, and a challenge that arrives before that is
never seen: the pair then waits forever (found in Phase 0 testing, scripted
vs foul-play stalled after battle 1).

This loop sends one challenge, waits for the battle to actually start, and if
it does not start within `retry_s` it cancels and re-sends. Shared by the
in-process scripted seat and the `subproc` shim, so it must only import
poke-env and the standard library.
"""
from __future__ import annotations

import asyncio
import time


async def challenge_loop(player, opponent: str, n: int, battle_format: str,
                         retry_s: float = 12.0, settle_s: float = 0.5,
                         max_retries: int = 20) -> int:
    """Play `n` battles against `opponent`. Returns battles finished.

    Must run on poke-env's own loop (POKE_LOOP).
    """
    await player.ps_client.logged_in.wait()
    finished_target = player.n_finished_battles
    for _ in range(n):
        finished_target += 1
        for attempt in range(max_retries):
            before = len(player.battles)
            await player.ps_client.challenge(opponent, battle_format, player.get_next_team())
            t0 = time.monotonic()
            while len(player.battles) == before and time.monotonic() - t0 < retry_s:
                await asyncio.sleep(0.2)
            if len(player.battles) > before:
                break
            # Not picked up: withdraw and try again after a short pause.
            await player.ps_client.send_message(f"/cancelchallenge {opponent}")
            await asyncio.sleep(1.0 + attempt * 0.5)
        else:
            raise RuntimeError(f"{opponent} never accepted a challenge "
                               f"after {max_retries} attempts")
        while player.n_finished_battles < finished_target:
            await asyncio.sleep(0.2)
        await asyncio.sleep(settle_s)
    return player.n_finished_battles

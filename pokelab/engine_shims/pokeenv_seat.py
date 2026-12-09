"""A poke-env heuristic player as a stand-alone process (engine `subproc`).

Command-line compatible with the subset of foul-play's run.py that PokeLab
uses, so it exercises exactly the same subprocess code path as foul-play and
Metamon. Two uses:

* tests and `--probe` runs that need an external engine without installing
  Rust or PyTorch;
* throughput: in-process `scripted` seats share one Python interpreter (one
  core, because of the GIL). Separate processes use all cores.

Runs with PokeLab's own interpreter (it needs poke-env, nothing else).
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--websocket-uri", required=True)
    ap.add_argument("--ps-username", required=True)
    ap.add_argument("--bot-mode", required=True, choices=["challenge_user", "accept_challenge"])
    ap.add_argument("--user-to-challenge", default="")
    ap.add_argument("--pokemon-format", required=True)
    ap.add_argument("--run-count", type=int, default=1)
    ap.add_argument("--team-file", required=True)
    ap.add_argument("--kind", default="heuristic",
                    choices=["random", "maxbp", "heuristic", "heuristic_stock"])
    ap.add_argument("--preview", default="",
                    help="team order at team preview, e.g. 341256 (first ones are brought, first lead)")
    ap.add_argument("--brain", default="fast", help="fast | smart | mix (see smart.py)")
    a = ap.parse_args(argv)

    from poke_env import AccountConfiguration, ServerConfiguration
    from poke_env.player import MaxBasePowerPlayer, RandomPlayer, SimpleHeuristicsPlayer
    from heuristic_player import GimmickHeuristicsPlayer   # same directory

    cls = {"random": RandomPlayer, "maxbp": MaxBasePowerPlayer,
           "heuristic": GimmickHeuristicsPlayer,
           "heuristic_stock": SimpleHeuristicsPlayer}[a.kind]
    team = open(a.team_file, encoding="utf-8").read()
    server = ServerConfiguration(a.websocket_uri, "https://play.pokemonshowdown.com/action.php?")
    player = cls(account_configuration=AccountConfiguration(a.ps_username, None),
                 server_configuration=server, battle_format=a.pokemon_format,
                 team=team, max_concurrent_battles=1, start_timer_on_battle_start=False)
    player.forced_preview = a.preview or None
    player.brain = a.brain

    async def go():
        # Do not await player.ps_client.logged_in here: it belongs to
        # poke-env's own event loop (POKE_LOOP), not this one, and awaiting it
        # from asyncio.run()'s loop hangs forever. send/accept_challenges wait
        # for login themselves, on the right loop.
        print(f"starting as {a.ps_username} ({a.bot_mode})", flush=True)
        if a.bot_mode == "challenge_user":
            from poke_env.concurrency import POKE_LOOP
            from challenge_loop import challenge_loop   # same directory as this script
            fut = asyncio.run_coroutine_threadsafe(
                challenge_loop(player, a.user_to_challenge, a.run_count, a.pokemon_format),
                POKE_LOOP)
            await asyncio.wrap_future(fut)
        else:
            await player.accept_challenges(a.user_to_challenge or None, a.run_count)
        for tag, b in player.battles.items():
            if b.finished:
                winner = a.ps_username if b.won else ("" if b.won is None else "opponent")
                print(f"Winner: {winner} ({tag})", flush=True)
        from poke_env.concurrency import POKE_LOOP
        asyncio.run_coroutine_threadsafe(player.ps_client.stop_listening(), POKE_LOOP).result(10)

    t = time.time()
    asyncio.run(go())
    print(f"finished {player.n_finished_battles} battles in {time.time() - t:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

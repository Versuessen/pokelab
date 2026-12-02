"""Is a username online on the local server? (Engine-agnostic readiness check.)

v13 decided an engine was "ready" by grepping its stdout for words like
"waiting" or "connected", and continued anyway after a timeout. If the
challenger then challenged a user who was not logged in yet, the challenge
vanished and the shard stalled until the 900 s watchdog.

Showdown answers `/cmd userdetails <name>` with `"rooms": false` for users who
are not connected and an object for users who are. That works for every
engine, because it asks the server rather than the engine.
"""
from __future__ import annotations

import asyncio
import json
import random
import time


async def _poll(ws_url: str, usernames: list[str], timeout: float,
                should_stop=None) -> set[str]:
    import websockets

    want = {u.lower(): u for u in usernames}
    online: set[str] = set()
    deadline = time.time() + timeout
    me = f"plpresence{random.randint(10000, 99999)}"
    async with websockets.connect(ws_url, max_size=None, open_timeout=20) as ws:
        await ws.send(f"|/trn {me},0,")
        while time.time() < deadline and len(online) < len(want):
            if should_stop and should_stop():
                break
            for uid in want:
                if uid not in online:
                    await ws.send(f"|/cmd userdetails {uid}")
            end = time.time() + 0.6
            while time.time() < end:
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=max(0.05, end - time.time()))
                except asyncio.TimeoutError:
                    break
                for line in msg.split("\n"):
                    if not line.startswith("|queryresponse|userdetails|"):
                        continue
                    try:
                        d = json.loads(line.split("|", 3)[3])
                    except (ValueError, IndexError):
                        continue
                    if d.get("rooms") is not False and d.get("userid") in want:
                        online.add(d["userid"])
    return {want[u] for u in online}


def wait_online(ws_url: str, usernames: list[str] | str, timeout: float = 60.0,
                should_stop=None) -> bool:
    """Block until every username is connected. True on success."""
    if isinstance(usernames, str):
        usernames = [usernames]
    ids = ["".join(c for c in u.lower() if c.isalnum()) for u in usernames]
    try:
        got = asyncio.run(_poll(ws_url, ids, timeout, should_stop))
    except Exception:
        return False
    return len(got) == len(set(ids))

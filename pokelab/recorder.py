"""Battle recorder — spectates every battle and saves the full protocol log.

Why this exists: Showdown only writes server-side battle logs under some
configurations, and foul-play is not a poke-env client so it produces no
replays. Without a protocol log there is no per-turn telemetry, only win/loss.

A spectator connection solves it for every engine at once: we join each battle
room as it opens and record the exact same stream the web client sees. The
resulting logs feed the normal telemetry parser.
"""
from __future__ import annotations

import asyncio
import random
import re
import threading
from pathlib import Path

BATTLE_RE = re.compile(r"battle-[a-z0-9]+-\d+")


class BattleRecorder:
    """Runs in its own thread with its own event loop and websocket."""

    def __init__(self, ws_url: str, out_dir: Path, battle_format: str = "",
                 log=print):
        self.ws_url = ws_url
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.battle_format = battle_format
        self.log = log
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.saved = 0
        self.error: str | None = None

    # ---------------- lifecycle ----------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._thread_main, daemon=True)
        self._thread.start()

    def stop(self, grace: float = 6.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=grace)

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as exc:            # never take the batch down with us
            self.error = str(exc)
            self.log(f"[recorder] stopped: {exc}")

    # ---------------- the websocket ----------------
    async def _run(self) -> None:
        try:
            import websockets
        except ImportError:
            self.error = "websockets not installed"
            self.log("[recorder] websockets missing; telemetry will be win/loss only")
            return

        name = f"pokelabrec{random.randint(1000, 9999)}"
        buffers: dict[str, list[str]] = {}
        joined: set[str] = set()

        async with websockets.connect(self.ws_url, max_size=None,
                                      ping_interval=30, ping_timeout=60) as ws:
            await ws.send(f"|/trn {name},0,")
            await asyncio.sleep(0.4)
            await ws.send("|/join lobby")
            self.log(f"[recorder] spectating as {name}")

            while not self._stop.is_set():
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                except Exception:
                    break

                room = ""
                body = raw
                if raw.startswith(">"):
                    head, _, body = raw.partition("\n")
                    room = head[1:].strip()

                # A battle room id appearing anywhere means a new game exists.
                for rid in BATTLE_RE.findall(raw):
                    if rid not in joined:
                        joined.add(rid)
                        buffers[rid] = []
                        try:
                            await ws.send(f"|/join {rid}")
                        except Exception:
                            pass

                if room.startswith("battle-"):
                    buf = buffers.setdefault(room, [])
                    for line in body.split("\n"):
                        if line.startswith("|"):
                            buf.append(line)
                    if "|win|" in body or "|tie" in body:
                        self._save(room, buf)
                        buffers.pop(room, None)
                        try:
                            await ws.send(f"|/leave {room}")
                        except Exception:
                            pass

            # Flush anything still in progress so a stopped run keeps its data.
            for rid, buf in buffers.items():
                if buf:
                    self._save(rid, buf, partial=True)

    def _save(self, room_id: str, lines: list[str], partial: bool = False) -> None:
        if not lines:
            return
        path = self.out_dir / f"{room_id}.log"
        try:
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.saved += 1
        except Exception as exc:
            self.log(f"[recorder] could not write {path.name}: {exc}")


def players_of(log_lines: list[str]) -> tuple[str | None, str | None]:
    """Extract (p1, p2) usernames from a recorded protocol log."""
    p1 = p2 = None
    for line in log_lines[:80]:
        parts = line.split("|")
        if len(parts) > 3 and parts[1] == "player":
            if parts[2] == "p1" and not p1:
                p1 = parts[3].strip()
            elif parts[2] == "p2" and not p2:
                p2 = parts[3].strip()
        if p1 and p2:
            break
    return p1, p2

"""Showdown's own battle logs: the single source of truth for battle results.

With `exports.logchallenges = true` the server writes one JSON file per
finished battle to

    <ps_root>/logs/<YYYY-MM>/<format>/<YYYY-MM-DD>/<format>-<N>.log.json

containing the winner, both usernames, both packed teams, the PRNG seed, the
full protocol log, the end type and the room id. That is everything PokeLab
needs, and it is identical whichever engine played each seat.

v13 instead trusted three different sources (engine stdout, a spectator socket
and globbed server files) and attached all three to the same battle, which
double-counted every external-engine battle. Now: one battle, one server log,
one row. Engine stdout is only a fallback when server logging is off.

Room ids restart at 1 whenever the server restarts, so they are not unique
across sessions. The battle id is the room id plus a hash of the seed, which is
128 random bits per battle.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ServerBattle:
    path: Path
    room_id: str
    format: str
    p1: str
    p2: str
    winner: str          # username, "" for a tie
    seed: str
    turns: int
    end_type: str        # "normal", "forfeit", ...
    timestamp: str
    log: tuple[str, ...]
    p1_team: tuple       # parsed set dicts as the server stored them
    p2_team: tuple

    @property
    def battle_id(self) -> str:
        return battle_uid(self.room_id, self.seed)

    def side_of(self, username: str) -> str | None:
        u = to_id(username)
        if to_id(self.p1) == u:
            return "p1"
        if to_id(self.p2) == u:
            return "p2"
        return None

    def won_by(self, username: str) -> int | None:
        """1 win, 0 loss, None tie/unknown, for the given player."""
        if not self.winner:
            return None
        return int(to_id(self.winner) == to_id(username))


def to_id(name: str) -> str:
    """Showdown's toID: lowercase alphanumerics only."""
    return "".join(ch for ch in (name or "").lower() if ch.isalnum())


def battle_uid(room_id: str, seed: str) -> str:
    h = hashlib.sha256((seed or room_id).encode()).hexdigest()[:10]
    return f"{room_id}~{h}"


def read(path: Path) -> ServerBattle | None:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None          # partially written; try again next scan
    return from_dict(d, Path(path))


def from_dict(d: dict, path: Path) -> ServerBattle | None:
    """A battle from the simulator's log JSON (a file here, or sent by a helper PC)."""
    if not isinstance(d, dict) or "p1" not in d:
        return None
    return ServerBattle(
        path=Path(path), room_id=str(d.get("roomid") or Path(path).stem),
        format=str(d.get("format") or ""), p1=str(d.get("p1") or ""),
        p2=str(d.get("p2") or ""), winner=str(d.get("winner") or ""),
        seed=str(d.get("seed") or _seed_from_input(d.get("inputLog") or [])),
        turns=int(d.get("turns") or 0), end_type=str(d.get("endType") or ""),
        timestamp=str(d.get("timestamp") or ""),
        log=tuple(d.get("log") or ()),
        p1_team=tuple(d.get("p1team") or ()), p2_team=tuple(d.get("p2team") or ()),
    )


def _seed_from_input(input_log: list) -> str:
    for entry in input_log:
        if isinstance(entry, str) and entry.startswith(">start"):
            try:
                seed = json.loads(entry[len(">start"):]).get("seed")
                return ",".join(map(str, seed)) if isinstance(seed, list) else str(seed or "")
            except ValueError:
                pass
    return ""


class ServerLogWatcher:
    """Incrementally finds server battle logs that involve given usernames.

    Thread-safe: many runner workers share one watcher. Each file is parsed at
    most once (successfully); the index maps every player's id to the battles
    they appeared in.
    """

    def __init__(self, ps_root: Path, battle_format: str, since: float | None = None,
                 logs_root: Path | None = None):
        self.root = Path(logs_root) if logs_root else Path(ps_root) / "logs"
        self.format = battle_format
        self.since = (since if since is not None else time.time()) - 5.0
        self._seen: set[Path] = set()
        self._by_player: dict[str, list[ServerBattle]] = {}
        self._lock = threading.Lock()

    @classmethod
    def for_cfg(cls, cfg, battle_format: str | None = None, since: float | None = None):
        """`server.logs_root` overrides <ps_root>/logs (tests, unusual installs)."""
        lr = cfg.get("server.logs_root") or ""
        return cls(cfg.path_of("server.ps_root"), battle_format or cfg["battle_format"],
                   since=since, logs_root=cfg.path_of("server.logs_root") if lr else None)

    def _candidates(self) -> list[Path]:
        if not self.root.exists():
            return []
        out: list[Path] = []
        # logs/<YYYY-MM>/<format>/<YYYY-MM-DD>/<format>-N.log.json. Only the
        # months/days that can contain files newer than `since` are listed, so
        # a large history does not slow every poll down.
        for month in sorted(self.root.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]")):
            fmt_dir = month / self.format
            if not fmt_dir.is_dir():
                continue
            for day in fmt_dir.iterdir():
                try:
                    if day.stat().st_mtime < self.since:
                        continue
                except OSError:
                    continue
                out.extend(day.glob("*.log.json"))
        return out

    def scan(self) -> int:
        """Parse new log files. Returns how many were added."""
        added = 0
        with self._lock:
            for p in self._candidates():
                if p in self._seen:
                    continue
                try:
                    if p.stat().st_mtime < self.since:
                        self._seen.add(p)
                        continue
                except OSError:
                    continue
                b = read(p)
                if b is None:
                    continue                     # retry next scan
                self._seen.add(p)
                for who in (b.p1, b.p2):
                    self._by_player.setdefault(to_id(who), []).append(b)
                added += 1
        return added

    def battles_between(self, a: str, b: str) -> list[ServerBattle]:
        with self._lock:
            ib = to_id(b)
            return [x for x in self._by_player.get(to_id(a), [])
                    if ib in (to_id(x.p1), to_id(x.p2))]

    def any_logs_seen(self) -> bool:
        with self._lock:
            return bool(self._seen)

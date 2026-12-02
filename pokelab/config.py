"""Single source of truth for run configuration."""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # setup not finished yet; UI still needs to boot
    yaml = None

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict[str, Any] = {
    "run_name": "baseline",
    "notes": "",
    "seed": 20260817,
    "battle_format": "gen9ou",
    "server": {
        "host": "localhost",
        "port": 8000,
        "ps_root": "external/pokemon-showdown",
        "auto_start": True,
        "node_max_old_space_mb": 4096,
        "node_bin": "",   # blank = auto-discover (see server.find_node)
    },
    "teams": {
        "mine": "",
        "meta_dir": "teams/meta/gen9ou",
        "meta_include": [],
        "meta_exclude": [],
        "holdout": [],
    },
    "engines": {
        "my_seat": "scripted",
        "opp_seat": "scripted",
        "scripted": {"kind": "heuristic"},
        "foulplay": {
            "root": "external/foul-play",
            "python": "",
            "bot_mode": "accept_challenge",
            "search_time_ms": 250,
            "search_parallelism": 2,
            "log_level": "INFO",
            "team_root": "",          # discovered by preflight
            "team_arg_form": "",      # discovered by preflight
            "args": {
                "websocket_uri": "--websocket-uri",
                "username": "--ps-username",
                "bot_mode": "--bot-mode",
                "pokemon_format": "--pokemon-format",
                "team": "--team-name",
                "run_count": "--run-count",
                "search_time_ms": "--search-time-ms",
                "search_parallelism": "--search-parallelism",
                "log_level": "--log-level",
            },
        },
    },
    "batch": {
        "battles_per_matchup": 200,
        "workers": 4,
        "shard_size": 25,
        "timeout_per_battle_s": 300,
    },
    "optimize": {
        "space_file": "config/space.yaml",
        "sweeps": 3,
        "rungs": [60, 180, 500],
        "target_wr": 0.55,
    },
    "storage": {
        "db": "data/lab.sqlite",
        "replays": "data/replays",
        "battlelogs": "data/battlelogs",
        "reports": "reports",
    },
    "ui": {
        "theme": "dark",
        "sound_on_finish": True,
        "show_tips": True,
        "confirm_destructive": True,
    },
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self, raw: dict[str, Any], path: Path | None = None):
        self.raw = raw
        self.path = path

    # -- access -----------------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.raw
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.raw
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = value

    def __getitem__(self, k: str) -> Any:
        return self.raw[k]

    # -- identity ---------------------------------------------------------
    @property
    def hash(self) -> str:
        payload = {k: v for k, v in self.raw.items() if k != "ui"}
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode()
        ).hexdigest()[:12]

    @property
    def run_id(self) -> str:
        # An explicit override lets the optimizer accumulate several racing
        # rungs into ONE run instead of forking a new run per battle count.
        override = self.raw.get("run_id_override")
        if override:
            return str(override)
        return f"{self.raw.get('run_name', 'run')}-{self.hash}"

    @property
    def git_sha(self) -> str:
        try:
            return subprocess.check_output(
                ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except Exception:
            return "nogit"

    @property
    def websocket(self) -> str:
        return f"ws://{self.get('server.host')}:{self.get('server.port')}/showdown/websocket"

    def path_of(self, dotted: str) -> Path:
        v = self.get(dotted) or ""
        p = Path(v)
        return p if p.is_absolute() else (ROOT / p)

    # -- io ---------------------------------------------------------------
    def save(self, path: Path | None = None) -> Path:
        # Never write back over config/default.yaml — that file ships with the
        # project and is the base layer. User state belongs in current.yaml.
        target = Path(path or self.path or ROOT / "config" / "current.yaml")
        if target.name == "default.yaml":
            target = ROOT / "config" / "current.yaml"
        target.parent.mkdir(parents=True, exist_ok=True)
        if yaml is None:
            target.with_suffix(".json").write_text(json.dumps(self.raw, indent=2))
            return target.with_suffix(".json")
        target.write_text(yaml.safe_dump(self.raw, sort_keys=False))
        self.path = target
        return target


def load(path: str | Path | None = None) -> Config:
    """Load config, layering: DEFAULTS < config/default.yaml < given path."""
    raw = copy.deepcopy(DEFAULTS)
    candidates = []
    if (ROOT / "config" / "default.yaml").exists():
        candidates.append(ROOT / "config" / "default.yaml")
    if path:
        candidates.append(Path(path))
    elif (ROOT / "config" / "current.yaml").exists():
        candidates.append(ROOT / "config" / "current.yaml")

    for c in candidates:
        if not Path(c).exists() or yaml is None:
            continue
        try:
            over = yaml.safe_load(Path(c).read_text()) or {}
            raw = _deep_merge(raw, over)
        except Exception:
            pass
    # self.path is where save() will write: the explicit path if given,
    # otherwise current.yaml — never default.yaml.
    if path:
        target = Path(path)
    else:
        target = ROOT / "config" / "current.yaml"
    return Config(raw, target)

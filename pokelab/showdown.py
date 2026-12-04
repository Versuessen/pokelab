"""Ask the installed Pokemon Showdown what is true, instead of hardcoding it.

Everything here shells out to the local Showdown checkout (node). Results that
cannot change while the checkout stays the same (format lists, per-format
mechanics) are cached in SQLite keyed by the Showdown commit, so a `git pull`
of Showdown invalidates them automatically.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
FORMAT_INFO_JS = HERE / "js" / "format_info.js"

MECHANICS = ("tera", "mega", "zmove", "dynamax")
MECHANIC_LABEL = {"tera": "Terastallization", "mega": "Mega Evolution",
                  "zmove": "Z-Moves", "dynamax": "Dynamax"}


class ShowdownError(RuntimeError):
    pass


@dataclass
class FormatInfo:
    id: str
    exists: bool
    name: str = ""
    gen: int = 0
    mod: str = ""
    game_type: str = "singles"
    mechanics: dict = field(default_factory=dict)

    @property
    def active_mechanics(self) -> list[str]:
        """Mechanics a player can actually use in this format."""
        return [m for m in MECHANICS if self.mechanics.get(m)]

    @property
    def is_singles(self) -> bool:
        return self.game_type == "singles"


def _node(cfg_or_none=None) -> str:
    from .server import find_node
    explicit = cfg_or_none.get("server.node_bin", "") if cfg_or_none is not None else ""
    node = find_node(explicit)
    if not node:
        raise ShowdownError("Node.js not found")
    return node


def commit(ps_root: Path) -> str:
    """Showdown git commit, or 'unknown'. Part of every result's provenance.

    Installs made from a source tarball (no git, e.g. the Windows desktop app)
    record their commit in .pokelab-commit."""
    head = Path(ps_root) / ".git" / "HEAD"
    stamp = Path(ps_root) / ".pokelab-commit"
    if stamp.exists() and not head.exists():
        return stamp.read_text(encoding="utf-8").strip()[:12]
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ps_root),
                           capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()[:12]
    except Exception:
        pass
    try:
        ref = head.read_text().strip()
        if ref.startswith("ref:"):
            return (Path(ps_root) / ".git" / ref[5:]).read_text().strip()[:12]
        return ref[:12]
    except Exception:
        return "unknown"


def _cache_key(ps_root: Path) -> str:
    """Showdown commit + our probe script's hash: either changing invalidates."""
    import hashlib
    js = hashlib.sha256(FORMAT_INFO_JS.read_bytes()).hexdigest()[:8]
    return f"{commit(ps_root)}:{js}"


def built(ps_root: Path) -> bool:
    return (Path(ps_root) / "dist" / "sim" / "index.js").exists()


def _run_info(ps_root: Path, arg: str, node: str, timeout: int = 120) -> object:
    if not built(ps_root):
        raise ShowdownError(
            f"Showdown at {ps_root} is not built yet (no dist/). Start the server once "
            "(it builds on first start) or run `node build` inside it.")
    r = subprocess.run([node, str(FORMAT_INFO_JS), str(ps_root), arg],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise ShowdownError((r.stderr or r.stdout).strip()[-400:])
    return json.loads(r.stdout)


def format_info(cfg, fmt: str, con=None) -> FormatInfo:
    """Mechanics and metadata for one format, from the simulator itself."""
    ps_root = cfg.path_of("server.ps_root")
    key = _cache_key(ps_root)
    if con is not None:
        row = con.execute("SELECT info_json FROM format_cache WHERE ps_commit=? AND format=?",
                          (key, fmt)).fetchone()
        if row:
            return _to_info(json.loads(row["info_json"]))
    raw = _run_info(ps_root, fmt, _node(cfg))
    if con is not None:
        con.execute("INSERT OR REPLACE INTO format_cache (ps_commit, format, info_json) "
                    "VALUES (?,?,?)", (key, fmt, json.dumps(raw)))
    return _to_info(raw)


def _to_info(raw: dict) -> FormatInfo:
    return FormatInfo(id=raw.get("id", ""), exists=bool(raw.get("exists")),
                      name=raw.get("name", ""), gen=int(raw.get("gen") or 0),
                      mod=raw.get("mod", ""), game_type=raw.get("gameType", "singles"),
                      mechanics=raw.get("mechanics") or {})


def list_formats(cfg, singles_only: bool = True, con=None) -> list[dict]:
    """The server's own format list (replaces v13's hardcoded COMMON_FORMATS)."""
    ps_root = cfg.path_of("server.ps_root")
    key = _cache_key(ps_root)
    rows = None
    if con is not None:
        row = con.execute("SELECT info_json FROM format_cache WHERE ps_commit=? AND format='__list__'",
                          (key,)).fetchone()
        if row:
            rows = json.loads(row["info_json"])
    if rows is None:
        rows = _run_info(ps_root, "--list", _node(cfg))
        if con is not None:
            con.execute("INSERT OR REPLACE INTO format_cache (ps_commit, format, info_json) "
                        "VALUES (?,?,?)", (key, "__list__", json.dumps(rows)))
    if singles_only:
        # Team-preview singles where you bring your own team; random formats
        # and custom games are not team-building targets.
        rows = [r for r in rows if r.get("gameType") == "singles" and not r.get("team")
                and "customgame" not in r["id"]]
    return rows


# ---------------------------------------------------------------- team CLI
def team_cli(cfg, command: str, text: str, *args: str, timeout: int = 60) -> str:
    """Run `pokemon-showdown <command>` (pack-team, export-team, json-team...)."""
    ps_root = cfg.path_of("server.ps_root")
    r = subprocess.run([_node(cfg), "pokemon-showdown", command, *args], cwd=str(ps_root),
                       input=text, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise ShowdownError(f"{command} failed: {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout

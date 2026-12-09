"""Data for the desktop app's team builder and format picker.

Everything comes from the installed Showdown simulator (js/teams_tool.js), so a
new format or regulation (e.g. a new Pokémon Champions regulation) shows up as
soon as Showdown has it, with no code change here.

Pixel icons are Showdown's own menu sprites, downloaded once from Showdown's
sprite server into data/icons/ on the user's computer (they are not shipped
with PokeLab).
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "data" / "app"
ICON_DIR = ROOT / "data" / "icons"
SPRITES = "https://play.pokemonshowdown.com/sprites/"
DEX_DATA_JS = "https://play.pokemonshowdown.com/js/battle-dex-data.js"
ICON_SHEET = "pokemonicons-sheet.png"   # 12 columns of 40x30
ITEM_SHEET = "itemicons-sheet.png"      # 16 columns of 24x24
NEW_FOR_DAYS = 45

_lock = threading.RLock()
_tools = None
_tools_commit = None
_movepools: dict[tuple[str, str], list] = {}


def _cfg():
    from . import config as cfgmod
    return cfgmod.load(None)


def showdown_commit(cfg=None) -> str:
    from .showdown import commit
    cfg = cfg or _cfg()
    return commit(cfg.path_of("server.ps_root"))


def call(**req) -> dict:
    """One request to the shared teams_tool process (serialised: it is a pipe).
    Restarted when Showdown changed underneath it (auto-update)."""
    global _tools, _tools_commit
    from .sdtools import ShowdownTools
    with _lock:
        cfg = _cfg()
        c = showdown_commit(cfg)
        if _tools is not None and (_tools_commit != c or _tools.proc.poll() is not None):
            _tools.close()
            _tools = None
            _movepools.clear()
        if _tools is None:
            _tools = ShowdownTools(cfg)
            _tools_commit = c
        return _tools.call(**req)


def reset() -> None:
    global _tools
    with _lock:
        if _tools is not None:
            _tools.close()
        _tools = None
        _movepools.clear()


# ------------------------------------------------------------------- formats
def _known_path() -> Path:
    return APP_DIR / "known_formats.json"


def classify(f: dict) -> str:
    """ready | unsupported | random | other.

    'ready': a format PokeLab can train for (you bring the team; singles or
    doubles, i.e. one or two Pokémon active per side). Triples, multi battles
    (four players) and free-for-all are 'unsupported'.
    """
    if f.get("random"):
        return "random"
    if f.get("gameType") not in ("singles", "doubles"):
        return "unsupported"            # triples, multi battles, free-for-all
    if re.search(r"custom game|draft|hackmons|metronome", f["name"], re.I):
        return "other"
    return "ready"


def formats(refresh: bool = False) -> list[dict]:
    """All Showdown formats with app metadata; formats first seen in the last
    NEW_FOR_DAYS days are marked new (the first run marks nothing)."""
    commit = showdown_commit()
    cache = APP_DIR / f"formats-{commit}.json"
    if cache.exists() and not refresh:
        out = json.loads(cache.read_text("utf-8"))
    else:
        out = call(op="formats")["formats"]
        APP_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(out), "utf-8")
    known_p = _known_path()
    known = json.loads(known_p.read_text("utf-8")) if known_p.exists() else None
    now = time.time()
    if known is None:                       # first run: everything is "known"
        known = {f["id"]: 0 for f in out}
    changed = False
    for f in out:
        if f["id"] not in known:
            known[f["id"]] = now
            changed = True
    if changed or not known_p.exists():
        APP_DIR.mkdir(parents=True, exist_ok=True)
        known_p.write_text(json.dumps(known), "utf-8")
    # The current regulation: the newest regulation tag Showdown has
    # ("Reg M-D" > "Reg M-C" > "Reg I"); every format using it is marked.
    tags = {}
    for f in out:
        m = re.search(r"Reg(?:ulation)? ([A-Z])(?:-([A-Z]))?\b", f["name"])
        if m:
            tags[f["id"]] = (m.group(1), m.group(2) or "")
    newest = max(tags.values()) if tags else None
    current = {fid for fid, t in tags.items() if t == newest}
    for f in out:
        seen = known.get(f["id"], 0)
        f["new"] = bool(seen) and now - seen < NEW_FOR_DAYS * 86400
        f["current"] = f["id"] in current
        f["status"] = classify(f)
    return out


def format_meta(fmt: str) -> dict:
    for f in formats():
        if f["id"] == fmt:
            return f
    raise ValueError(f"unknown format {fmt}")


# ----------------------------------------------------------------- dex pools
def pool(fmt: str) -> dict:
    """Legal species, items, abilities, natures and types of one format, with
    icon positions. Cached per Showdown commit."""
    commit = showdown_commit()
    cache = APP_DIR / "pools" / commit / f"{fmt}.json"
    if cache.exists():
        return json.loads(cache.read_text("utf-8"))
    data = call(op="pool", format=fmt)
    idx = icon_index()
    for s in data["species"]:
        s["icon"] = species_icon(s["id"], s["num"], idx)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data), "utf-8")
    return data


def movepool(fmt: str, species: str) -> list[dict]:
    key = (fmt, species)
    with _lock:
        if key not in _movepools:
            _movepools[key] = call(op="movepool", format=fmt, species=species)["moves"]
        return _movepools[key]


def stats(fmt: str, sets: list[dict]) -> list[dict | None]:
    return call(op="stats", format=fmt, sets=sets)["stats"]


def validate(fmt: str, sets: list[dict]) -> list[str]:
    sets = [s for s in sets if s and s.get("species")]
    if not sets:
        return []
    return call(op="validate", format=fmt, sets=sets)["problems"] or []


def import_text(text: str) -> list[dict]:
    return call(op="import", text=text)["sets"]


def export(sets: list[dict]) -> str:
    sets = [s for s in sets if s and s.get("species")]
    return call(op="export", sets=sets)["text"] if sets else ""


# --------------------------------------------------------------------- icons
def _get(url: str, timeout: float = 60) -> bytes:
    """GET with the system's certificates, falling back to certifi's bundle
    (some Python builds cannot read the operating system's store)."""
    import ssl
    req = urllib.request.Request(url, headers={"User-Agent": "PokeLab (local team lab; +https://github.com/Versuessen/pokelab)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except (ssl.SSLError, urllib.error.URLError) as exc:
        if not isinstance(exc, ssl.SSLError) and not isinstance(getattr(exc, "reason", None), ssl.SSLError):
            raise
        try:
            import certifi
        except ImportError:
            raise exc from None
        ctx = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return r.read()


def parse_icon_index(js: str) -> dict[str, int]:
    """BattlePokemonIconIndexes from Showdown's client data: {id: 'a+b'} -> int."""
    m = re.search(r"BattlePokemonIconIndexes\s*=\s*\{(.*?)\};", js, re.S)
    if not m:
        raise ValueError("icon index table not found")
    out = {}
    for key, expr in re.findall(r"([a-z0-9]+)\s*:\s*([0-9+\s]+)", m.group(1)):
        out[key] = sum(int(x) for x in expr.split("+") if x.strip())
    return out


def icon_index() -> dict[str, int]:
    p = ICON_DIR / "icon-index.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else {}


def species_icon(sid: str, num: int, idx: dict[str, int] | None = None) -> int:
    """Same rule as Showdown's client (Dex.getPokemonIconNum)."""
    idx = icon_index() if idx is None else idx
    n = num if 0 < (num or 0) <= 1025 else 0
    return idx.get(sid, n)


def icon_map() -> dict:
    """{"species": {id: icon index}, "items": {id: sprite index}} for every
    species and item the simulator knows (cached per Showdown commit)."""
    commit = showdown_commit()
    cache = APP_DIR / f"iconmap-{commit}.json"
    idx = icon_index()
    if cache.exists() and json.loads(cache.read_text("utf-8")).get("indexed") == bool(idx):
        return json.loads(cache.read_text("utf-8"))
    d = call(op="dexnums")
    out = {"species": {k: species_icon(k, n, idx) for k, n in d["species"].items()},
           "items": d["items"], "indexed": bool(idx)}
    APP_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out), "utf-8")
    return out


def icons_ready() -> bool:
    return all((ICON_DIR / f).exists() and (ICON_DIR / f).stat().st_size > 0
               for f in (ICON_SHEET, ITEM_SHEET, "icon-index.json"))


ICON_STATE: dict = {"error": None, "tried_at": 0.0, "running": False}


def ensure_icons_async(min_gap_s: float = 90) -> None:
    """Retry a failed icon download in the background (at most every `min_gap_s`)."""
    if icons_ready() or ICON_STATE["running"] or time.time() - ICON_STATE["tried_at"] < min_gap_s:
        return

    def run():
        try:
            ensure_icons(log=lambda m: None)
        except Exception:  # noqa: BLE001  (recorded in ICON_STATE)
            pass
    threading.Thread(target=run, daemon=True, name="icons").start()


def icon_sheet(name: str) -> bytes:
    if name not in (ICON_SHEET, ITEM_SHEET):
        raise ValueError("unknown icon sheet")
    return (ICON_DIR / name).read_bytes()


def ensure_icons(log=print, max_age_days: float = 30) -> None:
    """Download Showdown's icon sheets and icon index (refreshed monthly, so
    newly added Pokémon get their icons)."""
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    idx_p = ICON_DIR / "icon-index.json"
    fresh = icons_ready() and time.time() - idx_p.stat().st_mtime < max_age_days * 86400
    if fresh:
        return
    log("downloading Pokémon and item icons from Showdown")
    ICON_STATE.update(running=True, tried_at=time.time())
    try:
        got = {}
        for name in (ICON_SHEET, ITEM_SHEET):
            data = _get(SPRITES + name)
            if not data.startswith(b"\x89PNG") or b"IEND" not in data[-64:]:
                raise ValueError(f"{name}: incomplete or not a PNG ({len(data)} bytes)")
            got[name] = data
        idx = parse_icon_index(_get(DEX_DATA_JS).decode("utf-8", "replace"))
        for name, data in got.items():          # all or nothing, never a half-written sheet
            tmp = ICON_DIR / (name + ".part")
            tmp.write_bytes(data)
            tmp.replace(ICON_DIR / name)
        tmp = ICON_DIR / "icon-index.json.part"
        tmp.write_text(json.dumps(idx), "utf-8")
        tmp.replace(idx_p)
        ICON_STATE["error"] = None
    except Exception as exc:  # noqa: BLE001
        ICON_STATE["error"] = f"{type(exc).__name__}: {exc}"
        if icons_ready():                       # old icons still there: keep using them
            log(f"icon refresh failed ({exc}); keeping the previous icons")
            return
        raise
    finally:
        ICON_STATE["running"] = False
    # pools carry icon numbers: recompute them with the new index
    for p in (APP_DIR / "pools").glob("*/*.json"):
        p.unlink()
    log(f"icons ready ({len(idx)} special formes)")

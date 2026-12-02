"""Teams browser — browse and install competitive teams like mods.

Sources Smogon's official sample-team threads (the same place hs_deoxys_ho and
hs_spikestack came from), caches the index locally, and lets you toggle teams
in and out of your gauntlet.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = {"User-Agent": "Mozilla/5.0 (compatible; pokelab/1.0)"}

# Smogon sample-team threads per format. Singles only unless noted: foul-play
# and the poke-engine build are singles engines, so doubles formats are listed
# but flagged as unsupported for battling.
CATALOG_SOURCES: list[dict] = [
    {"format": "gen9ou", "tier": "OU", "gen": 9, "singles": True,
     "url": "https://www.smogon.com/forums/threads/sv-ou-sample-teams-new-samples-added-post-scl-and-olt.3712513/"},
    {"format": "gen9championsou", "tier": "Champions OU", "gen": 9, "singles": True,
     "url": ""},
    {"format": "gen9ubers", "tier": "Ubers", "gen": 9, "singles": True,
     "url": "https://www.smogon.com/forums/forums/ubers.62/"},
    {"format": "gen9uu", "tier": "UU", "gen": 9, "singles": True,
     "url": "https://www.smogon.com/forums/forums/underused.63/"},
    {"format": "gen9ru", "tier": "RU", "gen": 9, "singles": True,
     "url": "https://www.smogon.com/forums/forums/rarelyused.64/"},
    {"format": "gen9nu", "tier": "NU", "gen": 9, "singles": True,
     "url": "https://www.smogon.com/forums/forums/neverused.65/"},
    {"format": "gen9anythinggoes", "tier": "AG", "gen": 9, "singles": True,
     "url": "https://www.smogon.com/forums/forums/anything-goes.253/"},
    {"format": "gen8ou", "tier": "OU", "gen": 8, "singles": True,
     "url": "https://www.smogon.com/forums/forums/ss-ou.652/"},
    {"format": "gen7ou", "tier": "OU", "gen": 7, "singles": True,
     "url": "https://www.smogon.com/forums/forums/sm-ou.539/"},
    {"format": "gen6ou", "tier": "OU", "gen": 6, "singles": True,
     "url": "https://www.smogon.com/forums/forums/xy-ou.463/"},
    {"format": "gen5ou", "tier": "OU", "gen": 5, "singles": True,
     "url": "https://www.smogon.com/forums/forums/bw-ou.219/"},
    {"format": "gen4ou", "tier": "OU", "gen": 4, "singles": True,
     "url": "https://www.smogon.com/forums/forums/dpp-ou.253/"},
    {"format": "gen3ou", "tier": "OU", "gen": 3, "singles": True,
     "url": "https://www.smogon.com/forums/forums/adv-ou.246/"},
    {"format": "gen2ou", "tier": "OU", "gen": 2, "singles": True,
     "url": "https://www.smogon.com/forums/forums/gsc-ou.245/"},
    {"format": "gen1ou", "tier": "OU", "gen": 1, "singles": True,
     "url": "https://www.smogon.com/forums/forums/rby-ou.244/"},
]

# Smogon's forum blocks automated requests (HTTP 403), so the browser ships a
# verified seed catalog of real sample-team pastes and treats scraping as a
# bonus. Pastes themselves are fetchable, so installing works either way.
SEED_CATALOG: list[dict] = [
    # gen9 OU — Smogon SV OU sample teams, updated 2026-07-13 (post-SPL,
    # post-Tera Blast ban). Verified reachable.
    ("57780b9afe26d51b", "LO Outrage Dragonite + Hazards Deoxys-S HO", "Vert", "hyper offense"),
    ("5e8f4b8ad86c3163", "Dragonite + Darkrai Hazard Stack", "CTC", "balance"),
    ("efd0a22207f6e5f9", "Dragapult + Ogerpon-Wellspring BO", "Vert", "bulky offense"),
    ("6f16c982909428f7", "SD Gliscor Removal Stall", "", "stall"),
    ("973922f6b4b266e5", "Zarude Sun", "Ewin", "weather"),
    ("dce51a40b1e57f2d", "Samurott + Blissey + Ogerpon Fat Balance", "ABR", "balance"),
    ("f3c47120f38435fc", "LO Ceruledge Screens", "hellom", "hyper offense"),
    ("54d94a017c0f67ee", "AV Tornadus-T + Specs Kyurem BO", "", "bulky offense"),
    ("43eb8733a7cff75e", "Hawlucha + Gholdengo Grassy Terrain", "", "other"),
]

ARCHETYPES = {
    "hyper offense": ["hyper offense", " ho ", "screens", "webs", "suicide lead"],
    "bulky offense": ["bulky offense", " bo ", "bulky attackers"],
    "balance": ["balance", "spikestack", "spike stack", "hazard stack"],
    "stall": ["stall", "fat "],
    "weather": ["rain", "sun", "sand", "snow", "hail", "drizzle", "drought"],
    "trick room": ["trick room", " tr "],
}


@dataclass
class BrowserTeam:
    id: str
    name: str
    author: str
    paste_url: str
    battle_format: str
    tier: str
    gen: int
    archetype: str
    source: str

    def dict(self) -> dict:
        return asdict(self)


def _classify(name: str) -> str:
    low = f" {name.lower()} "
    for arch, keys in ARCHETYPES.items():
        if any(k in low for k in keys):
            return arch
    return "other"


def _fetch(url: str, timeout: int = 45) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


PASTE_RE = re.compile(r'https?://pokepast\.es/([0-9a-f]{16})')


def scrape_thread(src: dict, log=print) -> list[BrowserTeam]:
    """Pull pokepaste links plus their surrounding label out of a thread."""
    try:
        html = _fetch(src["url"])
    except Exception as exc:
        log(f"[browser] {src['format']}: {exc}")
        return []

    teams: list[BrowserTeam] = []
    seen: set[str] = set()
    for m in PASTE_RE.finditer(html):
        pid = m.group(1)
        if pid in seen:
            continue
        seen.add(pid)
        # The visible label usually sits just before the anchor.
        window = html[max(0, m.start() - 700):m.start()]
        text = re.sub(r"<[^>]+>", " ", window)
        text = re.sub(r"\s+", " ", text).strip()
        name = text[-90:].strip() if text else f"team {pid[:6]}"
        author = ""
        am = re.search(r"\bby\s+([A-Za-z0-9_ .\-]{2,24})\s*$", name)
        if am:
            author = am.group(1).strip()
        teams.append(BrowserTeam(
            id=pid, name=name or f"team {pid[:6]}", author=author,
            paste_url=f"https://pokepast.es/{pid}",
            battle_format=src["format"], tier=src["tier"], gen=src["gen"],
            archetype=_classify(name), source=src["url"]))
    log(f"[browser] {src['format']}: {len(teams)} team(s)")
    return teams


def catalog_path(cfg) -> Path:
    return ROOT / "data" / "teams_catalog.json"


def seed_teams() -> list[dict]:
    src = CATALOG_SOURCES[0]
    return [BrowserTeam(
        id=pid, name=name, author=author,
        paste_url=f"https://pokepast.es/{pid}",
        battle_format="gen9ou", tier="OU", gen=9,
        archetype=arch, source=src["url"]).dict()
        for pid, name, author, arch in SEED_CATALOG]


def from_pkmn_api(src: dict, log=print) -> list[dict]:
    """Validated sample teams from data.pkmn.cc (v2 primary source).

    The API aggregates the sample-team threads linked from Showdown's
    config/formats.ts and Smogon's RoA, re-validated daily. Entries carry the
    team text, so installing needs no pokepaste fetch.
    """
    from . import usage as usage_mod
    try:
        teams, fetched = usage_mod.fetch_sample_teams(src["format"], log=log)
    except Exception as exc:
        log(f"[browser] pkmn API {src['format']}: {exc}")
        return []
    if not teams:
        return []
    out = []
    for t in teams:
        sets = t.get("data") or []
        tid = hashlib.sha256(json.dumps(sets, sort_keys=True).encode()).hexdigest()[:16]
        out.append(dict(BrowserTeam(
            id=tid, name=t.get("name") or tid, author=t.get("author") or "",
            paste_url="", battle_format=src["format"], tier=src["tier"], gen=src["gen"],
            archetype=_classify(t.get("name") or ""), source="pkmn").dict(), sets=sets,
            fetched_at=fetched))
    log(f"[browser] {src['format']}: {len(out)} team(s) from the pkmn teams API")
    return out


def refresh(cfg, formats: list[str] | None = None, log=print) -> list[dict]:
    """Rebuild the catalog: pkmn teams API first, forum scraping and the
    built-in seed list only as fallbacks (v13 scraped forum HTML only)."""
    wanted = [s for s in CATALOG_SOURCES
              if not formats or s["format"] in formats]
    out: list[dict] = []
    for src in wanted:
        got = from_pkmn_api(src, log=log)
        if not got and src.get("url"):
            got = [t.dict() for t in scrape_thread(src, log=log)]
        out += got

    if not out:
        log("[browser] scraping returned nothing (Smogon blocks bots); "
            "using the built-in verified catalog")
        out = seed_teams()
        if formats:
            out = [t for t in out if t["battle_format"] in formats]

    p = catalog_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    existing = load_catalog(cfg)
    merged = {t["id"]: t for t in existing}
    for t in out:
        merged[t["id"]] = t
    payload = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "teams": list(merged.values())}
    p.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    log(f"[browser] catalog now holds {len(payload['teams'])} team(s)")
    return payload["teams"]


def add_by_url(cfg, url: str, battle_format: str = "gen9ou",
               name: str = "", log=print) -> dict:
    """Add any pokepaste link by hand — the escape hatch when a team is not
    in the catalog."""
    m = PASTE_RE.search(url) or re.search(r"([0-9a-f]{16})", url)
    if not m:
        raise RuntimeError("that does not look like a pokepast.es link")
    pid = m.group(1)
    t = BrowserTeam(id=pid, name=name or f"custom {pid[:6]}", author="",
                    paste_url=f"https://pokepast.es/{pid}",
                    battle_format=battle_format, tier="", gen=0,
                    archetype=_classify(name), source="manual").dict()
    cat = load_catalog(cfg)
    cat = [c for c in cat if c["id"] != pid] + [t]
    catalog_path(cfg).parent.mkdir(parents=True, exist_ok=True)
    catalog_path(cfg).write_text(json.dumps(
        {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
         "teams": cat}, indent=1), encoding="utf-8")
    log(f"[browser] catalogued {t['name']}")
    return t


def load_catalog(cfg) -> list[dict]:
    p = catalog_path(cfg)
    if not p.exists():
        return seed_teams()
    try:
        return json.loads(p.read_text()).get("teams", [])
    except Exception:
        return []


def installed(cfg, battle_format: str) -> set[str]:
    d = ROOT / "teams" / "meta" / battle_format
    if not d.exists():
        return set()
    out = set()
    for f in d.glob("*.txt"):
        head = f.read_text(errors="ignore")[:200]
        m = re.search(r"#\s*pokelab-id:\s*(\w+)", head)
        out.add(m.group(1) if m else f.stem)
    return out


def install(cfg, team_id: str, log=print) -> Path:
    """Fetch a paste and add it to the gauntlet for its format."""
    cat = {t["id"]: t for t in load_catalog(cfg)}
    t = cat.get(team_id)
    if not t:
        raise RuntimeError(f"unknown team id {team_id}")

    if t.get("sets"):
        from .sdtools import ShowdownTools
        with ShowdownTools(cfg) as sd:
            raw = sd.export(t["sets"])
    else:
        raw = _fetch(t["paste_url"].rstrip("/") + "/raw")
    if "@" not in raw and "Ability:" not in raw:
        raise RuntimeError("paste did not look like a Showdown export")

    safe = re.sub(r"[^a-z0-9]+", "_", t["name"].lower()).strip("_")[:40] or t["id"][:8]
    d = ROOT / "teams" / "meta" / t["battle_format"]
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"{safe}.txt"
    # Slash options (e.g. "Stone Edge / Crunch") are not legal for validation.
    cleaned, notes = _resolve_slashes(raw)
    header = (f"# pokelab-id: {t['id']}\n# source: {t['paste_url'] or 'pkmn teams API'}\n"
              f"# name: {t['name']}\n")
    dest.write_text(header + cleaned, encoding="utf-8")
    if notes:
        log(f"[browser] resolved {notes} slash option(s) in {dest.name}")
    log(f"[browser] installed {dest.name} ({t['battle_format']})")
    return dest


def _resolve_slashes(text: str) -> tuple[str, int]:
    """Take the first option where a paste offers 'A / B'."""
    out, n = [], 0
    for line in text.split("\n"):
        if line.strip().startswith("-") and "/" in line:
            head, _, _rest = line.partition("/")
            out.append(head.rstrip())
            n += 1
        else:
            out.append(line)
    return "\n".join(out), n


def uninstall(cfg, battle_format: str, stem: str, log=print) -> bool:
    f = ROOT / "teams" / "meta" / battle_format / f"{stem}.txt"
    if f.exists():
        f.unlink()
        log(f"[browser] removed {f.name}")
        return True
    return False


def local_teams(cfg, battle_format: str) -> list[dict]:
    d = ROOT / "teams" / "meta" / battle_format
    if not d.exists():
        return []
    rows = []
    for f in sorted(d.glob("*.txt")):
        txt = f.read_text(errors="ignore")
        m = re.search(r"#\s*name:\s*(.+)", txt)
        rows.append({"stem": f.stem,
                     "name": (m.group(1).strip() if m else f.stem)[:70],
                     "bytes": f.stat().st_size})
    return rows


def formats_available() -> list[dict]:
    return [{"format": s["format"], "tier": s["tier"], "gen": s["gen"],
             "singles": s["singles"]} for s in CATALOG_SOURCES]

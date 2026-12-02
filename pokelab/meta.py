"""Smogon usage stats -> meta team library."""
from __future__ import annotations

import json
import random
import re
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://www.smogon.com/stats"

# OU-family formats use the 1695 cutoff; most others use 1630.
CUTOFFS = {"ou": 1695, "ubers": 1695, "uu": 1630, "ru": 1630, "nu": 1630, "pu": 1630}


def cutoff_for(fmt: str) -> int:
    for tier, c in CUTOFFS.items():
        if fmt.endswith(tier):
            return c
    return 1630


def latest_month(fmt: str, cutoff: int, back: int = 8) -> str:
    y, m = date.today().year, date.today().month
    for _ in range(back):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        ym = f"{y:04d}-{m:02d}"
        url = f"{BASE}/{ym}/chaos/{fmt}-{cutoff}.json"
        try:
            req = urllib.request.Request(url, method="HEAD",
                                         headers={"User-Agent": "pokelab/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                if r.status == 200:
                    return ym
        except Exception:
            continue
    raise RuntimeError(f"no usage stats found for {fmt}-{cutoff} in the last {back} months")


def fetch_usage(fmt: str = "gen9ou", cutoff: int | None = None,
                month: str | None = None, cache_dir: Path | None = None,
                log=print) -> dict:
    cutoff = cutoff or cutoff_for(fmt)
    cache_dir = Path(cache_dir or ROOT / "data" / "usage")
    month = month or latest_month(fmt, cutoff)
    out = cache_dir / month / f"{fmt}-{cutoff}.json"
    if out.exists():
        log(f"using cached usage stats {month}/{fmt}-{cutoff}")
        return json.loads(out.read_text())
    url = f"{BASE}/{month}/chaos/{fmt}-{cutoff}.json"
    log(f"fetching {url}")
    out.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "pokelab/1.0"})
    with urllib.request.urlopen(req, timeout=180) as r:
        data = json.loads(r.read().decode())
    out.write_text(json.dumps(data))
    return data


def top_usage(data: dict, n: int = 20) -> list[tuple[str, float]]:
    mons = data.get("data", {})
    ranked = sorted(mons.items(), key=lambda kv: -kv[1].get("usage", 0))
    return [(k, v.get("usage", 0) * 100) for k, v in ranked[:n]]


def _pick(rng: random.Random, dist: dict[str, float]) -> str:
    items = [(k, v) for k, v in dist.items() if v > 0 and k]
    if not items:
        return ""
    total = sum(v for _, v in items)
    x = rng.random() * total
    for k, v in items:
        x -= v
        if x <= 0:
            return k
    return items[-1][0]


def _pretty(ident: str) -> str:
    """Best-effort id -> display name. Validation catches what this mangles."""
    special = {
        "willowisp": "Will-O-Wisp", "uturn": "U-turn", "kingsrock": "King's Rock",
        "nevermeltice": "Never-Melt Ice", "leftovers": "Leftovers",
        "choicescarf": "Choice Scarf", "choiceband": "Choice Band",
        "choicespecs": "Choice Specs", "heavydutyboots": "Heavy-Duty Boots",
        "assaultvest": "Assault Vest", "rockyhelmet": "Rocky Helmet",
        "boosterenergy": "Booster Energy", "lifeorb": "Life Orb",
        "focussash": "Focus Sash", "airballoon": "Air Balloon",
        "knockoff": "Knock Off", "closecombat": "Close Combat",
    }
    key = re.sub(r"[^a-z0-9]", "", ident.lower())
    if key in special:
        return special[key]
    return " ".join(w.capitalize() for w in re.split(r"[-_\s]+", ident) if w)


def synth_team(data: dict, rng: random.Random, size: int = 6) -> str:
    """Sample a team from marginal usage + per-mon conditionals.

    Species are drawn independently, so team COHESION IS NOT MODELLED.
    Use for breadth screening; curate real teams for verdicts.
    """
    mons = data["data"]
    weights = {k: v["usage"] for k, v in mons.items() if v.get("usage", 0) > 0}
    chosen: list[str] = []
    base_seen: set[str] = set()
    guard = 0
    while len(chosen) < size and guard < 500:
        guard += 1
        pick = _pick(rng, weights)
        base = pick.split("-")[0]
        if pick in chosen or base in base_seen:   # species clause incl. formes
            continue
        chosen.append(pick)
        base_seen.add(base)

    blocks = []
    for name in chosen:
        d = mons[name]
        item = _pretty(_pick(rng, d.get("Items", {}))) or "Leftovers"
        ability = _pretty(_pick(rng, d.get("Abilities", {})))
        tera = _pick(rng, d.get("Tera Types", {}))
        spread = _pick(rng, d.get("Spreads", {})) or "Serious:0/0/0/0/0/0"
        nature, evs = (spread.split(":") + ["0/0/0/0/0/0"])[:2]
        try:
            ev_vals = [int(x) for x in evs.split("/")]
        except ValueError:
            ev_vals = [0] * 6
        pool = {k: v for k, v in d.get("Moves", {}).items() if k}
        moves = []
        while len(moves) < 4 and pool:
            mv = _pick(rng, pool)
            if not mv:
                break
            pool.pop(mv, None)
            moves.append(_pretty(mv))

        ev_names = ["HP", "Atk", "Def", "SpA", "SpD", "Spe"]
        ev_str = " / ".join(f"{v} {n}" for n, v in zip(ev_names, ev_vals) if v)
        lines = [f"{name} @ {item}"]
        if ability:
            lines.append(f"Ability: {ability}")
        if tera:
            lines.append(f"Tera Type: {tera.capitalize()}")
        if ev_str:
            lines.append(f"EVs: {ev_str}")
        lines.append(f"{nature} Nature")
        lines += [f"- {m}" for m in moves]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def build_library(fmt: str, count: int, dest_dir: Path, seed: int = 7,
                  log=print, cfg=None, cutoff: int = 1500) -> list[Path]:
    """Write `count` cohesive, VALIDATED synthetic teams (v2: synth.py).

    v13's synth_team (independent species, mangled names) is kept above for
    reference but no longer used: its teams routinely failed validation.
    """
    from . import config as cfgmod
    from . import usage as usage_mod
    from .sdtools import ShowdownTools
    from .synth import Synthesizer
    cfg = cfg or cfgmod.load()
    u = usage_mod.load(fmt, cutoff, log=log)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    written = []
    with ShowdownTools(cfg) as sd:
        syn = Synthesizer(u, sd, fmt, seed=seed)
        while len(written) < count and syn.report.attempted < count * 5:
            sets = syn.team()
            if sets is None:
                continue
            p = dest_dir / f"synth_{len(written):02d}.txt"
            p.write_text(f"# pokelab: synthetic from {u.key}\n" + sd.export(sets))
            written.append(p)
    r = syn.report
    log(f"wrote {len(written)} validated synthetic teams to {dest_dir} "
        f"({r.valid_first_try} legal first try, {r.repaired} repaired, {r.discarded} discarded)")
    return written

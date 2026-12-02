"""Search over EV spreads, natures, items, movesets, tera and lead.

Strategy: coordinate descent (one Pokemon at a time) with successive-halving
races, because a full neighbourhood at confirmation sample sizes is
unaffordable. See docs: the raw space is ~10^90; we search a curated shortlist.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from .stats import wilson

try:
    import yaml
except ImportError:
    yaml = None


@dataclass(frozen=True)
class MonConfig:
    species: str
    spread: str
    item: str
    tera: str
    moves: tuple[str, ...]


@dataclass(frozen=True)
class Candidate:
    mons: tuple[MonConfig, ...]
    lead: int = 1

    @property
    def key(self) -> str:
        return hashlib.sha256(json.dumps(
            [m.__dict__ for m in self.mons] + [self.lead],
            sort_keys=True, default=str).encode()).hexdigest()[:12]


def load_space(path: Path) -> dict:
    if yaml is None:
        raise RuntimeError("pyyaml required for the optimizer")
    return yaml.safe_load(Path(path).read_text()) or {}


def space_size(space: dict) -> tuple[int, int]:
    """(joint configurations, single-step neighbours) — print this before running."""
    per_mon, neigh = [], 0
    for sp in space.values():
        s = max(len(sp.get("spreads", [])), 1)
        i = max(len(sp.get("items", [])), 1)
        t = max(len(sp.get("tera", [])), 1)
        m = max(len(sp.get("move_variants", [])), 1)
        per_mon.append(s * i * t * m)
        neigh += (s - 1) + (i - 1) + (t - 1) + (m - 1)
    joint = 1
    for p in per_mon:
        joint *= p
    return joint, neigh + max(len(space) - 1, 0)


def candidate_from_export(export: str, space: dict) -> Candidate:
    """Read the user's current team into a Candidate using the space's names."""
    mons = []
    for block in export.strip().split("\n\n"):
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        if not lines:
            continue
        head = lines[0]
        item = head.split("@", 1)[1].strip() if "@" in head else ""
        species = re.sub(r"\s*\((M|F)\)$", "", head.split("@")[0]).strip()
        m = re.match(r"^.*?\((.+?)\)\s*$", species)
        if m:
            species = m.group(1).strip()
        tera, nature, evs = "", "", ""
        moves = []
        for ln in lines[1:]:
            low = ln.lower()
            if low.startswith("tera type:"):
                tera = ln.split(":", 1)[1].strip()
            elif low.startswith("evs:"):
                evs = ln.split(":", 1)[1].strip()
            elif low.endswith("nature"):
                nature = ln.rsplit(" ", 1)[0].strip()
            elif ln.startswith("-"):
                moves.append(ln[1:].strip())
        spread_name = f"{nature}:{evs}"
        for s in space.get(species, {}).get("spreads", []):
            if s.get("nature") == nature and s.get("evs") == evs:
                spread_name = s["name"]
                break
        mons.append(MonConfig(species, spread_name, item, tera, tuple(moves)))
    return Candidate(tuple(mons))


def to_export(c: Candidate, space: dict) -> str:
    blocks = []
    for m in c.mons:
        sp = space.get(m.species, {})
        spread = next((s for s in sp.get("spreads", []) if s["name"] == m.spread), None)
        lines = [f"{m.species} @ {m.item}" if m.item else m.species]
        ability = sp.get("ability")
        if ability:
            lines.append(f"Ability: {ability}")
        if m.tera:
            lines.append(f"Tera Type: {m.tera}")
        if spread:
            lines.append(f"EVs: {spread['evs']}")
            lines.append(f"{spread['nature']} Nature")
        elif ":" in m.spread:
            nat, evs = m.spread.split(":", 1)
            if evs:
                lines.append(f"EVs: {evs}")
            if nat:
                lines.append(f"{nat} Nature")
        lines += [f"- {mv}" for mv in m.moves]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def neighbours(c: Candidate, space: dict, rng: random.Random,
               mon_index: int) -> list[tuple[Candidate, str]]:
    out = []
    m = c.mons[mon_index]
    sp = space.get(m.species, {})

    def swap(**kw):
        mons = list(c.mons)
        mons[mon_index] = replace(m, **kw)
        return Candidate(tuple(mons), c.lead)

    for s in sp.get("spreads", []):
        if s["name"] != m.spread:
            out.append((swap(spread=s["name"]),
                        f"{m.species}: spread {m.spread} -> {s['name']}"))
    for it in sp.get("items", []):
        if it != m.item:
            out.append((swap(item=it), f"{m.species}: item {m.item} -> {it}"))
    for tt in sp.get("tera", []):
        if tt != m.tera:
            out.append((swap(tera=tt), f"{m.species}: tera {m.tera} -> {tt}"))
    for mv in sp.get("move_variants", []):
        if tuple(mv) != m.moves:
            out.append((swap(moves=tuple(mv)), f"{m.species}: moveset -> {', '.join(mv)}"))
    for lead in range(1, len(c.mons) + 1):
        if lead != c.lead:
            out.append((Candidate(c.mons, lead), f"lead -> slot {lead}"))
    rng.shuffle(out)
    return out


def race(candidates, evaluate, rungs=(60, 180, 500), keep=(0.4, 0.4), should_stop=None):
    """Successive halving: kill a candidate when its CI can't beat the leader's."""
    import math
    alive = [{"cand": c, "why": w, "wins": 0, "n": 0} for c, w in candidates]
    for i, budget in enumerate(rungs):
        for a in alive:
            if should_stop and should_stop():
                return sorted(alive, key=lambda x: -(x["wins"] / max(x["n"], 1)))
            add = budget - a["n"]
            if add > 0:
                w, n = evaluate(a["cand"], add)
                a["wins"] += w
                a["n"] += n
        for a in alive:
            a["lo"], a["hi"] = wilson(a["wins"], a["n"])
        if not alive:
            break
        best_lo = max(a["lo"] for a in alive)
        alive = [a for a in alive if a["hi"] >= best_lo] or alive
        if i < len(keep):
            alive.sort(key=lambda a: -(a["wins"] / max(a["n"], 1)))
            alive = alive[: max(1, math.ceil(len(alive) * keep[i]))]
        if len(alive) == 1:
            break
    return sorted(alive, key=lambda a: -(a["wins"] / max(a["n"], 1)))


def coordinate_descent(start: Candidate, space: dict, evaluate, rng: random.Random,
                       sweeps: int = 3, rungs=(60, 180, 500), log=print,
                       on_step=None, should_stop=None):
    incumbent = start
    inc_w, inc_n = evaluate(incumbent, rungs[-1])
    history = []
    for sweep in range(sweeps):
        improved = False
        for idx in range(len(incumbent.mons)):
            if should_stop and should_stop():
                return incumbent, history
            cands = neighbours(incumbent, space, rng, idx)
            if not cands:
                continue
            results = race(cands, evaluate, rungs, should_stop=should_stop)
            if not results:
                continue
            top = results[0]
            lo_new, _ = wilson(top["wins"], top["n"])
            _, hi_inc = wilson(inc_w, inc_n)
            accepted = lo_new > hi_inc
            rec = {
                "sweep": sweep, "mon": incumbent.mons[idx].species,
                "change": top["why"], "new_wr": top["wins"] / max(top["n"], 1),
                "new_n": top["n"], "inc_wr": inc_w / max(inc_n, 1), "inc_n": inc_n,
                "accepted": accepted,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            history.append(rec)
            log(("ACCEPT " if accepted else "reject ") + rec["change"]
                + f"  ({rec['new_wr']*100:.1f}% n={rec['new_n']} vs "
                  f"{rec['inc_wr']*100:.1f}% n={rec['inc_n']})")
            if on_step:
                on_step(rec)
            if accepted:
                incumbent, inc_w, inc_n = top["cand"], top["wins"], top["n"]
                improved = True
        if not improved:
            log(f"converged after sweep {sweep+1}")
            break
    return incumbent, history

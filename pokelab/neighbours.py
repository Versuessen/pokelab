"""Single-change neighbours of a team, for optimize-my-team.

Sources, in order:
1. `config/space.yaml` (v13 format) for species listed there: the user's own
   shortlist of spreads, items, Tera types and full move variants.
2. Usage statistics for everything else: the species' common items, Tera
   types, spreads, and single-move swaps (replace one move with a common move
   the set does not have yet), above a usage threshold.

Species swaps and team building are Phase 3. Every neighbour is validated by
the real Showdown validator before it may be played; illegal ones are dropped
and counted.
"""
from __future__ import annotations

import copy
from pathlib import Path

from .roles import to_id


def load_space(path: Path) -> dict:
    try:
        import yaml
        return yaml.safe_load(Path(path).read_text()) or {}
    except FileNotFoundError:
        return {}


def _evs_from_text(text: str) -> dict:
    keys = {"hp": "hp", "atk": "atk", "def": "def", "spa": "spa", "spd": "spd", "spe": "spe"}
    out = dict.fromkeys(keys.values(), 0)
    for part in text.split("/"):
        bits = part.strip().split()
        if len(bits) >= 2 and bits[1].lower() in keys:
            out[keys[bits[1].lower()]] = int(bits[0])
    return out


def neighbours(sets: list[dict], slot: int, *, usage=None, sd=None, fmt: str = "",
               space: dict | None = None, max_n: int = 12, threshold: float = 0.05
               ) -> list[tuple[list[dict], str]]:
    """[(new_sets, human-readable change)], most plausible first."""
    cur = sets[slot]
    sp = cur["species"]
    out: list[tuple[list[dict], str, float]] = []      # (sets, why, prior score)

    def with_change(why: str, score: float, **fields):
        new = copy.deepcopy(sets)
        new[slot].update(fields)
        out.append((new, why, score))

    entry = (space or {}).get(sp)
    if entry:
        for s in entry.get("spreads", []):
            evs = _evs_from_text(s["evs"])
            if s.get("nature") != cur.get("nature") or evs != cur.get("evs"):
                with_change(f"{sp}: spread -> {s['name']} ({s['nature']} {s['evs']})", 1.0,
                            nature=s["nature"], evs=evs)
        for it in entry.get("items", []):
            if to_id(it) != to_id(cur.get("item")):
                with_change(f"{sp}: item {cur.get('item')} -> {it}", 1.0, item=it)
        for tt in entry.get("tera", []):
            if to_id(tt) != to_id(cur.get("teraType")):
                with_change(f"{sp}: tera {cur.get('teraType')} -> {tt}", 1.0, teraType=tt)
        for mv in entry.get("move_variants", []):
            if sorted(map(to_id, mv)) != sorted(map(to_id, cur.get("moves") or [])):
                with_change(f"{sp}: moves -> {', '.join(mv)}", 1.0, moves=list(mv))
    elif usage is not None and sd is not None and sp in usage.data:
        from .synth import set_candidates
        from .usage import parse_spread
        c = set_candidates(usage, sd, sp, threshold=threshold, fmt=fmt)
        for name, p in c["items"][:5]:
            if to_id(name) != to_id(cur.get("item")):
                with_change(f"{sp}: item {cur.get('item') or 'none'} -> {name} ({p*100:.0f}%)",
                            p, item=name)
        for name, p in c["tera_types"][:4]:
            if to_id(name) != to_id(cur.get("teraType")):
                with_change(f"{sp}: tera {cur.get('teraType') or 'none'} -> {name} "
                            f"({p*100:.0f}%)", p, teraType=name)
        for spread, p in c["spreads"][:3]:
            nature, evs = parse_spread(spread)
            if nature != cur.get("nature") or evs != cur.get("evs"):
                with_change(f"{sp}: spread -> {spread} ({p*100:.0f}%)", p * 2,
                            nature=nature, evs=evs)
        have = {to_id(m) for m in cur.get("moves") or []}
        new_moves = [(n, p) for n, p in c["moves"] if to_id(n) not in have][:3]
        for i, old in enumerate(cur.get("moves") or []):
            for name, p in new_moves:
                mv = list(cur["moves"])
                mv[i] = name
                with_change(f"{sp}: move {old} -> {name} ({p*100:.0f}%)", p / 2, moves=mv)
    out.sort(key=lambda x: -x[2])
    seen, result = set(), []
    for new, why, _ in out:
        key = repr(new[slot])
        if key in seen:
            continue
        seen.add(key)
        result.append((new, why))
    return result[: max_n * 2]       # caller validates and keeps max_n legal ones

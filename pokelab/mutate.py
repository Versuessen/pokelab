"""Legality-aware variation operators for team search.

Each operator returns (new_sets, description) or None. They draw only from
usage-plausible material (teammate conditionals, per-species distributions),
respect constraint locks and bans, and the caller always runs the real
validator afterwards. Nothing illegal is ever played.

  species_swap   replace one non-required mon by a teammate-plausible species
                 (its modal or sampled set)
  set_component  change one of item / Tera / spread / one move of one mon
  speed_retune   move Speed EVs to the minimum that outspeeds a named
                 benchmark (a top threat's common speed), rest into HP/Def/SpD
  crossover      transplant a 2-3 mon core from another team
"""
from __future__ import annotations

import copy
import math
import random

from .roles import to_id

NATURE_SPE = {"timid": 1.1, "jolly": 1.1, "hasty": 1.1, "naive": 1.1,
              "brave": 0.9, "relaxed": 0.9, "quiet": 0.9, "sassy": 0.9}


def speed_stat(base: int, ev: int, nature: str, level: int = 100, iv: int = 31) -> int:
    inner = math.floor((2 * base + iv + math.floor(ev / 4)) * level / 100) + 5
    return math.floor(inner * NATURE_SPE.get(nature.lower(), 1.0))


class Mutator:
    def __init__(self, syn, sd, fmt: str, rng: random.Random, constraints=None,
                 champions: bool = False, benchmarks: list[tuple[str, int]] | None = None):
        self.syn, self.sd, self.fmt, self.rng = syn, sd, fmt, rng
        self.c = constraints
        self.champions = champions
        self.benchmarks = benchmarks or []

    # ------------------------------------------------------------ helpers
    def _required(self, sp: str) -> bool:
        return bool(self.c) and to_id(sp) in {to_id(x) for x in self.c.must_include}

    def _locked(self, sp: str) -> set[str]:
        return self.c.locked_fields(sp) if self.c else set()

    def _allowed(self, sp: str) -> bool:
        return self.c.species_allowed(sp, self.syn.base_species.get(sp)) if self.c else True

    def mutate(self, sets: list[dict], others: list[list[dict]] | None = None
               ) -> tuple[list[dict], str] | None:
        ops = [(self.species_swap, 3), (self.set_component, 4), (self.speed_retune, 1)]
        if others:
            ops.append((lambda s: self.crossover(s, self.rng.choice(others)), 2))
        fns, ws = zip(*ops)
        for _ in range(6):
            out = self.rng.choices(fns, ws)[0](sets)
            if out is not None:
                return out
        return None

    # ------------------------------------------------------------ operators
    def species_swap(self, sets):
        slots = [i for i, s in enumerate(sets) if not self._required(s["species"])]
        if not slots:
            return None
        i = self.rng.choice(slots)
        others = tuple(s["species"] for j, s in enumerate(sets) if j != i)
        try:
            new_sp = self.syn.species_team(size=6, must=others, exclude={sets[i]["species"]},
                                           allowed=self._allowed)[-1]
        except IndexError:
            return None
        if new_sp in others:
            return None
        new = copy.deepcopy(sets)
        new[i] = self.syn.modal_set(new_sp) if self.rng.random() < 0.6 else self.syn.mon_set(new_sp)
        return new, f"swap {sets[i]['species']} -> {new_sp}"

    def set_component(self, sets):
        i = self.rng.randrange(len(sets))
        s = sets[i]
        sp = s["species"]
        if sp not in self.syn.u.data:
            return None
        locked = self._locked(sp)
        choices = [c for c in ("item", "teraType", "spread", "move")
                   if (c if c != "spread" else "evs") not in locked
                   and not (c == "move" and "moves" in locked)]
        if self.champions:
            choices = [c for c in choices if c != "teraType"]
        if not choices:
            return None
        what = self.rng.choice(choices)
        fresh = self.syn.mon_set(sp)           # a usage-plausible draw for this species
        new = copy.deepcopy(sets)
        t = new[i]
        if what == "item":
            if to_id(fresh["item"]) == to_id(t.get("item")):
                return None
            t["item"] = fresh["item"]
            return new, f"{sp}: item {s.get('item')} -> {fresh['item']}"
        if what == "teraType":
            if not fresh.get("teraType") or fresh["teraType"] == t.get("teraType"):
                return None
            t["teraType"] = fresh["teraType"]
            return new, f"{sp}: tera {s.get('teraType')} -> {fresh['teraType']}"
        if what == "spread":
            if fresh["evs"] == t.get("evs") and fresh["nature"] == t.get("nature"):
                return None
            t["evs"], t["nature"] = fresh["evs"], fresh["nature"]
            return new, f"{sp}: spread -> {fresh['nature']} {fresh['evs']}"
        have = {to_id(m) for m in t.get("moves") or []}
        cand = [m for m in fresh["moves"] if to_id(m) not in have]
        if not cand or not t.get("moves"):
            return None
        k = self.rng.randrange(len(t["moves"]))
        old = t["moves"][k]
        t["moves"][k] = cand[0]
        return new, f"{sp}: move {old} -> {cand[0]}"

    def speed_retune(self, sets):
        if self.champions or not self.benchmarks:
            return None        # Champions uses Stat Points; not modelled here
        i = self.rng.randrange(len(sets))
        s = sets[i]
        if "evs" in self._locked(s["species"]):
            return None
        base = (self.syn.sd.species(self.fmt, [s["species"]]).get(s["species"]) or {}) \
            .get("baseStats", {}).get("spe")
        if not base:
            return None
        nat = s.get("nature", "Serious")
        evs = dict(s.get("evs") or {})
        cur = speed_stat(base, evs.get("spe", 0), nat)
        near = [(n, v) for n, v in self.benchmarks
                if abs(v - cur) <= 40 and v != cur and n != s["species"]]
        if not near:
            return None
        name, target = self.rng.choice(near)
        need = next((ev for ev in range(0, 253, 4) if speed_stat(base, ev, nat) > target), None)
        if need is None:
            return None
        delta = need - evs.get("spe", 0)
        if delta == 0:
            return None
        evs["spe"] = need
        for k in ("hp", "def", "spd", "atk", "spa"):     # pay for it / refund it here
            if delta > 0:
                take = min(delta, evs.get(k, 0))
                evs[k] = evs.get(k, 0) - take
                delta -= take
            else:
                give = min(-delta, 252 - evs.get(k, 0))
                evs[k] = evs.get(k, 0) + give
                delta += give
            if delta == 0:
                break
        if delta > 0 or sum(evs.values()) > 510:
            return None
        new = copy.deepcopy(sets)
        new[i]["evs"] = evs
        verb = "outspeed" if speed_stat(base, need, nat) > cur else "creep down to just over"
        return new, f"{s['species']}: speed -> {need} EVs to {verb} {name} ({target})"

    def crossover(self, sets, donor):
        """Transplant donor's most cohesive 2-mon core into sets."""
        dsp = [s["species"] for s in donor]
        best, pair = -1e9, None
        for a in range(len(dsp)):
            for b in range(a + 1, len(dsp)):
                c = self.syn.cohesion([dsp[a], dsp[b]])
                if c > best:
                    best, pair = c, (a, b)
        if pair is None:
            return None
        core = [donor[pair[0]], donor[pair[1]]]
        have = {self.syn.base_species.get(s["species"], s["species"]) for s in sets}
        if any(self.syn.base_species.get(c["species"], c["species"]) in have for c in core):
            return None
        out_slots = [i for i, s in enumerate(sets) if not self._required(s["species"])]
        if len(out_slots) < 2:
            return None
        # drop the two members least cohesive with the rest
        def fit(i):
            rest = [s["species"] for j, s in enumerate(sets) if j != i]
            return self.syn.cohesion(rest + [sets[i]["species"]]) - self.syn.cohesion(rest)
        drop = sorted(out_slots, key=fit)[:2]
        new = copy.deepcopy(sets)
        for i, c in zip(drop, core):
            new[i] = copy.deepcopy(c)
        return new, (f"crossover core {core[0]['species']}+{core[1]['species']} "
                     f"replacing {sets[drop[0]]['species']}, {sets[drop[1]]['species']}")


def speed_benchmarks(syn, n: int = 30) -> list[tuple[str, int]]:
    """(species, speed of its most common spread) for the top-n threats."""
    out = []
    for sp in [s for s in syn.u.species if s in syn.pool][:n]:
        m = syn.modal_set(sp)
        base = (syn.sd.species(syn.fmt, [sp]).get(sp) or {}).get("baseStats", {}).get("spe")
        if base:
            out.append((sp, speed_stat(base, m["evs"].get("spe", 0), m["nature"])))
    return out

"""Cohesive synthetic teams from usage statistics.

v13 drew six species independently from marginal usage, so a "team" could be
three hazard setters and no plan, and its id->name prettifier mangled items
and moves until the validator rejected them.

Here:
* Species are drawn one at a time. The first is drawn by usage; each next one
  by the geometric mean of P(candidate | each teammate so far), from the chaos
  `Teammates` table (with a little smoothing toward plain usage). This is a
  simple co-occurrence model: it reproduces cores (Pelipper -> Barraskewda)
  without pretending to know archetypes.
* Each set draws item, ability, Tera type, spread and four moves from that
  species' own distributions, with two coherence rules: no status moves
  behind a Choice item (except Trick/Switcheroo/pivots), and no duplicate moves.
* Every id becomes a display name via the installed simulator, never by
  string mangling.
* Every team is validated by the real Showdown validator in-process. A mon the
  validator complains about gets its set resampled, then its species
  replaced; a team still illegal after that is discarded and counted.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .roles import to_id
from .usage import UsageStats, parse_spread

CHOICE_ITEMS = {"choiceband", "choicespecs", "choicescarf"}
CHOICE_OK_STATUS = {"trick", "switcheroo", "uturn", "voltswitch", "flipturn", "partingshot",
                    "healingwish", "memento", "destinybond"}


@dataclass
class SynthReport:
    attempted: int = 0
    valid_first_try: int = 0
    repaired: int = 0
    discarded: int = 0
    problems: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"attempted": self.attempted, "valid_first_try": self.valid_first_try,
                "repaired": self.repaired, "discarded": self.discarded,
                "sample_problems": self.problems[:10]}


def _pick(rng: random.Random, weights: dict[str, float]) -> str | None:
    items = [(k, w) for k, w in weights.items() if w > 0]
    if not items:
        return None
    total = sum(w for _, w in items)
    x = rng.random() * total
    for k, w in items:
        x -= w
        if x <= 0:
            return k
    return items[-1][0]


class Synthesizer:
    def __init__(self, usage: UsageStats, sd, fmt: str | None = None, seed: int = 7,
                 min_usage: float = 0.01, smoothing: float = 0.05,
                 temperature: float = 1.0, max_repairs: int = 6):
        self.u = usage
        self.sd = sd
        self.fmt = fmt or usage.format
        self.rng = random.Random(seed)
        self.smoothing = smoothing
        self.temperature = temperature
        self.max_repairs = max_repairs
        self.report = SynthReport()
        self.pool = [s for s in usage.species if usage.usage(s) >= min_usage]
        # Resolve every id once: names for export, categories for coherence.
        items, abil, moves, types = set(), set(), set(), set()
        for sp in self.pool:
            items |= set(usage.dist(sp, "Items"))
            abil |= set(usage.dist(sp, "Abilities"))
            moves |= set(usage.dist(sp, "Moves"))
            types |= set(usage.dist(sp, "Tera Types"))
        self.item_names = sd.names(self.fmt, "items", sorted(items))
        self.ability_names = sd.names(self.fmt, "abilities", sorted(abil))
        self.move_names = sd.names(self.fmt, "moves", sorted(moves))
        self.type_names = sd.names(self.fmt, "types", sorted(types))
        self.move_info = sd.moves(self.fmt, sorted(moves))
        sp_info = sd.species(self.fmt, self.pool)
        self.base_species = {s: (sp_info.get(s) or {}).get("baseSpecies", s) for s in self.pool}
        self.pool = [s for s in self.pool if sp_info.get(s)]
        # Formats with Item Clause (e.g. Champions) need distinct items; draw
        # them that way instead of letting the validator throw teams away.
        self.item_clause = any(r.startswith("itemclause") for r in sd.rules(self.fmt))

    # ------------------------------------------------------------ species
    def species_team(self, size: int = 6, must: tuple[str, ...] = (),
                     exclude: set[str] | None = None, allowed=None) -> list[str]:
        """`allowed(species) -> bool` lets constraints ban species up front."""
        team = list(must)
        exclude = set(exclude or ())
        while len(team) < size:
            bases = {self.base_species.get(s, s) for s in team}
            weights = {}
            for b in self.pool:
                if b in team or b in exclude or self.base_species.get(b, b) in bases:
                    continue
                if allowed is not None and not allowed(b):
                    continue
                pu = self.u.usage(b)
                if not team:
                    w = pu
                else:
                    a = self.smoothing
                    logs = [math.log(max((self.u.teammate(t, b) + a * pu) / (1 + a), 1e-9))
                            for t in team]
                    w = math.exp(sum(logs) / len(logs))
                weights[b] = w ** (1.0 / self.temperature)
            pick = _pick(self.rng, weights)
            if pick is None:
                break
            team.append(pick)
        return team

    # ------------------------------------------------------------ sets
    def mon_set(self, sp: str, taken_items: set[str] | None = None) -> dict:
        u, rng = self.u, self.rng
        taken = taken_items or set()
        item_id = _pick(rng, {k: v for k, v in u.dist(sp, "Items").items()
                              if k != "nothing" and k not in taken}) or ""
        ability_id = _pick(rng, u.dist(sp, "Abilities")) or ""
        spread = _pick(rng, u.dist(sp, "Spreads")) or "Serious:0/0/0/0/0/0"
        nature, evs = parse_spread(spread)
        mv_w = dict(u.dist(sp, "Moves"))
        # Coherence with the spread: a physical spread rarely carries special
        # attacks and vice versa (moves are drawn from per-species marginals,
        # which mix different sets of the same species).
        leaning = self._leaning(nature, evs)
        if leaning:
            off = "Special" if leaning == "physical" else "Physical"
            for m in list(mv_w):
                if (self.move_info.get(m) or {}).get("category") == off:
                    mv_w[m] *= 0.1
        if item_id in CHOICE_ITEMS:
            for m in list(mv_w):
                info = self.move_info.get(m) or {}
                if info.get("category") == "Status" and m not in CHOICE_OK_STATUS:
                    mv_w[m] *= 0.01
        moves = []
        while len(moves) < 4 and mv_w:
            m = _pick(rng, mv_w)
            if m is None:
                break
            mv_w.pop(m)
            name = self.move_names.get(m)
            if name:
                moves.append(name)
        s = {"name": "", "species": sp, "item": self.item_names.get(item_id) or "",
             "ability": self.ability_names.get(ability_id) or "", "moves": moves,
             "nature": nature, "evs": evs, "gender": "",
             "ivs": {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31}}
        tera = _pick(rng, u.dist(sp, "Tera Types"))
        if tera and tera != "nothing" and self.type_names.get(tera):
            s["teraType"] = self.type_names[tera]
        return s

    @staticmethod
    def _leaning(nature: str, evs: dict) -> str | None:
        """'physical' / 'special' / None from the spread (EVs win over nature)."""
        a, c = evs.get("atk", 0), evs.get("spa", 0)
        if a >= 100 and c < 60:
            return "physical"
        if c >= 100 and a < 60:
            return "special"
        n = nature.lower()
        if n in ("adamant", "jolly", "brave", "naughty", "lonely"):
            return "physical"
        if n in ("modest", "timid", "quiet", "rash", "mild"):
            return "special"
        return None

    def modal_set(self, sp: str) -> dict:
        """The species' most common item/ability/spread/Tera + top 4 coherent moves."""
        u = self.u
        top = lambda key: max(u.dist(sp, key).items(), key=lambda kv: kv[1])[0] \
            if u.dist(sp, key) else ""
        nature, evs = parse_spread(top("Spreads") or "Serious:0/0/0/0/0/0")
        lean = self._leaning(nature, evs)
        mv = sorted(u.dist(sp, "Moves").items(), key=lambda kv: -kv[1])
        moves = []
        for m, _ in mv:
            cat = (self.move_info.get(m) or {}).get("category")
            if lean and cat == ("Special" if lean == "physical" else "Physical") and len(mv) > 6:
                continue
            if self.move_names.get(m):
                moves.append(self.move_names[m])
            if len(moves) == 4:
                break
        s = {"name": "", "species": sp, "item": self.item_names.get(top("Items")) or "",
             "ability": self.ability_names.get(top("Abilities")) or "", "moves": moves,
             "nature": nature, "evs": evs, "gender": "",
             "ivs": {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31}}
        t = top("Tera Types")
        if t and self.type_names.get(t):
            s["teraType"] = self.type_names[t]
        return s

    def cohesion(self, species: list[str]) -> float:
        """Mean log-lift of all pairs: >0 = cores the ladder actually uses."""
        a, vals = self.smoothing, []
        for i, x in enumerate(species):
            for y in species[i + 1:]:
                for p, q in ((x, y), (y, x)):
                    pu = max(self.u.usage(q), 1e-4)
                    cond = (self.u.teammate(p, q) + a * pu) / (1 + a) if p in self.u.data else pu
                    vals.append(math.log(max(cond, 1e-6) / pu))
        return sum(vals) / len(vals) if vals else 0.0

    # ------------------------------------------------------------ teams
    def team(self, must: tuple[str, ...] = (), allowed=None) -> list[dict] | None:
        """One validated team, or None (discarded; counted in the report)."""
        self.report.attempted += 1
        species = self.species_team(must=must, allowed=allowed)
        sets = []
        for sp in species:
            taken = {to_id(x["item"]) for x in sets} if self.item_clause else None
            sets.append(self.mon_set(sp, taken))
        problems = self.sd.validate(self.fmt, sets)
        if not problems:
            self.report.valid_first_try += 1
            return sets
        for attempt in range(self.max_repairs):
            bad = self._blame(problems, sets)
            for i in bad:
                taken = ({to_id(x["item"]) for j, x in enumerate(sets) if j != i}
                         if self.item_clause else None)
                if attempt < self.max_repairs // 2 or sets[i]["species"] in must:
                    sets[i] = self.mon_set(sets[i]["species"], taken)
                else:
                    others = tuple(s["species"] for j, s in enumerate(sets) if j != i)
                    new_sp = self.species_team(size=len(others) + 1, must=others,
                                               exclude={sets[i]["species"]},
                                               allowed=allowed)[-1]
                    sets[i] = self.mon_set(new_sp, taken)
            problems = self.sd.validate(self.fmt, sets)
            if not problems:
                self.report.repaired += 1
                return sets
        self.report.discarded += 1
        self.report.problems.extend(problems[:3])
        return None

    def _blame(self, problems: list[str], sets: list[dict]) -> list[int]:
        """Which mons the validator complained about (by name in the message)."""
        hit = set()
        for p in problems:
            for i, s in enumerate(sets):
                names = {s["species"], self.base_species.get(s["species"], s["species"])}
                if any(n and n in p for n in names):
                    hit.add(i)
        if not hit:                                  # team-level problem
            hit.add(self.rng.randrange(len(sets)))
        return sorted(hit)


def set_candidates(u: UsageStats, sd, species: str, threshold: float = 0.05,
                   fmt: str | None = None) -> dict:
    """Usage-derived options for one species, above a usage threshold.

    The optimizer's search space (Phase 3); `space.yaml` stays as a manual
    override / whitelist on top. Probabilities are within-species shares.
    """
    fmt = fmt or u.format
    out = {}
    for key, kind in (("Items", "items"), ("Abilities", "abilities"),
                      ("Moves", "moves"), ("Tera Types", "types")):
        d = {k: v for k, v in u.dist(species, key).items() if v >= threshold and k != "nothing"}
        names = sd.names(fmt, kind, list(d)) if d else {}
        out[key.lower().replace(" ", "_")] = sorted(
            [(names.get(k) or k, round(v, 4)) for k, v in d.items() if names.get(k)],
            key=lambda x: -x[1])
    spreads = sorted(u.dist(species, "Spreads").items(), key=lambda x: -x[1])
    out["spreads"] = [(k, round(v, 4)) for k, v in spreads if v >= threshold / 5][:8]
    out["teammates"] = sorted(((b, round(u.teammate(species, b), 3)) for b in u.species
                               if u.teammate(species, b) >= 0.15), key=lambda x: -x[1])[:12]
    out["usage"] = round(u.usage(species), 4)
    return out

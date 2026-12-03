"""Team constraints: a small, readable YAML language (master prompt §6.4).

    format: gen9ou
    must_include: [Pelipper, Barraskewda]
    banned: [Kingambit]                 # species (base species bans its formes too)
    banned_items: []
    banned_moves: []
    archetype: rain                     # or a list: [rain, balance]
    roles: {hazard_setter: ">=1", hazard_removal: ">=1", speed_control: ">=1", pivot: ">=2"}
    max_low_usage: {threshold: 0.05, count: 2}
    tera: {allowed: any}                # any | none | [Water, Steel, ...]
    lock: {Pelipper: {item: Damp Rock}} # fields the optimizer may not touch

Every key is optional. `check()` returns human-readable violations (empty =
satisfied); generators reject or repair candidates that violate. Role names
are the tags of roles.mon_roles; aliases: setup_sweeper -> setup, removal ->
hazard_removal, hazards -> hazard_setter.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .roles import ARCHETYPES, to_id

ROLE_ALIASES = {"setup_sweeper": "setup", "removal": "hazard_removal",
                "hazards": "hazard_setter", "scarfer": "scarf", "breaker": "wallbreaker"}
KNOWN_ROLES = {"hazard_setter", "hazard_removal", "pivot", "speed_control", "scarf", "setup",
               "wallbreaker", "priority", "cleric", "phazer", "screens", "recovery", "wall",
               "offensive", "defensive", "trick_room"}
LOCKABLE = {"item", "ability", "moves", "teraType", "nature", "evs"}
_OP = re.compile(r"^\s*(>=|<=|==|>|<|=)?\s*(\d+)\s*$")


class ConstraintError(ValueError):
    pass


def _parse_count(spec) -> tuple[str, int]:
    m = _OP.match(str(spec))
    if not m:
        raise ConstraintError(f"bad role count {spec!r}; use e.g. \">=1\", \"<=2\", \"==1\"")
    op = m.group(1) or ">="
    return ("==" if op == "=" else op), int(m.group(2))


def _cmp(n: int, op: str, k: int) -> bool:
    return {">=": n >= k, "<=": n <= k, "==": n == k, ">": n > k, "<": n < k}[op]


@dataclass
class Constraints:
    format: str = ""
    must_include: list[str] = field(default_factory=list)
    banned: list[str] = field(default_factory=list)
    banned_items: list[str] = field(default_factory=list)
    banned_moves: list[str] = field(default_factory=list)
    archetypes: list[str] = field(default_factory=list)
    roles: dict[str, tuple[str, int]] = field(default_factory=dict)
    low_usage_threshold: float | None = None
    low_usage_count: int | None = None
    tera_allowed: str | list[str] = "any"
    lock: dict[str, dict] = field(default_factory=dict)
    source: str = ""

    # ------------------------------------------------------------ parsing
    @classmethod
    def from_dict(cls, d: dict, source: str = "") -> "Constraints":
        d = dict(d or {})
        unknown = set(d) - {"format", "must_include", "banned", "banned_items", "banned_moves",
                            "archetype", "roles", "max_low_usage", "tera", "lock"}
        if unknown:
            raise ConstraintError(f"unknown constraint key(s): {', '.join(sorted(unknown))}")
        arch = d.get("archetype") or []
        arch = [arch] if isinstance(arch, str) else list(arch)
        for a in arch:
            if a not in ARCHETYPES:
                raise ConstraintError(f"unknown archetype {a!r}; one of {', '.join(ARCHETYPES)}")
        roles = {}
        for r, spec in (d.get("roles") or {}).items():
            rr = ROLE_ALIASES.get(r, r)
            if rr not in KNOWN_ROLES:
                raise ConstraintError(f"unknown role {r!r}; known: {', '.join(sorted(KNOWN_ROLES))}")
            roles[rr] = _parse_count(spec)
        mlu = d.get("max_low_usage") or {}
        tera = (d.get("tera") or {}).get("allowed", "any")
        lock = {}
        for sp, fields in (d.get("lock") or {}).items():
            bad = set(fields or {}) - LOCKABLE
            if bad:
                raise ConstraintError(f"lock for {sp}: cannot lock {', '.join(bad)} "
                                      f"(lockable: {', '.join(sorted(LOCKABLE))})")
            lock[sp] = dict(fields or {})
        c = cls(format=d.get("format", ""), must_include=list(d.get("must_include") or []),
                banned=list(d.get("banned") or []),
                banned_items=list(d.get("banned_items") or []),
                banned_moves=list(d.get("banned_moves") or []), archetypes=arch, roles=roles,
                low_usage_threshold=mlu.get("threshold"), low_usage_count=mlu.get("count"),
                tera_allowed=tera, lock=lock, source=source)
        clash = {to_id(s) for s in c.must_include} & {to_id(s) for s in c.banned}
        if clash:
            raise ConstraintError(f"species both required and banned: {', '.join(clash)}")
        for sp in c.lock:
            if to_id(sp) not in {to_id(s) for s in c.must_include}:
                c.must_include.append(sp)        # a lock implies inclusion
        return c

    @classmethod
    def load(cls, path: str | Path) -> "Constraints":
        import yaml
        return cls.from_dict(yaml.safe_load(Path(path).read_text()) or {}, str(path))

    # ------------------------------------------------------------ species-level
    def species_allowed(self, species: str, base: str | None = None) -> bool:
        ids = {to_id(species), to_id(base or species.split("-")[0])}
        return not any(to_id(b) in ids for b in self.banned)

    # ------------------------------------------------------------ team-level
    def check(self, sets: list[dict], dex=None, usage=None) -> list[str]:
        """Violations of a full team (empty list = satisfied)."""
        out = []
        have = {to_id(s["species"]) for s in sets} | {to_id(s["species"].split("-")[0]) for s in sets}
        for sp in self.must_include:
            if to_id(sp) not in have:
                out.append(f"missing required {sp}")
        for s in sets:
            if not self.species_allowed(s["species"]):
                out.append(f"banned species {s['species']}")
            if to_id(s.get("item")) in {to_id(i) for i in self.banned_items}:
                out.append(f"banned item {s.get('item')} on {s['species']}")
            for m in s.get("moves") or []:
                if to_id(m) in {to_id(x) for x in self.banned_moves}:
                    out.append(f"banned move {m} on {s['species']}")
            if isinstance(self.tera_allowed, list) and s.get("teraType") and \
                    to_id(s["teraType"]) not in {to_id(t) for t in self.tera_allowed}:
                out.append(f"{s['species']}: Tera {s['teraType']} not allowed")
        out += self.check_locks(sets)
        if usage is not None and self.low_usage_threshold is not None:
            low = [s["species"] for s in sets if usage.usage(s["species"]) < self.low_usage_threshold]
            if len(low) > int(self.low_usage_count or 0):
                out.append(f"{len(low)} mons under {self.low_usage_threshold*100:.0f}% usage "
                           f"({', '.join(low)}); max {self.low_usage_count}")
        if dex is not None and (self.roles or self.archetypes):
            from .roles import classify, mon_roles
            counts: dict[str, int] = {}
            for s in sets:
                for r in mon_roles(s, dex):
                    counts[r] = counts.get(r, 0) + 1
            for r, (op, k) in self.roles.items():
                if not _cmp(counts.get(r, 0), op, k):
                    out.append(f"role {r}: have {counts.get(r, 0)}, need {op}{k}")
            if self.archetypes:
                a, _ = classify(sets, dex)
                if a not in self.archetypes:
                    out.append(f"archetype is {a}, need {' or '.join(self.archetypes)}")
        return out

    def check_locks(self, sets: list[dict]) -> list[str]:
        out = []
        for sp, fields in self.lock.items():
            s = next((x for x in sets if to_id(x["species"]) == to_id(sp)), None)
            if s is None:
                continue
            for k, v in fields.items():
                cur = s.get(k)
                same = (sorted(map(to_id, cur or [])) == sorted(map(to_id, v))) if k == "moves" \
                    else (cur == v if k == "evs" else to_id(cur) == to_id(v))
                if not same:
                    out.append(f"{sp}: locked {k} changed ({cur!r} != {v!r})")
        return out

    def apply_locks(self, sets: list[dict]) -> list[dict]:
        for sp, fields in self.lock.items():
            for s in sets:
                if to_id(s["species"]) == to_id(sp):
                    s.update({k: (list(v) if k == "moves" else v) for k, v in fields.items()})
        return sets

    def locked_fields(self, species: str) -> set[str]:
        for sp, fields in self.lock.items():
            if to_id(sp) == to_id(species):
                return set(fields)
        return set()

    def describe(self) -> str:
        parts = []
        if self.must_include:
            parts.append("must include " + ", ".join(self.must_include))
        if self.banned:
            parts.append("no " + ", ".join(self.banned))
        if self.archetypes:
            parts.append("archetype " + "/".join(self.archetypes))
        if self.roles:
            parts.append("roles " + ", ".join(f"{r}{op}{k}" for r, (op, k) in self.roles.items()))
        if self.low_usage_threshold is not None:
            parts.append(f"<= {self.low_usage_count} mons under "
                         f"{self.low_usage_threshold*100:.0f}% usage")
        if self.lock:
            parts.append("locked: " + ", ".join(f"{sp} {sorted(f)}" for sp, f in self.lock.items()))
        return "; ".join(parts) or "no constraints"

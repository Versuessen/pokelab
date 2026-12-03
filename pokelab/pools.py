"""Named, versioned opponent pools and the humanlike / ceiling seats.

A pool is a weighted mix of seat policies that stands in for the players of a
ladder rating band (config/pools/<name>.yaml). Every battle stores the exact
policy string that played it, and every session stores the pool identity
(name, version and a hash of its members), so a result can always be traced to
the mix that produced it.

The weights are a MODEL of the ladder, not a measurement: the report prints
them next to every number that depends on them.

Rules enforced here (master prompt §4.3):
  * humanlike members must sample their actions: no temperature ~0, no
    Metamon ensembles (they force argmax), no team-preview argmax;
  * a pool's weights are positive and are renormalised to 1.
"""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .engines import EngineError, Policy, parse_policy

ROOT = Path(__file__).resolve().parent.parent
POOL_DIR = ROOT / "config" / "pools"

# Metamon agents whose evaluation forces argmax (ensemble.py sets
# sample_actions_val=False): never allowed as a humanlike member.
ARGMAX_AGENTS = {"kakunaensemble", "taurosensemble"}


class PoolError(ValueError):
    pass


@dataclass
class Member:
    name: str
    policy: Policy
    weight: float
    humanlike: bool = False
    gxe: float | None = None
    note: str = ""

    def as_dict(self) -> dict:
        return {"name": self.name, "policy": str(self.policy), "weight": round(self.weight, 4),
                "humanlike": self.humanlike, "gxe": self.gxe, "note": self.note}


@dataclass
class Pool:
    name: str
    version: int
    description: str
    members: list[Member]
    weights_basis: str = "modelled"
    path: str = ""
    hash: str = field(default="", init=False)

    def __post_init__(self):
        if not self.members:
            raise PoolError(f"pool {self.name}: no members")
        tot = sum(m.weight for m in self.members)
        if tot <= 0 or any(m.weight <= 0 for m in self.members):
            raise PoolError(f"pool {self.name}: weights must all be > 0")
        for m in self.members:
            m.weight = m.weight / tot
        canon = json.dumps([[str(m.policy), round(m.weight, 6)] for m in self.members],
                           sort_keys=True)
        self.hash = hashlib.sha256(canon.encode()).hexdigest()[:8]

    @property
    def ident(self) -> str:
        return f"{self.name}@v{self.version}#{self.hash}"

    def draw(self, rng: random.Random) -> Member:
        return rng.choices(self.members, [m.weight for m in self.members])[0]

    def weights(self) -> dict[str, float]:
        return {str(m.policy): m.weight for m in self.members}

    def by_policy(self, policy: str) -> Member | None:
        return next((m for m in self.members if str(m.policy) == policy), None)

    def describe(self) -> str:
        return ", ".join(f"{m.name} {str(m.policy)} {m.weight*100:.0f}%" for m in self.members)

    def as_dict(self) -> dict:
        return {"name": self.name, "version": self.version, "ident": self.ident,
                "weights_basis": self.weights_basis, "description": self.description,
                "members": [m.as_dict() for m in self.members]}


def check_humanlike(policy: Policy, what: str) -> None:
    """Raise if a policy would play deterministically (argmax)."""
    if policy.engine != "metamon":
        return
    if policy.agent.lower() in ARGMAX_AGENTS:
        raise PoolError(f"{what}: {policy.agent} evaluates with argmax (Metamon ensembles "
                        "force sample_actions_val=False); humanlike seats must sample")
    t = policy.get("temperature")
    if t is not None and float(t) < 0.3:
        raise PoolError(f"{what}: temperature {t} is effectively argmax; humanlike seats "
                        "must sample (use >= 0.3, default 1.0)")
    if policy.get("team_preview_argmax"):
        raise PoolError(f"{what}: team_preview_argmax makes team preview deterministic")


def from_dict(d: dict, path: str = "") -> Pool:
    try:
        members = []
        for m in d.get("members") or []:
            pol = parse_policy(m["policy"])
            mem = Member(name=str(m.get("name") or pol), policy=pol,
                         weight=float(m.get("weight", 1.0)),
                         humanlike=bool(m.get("humanlike", pol.engine == "metamon")),
                         gxe=m.get("gxe"), note=" ".join(str(m.get("note") or "").split()))
            if mem.humanlike:
                check_humanlike(pol, f"pool {d.get('name')} member {mem.name}")
            members.append(mem)
        return Pool(name=str(d["name"]), version=int(d.get("version", 1)),
                    description=str(d.get("description") or "").strip(), members=members,
                    weights_basis=str(d.get("weights_basis") or "modelled"), path=path)
    except (KeyError, EngineError) as e:
        raise PoolError(f"bad pool definition {path or d.get('name')}: {e}") from e


def available() -> list[str]:
    return sorted(p.stem for p in POOL_DIR.glob("*.yaml"))


def load(name: str) -> Pool:
    """A pool by name (config/pools/<name>.yaml) or by path."""
    p = Path(name)
    if not p.suffix:
        p = POOL_DIR / f"{name}.yaml"
    if not p.exists():
        raise PoolError(f"no pool {name!r}; available: {', '.join(available()) or 'none'}")
    return from_dict(yaml.safe_load(p.read_text(encoding="utf-8")) or {}, str(p))


@dataclass
class EvalSeats:
    """Who plays MY seat at each fidelity, and which pool plays the opponent."""
    pool: Pool | None
    humanlike: Policy
    ceiling: Policy

    def as_dict(self) -> dict:
        return {"pool": self.pool.as_dict() if self.pool else None,
                "humanlike": str(self.humanlike), "ceiling": str(self.ceiling)}


def eval_seats(cfg, pool: str | None = None, humanlike: str | None = None,
               ceiling: str | None = None) -> EvalSeats:
    ev = cfg.get("evaluation") or {}
    pname = pool or ev.get("pool")
    h = parse_policy(humanlike or ev.get("humanlike") or "metamon:Abra")
    check_humanlike(h, "humanlike my-seat")
    c = parse_policy(ceiling or ev.get("ceiling") or "metamon:Kakuna")
    return EvalSeats(load(pname) if pname else None, h, c)


def metamon_seats(policies) -> int:
    return sum(1 for p in policies if parse_policy(p).engine == "metamon")

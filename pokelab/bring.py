"""Bring N of 6 and leads: options, a cheap pre-score, and plan lookup.

Formats with team preview and a picked team size below the team size (VGC: bring
4 of 6, lead 2; Battle Stadium singles: bring 3, lead 1) let each player choose
per opponent. The training tests a few promising choices against each common
opponent with real battles (autotrain, phase "bring"); this module only makes
the candidates and turns a choice into Showdown's team order.
"""
from __future__ import annotations

import itertools
import math

# Moves that make a Pokémon a better lead in doubles (same idea as the bot's preview).
LEAD_MOVES = {"fakeout": 0.35, "tailwind": 0.3, "trickroom": 0.3, "followme": 0.2,
              "ragepowder": 0.2, "helpinghand": 0.1, "spore": 0.2, "icywind": 0.1,
              "electroweb": 0.1, "partingshot": 0.1}


def toid(s) -> str:
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def type_chart() -> dict:
    """{DEFENDING: {ATTACKING: multiplier}} in upper case (poke-env's chart)."""
    from poke_env.data import GenData
    return GenData.from_gen(9).type_chart


def effectiveness(chart: dict, atk: str, def_types) -> float:
    m = 1.0
    for t in def_types or []:
        if t:
            m *= chart.get(str(t).upper(), {}).get(str(atk).upper(), 1.0)
    return m


def mon_score(me: dict, opps: list[dict], chart: dict) -> float:
    """How well one of my Pokémon fares against the opponent's six (log scale).

    me:   {"types": [...], "spe": base speed, "moves": [{"type","category","basePower"}]}
    opps: [{"types": [...], "spe": base speed}]"""
    attacks = [m for m in me.get("moves") or []
               if m.get("category") != "Status" and (m.get("basePower") or 0) > 0]
    total = 0.0
    for o in opps:
        off = max([effectiveness(chart, m["type"], o["types"]) * (1.5 if m["type"] in me["types"] else 1.0)
                   for m in attacks] or [1.0])
        dfn = max([effectiveness(chart, t, me["types"]) for t in o["types"] if t] or [1.0])
        spd = 1.15 if (me.get("spe") or 0) > (o.get("spe") or 0) else 0.9
        total += math.log(max(off, 0.25)) - math.log(max(dfn, 0.25)) + math.log(spd)
    return total / max(len(opps), 1)


def options(mine: list[dict], opps: list[dict], pick: int, leads: int, chart: dict,
            top: int = 5) -> list[dict]:
    """The `top` most promising (bring, lead) choices by a cheap matchup score.

    mine: my Pokémon as for mon_score plus "species" and "move_ids"."""
    score = {m["species"]: mon_score(m, opps, chart) for m in mine}
    bonus = {m["species"]: sum(LEAD_MOVES.get(x, 0) for x in m.get("move_ids") or []) for m in mine}
    names = [m["species"] for m in mine]
    out = []
    for bring in itertools.combinations(names, min(pick, len(names))):
        base = sum(score[x] for x in bring)
        for lead in itertools.combinations(bring, min(leads, len(bring))):
            s = base + 0.5 * sum(score[x] for x in lead) + (sum(bonus[x] for x in lead) if leads > 1 else 0)
            out.append({"bring": list(bring), "lead": list(lead), "score": round(s, 4)})
    out.sort(key=lambda o: (-o["score"], o["bring"], o["lead"]))
    picked, seen_bring = [], {}
    for o in out:                       # some variety: at most two leads per brought group
        key = tuple(sorted(o["bring"]))
        if seen_bring.get(key, 0) >= 2:
            continue
        seen_bring[key] = seen_bring.get(key, 0) + 1
        picked.append(o)
        if len(picked) >= top:
            break
    return picked


def order_string(species_order: list[str], bring: list[str], lead: list[str]) -> str:
    """Showdown's team order ("341256"): leads, the rest of the brought ones, then the bench.
    species_order is my team as exported (slot 1 first)."""
    ids = [toid(s) for s in species_order]

    def idx(sp):
        return ids.index(toid(sp)) + 1
    first = [idx(s) for s in lead] + [idx(s) for s in bring if toid(s) not in {toid(x) for x in lead}]
    rest = [i + 1 for i in range(len(ids)) if (i + 1) not in first]
    return "".join(str(i) for i in first + rest)


def nearest_plan(plan: list[dict], opp_species: list[str], min_shared: int | None = None):
    """The plan entry made against the most similar opponent team, if similar enough
    (at least all but two Pokémon shared). None: let the bot choose."""
    want = {toid(s) for s in opp_species}
    need = min_shared if min_shared is not None else max(1, len(want) - 2)
    best, best_n = None, -1
    for e in plan or []:
        n = len(want & {toid(s) for s in e.get("opp_species") or []})
        if n > best_n:
            best, best_n = e, n
    if best is None or best_n < need or not best.get("adopted"):
        return None
    return best


def with_preview(policy: str, order: str) -> str:
    """Add the team order to an engine policy string (engine[:agent][@k=v,...])."""
    policy = str(policy or "scripted")
    return policy + ("," if "@" in policy else "@") + f"preview={order}"


def one_sided_p(w1: int, n1: int, w2: int, n2: int) -> float:
    """P-value that rate 1 is not above rate 2 (two-proportion z test, one-sided)."""
    if n1 == 0 or n2 == 0:
        return 1.0
    p1, p2 = w1 / n1, w2 / n2
    p = (w1 + w2) / (n1 + n2)
    se = math.sqrt(max(p * (1 - p) * (1 / n1 + 1 / n2), 1e-12))
    z = (p1 - p2) / se
    return 0.5 * math.erfc(z / math.sqrt(2))

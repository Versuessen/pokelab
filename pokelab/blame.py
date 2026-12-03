"""Per-slot blame and species-swap neighbours for optimize-my-team.

Blame (which slot to try changing first) comes from the session's own battles
of the incumbent, via the per-mon telemetry parsed from server logs:

  blame = 0.5 * how early it faints in losses (1 = first to fall, 0 = last/never)
        + (damage taken - damage dealt) / 200        (per battle, in % HP)
        - 0.3 * KOs per battle
        + 0.2 * share of battles it never came in

Slots are visited most-blamed first. This only changes the ORDER of slot
visits; every slot is still visited each sweep, so a wrong blame estimate costs
time, never correctness.

Species swaps: for a slot, candidate replacements are scored by
  cohesion with the other five (mean log-lift of usage teammate conditionals)
  + how well they check the opposing species that actually KO'd us in losses
    (Smogon Checks & Counters, conservative score p - 4d).
"""
from __future__ import annotations


from collections import defaultdict

from .roles import to_id


def _incumbent_rows(con, session_id: str, cand: str, side: str, lost_only=False):
    q = ("SELECT m.*, b.won FROM mon_battle m JOIN battles b ON b.battle_id=m.battle_id "
         "JOIN session_jobs j ON j.job_id=b.job_id "
         "WHERE j.session_id=? AND j.candidate_key=? AND m.side=?")
    if lost_only:
        q += " AND b.won=0"
    return con.execute(q, (session_id, cand, side)).fetchall()


def _match(species: str, team: list[str]) -> int | None:
    sid = to_id(species)
    for i, sp in enumerate(team):
        if to_id(sp) == sid:
            return i
    base = sid.split("-")[0]
    for i, sp in enumerate(team):
        if to_id(sp).startswith(base) or base.startswith(to_id(sp)):
            return i
    return None


def slot_blame(con, session_id: str, cand: str, team_species: list[str]) -> list[dict]:
    """[{slot, species, blame, n, ...}] for the team's six slots (no data -> blame 0)."""
    agg = [defaultdict(float) for _ in team_species]
    battles = {r[0] for r in con.execute(
        "SELECT b.battle_id FROM battles b JOIN session_jobs j ON j.job_id=b.job_id "
        "WHERE j.session_id=? AND j.candidate_key=?", (session_id, cand))}
    losses = {r[0] for r in con.execute(
        "SELECT b.battle_id FROM battles b JOIN session_jobs j ON j.job_id=b.job_id "
        "WHERE j.session_id=? AND j.candidate_key=? AND b.won=0", (session_id, cand))}
    rows = _incumbent_rows(con, session_id, cand, "me")
    # faint order within each lost battle
    order: dict[str, list] = defaultdict(list)
    for r in rows:
        if r["battle_id"] in losses and r["fainted"] and r["faint_turn"] is not None:
            order[r["battle_id"]].append((r["faint_turn"], r["species"]))
    early: dict[tuple, float] = {}
    for bid, lst in order.items():
        lst.sort()
        k = len(team_species)
        for rank, (_, sp) in enumerate(lst):
            early[(bid, sp)] = 1 - rank / max(k - 1, 1)
    for r in rows:
        i = _match(r["species"], team_species)
        if i is None:
            continue
        a = agg[i]
        a["seen"] += 1
        a["kos"] += r["kos"] or 0
        a["dealt"] += r["dmg_dealt_pct"] or 0
        a["taken"] += r["dmg_taken_pct"] or 0
        a["idle"] += 1 if not (r["turns_active"] or 0) else 0
        if r["battle_id"] in losses:
            a["loss_seen"] += 1
            a["loss_faint"] += early.get((r["battle_id"], r["species"]), 0.0)
    n = max(len(battles), 1)
    out = []
    for i, sp in enumerate(team_species):
        a = agg[i]
        # A mon absent from a battle's telemetry never switched in.
        idle = (a["idle"] + (n - a["seen"])) / n if battles else 0.0
        faint_l = a["loss_faint"] / a["loss_seen"] if a["loss_seen"] else 0.0
        blame = (0.5 * faint_l + (a["taken"] - a["dealt"]) / n / 200
                 - 0.3 * a["kos"] / n + 0.2 * idle) if battles else 0.0
        out.append({"slot": i, "species": sp, "blame": round(blame, 4), "n": len(battles),
                    "kos_per_battle": round(a["kos"] / n, 3), "idle": round(idle, 3),
                    "early_faint_in_losses": round(faint_l, 3)})
    return out


def slot_order(blames: list[dict]) -> list[int]:
    """Most-blamed first; stable on ties (original slot order)."""
    return [b["slot"] for b in sorted(blames, key=lambda b: (-b["blame"], b["slot"]))]


def threats(con, session_id: str, cand: str, top: int = 6) -> dict[str, float]:
    """Opposing species weighted by KOs on us in lost battles (normalised to 1)."""
    c: dict[str, float] = defaultdict(float)
    for r in _incumbent_rows(con, session_id, cand, "opp", lost_only=True):
        if r["kos"]:
            c[r["species"]] += r["kos"]
    tot = sum(c.values())
    return {k: v / tot for k, v in sorted(c.items(), key=lambda kv: -kv[1])[:top]} if tot else {}


def check_score(usage, checker: str, threat: str) -> float:
    """Smogon conservative check score of `checker` against `threat` (0..1)."""
    for key in (threat, threat.split("-")[0]):
        e = usage.checks(key).get(checker)
        if e:
            return max(0.0, float(e["p"]) - 4 * float(e["d"]))
    return 0.0


def swap_candidates(syn, sets: list[dict], slot: int, threat_w: dict[str, float],
                    allowed=None, n: int = 3, min_usage: float = 0.01,
                    answer_weight: float = 2.0) -> list[tuple[str, float, str]]:
    """[(species, score, reason)] best replacements for sets[slot]."""
    others = [s["species"] for j, s in enumerate(sets) if j != slot]
    bases = {syn.base_species.get(sp, sp) for sp in others}
    cur = sets[slot]["species"]
    base_coh = syn.cohesion(others)
    scored = []
    for sp in syn.pool:
        if sp == cur or sp in others or syn.base_species.get(sp, sp) in bases:
            continue
        if syn.u.usage(sp) < min_usage:
            continue
        if allowed is not None and not allowed(sp):
            continue
        coh = syn.cohesion(others + [sp]) - base_coh
        ans = sum(w * check_score(syn.u, sp, t) for t, w in threat_w.items())
        score = coh + answer_weight * ans
        best_t = max(threat_w, key=lambda t: check_score(syn.u, sp, t)) if threat_w else None
        why = (f"cohesion {coh:+.2f}"
               + (f", checks {best_t} ({check_score(syn.u, sp, best_t)*100:.0f})"
                  if best_t and check_score(syn.u, sp, best_t) > 0 else ""))
        scored.append((sp, score, why))
    scored.sort(key=lambda x: -x[1])
    return scored[:n]


def describe_blame(blames: list[dict]) -> str:
    return ", ".join(f"{b['species']} {b['blame']:+.2f}"
                     for b in sorted(blames, key=lambda b: -b["blame"]))


__all__ = ["slot_blame", "slot_order", "threats", "swap_candidates", "check_score",
           "describe_blame"]


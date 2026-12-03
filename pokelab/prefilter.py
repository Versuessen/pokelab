"""Cheap, battle-free pre-filter for generated teams.

Signals (all explained in the score breakdown):
* answers: usage-weighted share of the top-N threats (each with its most
  common set) that some team member "answers" by damage calcs (@smogon/calc):
  outspeeds and OHKOs, or takes < 50% and 2HKOs (min roll), or walls it
  (takes < 34%, deals >= 34%).
* threatened: share of threats that outspeed AND OHKO four or more members.
* cohesion: mean log-lift of species pairs from the Teammates table.
* roles: hazards, removal, speed control, pivot present.

It PRUNES obviously bad candidates before any battle is spent. It never
decides between plausible ones: battles do, and the generator measures and
reports how well this score agrees with battle results (Spearman rho).
"""
from __future__ import annotations

import math

from .roles import mon_roles

CORE_ROLES = ("hazard_setter", "hazard_removal", "speed_control", "pivot")


class Prefilter:
    def __init__(self, syn, calc, dex, n_threats: int = 20, champions: bool = False):
        self.syn, self.calc, self.dex = syn, calc, dex
        self.champions = champions
        top = [sp for sp in syn.u.species if sp in syn.pool][:n_threats]
        self.threats = [syn.modal_set(sp) for sp in top]
        tot = sum(syn.u.usage(sp) for sp in top) or 1.0
        self.tw = [syn.u.usage(sp) / tot for sp in top]

    def score(self, sets: list[dict]) -> dict:
        if self.calc is None:
            # No damage calculator installed: cohesion + roles only (weaker filter).
            coh = self.syn.cohesion([s["species"] for s in sets])
            roles = set().union(*(mon_roles(s, self.dex) for s in sets))
            role_score = sum(r in roles for r in CORE_ROLES) / len(CORE_ROLES)
            coh01 = 1 / (1 + math.exp(-2 * coh))
            return {"total": round(0.6 * coh01 + 0.4 * role_score, 4), "answers": None,
                    "threatened": None, "cohesion": round(coh, 3),
                    "roles": round(role_score, 2), "unanswered": [], "calc": False}
        m = self.calc.matrix(sets, self.threats, champions=self.champions)
        atk, amin, dfn = m["atk"], m["atk_min"], m["def"]
        st, sh = m["spe_team"], m["spe_threats"]
        answered = threatened = 0.0
        unanswered = []
        for j, w in enumerate(self.tw):
            ok = False
            for i in range(len(sets)):
                if (st[i] > sh[j] and atk[i][j] >= 100) or (dfn[i][j] < 50 and amin[i][j] >= 50) \
                        or (dfn[i][j] < 34 and atk[i][j] >= 34):
                    ok = True
                    break
            if ok:
                answered += w
            else:
                unanswered.append(self.threats[j]["species"])
            swept = sum(1 for i in range(len(sets)) if sh[j] > st[i] and dfn[i][j] >= 100)
            if swept >= 4:
                threatened += w
        coh = self.syn.cohesion([s["species"] for s in sets])
        roles = set().union(*(mon_roles(s, self.dex) for s in sets))
        role_score = sum(r in roles for r in CORE_ROLES) / len(CORE_ROLES)
        coh01 = 1 / (1 + math.exp(-2 * coh))
        total = 0.55 * answered + 0.25 * coh01 + 0.20 * role_score - 0.25 * threatened
        return {"total": round(total, 4), "answers": round(answered, 3),
                "threatened": round(threatened, 3), "cohesion": round(coh, 3),
                "roles": round(role_score, 2), "unanswered": unanswered[:6]}

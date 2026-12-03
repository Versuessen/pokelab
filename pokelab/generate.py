"""Team generation: constrained build and novel search (session modes).

Quality-diversity search (MAP-Elites style) over legal teams:

  niche   = (archetype, speed profile, hazard stance)
  fitness = posterior objective (field-weighted mean / mean-CVaR / worst)

Per generation:
  1. offspring from archive parents via mutate.py (species swap, set change,
     speed benchmark retune, core crossover), repaired toward constraints,
     validated by Showdown, PRE-FILTERED by damage calcs/cohesion/roles
     (prefilter.py) so obviously bad teams cost no battles;
  2. tier t1 (cheap): a few battles each vs opponents drawn by field weight;
  3. tier t2: the top `promote_frac` by t1, PLUS one random non-top team per
     generation (an "audit" promotion, so the cheap-vs-expensive rank
     correlation is not computed on a truncated range), get more battles;
  4. the archive keeps the best team per niche.

When the budget reaches (1 - final_frac), the best distinct elites get a
FINAL tier of fresh battles; the reported CIs come only from those, so the
selection that picked them cannot inflate them.

Fidelity check: Spearman rho between prefilter score and t1, and between t1
and t2 results (independent battles of the same teams). If rho(t1, t2) is
below `trust_min_rho`, promotion widens (cheap tier trusted less) and the
report says so. Tiers can use different engines (`tiers` parameter), e.g. a
scripted t1 and a Metamon t2.
"""
from __future__ import annotations

import json
import math
import random

from .roles import ARCHETYPES, classify, mon_roles
from .seqstats import objective_value, pooled_mean, pooled_rates, spearman_ci, weighted_estimate
from .session import Mode, Session

GEN_DEFAULTS = {
    "pop_size": 16,
    "offspring": 10,
    "t1_battles": 12,
    "t2_battles": 36,
    "promote_frac": 0.25,
    "audit_promotions": 1,
    "final_teams": 5,
    "final_battles": 92,
    "final_frac": 0.3,
    "prefilter_keep": 0.4,       # offspring must beat this quantile of population prefilter
    "repair_tries": 40,
    "init_tries": 400,
    "trust_min_rho": 0.3,
    "max_generations": 200,
    "tiers": {},                 # {"t1": {"my_engine":..,"opp_engine":..}, "t2":.., "final":..}
}


def niche_of(sets, dex, stats=None) -> tuple[str, str, str]:
    arch, _ = classify(sets, dex)
    fast = 0
    for s in sets:
        spe = (dex.species(s["species"]).get("baseStats") or {}).get("spe", 0)
        if spe >= 100 or (s.get("item") or "").lower() == "choice scarf":
            fast += 1
    speed = "fast" if fast >= 3 else ("slow" if fast <= 1 else "mixed")
    roles = [mon_roles(s, dex) for s in sets]
    setters = sum("hazard_setter" in r for r in roles)
    removal = sum("hazard_removal" in r for r in roles)
    hazards = "stack" if setters >= 2 else ("removal" if removal else
                                            ("rocks" if setters else "none"))
    return arch, speed, hazards


def export_species(text: str) -> list[str]:
    """Species from Showdown export text without starting Node (status/report)."""
    import re
    out = []
    for block in re.split(r"\n\s*\n", text.strip()):
        head = block.strip().splitlines()[0].split(" @ ")[0].strip()
        head = re.sub(r"\s*\((M|F)\)\s*$", "", head)
        m = re.search(r"\(([^()]+)\)\s*$", head)
        out.append(m.group(1) if m else head)
    return out


class GenerateMode(Mode):
    novel = False

    def __init__(self, s: Session):
        super().__init__(s)
        self.p = {**GEN_DEFAULTS, **self.p}
        self.opps, self.w = s.opponents(False)
        self._tools = None

    # ------------------------------------------------------------ tools
    def tools(self):
        """Synthesizer, DexCache, Calc, Prefilter, Mutator, Constraints (lazy)."""
        if self._tools is None:
            from . import usage as usage_mod
            from .calc import Calc
            from .constraints import Constraints
            from .mutate import Mutator, speed_benchmarks
            from .prefilter import Prefilter
            from .roles import DexCache
            from .synth import Synthesizer
            s = self.s
            fmt = s.row["format"]
            import re
            m = re.fullmatch(r"(.+)-(\d+)@(\d{4}-\d{2})", s.row.get("usage_key") or "")
            if not m:
                raise RuntimeError("team generation needs usage stats; this field has none")
            u = usage_mod.load(m.group(1), int(m.group(2)), m.group(3), log=s.log)
            from .session import stable_seed
            syn = Synthesizer(u, self.sd, fmt, seed=stable_seed(s.id, "synth"),
                              min_usage=0.003 if self.novel else 0.01,
                              temperature=1.4 if self.novel else 1.0)
            # Generators use the session RNG for every decision (resumable).
            syn.rng = s.rng
            c = Constraints.from_dict(s.state.get("constraints") or {})
            dex = DexCache(self.sd, fmt)
            champions = "champions" in fmt
            try:
                calc = Calc(s.cfg)
            except RuntimeError as exc:
                calc = None
                s.log(f"[generate] WARNING: {exc}; the pre-filter falls back to "
                      "cohesion + roles (no damage calcs)")
            pf = Prefilter(syn, calc, dex, champions=champions)
            mut = Mutator(syn, self.sd, fmt, s.rng, c, champions=champions,
                          benchmarks=speed_benchmarks(syn))
            self._tools = (syn, dex, calc, pf, mut, c, u)
        return self._tools

    def summary(self) -> dict:
        st = self.s.state
        return {"phase": st.get("phase"), "generation": st.get("gen", 0),
                "archive": len(st.get("archive", {})), "rho": st.get("rho"),
                "final": st.get("final_result")}

    # ------------------------------------------------------------ candidates
    def _legal(self, sets) -> tuple[bool, list[str]]:
        syn, dex, calc, pf, mut, c, u = self.tools()
        c.apply_locks(sets)
        probs = self.sd.validate(self.s.row["format"], sets)
        if probs:
            return False, probs[:2]
        v = c.check(sets, dex, u)
        return (not v), v

    def _repair(self, sets) -> list[dict] | None:
        """Greedy: accept mutations that reduce constraint violations."""
        syn, dex, calc, pf, mut, c, u = self.tools()
        c.apply_locks(sets)
        cur = c.check(sets, dex, u)
        tries = 0
        while cur and tries < int(self.p["repair_tries"]):
            tries += 1
            r = mut.mutate(sets)
            if r is None:
                continue
            new = c.apply_locks(r[0])
            if self.sd.validate(self.s.row["format"], new):
                continue
            v = c.check(new, dex, u)
            if len(v) < len(cur):
                sets, cur = new, v
        if cur or self.sd.validate(self.s.row["format"], sets):
            return None
        return sets

    def _register(self, sets, origin: str, parent: str | None) -> str | None:
        syn, dex, calc, pf, mut, c, u = self.tools()
        st = self.s.state
        export = self.sd.export(sets)
        key = self.s.add_candidate(export, parent=parent, change=origin)
        meta = st.setdefault("meta", {})
        if key in meta:
            return None                          # duplicate team
        score = pf.score(sets)
        meta[key] = {"niche": list(niche_of(sets, dex)), "pf": score["total"],
                     "pf_detail": score, "gen": st.get("gen", 0), "origin": origin,
                     "expected": round(math.exp(sum(math.log(max(u.usage(x["species"]), 1e-4))
                                                    for x in sets) / len(sets)), 4)}
        return key

    def _jobs(self, cand: str, n: int, tier: str) -> list[dict]:
        k = int(self.p["job_size"])
        t = (self.p.get("tiers") or {}).get(tier) or {}
        jobs = []
        left = n
        while left > 0:
            jobs.append({"purpose": tier, "cand": cand, "opp": self.s.pick_opponent(self.w),
                         "k": min(k, left), "my_engine": self.s.resolve_policy(t.get("my_engine")),
                         "opp_engine": self.s.resolve_policy(t.get("opp_engine"))})
            left -= k
        return jobs

    def fitness(self, key: str, tiers=("t1", "t2")) -> float:
        """Objective at the partially pooled posterior mean over the given tiers."""
        recs = self.s.records(key, tiers)
        rates = pooled_rates(recs, self.w, pooled_mean(recs))
        return objective_value(rates, self.w, **self.obj_kw())

    # ------------------------------------------------------------ state machine
    def budget_frac(self) -> float:
        r = self.s.row
        f = 0.0
        if r.get("budget_s"):
            f = max(f, float(r.get("used_s") or 0) / float(r["budget_s"]))
        if r.get("budget_battles"):
            f = max(f, self.s.battles_played() / float(r["budget_battles"]))
        return f

    def plan(self, workers: int) -> list[dict] | None:
        st = self.s.state
        while True:
            ph = st.get("phase", "init")
            if ph not in ("final", "final_play", "done") and (
                    self.budget_frac() >= 1 - float(self.p["final_frac"])
                    or st.get("gen", 0) >= int(self.p["max_generations"])):
                st["phase"] = ph = "final"
            if ph == "init":
                jobs = self._init_population()
                st.update(phase="t1", gen=0)
                return jobs
            if ph == "t1":
                st["phase"] = "t2"
                jobs = self._promote()
                if jobs:
                    return jobs
                continue
            if ph == "t2":
                self._update_archive()
                self._fidelity()
                st["phase"] = "breed"
                continue
            if ph == "breed":
                st["gen"] = st.get("gen", 0) + 1
                jobs = self._breed()
                st["phase"] = "t1"
                if jobs:
                    return jobs
                continue
            if ph == "final":
                jobs = self._final()
                st["phase"] = "final_play"
                if jobs:
                    return jobs
                continue
            if ph == "final_play":
                self._final_result()
                st["phase"] = "done"
                continue
            if ph == "done":
                fr = st.get("final_result") or []
                if fr:
                    self.s.save(champion_key=fr[0]["key"])
                return None

    def _init_population(self) -> list[dict]:
        syn, dex, calc, pf, mut, c, u = self.tools()
        st, s = self.s.state, self.s
        must = tuple(c.must_include)
        allowed = lambda sp: c.species_allowed(sp, syn.base_species.get(sp))
        pop, tries = [], 0
        while len(pop) < int(self.p["pop_size"]) and tries < int(self.p["init_tries"]):
            tries += 1
            sets = syn.team(must=must, allowed=allowed)
            if sets is None:
                continue
            sets = self._repair(sets)
            if sets is None:
                continue
            k = self._register(sets, "initial (cohesive synthesis)", None)
            if k:
                pop.append(k)
        s.event("init", {"population": len(pop), "tries": tries,
                         "constraints": c.describe()})
        s.log(f"[generate] initial population {len(pop)} legal team(s) satisfying: "
              f"{c.describe()} ({tries} draws)")
        if not pop:
            raise RuntimeError("could not generate any team satisfying the constraints; "
                               "relax them (see the violations with `pokelab check-team`)")
        st["pending_t1"] = pop
        return [j for k in pop for j in self._jobs(k, int(self.p["t1_battles"]), "t1")]

    def _promote(self) -> list[dict]:
        st, s = self.s.state, self.s
        new = st.get("pending_t1") or []
        if not new:
            return []
        frac = float(self.p["promote_frac"])
        if self._cheap_untrusted():
            frac = min(1.0, frac * 2)        # cheap tier unreliable: promote more
        ranked = sorted(new, key=lambda k: -self.fitness(k, ("t1",)))
        top = ranked[:max(1, math.ceil(len(ranked) * frac))]
        rest = ranked[len(top):]
        audit = s.rng.sample(rest, min(len(rest), int(self.p["audit_promotions"])))
        st.setdefault("audit", []).extend(audit)
        st.setdefault("promoted", []).extend(top + audit)
        st["pending_t1"] = []
        return [j for k in top + audit for j in self._jobs(k, int(self.p["t2_battles"]), "t2")]

    def _update_archive(self) -> None:
        st = self.s.state
        arch = st.setdefault("archive", {})
        for k in st.get("promoted", []):
            niche = "|".join(st["meta"][k]["niche"])
            f = self.fitness(k)
            cur = arch.get(niche)
            if cur is None or f > self.fitness(cur):
                arch[niche] = k
        st["archive"] = arch
        best = max(arch.values(), key=self.fitness) if arch else None
        if best:
            self.s.log(f"[generate] gen {st.get('gen', 0)}: archive {len(arch)} niche(s); best "
                       f"{best} {st['meta'][best]['niche']} objective "
                       f"{self.fitness(best)*100:.1f}")

    def _fidelity(self) -> None:
        """Rank agreement between fidelities (master prompt §6.6)."""
        st, s = self.s.state, self.s
        promoted = st.get("promoted", [])
        evaluated = list(st.get("meta", {}))
        out = {}
        xs, ys = [], []
        for k in evaluated:
            if s.records(k, ("t1",)):
                xs.append(st["meta"][k]["pf"])
                ys.append(self.fitness(k, ("t1",)))
        if len(xs) >= 6:
            r, lo, hi = spearman_ci(xs, ys)
            out.update(prefilter_t1=round(r, 3), prefilter_t1_ci=[round(lo, 2), round(hi, 2)],
                       n_prefilter_t1=len(xs))
        xs, ys = [], []
        for k in promoted:
            if s.records(k, ("t2",)):
                xs.append(self.fitness(k, ("t1",)))
                ys.append(self.fitness(k, ("t2",)))
        if len(xs) >= 6:
            r, lo, hi = spearman_ci(xs, ys)
            out.update(t1_t2=round(r, 3), t1_t2_ci=[round(lo, 2), round(hi, 2)], n_t1_t2=len(xs))
        if out:
            st["rho"] = out
            if self._cheap_untrusted():
                s.log(f"[generate] cheap tier agrees poorly with t2 (rho={out['t1_t2']} "
                      f"90% CI {out['t1_t2_ci']}); promoting more teams per generation")

    def _cheap_untrusted(self) -> bool:
        """Point estimate below trust_min_rho. Widening promotion is the cautious
        direction, so a noisy low rho errs toward spending more on t2."""
        rho = (self.s.state.get("rho") or {}).get("t1_t2")
        return rho is not None and rho < float(self.p["trust_min_rho"])

    def _breed(self) -> list[dict]:
        syn, dex, calc, pf, mut, c, u = self.tools()
        st, s = self.s.state, self.s
        arch = st.get("archive") or {}
        parents = list(arch.values()) or list(st.get("meta", {}))
        if not parents:
            return []
        shares = (s.state.get("archetype_shares") or {})
        pf_pop = sorted(st["meta"][k]["pf"] for k in st["meta"])
        thr = pf_pop[int(len(pf_pop) * float(self.p["prefilter_keep"]))] if pf_pop else -1
        kids, tries, pruned = [], 0, 0
        while len(kids) < int(self.p["offspring"]) and tries < int(self.p["offspring"]) * 25:
            tries += 1
            if self.novel and shares:
                # favour parents in archetypes the ladder rarely plays
                wts = [1 / math.sqrt(shares.get(st["meta"][k]["niche"][0], 0.01) + 0.01)
                       for k in parents]
                pk = s.rng.choices(parents, wts)[0]
            else:
                # tournament of two on fitness
                a, b = s.rng.choice(parents), s.rng.choice(parents)
                pk = a if self.fitness(a) >= self.fitness(b) else b
            sets = self.sd.import_text(s.candidate_export(pk))
            donors = [self.sd.import_text(s.candidate_export(k))
                      for k in s.rng.sample(parents, min(2, len(parents))) if k != pk]
            r = mut.mutate(sets, donors or None)
            if r is None:
                continue
            new, why = r
            new = self._repair(new)
            if new is None:
                continue
            if pf.score(new)["total"] < thr:
                pruned += 1
                continue
            k = self._register(new, why, pk)
            if k:
                kids.append(k)
        s.event("generation", {"gen": st["gen"], "offspring": len(kids), "tries": tries,
                               "prefilter_pruned": pruned})
        st["pending_t1"] = kids
        return [j for k in kids for j in self._jobs(k, int(self.p["t1_battles"]), "t1")]

    def _final(self) -> list[dict]:
        st, s = self.s.state, self.s
        arch = st.get("archive") or {}
        pool = sorted(set(arch.values()) | set(st.get("promoted", [])),
                      key=lambda k: -self.fitness(k))
        chosen = []
        for k in pool:
            sp = {x for x in self._species(k)}
            # distinct = at least 2 different species (a 1-mon swap is a variant,
            # even if it changes the niche label)
            if all(len(sp ^ set(self._species(o))) >= 4 for o in chosen):
                chosen.append(k)
            if len(chosen) >= int(self.p["final_teams"]):
                break
        st["final"] = chosen
        n = self._final_battles(len(chosen))
        s.event("final", {"teams": chosen, "battles_each": n})
        s.log(f"[generate] final evaluation of {len(chosen)} distinct team(s), "
              f"{n} fresh battles each")
        return [j for k in chosen for j in self._jobs(k, n, "final")]

    def _final_battles(self, n_teams: int) -> int:
        """Spend the reserved budget: at least `final_battles` per team, more if
        the remaining budget (battles, or time x observed rate) allows."""
        r, s = self.s.row, self.s
        base = int(self.p["final_battles"])
        if not n_teams:
            return base
        played = s.battles_played()
        left = []
        if r.get("budget_battles"):
            left.append(int(r["budget_battles"]) - played)
        if r.get("budget_s") and float(r.get("used_s") or 0) > 60 and played:
            rate = played / float(r["used_s"])
            left.append(int(rate * (float(r["budget_s"]) - float(r["used_s"]))))
        if not left:
            return base
        k = int(self.p["job_size"])
        per = int(0.9 * min(left) / n_teams) // k * k
        return max(base, per)

    def _species(self, key: str) -> list[str]:
        return export_species(self.s.candidate_export(key))

    def _final_result(self) -> None:
        st, s = self.s.state, self.s
        out = []
        for k in st.get("final", []):
            est = weighted_estimate(s.records(k, ("final",)), self.w)
            m = st["meta"][k]
            out.append({"key": k, "estimate": est, "niche": m["niche"], "origin": m["origin"],
                        "prefilter": m["pf"], "expected": m["expected"],
                        "cheap_objective": round(self.fitness(k), 4)})
        out.sort(key=lambda r: -(r["estimate"][0] if r["estimate"] else 0))
        st["final_result"] = out
        s.event("final_result", {"teams": out, "rho": st.get("rho")})
        for r in out:
            e = r["estimate"]
            if e:
                s.log(f"[generate] {r['key']} {r['niche']}: {e[0]*100:.1f}% "
                      f"[{e[1]*100:.1f}-{e[2]*100:.1f}] n={e[3]} (fresh final battles)")


class BuildMode(GenerateMode):
    novel = False


class NovelMode(GenerateMode):
    novel = True


def register_modes():
    from . import session
    session.MODES["build"] = BuildMode
    session.MODES["novel"] = NovelMode


register_modes()


def _mode_for(s: Session) -> GenerateMode:
    return (NovelMode if s.row["mode"] == "novel" else BuildMode)(s)

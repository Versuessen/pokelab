"""Decision rules mined from logged battles, with false-discovery-rate control.

A candidate rule compares the win rate when a condition holds (arm A) with the
win rate when it does not (arm B), within a scope (all battles, or battles vs
teams with a given species / of a given archetype):

  alive   my X alive at the start of turn T          (battles that reached T)
  tera    Terastallized by turn 5 / not at all / on X
  lead    led with X
  first   X was my first mon to faint

Each rule gets a two-sided Fisher exact p-value and a Newcombe (hybrid Wilson)
95 % CI for the difference of win rates. All rules tested for a team form ONE
family; Benjamini-Hochberg at q (default 0.10) decides which survive. Only
survivors are shown in the game plan, always with both arms' n and the CI.

These are ASSOCIATIONS from observational data. "X alive at turn 15" is partly a
symptom of already winning, so alive rules are compared AT EQUAL MATERIAL (strata
of (my mons down, their mons down) at that turn; Mantel-Haenszel risk difference with Sato's
variance, Cochran-Mantel-Haenszel p): they say what keeping X specifically alive
is worth compared with having lost a different mon instead. Lead rules would be a randomized
comparison only if the pilot picked leads at random; since v2.1 the scripted bot picks them
from the matchup, so lead rules are associations like the others.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from .features import alive_at, lead_options

MIN_ARM = 15            # battles per arm before a rule is even tested
TURNS = (5, 10, 15, 20)


# ------------------------------------------------------------------ statistics
def _lgamma_comb(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def fisher_two_sided(a: int, b: int, c: int, d: int) -> float:
    """2x2 table [[a, b], [c, d]] -> two-sided Fisher exact p (sum of tables at
    most as likely as the observed one)."""
    r1, r2, c1 = a + b, c + d, a + c
    n = r1 + r2
    lo, hi = max(0, c1 - r2), min(c1, r1)
    denom = _lgamma_comb(n, c1)

    def lp(x):
        return _lgamma_comb(r1, x) + _lgamma_comb(r2, c1 - x) - denom
    obs = lp(a)
    p = 0.0
    for x in range(lo, hi + 1):
        v = lp(x)
        if v <= obs + 1e-9:
            p += math.exp(v)
    return min(1.0, p)


def wilson(w: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if not n:
        return 0.0, 1.0
    p = w / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def newcombe(w1: int, n1: int, w2: int, n2: int) -> tuple[float, float, float]:
    """Difference p1 - p2 with Newcombe's hybrid score 95 % interval."""
    p1, p2 = w1 / n1, w2 / n2
    l1, u1 = wilson(w1, n1)
    l2, u2 = wilson(w2, n2)
    d = p1 - p2
    lo = d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    hi = d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return d, lo, hi


def mantel_haenszel(strata: list[tuple[int, int, int, int]]):
    """Stratified comparison of two arms.

    strata: [(w_a, n_a, w_b, n_b)] per stratum. Returns (risk difference,
    lo, hi, p): the Mantel-Haenszel common risk difference with Sato's variance
    (95 % normal CI) and the two-sided Cochran-Mantel-Haenszel p-value (1 df,
    continuity-corrected). Strata with an empty arm carry no information and
    drop out."""
    num = den = sum_p = sum_q = 0.0
    dev = var = 0.0
    used = 0
    for y1, n1, y0, n0 in strata:
        if n1 == 0 or n0 == 0:
            continue
        N = n1 + n0
        used += 1
        w = n1 * n0 / N
        num += (y1 * n0 - y0 * n1) / N
        den += w
        sum_p += (n1 * n1 * y0 - n0 * n0 * y1 + n1 * n0 * (n0 - n1) / 2) / (N * N)
        sum_q += (y1 * (n0 - y0) + y0 * (n1 - y1)) / (2 * N)
        m1 = y1 + y0
        m0 = N - m1
        dev += y1 - n1 * m1 / N
        if N > 1:
            var += n1 * n0 * m1 * m0 / (N * N * (N - 1))
    if not den:
        return 0.0, -1.0, 1.0, 1.0
    rd = num / den
    v = max((rd * sum_p + sum_q) / (den * den), 0.0)
    se = math.sqrt(v)
    if var > 0:
        chi = (max(abs(dev) - 0.5, 0.0)) ** 2 / var
        p = math.erfc(math.sqrt(chi / 2))
    else:
        p = 1.0
    return rd, max(-1.0, rd - 1.96 * se), min(1.0, rd + 1.96 * se), p


def benjamini_hochberg(ps: list[float], q: float = 0.10) -> tuple[list[float], list[bool]]:
    """Adjusted q-values and survive flags, in input order."""
    m = len(ps)
    if not m:
        return [], []
    order = sorted(range(m), key=lambda i: ps[i])
    adj = [0.0] * m
    prev = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        prev = min(prev, ps[i] * m / rank)
        adj[i] = prev
    return adj, [a <= q for a in adj]


# ------------------------------------------------------------------ rules
@dataclass
class Rule:
    family: str
    scope: str               # "all" | "vs <Species>" | "vs <archetype>"
    text: str                # human sentence for arm A
    text_b: str              # ... for arm B
    n_a: int
    w_a: int
    n_b: int
    w_b: int
    diff: float = 0.0
    lo: float = 0.0
    hi: float = 0.0
    p: float = 1.0
    q: float = 1.0
    survives: bool = False
    subjects: list = field(default_factory=list)   # species the rule is about (for --vs)
    adjusted: str = ""       # what the diff/CI/p are adjusted for ("" = raw comparison)

    @property
    def wr_a(self) -> float:
        return self.w_a / self.n_a

    @property
    def wr_b(self) -> float:
        return self.w_b / self.n_b

    def as_dict(self) -> dict:
        d = asdict(self)
        d.update(wr_a=self.wr_a, wr_b=self.wr_b)
        return d

    def sentence(self) -> str:
        adj = f" {self.adjusted}" if self.adjusted else ""
        return (f"{self.text}: {self.wr_a*100:.0f}% (n={self.n_a}) vs {self.text_b}: "
                f"{self.wr_b*100:.0f}% (n={self.n_b}); difference{adj} {self.diff*100:+.1f} "
                f"pts [{self.lo*100:+.1f}, {self.hi*100:+.1f}], q={self.q:.3f}")


def _test(rules: list[Rule], family, scope, text, text_b, arm_a, arm_b, subjects):
    if len(arm_a) < MIN_ARM or len(arm_b) < MIN_ARM:
        return
    w_a, w_b = sum(arm_a), sum(arm_b)
    r = Rule(family, scope, text, text_b, len(arm_a), w_a, len(arm_b), w_b,
             subjects=list(subjects))
    r.diff, r.lo, r.hi = newcombe(w_a, r.n_a, w_b, r.n_b)
    r.p = fisher_two_sided(w_a, r.n_a - w_a, w_b, r.n_b - w_b)
    rules.append(r)


def _material(f: dict, t: int) -> tuple[int, int]:
    """(my mons down, their mons down) before turn t.

    The full count, not the difference: 5-v-4 and 2-v-1 are both "+1" but very
    different games, and "X already down" always means at least one of mine is
    gone. Holding both counts fixed leaves only WHICH mon is missing to compare
    (found by the null-data test: difference strata let alive rules 'survive' on
    data with no real effects)."""
    mine = sum(1 for v in f["my_faint"].values() if v < t)
    theirs = sum(1 for v in f["opp_faint"].values() if v < t)
    return mine, theirs


def _test_alive(rules, scope, sp, t, fs, subjects):
    """X alive at turn t vs X down, compared at EQUAL material (stratified)."""
    reach = [f for f in fs if f["turns"] >= t]
    a = [f for f in reach if alive_at(f, sp, t)]
    b = [f for f in reach if not alive_at(f, sp, t)]
    if len(a) < MIN_ARM or len(b) < MIN_ARM:
        return
    keys = {_material(f, t) for f in reach}
    strata = []
    for m in sorted(keys):
        sa = [f["won"] for f in a if _material(f, t) == m]
        sb = [f["won"] for f in b if _material(f, t) == m]
        strata.append((sum(sa), len(sa), sum(sb), len(sb)))
    informative = sum(min(x[1], x[3]) for x in strata)
    if informative < MIN_ARM:
        return                         # arms never overlap in material: nothing to compare
    w_a, w_b = sum(f["won"] for f in a), sum(f["won"] for f in b)
    r = Rule("alive", scope, f"{sp} alive at turn {t}", f"{sp} already down",
             len(a), w_a, len(b), w_b, subjects=list(subjects),
             adjusted="at equal material")
    r.diff, r.lo, r.hi, r.p = mantel_haenszel(strata)
    rules.append(r)


def scopes(feats: list[dict], top_threats: list[str], min_n: int = 2 * MIN_ARM):
    """[(scope label, battles, subject species)] to mine rules within."""
    out = [("all battles", feats, [])]
    for sp in top_threats:
        sub = [f for f in feats if sp in f["opp_team"]]
        if len(sub) >= min_n:
            out.append((f"vs teams with {sp}", sub, [sp]))
    arches = {}
    for f in feats:
        arches.setdefault(f["opp_archetype"], []).append(f)
    for a, sub in sorted(arches.items(), key=lambda kv: -len(kv[1])):
        if a != "unknown" and len(sub) >= min_n and len(sub) < len(feats):
            out.append((f"vs {a}", sub, []))        # (a scope equal to all battles adds nothing)
    return out


def mine(feats: list[dict], my_team: list[str], top_threats: list[str],
         q: float = 0.10, lead_random: bool = False) -> list[Rule]:
    """All candidate rules for this team; BH over the whole family."""
    rules: list[Rule] = []
    for scope, fs, subj in scopes(feats, top_threats):
        for sp in my_team:
            for t in TURNS:
                _test_alive(rules, scope, sp, t, fs, [sp] + subj)
        for sp in lead_options(fs, my_team):
            a = [f["won"] for f in fs if f["my_lead"] == sp]
            b = [f["won"] for f in fs if f["my_lead"] not in (None, sp)]
            _test(rules, "lead", scope, f"leading {sp}", "other leads", a, b, [sp] + subj)
        for sp in my_team:
            first = [f for f in fs if f["my_faint"]]
            a = [f["won"] for f in first if min(f["my_faint"], key=f["my_faint"].get) == sp]
            b = [f["won"] for f in first if min(f["my_faint"], key=f["my_faint"].get) != sp]
            _test(rules, "first", scope, f"{sp} first to faint", "another mon first",
                  a, b, [sp] + subj)
            tered = [f for f in fs if f["my_tera"]]
            a = [f["won"] for f in tered if f["my_tera"]["species"] == sp]
            b = [f["won"] for f in tered if f["my_tera"]["species"] != sp]
            _test(rules, "tera", scope, f"Tera on {sp}", "Tera on another mon", a, b,
                  [sp] + subj)
        a = [f["won"] for f in fs if f["my_tera"] and f["my_tera"]["turn"] <= 5]
        b = [f["won"] for f in fs if not f["my_tera"] or f["my_tera"]["turn"] > 5]
        _test(rules, "tera", scope, "Tera by turn 5", "later or no Tera", a, b, subj)
        a = [f["won"] for f in fs if not f["my_tera"]]
        b = [f["won"] for f in fs if f["my_tera"]]
        _test(rules, "tera", scope, "no Tera at all", "Tera used", a, b, subj)
    adj, keep = benjamini_hochberg([r.p for r in rules], q)
    for r, a, k in zip(rules, adj, keep):
        r.q, r.survives = a, k
    return rules


def describe_family(rules: list[Rule], q: float) -> str:
    s = sum(r.survives for r in rules)
    return (f"{len(rules)} rules tested as one family (each arm n >= {MIN_ARM}); "
            f"{s} survive Benjamini-Hochberg at q = {q}")

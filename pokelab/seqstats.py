"""Sequential statistics for team search.

Replaces v13's accept rule ("new Wilson lower bound > incumbent upper bound").
That rule was far stricter than a test needs to be at feasible sample sizes,
compared the race winner's selection-inflated rate (winner's curse), and never
re-measured the incumbent.

Model (after computer-chess testing, e.g. Stockfish's fishtest, which runs an
SPRT on game pairs):

* PAIRED design. A pair is one battle of the candidate and one of the
  incumbent against the SAME opponent team with the same opponent policy.
  Opponents are drawn by field weight, so the pair statistics estimate the
  field-weighted objective. (Common random numbers would tighten pairs further,
  but the websocket server cannot be seeded; see DECISIONS D10.)
* Only discordant pairs (one won, the other lost) carry information. Under
  "no difference" a discordant pair favours the candidate with probability
  exactly 1/2, whatever the opponent mix, so the null is exact.
* Wald SPRT on discordant pairs: H0 delta = delta0 vs H1 delta = delta1 (in
  win-rate points around the incumbent's rate), error rates alpha / beta,
  truncated at max_pairs (truncation = "not shown better", keep incumbent;
  it can only lower the false-positive rate).
* Fresh battles only: the challenge never reuses the screening battles that
  picked the candidate, so selection bias cannot leak into the test.

Allocation during screening uses Beta posteriors per candidate x opponent and
top-two Thompson sampling (Russo 2016) on the chosen objective: field-weighted
mean, mean - lambda * CVaR (worst alpha mass of opponents), or worst case.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

Z95 = 1.959963984540054


# ------------------------------------------------------------------ SPRT
def discordant_p(base: float, delta: float) -> float:
    """P(candidate wins a discordant pair) if it wins base+delta and the
    incumbent wins base, battles independent."""
    a = min(max(base + delta, 1e-6), 1 - 1e-6)
    b = min(max(base, 1e-6), 1 - 1e-6)
    return a * (1 - b) / (a * (1 - b) + b * (1 - a))


@dataclass
class SPRT:
    delta0: float = 0.0
    delta1: float = 0.05
    alpha: float = 0.05
    beta: float = 0.20
    base: float = 0.5
    max_pairs: int = 1500

    def __post_init__(self):
        self.p0 = discordant_p(self.base, self.delta0)
        self.p1 = discordant_p(self.base, self.delta1)
        # Wald's classical bounds ln((1-b)/a), ln(b/(1-a)) only give
        # FPR <= a/(1-b) (6.25% at a=5%, b=20%), and with large delta1 the
        # simulated FPR did exceed 5%. These conservative bounds guarantee
        # FPR <= a and FNR <= b exactly (Wald's inequality P0(accept) <= 1/A),
        # at the cost of slightly more pairs.
        self.upper = math.log(1 / self.alpha)
        self.lower = math.log(self.beta)

    def llr(self, cand_wins: int, inc_wins: int) -> float:
        """Log-likelihood ratio from discordant pair counts."""
        return (cand_wins * math.log(self.p1 / self.p0)
                + inc_wins * math.log((1 - self.p1) / (1 - self.p0)))

    def decide(self, cand_wins: int, inc_wins: int, pairs: int) -> str:
        """'accept' (H1) | 'reject' (H0) | 'truncated' | 'continue'."""
        l = self.llr(cand_wins, inc_wins)
        if l >= self.upper:
            return "accept"
        if l <= self.lower:
            return "reject"
        if pairs >= self.max_pairs:
            return "truncated"
        return "continue"


def pair_counts(a_results: list, b_results: list) -> tuple[int, int, int]:
    """(pairs, pairs the candidate did better in, pairs the incumbent did better in).

    For win/loss results this is the classic discordant-pair count; for scores
    in [0, 1] (reward settings) it is the sign test on the paired scores. Ties
    carry no information either way."""
    n = min(len(a_results), len(b_results))
    ca = sum(1 for i in range(n) if a_results[i] > b_results[i] + 1e-9)
    cb = sum(1 for i in range(n) if b_results[i] > a_results[i] + 1e-9)
    return n, ca, cb


def simulate_sprt(test: SPRT, cand_rates: list[float], inc_rates: list[float],
                  weights: list[float], sims: int = 2000, seed: int = 1) -> dict:
    """Monte Carlo of the paired, opponent-sampled SPRT.

    Returns accept rate, mean pairs used (ASN) and truncation rate. Used by the
    test suite (false-positive rate <= alpha) and by `pokelab sprt-sim`.
    """
    rng = random.Random(seed)
    idx = list(range(len(weights)))
    acc = trunc = 0
    pairs_used = 0
    for _ in range(sims):
        ca = cb = n = 0
        while True:
            o = rng.choices(idx, weights)[0]
            a = rng.random() < cand_rates[o]
            b = rng.random() < inc_rates[o]
            n += 1
            ca += a and not b
            cb += b and not a
            d = test.decide(ca, cb, n)
            if d != "continue":
                acc += d == "accept"
                trunc += d == "truncated"
                pairs_used += n
                break
    return {"accept_rate": acc / sims, "asn_pairs": pairs_used / sims,
            "truncated_rate": trunc / sims, "sims": sims}


# ------------------------------------------------------------------ posteriors
@dataclass
class Record:
    wins: int = 0
    n: int = 0


POOL_STRENGTH = 8.0   # pseudo-battles of "this team's overall level" per matchup


def pooled_rates(per_opp: dict[str, Record], weights: dict[str, float], p_pool: float,
                 m: float = POOL_STRENGTH) -> dict[str, float]:
    """Per-opponent win rates shrunk toward the team's own overall rate.

    rate_o = (m * p_pool + wins_o) / (m + n_o). An opponent never played gets
    p_pool, not 0.5: with ~40 field opponents and a few dozen battles, most
    matchups are unseen, and a flat Beta(1,1) per opponent pulls every lightly
    measured team toward 50 % (biasing screening against challengers)."""
    out = {}
    for o in weights:
        r = per_opp.get(o) or Record()
        out[o] = (m * p_pool + r.wins) / (m + r.n)
    return out


def pooled_mean(per_opp: dict[str, Record]) -> float:
    w = sum(r.wins for r in per_opp.values())
    n = sum(r.n for r in per_opp.values())
    return (w + 1) / (n + 2)


def sample_objective(per_opp: dict[str, Record], weights: dict[str, float],
                     rng: random.Random, objective: str = "mean", lam: float = 0.5,
                     cvar_alpha: float = 0.1, prior: tuple[float, float] = (1.0, 1.0),
                     m: float = POOL_STRENGTH) -> float:
    """One posterior draw of the objective under partial pooling.

    Draws the team's overall rate from Beta(prior + pooled record), then plugs
    in each matchup's conditional mean given that draw (pooled_rates). The
    pooled draw carries the uncertainty; per-matchup structure comes from the
    data. Plugging in means (not per-matchup draws) keeps the CVaR term from
    penalising a team merely for having few battles."""
    w = sum(r.wins for r in per_opp.values())
    n = sum(r.n for r in per_opp.values())
    p = rng.betavariate(prior[0] + w, prior[1] + n - w)
    return objective_value(pooled_rates(per_opp, weights, p, m), weights, objective, lam,
                           cvar_alpha)


def objective_value(rates: dict[str, float], weights: dict[str, float],
                    objective: str = "mean", lam: float = 0.5, cvar_alpha: float = 0.1) -> float:
    tot = sum(weights.values()) or 1.0
    mean = sum(weights[o] * rates[o] for o in weights) / tot
    if objective == "mean":
        return mean
    if objective == "worst":
        return min(rates[o] for o in weights if weights[o] > 0)
    cv = cvar(rates, weights, cvar_alpha)
    if objective in ("mean-cvar", "mean_cvar"):
        # "mean - lambda * CVaR shortfall": penalise how far the worst
        # alpha-mass of matchups sits below the mean.
        return mean - lam * (mean - cv)
    if objective == "cvar":
        return cv
    raise ValueError(f"unknown objective {objective!r}")


def cvar(rates: dict[str, float], weights: dict[str, float], alpha: float = 0.1) -> float:
    """Weighted mean win rate over the worst `alpha` weight-mass of opponents."""
    tot = sum(weights.values()) or 1.0
    need, acc, val = alpha, 0.0, 0.0
    for o in sorted(weights, key=lambda o: rates[o]):
        w = weights[o] / tot
        take = min(w, need - acc)
        if take <= 0:
            break
        val += take * rates[o]
        acc += take
    return val / acc if acc else 0.0


def top_two_thompson(cands: dict[str, dict[str, Record]], weights: dict[str, float],
                     rng: random.Random, objective: str = "mean", lam: float = 0.5,
                     cvar_alpha: float = 0.1, beta: float = 0.5, max_resample: int = 50
                     ) -> str:
    """Pick the candidate to measure next (top-two Thompson sampling)."""
    keys = list(cands)
    if len(keys) == 1:
        return keys[0]

    def leader():
        return max(keys, key=lambda k: sample_objective(cands[k], weights, rng, objective,
                                                        lam, cvar_alpha))
    first = leader()
    if rng.random() < beta:
        return first
    for _ in range(max_resample):
        second = leader()
        if second != first:
            return second
    return first


def prob_best(cands: dict[str, dict[str, Record]], weights: dict[str, float],
              rng: random.Random, draws: int = 1000, **kw) -> dict[str, float]:
    keys = list(cands)
    wins = dict.fromkeys(keys, 0)
    for _ in range(draws):
        vals = {k: sample_objective(cands[k], weights, rng, **kw) for k in keys}
        wins[max(vals, key=vals.get)] += 1
    return {k: v / draws for k, v in wins.items()}


def prob_greater(a: dict[str, Record], b: dict[str, Record], weights: dict[str, float],
                 rng: random.Random, draws: int = 1000, **kw) -> float:
    return sum(sample_objective(a, weights, rng, **kw) > sample_objective(b, weights, rng, **kw)
               for _ in range(draws)) / draws


# ------------------------------------------------------------------ estimates
def weighted_estimate(per_opp: dict[str, Record], weights: dict[str, float]
                      ) -> tuple[float, float, float, int] | None:
    """Field-weighted win rate with a normal 95% CI over opponents that have
    battles (weights renormalised). (mean, lo, hi, n)."""
    rows = [(weights[o], per_opp[o]) for o in weights if o in per_opp and per_opp[o].n]
    tot = sum(w for w, _ in rows)
    if not rows or tot <= 0:
        return None
    mean = var = 0.0
    for w, r in rows:
        w /= tot
        p = r.wins / r.n
        ps = (r.wins + 1) / (r.n + 2)
        mean += w * p
        var += w * w * ps * (1 - ps) / r.n
    half = Z95 * math.sqrt(var)
    return mean, max(0.0, mean - half), min(1.0, mean + half), sum(r.n for _, r in rows)


def paired_delta(a: dict[str, Record], b: dict[str, Record], weights: dict[str, float]
                 ) -> tuple[float, float, float] | None:
    """Field-weighted difference A - B with a 95% CI, over opponents both
    have played. Pairing by opponent removes between-opponent variance."""
    common = [o for o in weights if a.get(o) and b.get(o) and a[o].n and b[o].n]
    tot = sum(weights[o] for o in common)
    if not common or tot <= 0:
        return None
    d = var = 0.0
    for o in common:
        w = weights[o] / tot
        pa, pb = a[o].wins / a[o].n, b[o].wins / b[o].n
        sa = (a[o].wins + 1) / (a[o].n + 2)
        sb = (b[o].wins + 1) / (b[o].n + 2)
        d += w * (pa - pb)
        var += w * w * (sa * (1 - sa) / a[o].n + sb * (1 - sb) / b[o].n)
    half = Z95 * math.sqrt(var)
    return d, d - half, d + half


def battles_for_halfwidth(current_half: float, current_n: int, target_half: float) -> int:
    """CI half-width shrinks ~ 1/sqrt(n): battles needed in total for a target."""
    if current_half <= 0 or current_n <= 0 or target_half <= 0:
        return 0
    return int(math.ceil(current_n * (current_half / target_half) ** 2))


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for t in range(i, j + 1):
            ranks[order[t]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float:
    """Spearman rank correlation (average ranks for ties)."""
    if len(xs) != len(ys) or len(xs) < 2:
        return float("nan")
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    return cov / math.sqrt(vx * vy) if vx and vy else 0.0


def spearman_ci(xs: list[float], ys: list[float], n_boot: int = 2000,
                level: float = 0.9, seed: int = 0) -> tuple[float, float, float]:
    """Spearman rho with a percentile bootstrap interval (pairs resampled).

    Uses its own RNG so calling it never perturbs a session's RNG stream."""
    import random as _r
    rho = spearman(xs, ys)
    rng = _r.Random(seed)
    n = len(xs)
    boots = []
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        b = spearman([xs[i] for i in idx], [ys[i] for i in idx])
        if b == b:          # drop NaN (all-tied resamples)
            boots.append(b)
    if not boots:
        return rho, float("nan"), float("nan")
    boots.sort()
    a = (1 - level) / 2
    return rho, boots[int(a * len(boots))], boots[min(len(boots) - 1, int((1 - a) * len(boots)))]

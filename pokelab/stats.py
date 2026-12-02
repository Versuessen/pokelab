"""Confidence intervals and sample-size math. No scipy required."""
from __future__ import annotations

import math

Z95 = 1.959963984540054


def wilson(wins: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval. Correct near 0/1 and at small n, unlike normal approx."""
    if n <= 0:
        return (0.0, 1.0)
    p = wins / n
    d = 1 + z * z / n
    centre = p + z * z / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (centre - half) / d), min(1.0, (centre + half) / d))


def ci_halfwidth(n: int, p: float = 0.5) -> float:
    lo, hi = wilson(int(round(p * n)), n)
    return (hi - lo) / 2


def required_n(delta: float, p: float = 0.5, power: float = 0.8,
               alpha: float = 0.05) -> int:
    """Battles per arm to detect `delta` (as a proportion) at given power."""
    if delta <= 0:
        return 10 ** 9
    za, zb = _z(1 - alpha / 2), _z(power)
    return math.ceil(2 * (za + zb) ** 2 * p * (1 - p) / (delta ** 2))


def _z(p: float) -> float:
    """Inverse normal CDF (Acklam's approximation), avoids a scipy dependency."""
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    pl, ph = 0.02425, 1 - 0.02425
    if p < pl:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
               ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    if p > ph:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
                ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    q = p - 0.5
    r = q * q
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / \
           (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)


def two_proportion_p(w1: int, n1: int, w2: int, n2: int) -> float:
    """Two-sided p-value for difference of proportions (normal approx)."""
    if n1 == 0 or n2 == 0:
        return 1.0
    p1, p2 = w1 / n1, w2 / n2
    p = (w1 + w2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    if se == 0:
        return 1.0
    z = abs(p1 - p2) / se
    return 2 * (1 - _norm_cdf(z))


def _norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def benjamini_hochberg(pvals: list[float], alpha: float = 0.05) -> list[bool]:
    """Return which hypotheses survive FDR correction."""
    m = len(pvals)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: pvals[i])
    keep = [False] * m
    thresh = 0
    for rank, i in enumerate(order, start=1):
        if pvals[i] <= alpha * rank / m:
            thresh = rank
    for rank, i in enumerate(order, start=1):
        if rank <= thresh:
            keep[i] = True
    return keep


def summarize(wins: int, n: int) -> str:
    lo, hi = wilson(wins, n)
    wr = wins / n if n else 0.0
    return f"{wr*100:.1f}% [{lo*100:.1f}–{hi*100:.1f}] n={n}"

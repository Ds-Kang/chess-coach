"""Statistics for the playstyle report. Pure functions, standard library only.

Wilson intervals for proportions; per-move rates are a ratio estimator clustered by game (moves in a game are not
independent), Var(r) = Σ(x_i − r·m_i)² / (n(n−1)·m̄²); median CI by order statistics.
"""
from __future__ import annotations

import math
from typing import Sequence

Z95 = 1.96


def wilson(k: float, n: int, z: float = Z95) -> tuple[float, float, float] | None:
    """`(p, lo, hi)`. None when n = 0."""
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(max(p * (1 - p), 0.0) / n + z * z / (4 * n * n)) / denom
    return p, max(0.0, centre - half), min(1.0, centre + half)


def ratio_ci(xs: Sequence[float], ms: Sequence[float], z: float = Z95) -> tuple[float, float, float, float] | None:
    """Per-game event counts `xs` and move counts `ms` → `(r, lo, hi, se)`. None with fewer than 2 games or 0
    moves."""
    n = len(xs)
    total_x, total_m = sum(xs), sum(ms)
    if n < 2 or total_m <= 0:
        return None
    r = total_x / total_m
    m_bar = total_m / n
    var = sum((x - r * m) ** 2 for x, m in zip(xs, ms)) / (n * (n - 1) * m_bar * m_bar)
    se = math.sqrt(var)
    return r, r - z * se, r + z * se, se


def two_prop_z(k1: float, n1: int, k2: float, n2: int) -> float | None:
    """z of the second group − the first (pooled variance). None if either is empty, 0 if the variance is 0."""
    if n1 <= 0 or n2 <= 0:
        return None
    pooled = (k1 + k2) / (n1 + n2)
    se = math.sqrt(max(pooled * (1 - pooled), 0.0) * (1 / n1 + 1 / n2))
    if se == 0:
        return 0.0
    return (k2 / n2 - k1 / n1) / se


def diff_z(a: float, se_a: float, b: float, se_b: float) -> float | None:
    """z of the difference b − a of two independent estimates. None if both standard errors are 0."""
    se = math.sqrt(se_a * se_a + se_b * se_b)
    if se == 0:
        return None
    return (b - a) / se


def median(values: Sequence[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def median_ci(values: Sequence[float], z: float = Z95) -> tuple[float, float, float] | None:
    """`(median, lo, hi)`. Ranks j = ⌊n/2 − z√n/2⌋, k = ⌈1 + n/2 + z√n/2⌉ (1-based), clipped to [1, n]."""
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    half = z * math.sqrt(n) / 2
    lo_rank = max(1, math.floor(n / 2 - half))
    hi_rank = min(n, math.ceil(1 + n / 2 + half))
    return median(ordered), float(ordered[lo_rank - 1]), float(ordered[hi_rank - 1])


def paired_z(diffs: Sequence[float]) -> float | None:
    """Mean / standard error of paired differences (me − opponent in the same game). None with fewer than 2 or zero
    variance."""
    n = len(diffs)
    if n < 2:
        return None
    mean = sum(diffs) / n
    var = sum((d - mean) ** 2 for d in diffs) / (n - 1)
    if var == 0:
        return None
    return mean / math.sqrt(var / n)


def mean_diff_ci(a: Sequence[float], b: Sequence[float], z: float = Z95) -> tuple[float, float, float] | None:
    """`(diff, lo, hi)` of mean(a) − mean(b), independent samples, Welch normal approximation. None if either has
    fewer than 2."""
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return None
    ma, mb = sum(a) / na, sum(b) / nb
    va = sum((x - ma) ** 2 for x in a) / (na - 1)
    vb = sum((x - mb) ** 2 for x in b) / (nb - 1)
    se = math.sqrt(va / na + vb / nb)
    diff = ma - mb
    return diff, diff - z * se, diff + z * se


def relative(a: float, b: float) -> float | None:
    """(a − b) / b. None when b = 0 (0 when both are 0)."""
    if b == 0:
        return 0.0 if a == 0 else None
    return (a - b) / b


__all__ = ["Z95", "wilson", "ratio_ci", "two_prop_z", "diff_z", "median", "median_ci", "paired_z", "mean_diff_ci",
           "relative"]

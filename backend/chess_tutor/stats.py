"""Quantiles with stdlib `math` only. `percentile_linear` (linear interpolation at `h = (n-1)·q`) matches numpy's default
and `statistics.quantiles(method="inclusive")`; used by `dev/perf.py`.
Tail quantiles are not reported for small samples (`TAIL_MIN_N`): below that the value is practically the max."""
from __future__ import annotations

import math
from typing import Sequence

# A tail quantile q needs at least one sample beyond that tail: n ≥ 1/(1-q).
TAIL_MIN_N = {0.95: 20, 0.99: 100}


def percentile_linear(values: Sequence[float], q: float) -> float | None:
    """Linearly interpolated quantile. The minimum sample count is not checked here; use `tail_percentile()` for tails."""
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    h = (n - 1) * min(1.0, max(0.0, q))
    lo = math.floor(h)
    hi = min(lo + 1, n - 1)
    return ordered[lo] + (h - lo) * (ordered[hi] - ordered[lo])


def tail_percentile(values: Sequence[float], q: float) -> float | None:
    """Like `percentile_linear()`, but None with fewer than `TAIL_MIN_N[q]` samples (it would effectively be the
    max)."""
    if len(values) < TAIL_MIN_N.get(q, 0):
        return None
    return percentile_linear(values, q)


def describe_linear(values: Sequence[float], *, digits: int = 2) -> dict:
    """n/p50/p95/p99/max/min/mean; only n=0 without values. p95 and p99 are None with too few samples (`TAIL_MIN_N`)."""
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    n = len(ordered)

    def r(x: float | None) -> float | None:
        return None if x is None else round(x, digits)

    return {
        "n": n,
        "p50": r(percentile_linear(ordered, 0.50)),
        "p95": r(tail_percentile(ordered, 0.95)),
        "p99": r(tail_percentile(ordered, 0.99)),
        "max": r(ordered[-1]),
        "min": r(ordered[0]),
        "mean": r(sum(ordered) / n),
    }


__all__ = ["TAIL_MIN_N", "percentile_linear", "tail_percentile", "describe_linear"]

"""Whether chess_tutor.stats gives the same values as the reference formulas kept verbatim in this file.

dev/perf.py re-exports stats under its own names, so it cannot serve as the reference.
"""
from __future__ import annotations

import math
import random
import statistics
import unittest

from chess_tutor import stats
from chess_tutor.dev import perf

# Reference formulas

REF_TAIL_MIN_N = {0.95: 20, 0.99: 100}


def ref_percentile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    h = (n - 1) * min(1.0, max(0.0, q))
    lo = math.floor(h)
    hi = min(lo + 1, n - 1)
    return ordered[lo] + (h - lo) * (ordered[hi] - ordered[lo])


def ref_tail_percentile(values, q):
    if len(values) < REF_TAIL_MIN_N.get(q, 0):
        return None
    return ref_percentile(values, q)


def ref_describe(values, *, digits=2):
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    n = len(ordered)

    def r(x):
        return None if x is None else round(x, digits)

    return {
        "n": n,
        "p50": r(ref_percentile(ordered, 0.50)),
        "p95": r(ref_tail_percentile(ordered, 0.95)),
        "p99": r(ref_tail_percentile(ordered, 0.99)),
        "max": r(ordered[-1]),
        "min": r(ordered[0]),
        "mean": r(sum(ordered) / n),
    }


QS = (0.0, 0.01, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 1.0)


def _samples():
    rng = random.Random(4242)
    for n in range(1, 301):
        kind = n % 3
        if kind == 0:
            values = [rng.uniform(0, 1000) for _ in range(n)]
        elif kind == 1:
            values = [float(rng.randint(0, 5)) for _ in range(n)]     # sample with many ties
        else:
            values = [rng.expovariate(0.01) for _ in range(n)]         # long-tailed sample
        yield n, values, [rng.random() for _ in range(3)]


class LinearParityTest(unittest.TestCase):
    def test_percentile_linear_matches_reference(self):
        for n, values, extra_qs in _samples():
            for q in (*QS, *extra_qs, -0.5, 1.5):
                with self.subTest(n=n, q=q):
                    self.assertEqual(stats.percentile_linear(values, q), ref_percentile(values, q))
        self.assertIsNone(stats.percentile_linear([], 0.5))

    def test_tail_percentile_matches_reference(self):
        self.assertEqual(stats.TAIL_MIN_N, REF_TAIL_MIN_N)
        for n, values, extra_qs in _samples():
            for q in (*QS, *extra_qs):
                with self.subTest(n=n, q=q):
                    self.assertEqual(stats.tail_percentile(values, q), ref_tail_percentile(values, q))

    def test_describe_linear_matches_reference(self):
        for n, values, _ in _samples():
            for digits in (0, 2, 4):
                with self.subTest(n=n, digits=digits):
                    self.assertEqual(stats.describe_linear(values, digits=digits),
                                     ref_describe(values, digits=digits))
        self.assertEqual(stats.describe_linear([]), {"n": 0})

    def test_perf_names_point_at_stats(self):
        """dev/perf.py's names point straight at stats."""
        self.assertIs(perf.percentile, stats.percentile_linear)
        self.assertIs(perf.tail_percentile, stats.tail_percentile)
        self.assertIs(perf.describe, stats.describe_linear)
        self.assertIs(perf.TAIL_MIN_N, stats.TAIL_MIN_N)

    def test_linear_matches_statistics(self):
        rng = random.Random(9)
        for n in (2, 3, 10, 21, 100, 257):
            values = [rng.uniform(0, 1000) for _ in range(n)]
            cuts = statistics.quantiles(values, n=100, method="inclusive")
            self.assertAlmostEqual(stats.percentile_linear(values, 0.5), statistics.median(values), places=9)
            self.assertAlmostEqual(stats.percentile_linear(values, 0.95), cuts[94], places=9)


if __name__ == "__main__":
    unittest.main()

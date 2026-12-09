"""Playstyle statistics tools. Expected values were computed by hand (formulas in comments).

Wilson for 8/10 at z = 1.96: p = 0.8, denominator 1 + 3.8416/10 = 1.38416,
  centre (0.8 + 0.19208)/1.38416 = 0.716738, half-width 1.96·√(0.016 + 0.009604)/1.38416 = 0.226581 → [0.490157, 0.943319].
"""
from __future__ import annotations

import math
import unittest

from chess_tutor.style.stats import (
    diff_z,
    mean_diff_ci,
    median,
    median_ci,
    paired_z,
    ratio_ci,
    relative,
    two_prop_z,
    wilson,
)


class WilsonTest(unittest.TestCase):
    def test_known_values(self) -> None:
        p, lo, hi = wilson(8, 10)
        self.assertAlmostEqual(p, 0.8)
        self.assertAlmostEqual(lo, 0.490157, places=6)
        self.assertAlmostEqual(hi, 0.943319, places=6)
        # 0/20: centre = half-width = (z²/2n)/(1+z²/n) = 0.09604/1.19208 = 0.080565 → [0, 0.161130].
        p, lo, hi = wilson(0, 20)
        self.assertEqual((p, lo), (0.0, 0.0))
        self.assertAlmostEqual(hi, 0.161130, places=6)

    def test_half_widths_quoted_in_the_rules(self) -> None:
        # Basis for rules.OPENING_SHOW_N (30) and CLAIM_N (100): at p = 0.5 the half-width is ±17 and ±10 points.
        for n, half in ((30, 0.168), (100, 0.096)):
            _p, lo, hi = wilson(n / 2, n)
            self.assertAlmostEqual((hi - lo) / 2, half, places=3)

    def test_fractional_successes_and_empty(self) -> None:
        self.assertAlmostEqual(wilson(2.5, 5)[0], 0.5)
        self.assertIsNone(wilson(0, 0))


class RatioTest(unittest.TestCase):
    def test_clustered_ratio_by_hand(self) -> None:
        # xs=[1,2,3], ms=[10,10,20]: r = 6/40 = 0.15, m̄ = 40/3,
        # residuals −0.5, 0.5, 0 → Σ² = 0.5, Var = 0.5/(3·2·(40/3)²) = 0.00046875, se = 0.0216506.
        r, lo, hi, se = ratio_ci([1, 2, 3], [10, 10, 20])
        self.assertAlmostEqual(r, 0.15)
        self.assertAlmostEqual(se, math.sqrt(0.00046875))
        self.assertAlmostEqual(lo, 0.15 - 1.96 * math.sqrt(0.00046875))
        self.assertAlmostEqual(hi, 0.15 + 1.96 * math.sqrt(0.00046875))

    def test_clustering_widens_the_interval(self) -> None:
        """The same event count gives a wider interval when bunched in one game — missed if moves are treated as
        independent."""
        spread = ratio_ci([1] * 10, [20] * 10)
        lumped = ratio_ci([10] + [0] * 9, [20] * 10)
        self.assertAlmostEqual(spread[0], lumped[0])
        self.assertEqual(spread[3], 0.0)
        self.assertGreater(lumped[3], 0.0)

    def test_degenerate(self) -> None:
        self.assertIsNone(ratio_ci([1], [10]))
        self.assertIsNone(ratio_ci([0, 0], [0, 0]))


class ZTest(unittest.TestCase):
    def test_two_proportion_by_hand(self) -> None:
        # 30/100 → 45/100: pooled 0.375, se = √(0.375·0.625·0.02) = 0.0684653, z = 0.15/0.0684653 = 2.190890.
        self.assertAlmostEqual(two_prop_z(30, 100, 45, 100), 2.190890, places=6)
        self.assertAlmostEqual(two_prop_z(45, 100, 30, 100), -2.190890, places=6)
        self.assertEqual(two_prop_z(0, 10, 0, 10), 0.0)
        self.assertIsNone(two_prop_z(1, 0, 1, 10))

    def test_rate_difference(self) -> None:
        # (3 − 5)/√(0.3² + 0.4²) = −2/0.5 = −4.
        self.assertAlmostEqual(diff_z(5.0, 0.3, 3.0, 0.4), -4.0)
        self.assertIsNone(diff_z(1.0, 0.0, 2.0, 0.0))

    def test_paired(self) -> None:
        # differences [1, 2, 3]: mean 2, sample variance 1, se = 1/√3 → z = 2√3.
        self.assertAlmostEqual(paired_z([1, 2, 3]), 2 * math.sqrt(3))
        self.assertIsNone(paired_z([1]))
        self.assertIsNone(paired_z([2, 2, 2]))

    def test_relative(self) -> None:
        self.assertAlmostEqual(relative(3, 4), -0.25)
        self.assertEqual(relative(0, 0), 0.0)
        self.assertIsNone(relative(1, 0))


class MedianTest(unittest.TestCase):
    def test_median_and_rank_interval(self) -> None:
        self.assertEqual(median([3, 1, 2]), 2)
        self.assertEqual(median([4, 1, 3, 2]), 2.5)
        self.assertIsNone(median([]))
        # 1..100: half-width 1.96·10/2 = 9.8 → ranks ⌊50 − 9.8⌋ = 40, ⌈51 + 9.8⌉ = 61.
        self.assertEqual(median_ci(list(range(1, 101))), (50.5, 40.0, 61.0))
        self.assertEqual(median_ci([7]), (7.0, 7.0, 7.0))
        self.assertIsNone(median_ci([]))



class MeanDiffTest(unittest.TestCase):
    def test_welch_interval(self) -> None:
        # a = [1, 2, 3]: mean 2, variance 1. b = [0, 0, 0, 1]: mean 0.25, variance 0.25.
        # se = √(1/3 + 0.25/4) = √0.395833 = 0.629153 → 1.75 ± 1.233140.
        diff, lo, hi = mean_diff_ci([1, 2, 3], [0, 0, 0, 1])
        self.assertAlmostEqual(diff, 1.75)
        self.assertAlmostEqual(lo, 1.75 - 1.96 * math.sqrt(1 / 3 + 0.25 / 4))
        self.assertAlmostEqual(hi, 1.75 + 1.96 * math.sqrt(1 / 3 + 0.25 / 4))

    def test_too_small(self) -> None:
        self.assertIsNone(mean_diff_ci([1], [0, 1]))
        self.assertEqual(mean_diff_ci([1, 1], [0, 0]), (1.0, 1.0, 1.0))     # variance 0 → interval width 0

if __name__ == "__main__":
    unittest.main()

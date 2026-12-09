"""dev/perf.py quantiles: linear interpolation, and no tail quantiles for small samples."""
from __future__ import annotations

import random
import statistics
import unittest

from chess_tutor.dev.perf import PerfRecorder, RouteStat, TAIL_MIN_N, describe, percentile, tail_percentile


class PercentileTest(unittest.TestCase):
    def test_small_samples_are_not_max(self):
        # The naive definition sorted[int(q*n)] makes p50 the max at n=2.
        self.assertEqual(percentile([10.0, 20.0], 0.5), 15.0)
        self.assertEqual(percentile([7.0], 0.95), 7.0)
        self.assertIsNone(percentile([], 0.5))

    def test_matches_statistics_inclusive(self):
        rng = random.Random(7)
        for n in (2, 3, 10, 21, 100, 257):
            values = [rng.uniform(0, 1000) for _ in range(n)]
            cuts = statistics.quantiles(values, n=100, method="inclusive")
            with self.subTest(n=n):
                self.assertAlmostEqual(percentile(values, 0.50), statistics.median(values), places=9)
                self.assertAlmostEqual(percentile(values, 0.95), cuts[94], places=9)
                self.assertAlmostEqual(percentile(values, 0.99), cuts[98], places=9)

    def test_tail_needs_enough_samples(self):
        self.assertEqual(TAIL_MIN_N, {0.95: 20, 0.99: 100})
        self.assertIsNone(tail_percentile(list(range(19)), 0.95))
        p95 = tail_percentile([float(x) for x in range(20)], 0.95)
        self.assertIsNotNone(p95)
        self.assertLess(p95, 19.0)                       # at n=20 it is no longer the max
        self.assertIsNone(tail_percentile(list(range(99)), 0.99))
        self.assertIsNotNone(tail_percentile(list(range(100)), 0.99))

    def test_describe_suppresses_tails(self):
        small = describe([1.0, 2.0, 3.0])
        self.assertEqual(small["p50"], 2.0)
        self.assertIsNone(small["p95"])
        self.assertIsNone(small["p99"])
        self.assertEqual(small["max"], 3.0)
        self.assertEqual(describe([]), {"n": 0})

    def test_route_stat(self):
        stat = RouteStat("GET /api/x")
        for ms in (5.0, 15.0):
            stat.add({"status": 200, "total_ms": ms, "ttfb_ms": ms / 5, "at": 0.0})
        row = stat.to_dict()
        self.assertEqual(row["p50"], 10.0)
        self.assertIsNone(row["p95"])
        self.assertIsNone(row["ttfb_p95"])
        self.assertEqual(row["max"], 15.0)
        for ms in range(30):
            stat.add({"status": 200, "total_ms": float(ms), "ttfb_ms": 1.0, "at": 0.0})
        self.assertIsNotNone(stat.to_dict()["p95"])


class SnapshotTest(unittest.TestCase):
    def _recorder(self) -> PerfRecorder:
        recorder = PerfRecorder(ring_max=10)
        for route, status, ms in (("GET /api/games", 200, 5.0), ("GET /api/games", 500, 50.0),
                                  ("GET /api/dev/health", 200, 2.0), ("POST /api/chat", 503, 80.0)):
            recorder.record({"route": route, "status": status, "total_ms": ms, "ttfb_ms": ms, "at": 0.0})
        return recorder

    def test_totals_stay_global_under_a_filter(self):
        recorder = self._recorder()
        unfiltered = recorder.snapshot()
        self.assertNotIn("filtered", unfiltered)
        snap = recorder.snapshot(route="/api/games", min_total_ms=10)
        self.assertEqual({k: snap["totals"][k] for k in ("requests", "buffered", "routes", "errors")},
                         {"requests": 4, "buffered": 4, "routes": 3, "errors": 2})
        self.assertEqual(snap["totals"], {**unfiltered["totals"], "uptime_s": snap["totals"]["uptime_s"]})
        self.assertEqual(snap["filtered"], {"route": "/api/games", "min_total_ms": 10, "routes": 1, "requests": 2,
                                            "errors": 1, "recent": 1})
        self.assertEqual([r["route"] for r in snap["routes"]], ["GET /api/games"])

    def test_filtered_recent_counts_before_the_limit(self):
        snap = self._recorder().snapshot(limit=0, route="/api/")
        self.assertEqual(snap["recent"], [])
        self.assertEqual(snap["filtered"]["recent"], 4)
        self.assertEqual(snap["filtered"]["requests"], 4)


if __name__ == "__main__":
    unittest.main()

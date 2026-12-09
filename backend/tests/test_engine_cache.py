"""Budget keys, engine lookup and cache storage rules. Neither the engine nor `data/tutor.db` is touched; where a DB
is needed, `db.DDL` is laid on in-memory SQLite and passed as `conn=`."""
from __future__ import annotations

import asyncio
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from tests.engine_fakes import memory_db

import chess
import chess.engine

from chess_tutor.analysis import cache, engine_loop
from chess_tutor.analysis.engine_loop import BUDGETS, Budget, find_engine

BASE = BUDGETS["base"]


def infos(*, nodes: int | None, depth: int | None = 15, time_s: float = 0.3) -> list[dict]:
    row = {"multipv": 1, "score": chess.engine.PovScore(chess.engine.Cp(25), chess.WHITE),
           "pv": [chess.Move.from_uci("e2e4"), chess.Move.from_uci("e7e5")], "time": time_s}
    if nodes is not None:
        row["nodes"] = nodes
    if depth is not None:
        row["depth"] = depth
    return [row]



class BudgetKeyTest(unittest.TestCase):
    def test_existing_keys_unchanged(self):
        """The DB already holds cache rows and judgements under these keys. Changing them orphans all of it."""
        self.assertEqual({name: b.key for name, b in BUDGETS.items()}, {
            "base": "n800000/t15/mpv3",
            "chat": "n800000/t10/mpv3",
            "threat": "n150000/t5/mpv1",
            "screen": "n300000/t7/mpv3",
            "style_deep": "d16/t3/mpv1",  # does not collide with the other keys
        })
        self.assertEqual(Budget("d", nodes=None, depth=16, time_s=15.0, multipv=3).key, "d16/t15/mpv3")

    def test_depth_with_nodes_does_not_collide_with_base(self):
        """The dev lab's nodes=800k + depth=8 ends shallow. It must not be stored under the base pass key."""
        lab = Budget("devlab", nodes=800_000, depth=8, time_s=15.0, multipv=3)
        self.assertNotEqual(lab.key, BASE.key)
        self.assertEqual(lab.key, "n800000/d8/t15/mpv3")



class FindEngineTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(mock.patch.object(engine_loop, "REPO", self.root))

    def touch(self, rel: str) -> Path:
        path = self.root / "tools" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return path

    def test_known_path_wins(self):
        self.touch("aaa/stockfish-other.exe")
        known = self.touch("stockfish/stockfish/stockfish-windows-x86-64-universal.exe")
        self.assertEqual(find_engine(), known)

    def test_candidates_are_sorted(self):
        self.touch("zzz/stockfish-z.exe")
        first = self.touch("aaa/stockfish-a.exe")
        self.assertEqual(find_engine(), first)

    def test_directory_named_stockfish_is_skipped(self):
        (self.root / "tools" / "stockfish").mkdir(parents=True)
        binary = self.touch("stockfish/bin/stockfish")
        self.assertEqual(find_engine(), binary)

    def test_missing_engine_raises(self):
        (self.root / "tools" / "stockfish").mkdir(parents=True)
        with self.assertRaises(FileNotFoundError):
            find_engine()



class TruncatedSearchTest(unittest.TestCase):
    def build(self, data, budget: Budget = BASE):
        return cache.build_analysis(data, chess.Board(), budget, "sf-test/T1", chess.WHITE)

    def test_stopped_search_is_not_stored(self):
        """A search stopped after 0.3 s (measured: 264,249 nodes) must not be stored under the base pass key."""
        cx = memory_db()
        analysis = self.build(infos(nodes=264_249))
        self.assertTrue(analysis.truncated)
        self.assertFalse(analysis.exact)
        self.assertFalse(analysis.time_capped)
        self.assertFalse(cache.put(analysis, conn=cx))
        self.assertEqual(cx.execute("SELECT COUNT(*) FROM evals").fetchone()[0], 0)

    def test_full_search_is_stored(self):
        cx = memory_db()
        analysis = self.build(infos(nodes=800_123))
        self.assertFalse(analysis.truncated)
        self.assertTrue(analysis.exact)
        self.assertTrue(cache.put(analysis, conn=cx))
        hit = cache.get(analysis.pos_key, "sf-test/T1", BASE.key, conn=cx)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.nodes, 800_123)

    def test_depth_budget(self):
        budget = Budget("d8", nodes=None, depth=8, time_s=15.0, multipv=3)
        self.assertTrue(self.build(infos(nodes=5_000, depth=5), budget).truncated)
        self.assertFalse(self.build(infos(nodes=5_000, depth=8), budget).truncated)

    def test_nodes_and_depth_either_reached(self):
        budget = Budget("lab", nodes=800_000, depth=8, time_s=15.0, multipv=3)
        self.assertFalse(self.build(infos(nodes=40_000, depth=8), budget).truncated)
        self.assertFalse(self.build(infos(nodes=800_000, depth=6), budget).truncated)
        self.assertTrue(self.build(infos(nodes=40_000, depth=6), budget).truncated)

    def test_missing_counters_are_not_judged(self):
        self.assertFalse(self.build(infos(nodes=None, depth=None)).truncated)

    def test_search_that_reached_max_depth_is_stored(self):
        """A search that ended by itself at max depth (245) right before mate is complete even with few nodes (measured:
        14,710 nodes)."""
        cx = memory_db()
        lines = infos(nodes=14_710, depth=cache.ENGINE_MAX_DEPTH, time_s=0.01)
        lines.append({**lines[0], "multipv": 2, "depth": cache.ENGINE_MAX_DEPTH - 1,
                      "pv": [chess.Move.from_uci("d2d4")]})        # a less updated line arrives one depth lower
        analysis = self.build(lines)
        self.assertFalse(analysis.truncated)
        self.assertTrue(analysis.exact)
        self.assertTrue(cache.put(analysis, conn=cx))
        hit = cache.get(analysis.pos_key, "sf-test/T1", BASE.key, conn=cx)
        self.assertIsNotNone(hit)
        self.assertEqual((hit.depth, hit.nodes), (cache.ENGINE_MAX_DEPTH, 14_710))

    def test_max_depth_counts_for_every_budget(self):
        threat = Budget("threat", nodes=150_000, depth=None, time_s=5.0, multipv=1)
        self.assertFalse(self.build(infos(nodes=490, depth=cache.ENGINE_MAX_DEPTH), threat).truncated)
        lab = Budget("lab", nodes=800_000, depth=8, time_s=15.0, multipv=3)
        self.assertFalse(self.build(infos(nodes=512, depth=cache.ENGINE_MAX_DEPTH), lab).truncated)

    def test_stopped_search_with_few_nodes_is_still_truncated(self):
        """A search `stop`ped midway never reaches max depth, even when depth climbs fast right before mate (measured:
        229)."""
        cx = memory_db()
        for nodes, depth in ((23_110, 229), (16_426, 13), (30, 4)):
            with self.subTest(depth=depth):
                analysis = self.build(infos(nodes=nodes, depth=depth))
                self.assertTrue(analysis.truncated)
                self.assertFalse(analysis.exact)
                self.assertFalse(cache.put(analysis, conn=cx))
        self.assertTrue(self.build(infos(nodes=23_110, depth=cache.ENGINE_MAX_DEPTH - 1)).truncated)
        self.assertEqual(cx.execute("SELECT COUNT(*) FROM evals").fetchone()[0], 0)

    def test_old_put_callers_without_flag_still_work(self):
        cx = memory_db()
        analysis = self.build(infos(nodes=800_000))
        old_shape = types.SimpleNamespace(       # old shape without the flag (another test's fake)
            **{k: v for k, v in analysis.__dict__.items() if k != "truncated"})
        self.assertTrue(cache.put(old_shape, conn=cx))



class FakeSubmitPool:
    engine_id = "sf-test/T1"

    def submit(self, make_coro, *, timeout=None):
        future = asyncio.get_running_loop().create_future()
        future.set_result(infos(nodes=800_000))
        return future


class CacheOffLoopTest(unittest.TestCase):
    def run_with_recorders(self, conn):
        seen: dict[str, int] = {}

        def fake_get(*args, **kwargs):
            seen["get"] = threading.get_ident()
            return None

        def fake_put(analysis, **kwargs):
            seen["put"] = threading.get_ident()
            return True

        async def main():
            seen["loop"] = threading.get_ident()
            return await cache.analyse_cached(FakeSubmitPool(), chess.Board(), BASE, chess.WHITE, conn=conn)

        with mock.patch.object(cache, "get", fake_get), mock.patch.object(cache, "put", fake_put):
            analysis = asyncio.run(main())
        return seen, analysis

    def test_default_connection_runs_off_loop(self):
        seen, analysis = self.run_with_recorders(None)
        self.assertNotEqual(seen["get"], seen["loop"])
        self.assertNotEqual(seen["put"], seen["loop"])
        self.assertEqual(analysis.nodes, 800_000)

    def test_explicit_connection_stays_on_its_thread(self):
        """A connection passed in is bound to the thread that made it (sqlite3 check_same_thread)."""
        seen, _ = self.run_with_recorders(object())
        self.assertEqual(seen["get"], seen["loop"])
        self.assertEqual(seen["put"], seen["loop"])

    def test_explicit_connection_round_trip(self):
        cx = memory_db()

        async def main():
            first = await cache.analyse_cached(FakeSubmitPool(), chess.Board(), BASE, chess.WHITE, conn=cx)
            second = await cache.analyse_cached(FakeSubmitPool(), chess.Board(), BASE, chess.WHITE, conn=cx)
            return first, second

        first, second = asyncio.run(main())
        self.assertFalse(first.cached)
        self.assertTrue(second.cached)


if __name__ == "__main__":
    unittest.main()

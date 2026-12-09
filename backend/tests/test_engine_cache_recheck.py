"""Cache re-check after leasing an engine, and shared re-searches after a cap. Neither the engine nor `data/tutor.db`
is touched. A queued search that finds another search's stored result at lease time does not search and returns the
engine at once; `use_cache=False` does not re-check; a failed lookup searches as usual. Two base calls with the same
capped result (chat t10) share one re-search: it continues while one waits and is cancelled when both leave.
"""
from __future__ import annotations

import asyncio
import sqlite3
import threading
import unittest
from unittest import mock

from tests.api_harness import fresh_settings  # noqa: F401 - sets the temp DB env vars first
from tests.engine_fakes import (
    ENGINE_ID,
    FakeEngines,
    FakePool,
    fake_infos,
    started_loop,
    temp_file,
    until,
    wait_until,
    waiters,
    FakeProcessPool,
)

import chess

from chess_tutor import db
from chess_tutor.analysis import cache, engine_loop
from chess_tutor.analysis.engine_loop import BUDGETS
from chess_tutor.api.analysis import _stream_analysis

BASE, CHAT, THREAT = BUDGETS["base"], BUDGETS["chat"], BUDGETS["threat"]
X1 = chess.Board("8/8/2k5/8/3R4/8/5PK1/8 w - - 0 1")
X2 = chess.Board("6k1/5pp1/8/8/8/8/1B4K1/8 b - - 0 1")
X3 = chess.Board("8/5k2/8/2n5/8/4K3/8/7Q w - - 0 1")


def stored(board: chess.Board, budget, *, engine_id: str = ENGINE_ID) -> cache.Analysis:
    """A result made as if fully measured with `budget` (same shape as the fake engine's)."""
    return cache.build_analysis(fake_infos(board, budget), board, budget, engine_id, chess.WHITE)


class GetCalls:
    """Wraps `cache.get` and counts calls in order. `on[n]` replaces the n-th call (from 1)."""

    def __init__(self, on: dict | None = None) -> None:
        self.real = cache.get
        self.n = 0
        self.on = on or {}

    def __call__(self, *args, **kwargs):
        self.n += 1
        action = self.on.get(self.n)
        if action is not None:
            return action(*args, **kwargs)
        return self.real(*args, **kwargs)



class RecheckTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()

    async def asyncTearDown(self) -> None:
        self.assertEqual(cache.flights_in_progress(), 0)

    async def test_queued_flight_hits_after_a_sibling_of_another_pool_finishes(self):
        """While the base pass was queued, a fact sheet (chat pool) measured and stored the same position; the batch search
        reads it after its lease and the engine goes back without a search."""
        batch, chat = FakePool("batch"), FakePool("chat")
        batch.lease_gate.clear()
        game_pass = asyncio.create_task(cache.analyse_cached(batch, X1, BASE, chess.WHITE))
        await until(lambda: waiters(batch, X1, BASE) == 1)
        sheet = await cache.analyse_cached(chat, X1, CHAT, chess.BLACK)      # cannot join (no lease yet)
        self.assertFalse(sheet.cached)
        batch.lease_gate.set()
        result = await game_pass
        self.assertTrue(result.cached)
        self.assertEqual((result.budget, result.budget_key, result.my_color), ("base", BASE.key, chess.WHITE))
        self.assertEqual(result.lines_white, sheet.lines_white)
        self.assertEqual((batch.calls, batch.leases, batch.leased), ([], 1, 0))
        self.assertEqual(len(chat.calls), 1)

    async def test_joiners_of_a_flight_that_hit_get_the_cached_result(self):
        batch, chat = FakePool("batch"), FakePool("chat")
        batch.lease_gate.clear()
        first = asyncio.create_task(cache.analyse_cached(batch, X2, BASE, chess.WHITE))
        second = asyncio.create_task(cache.analyse_cached(batch, X2, CHAT, chess.BLACK))    # same pool, so it joins
        await until(lambda: waiters(batch, X2, BASE) == 2)
        await cache.analyse_cached(chat, X2, CHAT, chess.WHITE)
        batch.lease_gate.set()
        a, b = await asyncio.gather(first, second)
        self.assertTrue(a.cached and b.cached)
        self.assertEqual((b.budget_key, b.my_color), (CHAT.key, chess.BLACK))
        self.assertEqual((batch.calls, batch.leases), ([], 1))

    async def test_hit_after_acquiring_is_not_stored_again(self):
        batch = FakePool("batch")
        batch.lease_gate.clear()
        task = asyncio.create_task(cache.analyse_cached(batch, X3, BASE, chess.WHITE))
        await until(lambda: waiters(batch, X3, BASE) == 1)
        self.assertTrue(cache.put(stored(X3, CHAT)))
        with mock.patch.object(cache, "put", wraps=cache.put) as put:
            batch.lease_gate.set()
            result = await task
        self.assertTrue(result.cached)
        put.assert_not_called()
        rows = db.query("SELECT budget_key FROM evals WHERE pos_key=?", (cache.pos_key(X3),))
        self.assertEqual([r["budget_key"] for r in rows], [CHAT.key])      # no new base row

    async def test_other_budgets_still_search(self):
        """The threat probe does not read base rows; the re-check looks only at the same key group."""
        batch = FakePool("batch")
        batch.lease_gate.clear()
        probe = asyncio.create_task(cache.analyse_cached(batch, X1, THREAT, chess.WHITE))
        await until(lambda: waiters(batch, X1, THREAT) == 1)
        self.assertTrue(cache.put(stored(X1, BASE)))
        batch.lease_gate.set()
        self.assertFalse((await probe).cached)
        self.assertEqual(batch.calls, [(cache.pos_key(X1), THREAT.key)])

    async def test_failed_recheck_falls_back_to_the_search(self):
        """Lookups 1 and 2 (before the engine) miss and lookup 3 (after the lease) raises. The search runs as usual
        and is stored."""
        batch = FakePool("batch")

        def boom(*_args, **_kwargs):
            raise RuntimeError("lookup failed")

        calls = GetCalls({3: boom})
        with mock.patch.object(cache, "get", calls):
            result = await cache.analyse_cached(batch, X2, BASE, chess.WHITE)
        self.assertEqual(calls.n, 3)
        self.assertFalse(result.cached)
        self.assertEqual((len(batch.calls), batch.leased), (1, 0))
        self.assertTrue((await cache.analyse_cached(batch, X2, BASE, chess.WHITE)).cached)

    async def test_cancel_during_the_recheck_returns_the_engine(self):
        batch = FakePool("batch")
        entered, release = threading.Event(), threading.Event()

        def slow(*args, **kwargs):
            entered.set()
            release.wait(5.0)
            return None

        calls = GetCalls({3: slow})
        with mock.patch.object(cache, "get", calls):
            task = asyncio.create_task(cache.analyse_cached(batch, X3, BASE, chess.WHITE))
            await until(entered.is_set)
            self.assertEqual(batch.leased, 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            release.set()
        await until(lambda: batch.leased == 0)
        self.assertEqual((batch.calls, batch.leases), ([], 1))

    async def test_fresh_search_does_not_recheck(self):
        """Experiments (`use_cache=False`) exist to measure, so they do not re-check the cache."""
        batch = FakePool("batch")
        self.assertTrue(cache.put(stored(X1, BASE)))
        calls = GetCalls()
        with mock.patch.object(cache, "get", calls):
            fresh = await cache.analyse_cached(batch, X1, BASE, chess.WHITE, use_cache=False, store=False)
        self.assertFalse(fresh.cached)
        self.assertEqual((calls.n, len(batch.calls)), (0, 1))

    async def test_lookup_only_call_rechecks_too(self):
        """Even with `store=False`, a call that uses the cache re-checks it after the lease."""
        batch = FakePool("batch")
        batch.lease_gate.clear()
        task = asyncio.create_task(cache.analyse_cached(batch, X2, CHAT, chess.WHITE, store=False))
        await until(lambda: batch.queued == 1)
        self.assertTrue(cache.put(stored(X2, BASE)))
        batch.lease_gate.set()
        self.assertTrue((await task).cached)
        self.assertEqual(batch.calls, [])


class SharedRerunTest(unittest.IsolatedAsyncioTestCase):
    """When a chat (t10) search hits its cap, joined base (t15) calls re-measure; they share that re-run."""

    def setUp(self) -> None:
        fresh_settings()

    async def asyncTearDown(self) -> None:
        self.assertEqual(cache.flights_in_progress(), 0)

    async def start_capped_chat_with_two_base_joiners(self, pool: FakePool, board: chess.Board):
        pool.capped = {CHAT.key}
        pool.gate.clear()
        prewarm = asyncio.create_task(cache.analyse_cached(pool, board, CHAT, chess.WHITE))
        await until(lambda: pool.running == 1)
        first = asyncio.create_task(cache.analyse_cached(pool, board, BASE, chess.WHITE))
        second = asyncio.create_task(cache.analyse_cached(pool, board, BASE, chess.BLACK))
        await until(lambda: waiters(pool, board, CHAT) == 3)
        return prewarm, first, second

    async def test_two_base_callers_share_one_rerun(self):
        pool = FakePool("batch")
        prewarm, first, second = await self.start_capped_chat_with_two_base_joiners(pool, X1)
        pool.gate.set()
        capped, a, b = await asyncio.gather(prewarm, first, second)
        self.assertTrue(capped.time_capped)
        self.assertFalse(a.time_capped or b.time_capped)
        self.assertEqual(pool.calls, [(cache.pos_key(X1), CHAT.key), (cache.pos_key(X1), BASE.key)])
        self.assertEqual(a.lines_white, b.lines_white)
        self.assertEqual((a.budget_key, b.budget_key, b.my_color), (BASE.key, BASE.key, chess.BLACK))
        again = await cache.analyse_cached(pool, X1, CHAT, chess.WHITE)
        self.assertTrue(again.cached and again.exact)
        self.assertEqual(len(pool.calls), 2)

    async def test_rerun_survives_one_leaving_and_stops_when_all_leave(self):
        pool = FakePool("batch")
        prewarm, first, second = await self.start_capped_chat_with_two_base_joiners(pool, X2)
        pool.gate.set()
        await prewarm
        pool.gate.clear()
        await until(lambda: len(pool.calls) == 2 and pool.running == 1)    # one re-run is running
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        await asyncio.sleep(0.02)
        self.assertEqual((pool.cancelled, pool.running), (0, 1))          # the remaining caller still waits
        second.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await second
        await until(lambda: pool.running == 0)
        self.assertEqual(pool.cancelled, 1)
        self.assertEqual(len(pool.calls), 2)

    async def test_a_single_base_joiner_still_reruns(self):
        """A lone joiner re-measures too; a chat call does not re-measure a base-capped result."""
        pool = FakePool("batch")
        pool.capped = {CHAT.key}
        pool.gate.clear()
        prewarm = asyncio.create_task(cache.analyse_cached(pool, X3, CHAT, chess.WHITE))
        await until(lambda: pool.running == 1)
        game_pass = asyncio.create_task(cache.analyse_cached(pool, X3, BASE, chess.WHITE))
        await until(lambda: waiters(pool, X3, CHAT) == 2)
        pool.gate.set()
        _, result = await asyncio.gather(prewarm, game_pass)
        self.assertFalse(result.time_capped)
        self.assertEqual([k for _p, k in pool.calls], [CHAT.key, BASE.key])


class StreamRecheckTest(unittest.IsolatedAsyncioTestCase):
    """The live stream's own search (`/positions/stream`) also re-checks the cache after its lease."""

    def setUp(self) -> None:
        fresh_settings()

    async def asyncTearDown(self) -> None:
        self.assertEqual(cache.flights_in_progress(), 0)

    async def drain(self, engines, board) -> list[tuple]:
        return [item async for item in _stream_analysis(engines, board, CHAT, chess.BLACK)]

    async def test_queued_stream_reads_a_result_stored_meanwhile(self):
        engines = FakeEngines()
        engines.chat.lease_gate.clear()
        stream = asyncio.create_task(self.drain(engines, X1))
        await until(lambda: cache.flights_in_progress() == 1)
        self.assertTrue(cache.put(stored(X1, BASE)))           # the base pass stored it meanwhile
        engines.chat.lease_gate.set()
        events = await stream
        self.assertEqual([e[0] for e in events], ["done"])
        self.assertTrue(events[0][1]["cached"])
        self.assertEqual((engines.chat.calls, engines.chat.leases, engines.chat.leased), ([], 1, 0))

    async def test_stream_still_searches_on_a_miss(self):
        engines = FakeEngines()
        events = await self.drain(engines, X2)
        self.assertEqual([e[0] for e in events][-1], "done")
        self.assertIn("depth", [e[0] for e in events])
        self.assertEqual(len(engines.chat.calls), 1)


# --------------------------------------------------------------------------------------
# Real EnginePool (fake processes): re-checks on the engine loop thread and returns the lease
# --------------------------------------------------------------------------------------

class RealPoolRecheckTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        exe = temp_file(self)
        self.loop = started_loop(self)
        self.enterContext(mock.patch.object(engine_loop, "kill_pids", return_value=0))
        self.pool = FakeProcessPool("t", 1, loop=self.loop, exe=exe)
        self.pool.start()
        self.addCleanup(self.pool.close)

    def run_queued_hit(self, conn: sqlite3.Connection | None) -> cache.Analysis:
        """X1 (base) queues while another search holds the only engine. Meanwhile X1 gets stored."""
        pool, handle = self.pool, self.pool.spawned[0]

        async def main():
            handle.protocol.mode = "hang"
            busy = pool.submit(lambda h: h.analyse(X2, BASE))
            await until(lambda: pool.stats().available == 0)
            task = asyncio.create_task(cache.analyse_cached(pool, X1, BASE, chess.WHITE, conn=conn))
            await until(lambda: waiters(pool, X1, BASE) == 1)
            await until(lambda: pool.stats().leases_waited == 1)   # post-open lookup done; waits for the engine
            self.assertEqual(pool.stats().available, 0)
            self.assertTrue(cache.put(stored(X1, CHAT, engine_id=pool.engine_id), conn=conn))
            handle.protocol.mode = "ok"
            busy.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await busy
            return await asyncio.wait_for(task, 5.0)

        searches = pool.stats().searches
        result = asyncio.run(main())
        self.assertEqual(pool.stats().searches, searches + 1)       # only the search that held the engine
        self.assertTrue(wait_until(lambda: pool.stats().available == 1))
        return result

    def test_recheck_on_the_engine_loop_releases_the_engine(self):
        result = self.run_queued_hit(None)
        self.assertTrue(result.cached)
        self.assertEqual(result.budget_key, BASE.key)

    def test_explicit_connection_is_used_on_its_own_thread(self):
        """A connection passed in (sqlite3 `check_same_thread`) fails on the engine loop; look it up on the caller's
        thread."""
        cx = sqlite3.connect(":memory:", isolation_level=None)
        cx.executescript(db.DDL)
        result = self.run_queued_hit(cx)
        self.assertTrue(result.cached)


if __name__ == "__main__":
    unittest.main()

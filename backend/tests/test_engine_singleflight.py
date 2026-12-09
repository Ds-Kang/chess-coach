"""Single flight (`cache.Flight`): searches with the same cache key reach the engine once.

Covers cancellation, failures, uncached cut results, joining only after an engine lease, and stream/fact sheet sharing.
Neither the engine nor `data/tutor.db` is touched.
"""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from tests.api_harness import fresh_settings  # noqa: F401 - sets the temp DB env vars first
from tests.engine_fakes import FakeEngines, FakePool, drain, until, waiters

import chess

from chess_tutor.analysis import cache
from chess_tutor.analysis.engine_loop import BUDGETS
from chess_tutor.api.analysis import _stream_analysis

CHAT = BUDGETS["chat"]
BOARD = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")


class SingleFlightTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()

    async def asyncTearDown(self) -> None:
        self.assertEqual(cache.flights_in_progress(), 0)

    async def test_concurrent_callers_make_one_engine_call(self) -> None:
        pool = FakePool()
        pool.gate.clear()
        calls = asyncio.gather(
            cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE),
            cache.analyse_cached(pool, BOARD, CHAT, chess.BLACK),
            cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE),
        )
        await until(lambda: pool.running == 1 and waiters(pool, BOARD, CHAT) == 3)
        pool.gate.set()
        results = await calls
        self.assertEqual(len(pool.calls), 1)
        self.assertEqual(results[0].lines_white, results[1].lines_white)
        # The point of view is per caller.
        self.assertEqual(results[0].score, -results[1].score)
        self.assertEqual(results[1].my_color, chess.BLACK)
        again = await cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE)
        self.assertTrue(again.cached)
        self.assertEqual(len(pool.calls), 1)

    async def test_result_stored_just_before_opening_is_not_searched_again(self) -> None:
        """A lookup that missed just before the earlier search's `put` is re-checked when the new flight opens, so it
        does not go to the engine."""
        pool = FakePool()
        await cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE)
        self.assertEqual(len(pool.calls), 1)
        real_get = cache.get
        seen = {"n": 0}

        def stale_then_real(*args, **kwargs):
            seen["n"] += 1
            return None if seen["n"] == 1 else real_get(*args, **kwargs)

        with mock.patch.object(cache, "get", stale_then_real):
            analysis = await cache.analyse_cached(pool, BOARD, CHAT, chess.BLACK)
        self.assertTrue(analysis.cached)
        self.assertEqual(analysis.my_color, chess.BLACK)
        self.assertEqual(len(pool.calls), 1)

    async def test_cancelled_joiner_does_not_cancel_the_shared_search(self) -> None:
        pool = FakePool()
        pool.gate.clear()
        first = asyncio.create_task(cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE))
        second = asyncio.create_task(cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE))
        await until(lambda: pool.running == 1 and waiters(pool, BOARD, CHAT) == 2)
        second.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await second
        pool.gate.set()
        analysis = await first
        self.assertFalse(analysis.cached)
        self.assertEqual(len(pool.calls), 1)
        self.assertEqual(pool.cancelled, 0)

    async def test_search_is_cancelled_when_nobody_waits(self) -> None:
        pool = FakePool()
        pool.gate.clear()
        tasks = [asyncio.create_task(cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE)) for _ in range(2)]
        await until(lambda: pool.running == 1)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await until(lambda: pool.cancelled == 1)          # the cancel reached the engine search
        self.assertEqual(cache.flights_in_progress(), 0)
        # The next call measures again (it does not join the cancelled search).
        pool.gate.set()
        analysis = await cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE)
        self.assertFalse(analysis.cached)
        self.assertEqual(len(pool.calls), 2)

    async def test_failure_reaches_every_waiter(self) -> None:
        pool = FakePool()
        pool.fail = RuntimeError("engine died")
        pool.gate.clear()
        calls = asyncio.gather(
            cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE),
            cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE),
            return_exceptions=True,
        )
        # Fail only once both wait on the search; a caller still in its cache lookup would open a second one.
        await until(lambda: pool.running == 1 and waiters(pool, BOARD, CHAT) == 2)
        pool.gate.set()
        results = await calls
        self.assertEqual(len(pool.calls), 1)
        self.assertTrue(all(isinstance(r, RuntimeError) for r in results), results)
        pool.fail = None
        await cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE)
        self.assertEqual(len(pool.calls), 2)

    async def test_truncated_result_is_shared_but_not_cached(self) -> None:
        pool = FakePool()
        pool.truncated = True
        pool.gate.clear()
        calls = asyncio.gather(cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE),
                               cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE))
        await until(lambda: pool.running == 1 and waiters(pool, BOARD, CHAT) == 2)
        pool.gate.set()
        a, b = await calls
        self.assertTrue(a.truncated and b.truncated)
        self.assertEqual(len(pool.calls), 1)
        pool.truncated = False
        c = await cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE)
        self.assertFalse(c.cached)
        self.assertEqual(len(pool.calls), 2)

    async def test_other_pool_joins_only_after_its_search_started(self) -> None:
        batch, chat = FakePool("batch"), FakePool("chat")
        # The batch search has no engine lease yet (queued behind the base pass) → chat measures alone, no join.
        batch.lease_gate.clear()
        queued = asyncio.create_task(cache.analyse_cached(batch, BOARD, CHAT, chess.WHITE))
        await until(lambda: waiters(batch, BOARD, CHAT) == 1 and batch.queued == 1)    # at the lease, past its lookup
        live = await cache.analyse_cached(chat, BOARD, CHAT, chess.WHITE)
        self.assertFalse(live.cached)
        self.assertEqual((len(batch.calls), len(chat.calls)), (0, 1))
        batch.lease_gate.set()
        # The queued batch search re-checks the cache after its lease and uses the result chat stored.
        self.assertTrue((await queued).cached)
        self.assertEqual((len(batch.calls), batch.leases, batch.leased), (0, 1, 0))

        # A batch search that holds an engine and is running gets joined.
        other = chess.Board("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
        batch.gate.clear()
        running = asyncio.create_task(cache.analyse_cached(batch, other, CHAT, chess.WHITE))
        await until(lambda: batch.running == 1)
        joined = asyncio.create_task(cache.analyse_cached(chat, other, CHAT, chess.WHITE))
        await until(lambda: waiters(batch, other, CHAT) == 2)
        batch.gate.set()
        await asyncio.gather(running, joined)
        self.assertEqual(len(chat.calls), 1)               # only the one from the first step
        self.assertEqual(len(batch.calls), 1)

    async def test_queued_batch_search_does_not_hide_a_chat_search(self) -> None:
        """chat search (before its lease), batch search on the same key, another chat call. With one flight slot per key,
        batch overwrote the slot and chat measured twice."""
        batch, chat = FakePool("batch"), FakePool("chat")
        chat.lease_gate.clear()
        batch.lease_gate.clear()
        first_chat = asyncio.create_task(cache.analyse_cached(chat, BOARD, CHAT, chess.WHITE))
        await until(lambda: waiters(chat, BOARD, CHAT) == 1)
        queued_batch = asyncio.create_task(cache.analyse_cached(batch, BOARD, CHAT, chess.WHITE))
        await until(lambda: waiters(chat, BOARD, CHAT) == 2)
        second_chat = asyncio.create_task(cache.analyse_cached(chat, BOARD, CHAT, chess.BLACK))
        await until(lambda: waiters(chat, BOARD, CHAT) == 3)
        self.assertEqual(cache.flights_in_progress(), 2)    # one chat + one batch
        await until(lambda: (chat.queued, batch.queued) == (1, 1))     # both past their first lookup, at the lease
        # Chat leases first: leasing together, batch could store its result before chat's lookup after the lease,
        # and chat would read it instead of measuring.
        chat.lease_gate.set()
        a, b = await asyncio.gather(first_chat, second_chat)
        self.assertEqual(len(chat.calls), 1)
        self.assertEqual(a.lines_white, b.lines_white)
        # The queued batch search re-checks the cache after its lease and uses chat's result.
        batch.lease_gate.set()
        self.assertTrue((await queued_batch).cached)
        self.assertEqual((len(batch.calls), batch.leases), (0, 1))

    async def test_chat_prefers_its_own_pool_and_falls_back_to_a_started_batch_search(self) -> None:
        batch, chat = FakePool("batch"), FakePool("chat")
        batch.gate.clear()
        chat.gate.clear()
        running_batch = asyncio.create_task(cache.analyse_cached(batch, BOARD, CHAT, chess.WHITE))
        await until(lambda: batch.running == 1)
        joined = asyncio.create_task(cache.analyse_cached(chat, BOARD, CHAT, chess.WHITE))
        await until(lambda: waiters(batch, BOARD, CHAT) == 2)
        batch.gate.set()
        chat.gate.set()
        await asyncio.gather(running_batch, joined)
        self.assertEqual((len(chat.calls), len(batch.calls)), (0, 1))

    async def test_stream_and_factsheet_search_share_one_engine_call(self) -> None:
        engines = FakeEngines()
        pool = engines.chat
        pool.gate.clear()
        stream = _stream_analysis(engines, BOARD, CHAT, chess.WHITE)
        stream_task = asyncio.create_task(drain(stream))
        await until(lambda: pool.running == 1)
        sheet_search = asyncio.create_task(cache.analyse_cached(pool, BOARD, CHAT, chess.BLACK))
        await until(lambda: waiters(pool, BOARD, CHAT) == 2)
        pool.gate.set()
        events, analysis = await asyncio.gather(stream_task, sheet_search)
        self.assertEqual(len(pool.calls), 1)
        self.assertEqual([e[0] for e in events][-1], "done")
        self.assertIn("depth", [e[0] for e in events])
        self.assertEqual(analysis.my_color, chess.BLACK)

    async def test_stream_joins_a_running_search_and_sends_done(self) -> None:
        engines = FakeEngines()
        pool = engines.chat
        pool.gate.clear()
        sheet_search = asyncio.create_task(cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE))
        await until(lambda: pool.running == 1)
        stream_task = asyncio.create_task(drain(_stream_analysis(engines, BOARD, CHAT, chess.WHITE)))
        await until(lambda: waiters(pool, BOARD, CHAT) == 2)
        pool.gate.set()
        events, _ = await asyncio.gather(stream_task, sheet_search)
        self.assertEqual(len(pool.calls), 1)
        self.assertEqual([e[0] for e in events], ["done"])

    async def test_aborted_stream_leaves_the_search_to_the_fact_sheet(self) -> None:
        engines = FakeEngines()
        pool = engines.chat
        pool.gate.clear()
        stream = _stream_analysis(engines, BOARD, CHAT, chess.WHITE)
        first = asyncio.create_task(stream.__anext__())
        await until(lambda: pool.running == 1)
        sheet_search = asyncio.create_task(cache.analyse_cached(pool, BOARD, CHAT, chess.WHITE))
        await until(lambda: waiters(pool, BOARD, CHAT) == 2)
        first.cancel()                                      # the client moved on to another move
        await asyncio.gather(first, return_exceptions=True)
        await stream.aclose()
        self.assertEqual(pool.cancelled, 0)
        pool.gate.set()
        analysis = await sheet_search
        self.assertFalse(analysis.cached)
        self.assertEqual((len(pool.calls), pool.cancelled), (1, 0))

    async def test_aborted_stream_alone_stops_the_engine(self) -> None:
        engines = FakeEngines()
        pool = engines.chat
        pool.gate.clear()
        stream = _stream_analysis(engines, BOARD, CHAT, chess.WHITE)
        first = asyncio.create_task(stream.__anext__())
        await until(lambda: pool.running == 1)
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        await stream.aclose()
        await until(lambda: pool.cancelled == 1)


if __name__ == "__main__":
    unittest.main()

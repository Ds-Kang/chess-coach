"""EnginePool leasing, closing and restarting on fake handles (no Stockfish).

The `EngineLoop` thread is real; the process is a fake transport/protocol. `kill_pids` is fully mocked because
`taskkill` on a fake pid could kill someone else's process.
"""
from __future__ import annotations

import asyncio
import threading
import time
import unittest
from unittest import mock

from tests.engine_fakes import quiet_engine_logs as setUpModule  # noqa: F401
from tests.engine_fakes import restore_engine_logs as tearDownModule  # noqa: F401
from tests.engine_fakes import FakeProcessPool, fake_handle, started_loop, temp_file, wait_until

import chess
import chess.engine

from chess_tutor.analysis import engine_loop
from chess_tutor.analysis.engine_loop import (
    Budget,
    EngineHandle,
    EngineHung,
    EngineLoop,
    EnginePool,
    Engines,
)

BOARD = chess.Board()
BIG = Budget("big", nodes=800_000, depth=None, time_s=10.0, multipv=1)
QUICK = Budget("quick", nodes=1_000, depth=None, time_s=0.1, multipv=1)
class PoolTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.exe = temp_file(self)
        self.loop = started_loop(self)
        self.kill_calls: list[list[int]] = []
        self.enterContext(mock.patch.object(engine_loop, "kill_pids",
                                            side_effect=lambda pids: self.kill_calls.append(list(pids)) or 0))

    def make_pool(self, size: int) -> FakeProcessPool:
        pool = FakeProcessPool("t", size, loop=self.loop, exe=self.exe)
        pool.start()
        self.addCleanup(pool.close)      # runs before loop.stop (cleanups run in reverse)
        return pool

    def search(self, pool: EnginePool, budget: Budget = BIG, timeout: float = 3.0):
        async def main():
            return await asyncio.wait_for(pool.submit(lambda h: h.analyse(BOARD, budget)), timeout)
        return asyncio.run(main())


class LeaseReturnTest(PoolTestCase):
    def test_cancel_returns_handles(self):
        """Cancelling from outside (SSE disconnect, job cancel) must not shrink the pool, even twice in a row."""
        pool = self.make_pool(2)
        for handle in pool.spawned:
            handle.protocol.mode = "hang"

        async def main():
            futures = [pool.submit(lambda h: h.analyse(BOARD, BIG)) for _ in range(2)]
            await asyncio.sleep(0.05)
            self.assertEqual(pool.stats().available, 0)
            for future in futures:
                future.cancel()
            for future in futures:
                with self.assertRaises(asyncio.CancelledError):
                    await future

        asyncio.run(main())
        self.assertTrue(wait_until(lambda: pool.stats().available == 2))
        self.assertEqual(len(pool.spawned), 2)           # live engines are not respawned
        for handle in pool.spawned:
            handle.protocol.mode = "ok"
        self.assertEqual(self.search(pool)[0]["mode"], "ok")

    def test_ordinary_exception_returns_handle(self):
        pool = self.make_pool(1)
        pool.spawned[0].protocol.mode = "boom"
        with self.assertRaises(ValueError):
            self.search(pool)
        self.assertEqual(pool.stats().available, 1)
        pool.spawned[0].protocol.mode = "ok"
        self.assertEqual(self.search(pool)[0]["mode"], "ok")
        self.assertEqual(len(pool.spawned), 1)

    def test_dead_engine_is_replaced_in_place(self):
        pool = self.make_pool(2)
        dead = pool.spawned[0]
        dead.protocol.mode = "die"
        pool.spawned[1].protocol.mode = "die"
        with self.assertRaises(chess.engine.EngineTerminatedError):
            self.search(pool)
        self.assertTrue(wait_until(lambda: pool.stats().available == 2))
        self.assertEqual(len(pool.spawned), 3)
        self.assertEqual(len(pool.pids()), 2)
        self.assertNotIn(dead.pid, pool.pids())
        self.assertIn(pool.spawned[2].pid, pool.pids())

    def test_engine_dying_after_result_is_replaced(self):
        """The result arrived but the process died; the dead handle must not return to the queue."""
        pool = self.make_pool(1)
        dead = pool.spawned[0]
        dead.protocol.mode = "ok_then_die"
        self.assertEqual(self.search(pool)[0]["mode"], "ok")
        self.assertTrue(wait_until(lambda: len(pool.spawned) == 2))
        self.assertEqual(pool.pids(), [pool.spawned[1].pid])
        self.assertEqual(self.search(pool)[0]["mode"], "ok")

    def test_failed_respawn_keeps_pool_size(self):
        """A failed respawn does not shrink the pool. The next lease tries again."""
        pool = self.make_pool(1)
        pool.spawned[0].protocol.mode = "die"
        pool.fail_spawn_at = {1}
        with self.assertRaises(chess.engine.EngineTerminatedError):
            self.search(pool)
        self.assertTrue(wait_until(lambda: pool.stats().available == 1))
        with self.assertRaises(chess.engine.EngineTerminatedError):
            self.search(pool)                             # dead handle → this time the respawn works
        self.assertTrue(wait_until(lambda: len(pool.spawned) == 2))
        self.assertEqual(self.search(pool)[0]["mode"], "ok")
        self.assertEqual(pool.stats().available, 1)


class HungEngineTest(PoolTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(engine_loop, "WAIT_MARGIN_S", 0.1))

    def test_hung_analyse_is_killed_and_replaced(self):
        pool = self.make_pool(1)
        hung = pool.spawned[0]
        hung.protocol.mode = "hang"
        started = time.monotonic()
        with self.assertRaises(EngineHung):
            self.search(pool, QUICK)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertTrue(issubclass(EngineHung, chess.engine.EngineTerminatedError))
        self.assertTrue(hung.killed)
        self.assertTrue(wait_until(lambda: len(pool.spawned) == 2))
        self.assertEqual(self.search(pool, QUICK)[0]["mode"], "ok")
        self.assertNotIn(hung.pid, pool.pids())

    def test_hung_stream_is_killed_by_watchdog(self):
        pool = self.make_pool(1)
        hung = pool.spawned[0]
        hung.protocol.mode = "hang"

        async def consume(handle):
            async with handle.stream(BOARD, QUICK) as analysis:
                async for _info in analysis:
                    pass

        async def main():
            await asyncio.wait_for(pool.submit(consume), 3.0)

        with self.assertRaises(chess.engine.EngineTerminatedError):
            asyncio.run(main())
        self.assertTrue(hung.killed)
        self.assertTrue(wait_until(lambda: pool.stats().available == 1 and len(pool.spawned) == 2))

    def test_deaf_engine_is_cut_when_killed(self):
        """For an engine stuck in the start phase (ACTIVE), the watchdog's `kill()` cancels the start, so it is cut at
        wait_s without reaching the `wait_for` backstop (wait_s + KILL_GRACE_S)."""
        pool = self.make_pool(1)
        deaf = pool.spawned[0]
        deaf.protocol.mode = "deaf"
        with mock.patch.object(engine_loop, "KILL_GRACE_S", 1.0):
            started = time.monotonic()
            with self.assertRaises(EngineHung):
                self.search(pool, QUICK)
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, QUICK.wait_s + 0.6)        # the backstop would take wait_s + 1.0 s
        self.assertTrue(deaf.killed)
        self.assertTrue(wait_until(lambda: len(pool.spawned) == 2 and pool.stats().available == 1))

    def test_queued_start_on_unkillable_engine_is_cut_by_backstop(self):
        """`kill()` does not cancel a queued (NEW) start; if the process never exits, only the `wait_for` backstop
        (wait_s + KILL_GRACE_S) cuts it."""
        pool = self.make_pool(1)
        stuck = pool.spawned[0]
        stuck.protocol.mode = "queued"
        stuck.transport.killable = False
        with mock.patch.object(engine_loop, "KILL_GRACE_S", 0.4):
            started = time.monotonic()
            with self.assertRaises(EngineHung):
                self.search(pool, QUICK)
            elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, QUICK.wait_s + 0.4 - 0.05)    # it went to the backstop
        self.assertLess(elapsed, 2.0)
        self.assertTrue(stuck.killed)
        self.assertGreaterEqual(stuck.transport.kills, 1)
        self.assertTrue(wait_until(lambda: len(pool.spawned) == 2 and pool.stats().available == 1))
        start = stuck._starting
        self.assertFalse(start.done())          # the queued start is still python-chess's (process exit) to finish
        pool._loop.loop.call_soon_threadsafe(stuck.protocol.exit, 0)
        self.assertTrue(wait_until(start.done))
        self.assertFalse(start.cancelled())     # ended with EngineTerminatedError, retrieved by `_stop_orphan`

    def test_budget_wait_s(self):
        self.assertAlmostEqual(QUICK.wait_s, 0.2)
        self.assertAlmostEqual(engine_loop.BUDGETS["base"].wait_s, 15.0 + 0.1)


class CloseTest(PoolTestCase):
    def test_close_during_search_does_not_respawn(self):
        pool = self.make_pool(2)
        for handle in pool.spawned:
            handle.protocol.mode = "hang"

        async def main():
            futures = [pool.submit(lambda h: h.analyse(BOARD, BIG)) for _ in range(2)]
            await asyncio.sleep(0.05)
            await asyncio.to_thread(pool.close)
            return await asyncio.gather(*futures, return_exceptions=True)

        results = asyncio.run(main())
        self.assertTrue(all(isinstance(r, chess.engine.EngineTerminatedError) for r in results), results)
        time.sleep(0.05)
        self.assertEqual(len(pool.spawned), 2)
        self.assertEqual(pool.pids(), [])
        self.assertTrue(all(h.protocol.returncode.done() for h in pool.spawned))
        self.assertEqual(self.kill_calls, [[]])           # every exit was confirmed via quit

    def test_respawn_finishing_during_close_is_killed(self):
        pool = self.make_pool(1)
        pool.spawned[0].protocol.mode = "die"
        gate = threading.Event()
        pool.spawn_gate = gate

        async def main():
            future = pool.submit(lambda h: h.analyse(BOARD, BIG))
            self.assertTrue(await asyncio.to_thread(wait_until, lambda: pool.attempts == 2))
            await asyncio.to_thread(pool.close)
            gate.set()
            with self.assertRaises(chess.engine.EngineTerminatedError):
                await asyncio.wait_for(future, 3.0)

        asyncio.run(main())
        self.assertEqual(len(pool.spawned), 2)
        self.assertTrue(pool.spawned[1].killed)
        self.assertEqual(pool.pids(), [])
        self.assertEqual(pool.stats().available, 0)

    def test_kill_fallback_only_for_unconfirmed_engines(self):
        """A pid whose exit was confirmed via quit is not taskkilled (pid reuse)."""
        pool = self.make_pool(2)
        stuck = pool.spawned[1]
        stuck.protocol.quit_fails = True
        stuck.transport.killable = False
        pool.close()
        self.assertEqual(self.kill_calls, [[stuck.pid]])
        self.assertEqual(pool.pids(), [])


class StartFailureTest(PoolTestCase):
    def test_run_timeout_cancels_coroutine(self):
        state = {}

        async def slow():
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                state["cancelled"] = True
                raise

        with self.assertRaises(TimeoutError):
            self.loop.run(slow(), timeout=0.1)
        self.assertTrue(wait_until(lambda: state.get("cancelled")))

    def test_pool_start_failure_closes_what_it_spawned(self):
        pool = FakeProcessPool("t", 3, loop=self.loop, exe=self.exe)
        pool.fail_spawn_at = {2}
        with self.assertRaises(OSError):
            pool.start()
        self.assertEqual(len(pool.spawned), 2)
        self.assertTrue(all(h.protocol.returncode.done() for h in pool.spawned))
        self.assertEqual(pool.pids(), [])

    def test_engines_start_rolls_back_when_batch_fails(self):
        loops: list[EngineLoop] = []
        spawned: list[EngineHandle] = []

        class RecordingLoop(EngineLoop):
            def __init__(self) -> None:
                super().__init__()
                loops.append(self)

        async def fake_spawn(pool_self, index):
            if pool_self.name == "batch" and index == 1:
                raise OSError("fake batch spawn failure")
            handle = fake_handle(index)
            spawned.append(handle)
            return handle

        with mock.patch.object(engine_loop, "find_engine", return_value=self.exe), \
                mock.patch.object(engine_loop, "EngineLoop", RecordingLoop), \
                mock.patch.object(EnginePool, "_spawn", fake_spawn):
            with self.assertRaises(OSError):
                Engines.start(chat_size=2, batch_size=2, hash_mb=1)
        self.assertEqual(len(spawned), 3)                 # chat 2 + batch 1
        self.assertTrue(all(h.protocol.returncode.done() for h in spawned))
        self.assertIsNone(loops[0]._thread)               # the loop thread was stopped too


class RestartTest(PoolTestCase):
    def test_waiter_survives_close_and_start(self):
        pool = self.make_pool(1)
        old = pool.spawned[0]
        old.protocol.mode = "hang"

        async def main():
            holder = pool.submit(lambda h: h.analyse(BOARD, BIG))
            await asyncio.sleep(0.05)
            waiter = pool.submit(lambda h: h.analyse(BOARD, BIG))
            await asyncio.sleep(0.05)
            self.assertEqual(pool.stats().leases_waited, 1)
            await asyncio.to_thread(pool.close)
            await asyncio.to_thread(pool.start)
            result = await asyncio.wait_for(waiter, 3.0)
            with self.assertRaises(chess.engine.EngineTerminatedError):
                await holder
            return result

        result = asyncio.run(main())
        self.assertEqual(result[0]["mode"], "ok")
        self.assertTrue(wait_until(lambda: pool.stats().available == 1))
        self.assertEqual(len(pool.spawned), 2)
        self.assertEqual(pool.pids(), [pool.spawned[1].pid])   # the old handle does not return to the queue

    def test_restart_twice_keeps_size(self):
        pool = self.make_pool(2)
        for _ in range(2):
            pool.close()
            pool.start()
        self.assertEqual(pool.stats().available, 2)
        self.assertEqual(len(pool.pids()), 2)
        self.assertEqual(self.search(pool)[0]["mode"], "ok")


if __name__ == "__main__":
    unittest.main()

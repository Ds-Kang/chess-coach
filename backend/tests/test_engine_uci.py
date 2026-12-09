"""Lease regression tests on the real python-chess `UciProtocol` against a fake UCI engine (one Python file).

`go nodes`: 999 thinks until `stop`/`movetime`, 666 answers neither, else `bestmove` at once. Hash: 666 never answers
`isready`, 777 sends `readyok` `SLOW_READY_S` late (a `stop` in between is dropped), 555 exits unanswered.
"""
from __future__ import annotations

import asyncio
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.engine_fakes import quiet_engine_logs as setUpModule  # noqa: F401
from tests.engine_fakes import restore_engine_logs as tearDownModule  # noqa: F401
from tests.engine_fakes import started_loop, temp_file, wait_until

import chess
import chess.engine

from chess_tutor.analysis import engine_loop
from chess_tutor.analysis.engine_loop import Budget, EngineHandle, EngineHung, EngineLoop, EnginePool

SLOW_READY_S = 0.4

FAKE_UCI = r'''
import queue
import sys
import threading
import time

SLOW_READY_S = @SLOW_READY_S@

def out(line):
    sys.stdout.write(line + "\n")
    sys.stdout.flush()

position = ""
pending = None
deadline = None
deaf = False
slow_ready = False
dies = False
lines = queue.Queue()

def read_stdin():
    for raw in sys.stdin:
        lines.put(raw.strip())
    lines.put(None)

threading.Thread(target=read_stdin, daemon=True).start()

def best():
    return "e7e5" if "moves e2e4" in position else "e2e4"

def finish(move, nodes):
    out("info depth 5 seldepth 5 multipv 1 score cp 20 nodes %d nps 1000 time 5 pv %s" % (nodes, move))
    out("bestmove " + move)

while True:
    try:
        line = lines.get(timeout=None if deadline is None else max(0.0, deadline - time.monotonic()))
    except queue.Empty:
        finish(pending, 999)            # movetime used up
        pending = deadline = None
        continue
    if line is None:
        break
    if line == "uci":
        out("id name fake-uci")
        out("option name Threads type spin default 1 min 1 max 512")
        out("option name Hash type spin default 16 min 1 max 33554432")
        out("option name MultiPV type spin default 1 min 1 max 500")
        out("uciok")
    elif line.startswith("setoption name Hash value"):
        deaf = line.split()[-1] == "666"
        slow_ready = line.split()[-1] == "777"
        dies = line.split()[-1] == "555"
    elif line == "isready":
        if slow_ready or dies:
            time.sleep(SLOW_READY_S)
        if dies:
            break
        if not deaf:
            out("readyok")
    elif line.startswith("position"):
        position = line
    elif line.startswith("go"):
        parts = line.split()
        nodes = int(parts[parts.index("nodes") + 1]) if "nodes" in parts else 1
        if nodes == 999:
            pending = best()
            if "movetime" in parts:
                deadline = time.monotonic() + int(parts[parts.index("movetime") + 1]) / 1000
        elif nodes == 666:
            pending = None
        else:
            finish(best(), nodes)
    elif line == "stop":
        if pending is not None:
            finish(pending, 10)
            pending = deadline = None
    elif line == "quit":
        break
'''.replace("@SLOW_READY_S@", repr(SLOW_READY_S))

SLOW = Budget("slow", nodes=999, depth=None, time_s=1.0, multipv=1)
HUNG = Budget("hung", nodes=666, depth=None, time_s=0.2, multipv=1)
FAST = Budget("fast", nodes=1_000, depth=None, time_s=1.0, multipv=1)
LONG = Budget("long", nodes=999, depth=None, time_s=4.0, multipv=1)
"""Uses the full 4 s movetime unless `stop` arrives; detects a search cancelled at startup being left orphaned."""


class FakeUciPool(EnginePool):
    """A pool with only `_spawn` swapped for the fake UCI engine; lease, return and close are real code."""

    script: Path

    async def _spawn(self, index: int) -> EngineHandle:
        transport, protocol = await chess.engine.popen_uci([sys.executable, "-u", str(self.script)])
        await protocol.configure({"Threads": self.threads, "Hash": self.hash_mb})
        return EngineHandle(index=index, threads=self.threads, hash_mb=self.hash_mb,
                            transport=transport, protocol=protocol, pid=transport.get_pid())


def start_pool(test: unittest.TestCase, name: str, loop: EngineLoop, script: Path, hash_mb: int) -> FakeUciPool:
    """A started one-engine `FakeUciPool` running `script`, closed when `test` ends."""
    pool = FakeUciPool(name, 1, loop=loop, exe=script, hash_mb=hash_mb)
    pool.script = script
    pool.start()
    test.addCleanup(pool.close)
    return pool


def after_e4() -> chess.Board:
    board = chess.Board()
    board.push_san("e4")
    return board


def read_stream(budget: Budget):
    """A pool job that reads `stream(start position, budget)` to the end."""
    async def consume(handle: EngineHandle) -> None:
        async with handle.stream(chess.Board(), budget) as analysis:
            async for _info in analysis:
                pass

    return consume


def collect_loop_errors(loop: EngineLoop) -> list[dict]:
    """Collects what reaches the engine loop's exception handler (e.g. "Exception in callback")."""
    errors: list[dict] = []
    loop.loop.call_soon_threadsafe(loop.loop.set_exception_handler, lambda _loop, ctx: errors.append(ctx))
    return errors


def describe(errors: list[dict]) -> list[str]:
    return [repr(ctx.get("exception")) + " | " + str(ctx.get("message")) for ctx in errors]


class UciLeaseTest(unittest.TestCase):
    def setUp(self) -> None:
        script = temp_file(self, "fake_uci.py", FAKE_UCI)
        self.loop = started_loop(self)
        self.errors = collect_loop_errors(self.loop)
        self.pool = start_pool(self, "uci", self.loop, script, 16)

    def handle(self) -> EngineHandle:
        return self.pool._handles[0]

    def test_cancelled_search_handle_is_reused_safely(self):
        """Re-leasing a handle right after cancelling its search does not mix a late bestmove into the new search."""
        first_pid = self.handle().pid

        async def main():
            future = self.pool.submit(lambda h: h.analyse(chess.Board(), SLOW))
            await asyncio.sleep(0.3)                    # the fake engine got go and waits for stop
            future.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await future
            return await asyncio.wait_for(
                self.pool.submit(lambda h: h.analyse(after_e4(), FAST)), 5.0)

        infos = asyncio.run(main())
        self.assertEqual(infos[0]["pv"][0].uci(), "e7e5")
        self.assertEqual(infos[0]["nodes"], 1_000)
        self.assertEqual(self.handle().pid, first_pid)
        self.assertEqual(self.pool.stats().available, 1)

    def test_hung_engine_is_killed_and_replaced(self):
        hung = self.handle()
        with mock.patch.object(engine_loop, "WAIT_MARGIN_S", 0.3):
            async def main():
                with self.assertRaises(EngineHung):
                    await asyncio.wait_for(self.pool.submit(lambda h: h.analyse(chess.Board(), HUNG)), 5.0)
                return await asyncio.wait_for(
                    self.pool.submit(lambda h: h.analyse(chess.Board(), FAST)), 10.0)

            infos = asyncio.run(main())
        self.assertEqual(infos[0]["pv"][0].uci(), "e2e4")
        self.assertTrue(wait_until(lambda: hung.protocol.returncode.done(), 5.0, 0.02))
        self.assertNotEqual(self.handle().pid, hung.pid)
        self.assertEqual(self.pool.pids(), [self.handle().pid])

    def test_hung_stream_is_killed_by_watchdog(self):
        hung = self.handle()
        with mock.patch.object(engine_loop, "WAIT_MARGIN_S", 0.3):
            async def main():
                await asyncio.wait_for(self.pool.submit(read_stream(HUNG)), 5.0)

            with self.assertRaises(chess.engine.EngineTerminatedError):
                asyncio.run(main())
        self.assertTrue(wait_until(lambda: self.handle() is not hung, 5.0, 0.02))
        self.assertTrue(hung.protocol.returncode.done())

    def test_engine_deaf_before_readyok_is_cut_when_killed(self):
        """An engine stuck before `readyok` is not released by python-chess after a kill, but `_begin` sees `returncode`
        and cuts right away, before the `wait_for` backstop (wait_s + KILL_GRACE_S)."""
        pool = start_pool(self, "deaf", self.loop, self.pool.script, 666)
        deaf = pool._handles[0]
        with mock.patch.object(engine_loop, "WAIT_MARGIN_S", 0.3), \
                mock.patch.object(engine_loop, "KILL_GRACE_S", 2.0):
            async def main():
                started = time.monotonic()
                with self.assertRaises(EngineHung):
                    await asyncio.wait_for(pool.submit(lambda h: h.analyse(chess.Board(), FAST)), 6.0)
                return time.monotonic() - started

            elapsed = asyncio.run(main())
            wait_s = FAST.wait_s
        self.assertLess(elapsed, wait_s + 1.0)      # the backstop would take wait_s + 2.0 s
        self.assertTrue(wait_until(lambda: deaf.protocol.returncode.done(), 5.0, 0.02))
        self.assertTrue(wait_until(lambda: pool._handles[0] is not deaf, 5.0, 0.02))
        self.assertEqual(describe(self.errors), [])

    def cancel_as_start_finishes(self, make_coro) -> float:
        """Cancels the consumer as the search start (`_begin`) finishes; returns the time until the next search.

        In 3.11 `wait_for` swallows that cancel, so the consumer runs LONG (4 s) to the end and the next search queues behind it.
        """
        real_begin = EngineHandle._begin
        consumer: list[asyncio.Task] = []

        async def begin_then_cancel(handle, *args, **kwargs):
            analysis = await real_begin(handle, *args, **kwargs)
            consumer[0].cancel()
            return analysis

        async def run(handle):
            consumer.append(asyncio.current_task())
            return await make_coro(handle)

        async def main():
            with mock.patch.object(EngineHandle, "_begin", begin_then_cancel):
                future = self.pool.submit(run)
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(future, 10.0)
            started = time.monotonic()
            infos = await asyncio.wait_for(self.pool.submit(lambda h: h.analyse(chess.Board(), FAST)), 10.0)
            self.assertEqual(infos[0]["nodes"], 1_000)
            return time.monotonic() - started

        return asyncio.run(main())

    def test_stream_cancelled_as_start_finishes(self):
        first_pid = self.handle().pid
        elapsed = self.cancel_as_start_finishes(read_stream(LONG))
        self.assertLess(elapsed, 1.0)                    # an orphan run would add LONG's 4 s
        self.assertEqual(self.handle().pid, first_pid)
        self.assertEqual(describe(self.errors), [])

    def test_analyse_cancelled_as_start_finishes(self):
        first_pid = self.handle().pid
        elapsed = self.cancel_as_start_finishes(lambda h: h.analyse(chess.Board(), LONG))
        self.assertLess(elapsed, 1.0)
        self.assertEqual(self.handle().pid, first_pid)
        self.assertEqual(describe(self.errors), [])

    def test_watchdog_on_search_queued_behind_stuck_orphan(self):
        """On an engine that ignores `stop`, a search queued behind a cancelled one that trips the watchdog leaves no error log.

        Cancelling the queued start at kill time would log "failed after returning preliminary result"; it is left to python-chess.
        """
        stuck = self.handle()
        with mock.patch.object(engine_loop, "WAIT_MARGIN_S", 0.3):
            async def main():
                future = self.pool.submit(lambda h: h.analyse(chess.Board(), HUNG))
                self.assertTrue(wait_until(       # got as far as go (the start finished)
                    lambda: stuck.protocol.command is not None and stuck.protocol.command.result.done(),
                    5.0, 0.02))
                future.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await future
                with self.assertRaises(EngineHung):
                    await asyncio.wait_for(self.pool.submit(lambda h: h.analyse(chess.Board(), FAST)), 5.0)

            asyncio.run(main())
        self.assertTrue(wait_until(lambda: stuck.protocol.returncode.done(), 5.0, 0.02))
        self.assertTrue(wait_until(lambda: self.handle() is not stuck, 5.0, 0.02))
        self.assertTrue(wait_until(stuck._starting.done, 2.0, 0.02))
        self.assertEqual(describe(self.errors), [])


class HandshakeCancelTest(unittest.TestCase):
    """A search cancelled between `isready` and `readyok` (the start phase).

    python-chess still sends `go` on `readyok` and fails on the cancelled future, so the orphan search uses its whole budget; the fake sends `readyok` late to open that gap.
    """

    def setUp(self) -> None:
        script = temp_file(self, "fake_uci.py", FAKE_UCI)
        self.loop = started_loop(self)
        self.errors = collect_loop_errors(self.loop)
        self.pool = start_pool(self, "slow-ready", self.loop, script, 777)
        self.first_pid = self.pool._handles[0].pid

    def in_handshake(self) -> bool:
        """`isready` was sent to the engine and `readyok` is awaited."""
        return bool(getattr(self.pool._handles[0].protocol.command, "sent_isready", False))

    async def cancel_in_handshake(self, make_coro) -> None:
        future = self.pool.submit(make_coro)
        self.assertTrue(wait_until(self.in_handshake, 5.0, 0.02))
        future.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await future

    async def next_search(self) -> tuple[list[dict], float]:
        board = after_e4()
        started = time.monotonic()
        infos = await asyncio.wait_for(self.pool.submit(lambda h: h.analyse(board, FAST)), 10.0)
        return infos, time.monotonic() - started

    def assert_engine_free(self, infos: list[dict], elapsed: float) -> None:
        self.assertEqual(describe(self.errors), [])
        # About the remaining readyok wait plus its own. An orphan search would add LONG.time_s (4 s).
        self.assertLess(elapsed, 2 * SLOW_READY_S + 1.0)
        self.assertEqual(infos[0]["pv"][0].uci(), "e7e5")       # the orphan's bestmove (e2e4) did not leak in
        self.assertEqual(infos[0]["nodes"], 1_000)
        self.assertEqual(self.pool._handles[0].pid, self.first_pid)
        self.assertTrue(wait_until(lambda: self.pool.stats().available == 1, 5.0, 0.02))

    def test_analyse_cancelled_in_handshake(self):
        async def main():
            await self.cancel_in_handshake(lambda h: h.analyse(chess.Board(), LONG))
            return await self.next_search()

        self.assert_engine_free(*asyncio.run(main()))

    def test_stream_cancelled_in_handshake(self):
        async def main():
            await self.cancel_in_handshake(read_stream(LONG))
            return await self.next_search()

        self.assert_engine_free(*asyncio.run(main()))

    def test_cancel_while_previous_start_is_pending(self):
        """If the search queued behind one cancelled at startup is cancelled too, the next search is neither broken nor late."""
        async def main():
            await self.cancel_in_handshake(lambda h: h.analyse(chess.Board(), LONG))
            queued = self.pool.submit(lambda h: h.analyse(chess.Board(), LONG))
            await asyncio.sleep(0.1)                    # cancel before the earlier search's readyok (0.4 s)
            self.assertTrue(self.in_handshake())
            queued.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await queued
            return await self.next_search()

        self.assert_engine_free(*asyncio.run(main()))

    def test_engine_dying_in_orphan_handshake_leaves_no_pending_start(self):
        """If the engine of a search cancelled at startup dies before `readyok`, its start task is not left pending.

        python-chess never fills a dead engine's start result; the next search, woken by `returncode`, must clean it up.
        """
        pool = start_pool(self, "dies", self.loop, self.pool.script, 555)
        dying = pool._handles[0]

        async def main():
            future = pool.submit(lambda h: h.analyse(chess.Board(), LONG))
            self.assertTrue(wait_until(lambda: bool(getattr(dying.protocol.command, "sent_isready", False)), 5.0, 0.02))
            future.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await future
            orphan = dying._starting
            with self.assertRaises(chess.engine.EngineTerminatedError) as caught:
                await asyncio.wait_for(pool.submit(lambda h: h.analyse(chess.Board(), FAST)), 5.0)
            self.assertNotIsInstance(caught.exception, EngineHung)   # died by itself, not by the watchdog
            return orphan

        orphan = asyncio.run(main())
        self.assertIsNotNone(orphan)
        self.assertTrue(wait_until(orphan.done, 2.0, 0.02))
        self.assertTrue(wait_until(lambda: pool._handles[0] is not dying, 5.0, 0.02))
        self.assertEqual(describe(self.errors), [])


if __name__ == "__main__":
    unittest.main()

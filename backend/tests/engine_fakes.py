"""Fake engine pool for single-flight and prewarm tests (a helper, not collected).
`make_coro(handle)` runs after the lease is granted, like `EnginePool.submit()`; cancellation reaches the search coroutine.
`lease_gate` holds leases, `gate` holds searches; `calls`, `running`/`peak`, `leases`/`leased`/`queued` count them.
`waiters()` counts callers on one key's single flight; tests wait on it instead of `sleep`.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import chess
import chess.engine

from chess_tutor import db
from chess_tutor.analysis import cache, engine_loop
from chess_tutor.analysis.engine_loop import EngineHandle, EngineLoop, EnginePool

ENGINE_ID = "sf-test/T1"


def waiters(pool, board: chess.Board, budget, *, rerun: bool = False) -> int:
    """Number of calls waiting on the running single flight for the `board`/`budget` key (all pools); call it inside the loop.

    The opener also waits, so 1 means opened and 2 means one joined. Waiting by time flipped the order on slow machines.
    """
    slots = cache._FLIGHTS.get(cache._flight_key(board, pool.engine_id, budget, "", rerun=rerun)) or {}
    return sum(f.waiters for f in slots.values() if f.task is not None and not f.task.done())


def fake_infos(board: chess.Board, budget, *, truncated: bool = False, capped: bool = False) -> list[dict]:
    """MultiPV lines from the first legal moves, with the full node budget so they enter the cache.

    `capped` simulates a search that hit the budget's time cap.
    """
    moves = list(board.legal_moves)[: budget.multipv]
    nodes = 1_000 if truncated or capped else (budget.nodes or 0)
    seconds = budget.time_s if capped else 0.1
    return [{"multipv": i, "score": chess.engine.PovScore(chess.engine.Cp(20 - i), chess.WHITE),
             "pv": [move], "depth": 14, "nodes": nodes, "time": seconds}
            for i, move in enumerate(moves, 1)]


class FakeStreamResult:
    """Stand-in for the `AnalysisResult` that `handle.stream()` yields. Streams info at depths 6, 10 and 14."""

    def __init__(self, infos: list[dict]) -> None:
        self.multipv = infos

    async def _gen(self):
        for depth in (6, 10, 14):
            for info in self.multipv:
                yield {**info, "depth": depth}

    def __aiter__(self):
        return self._gen()


class FakeHandle:
    def __init__(self, pool: "FakePool") -> None:
        self.pool = pool

    async def _search(self, board: chess.Board, budget) -> list[dict]:
        pool = self.pool
        pool.calls.append((cache.pos_key(board), budget.key))
        pool.running += 1
        pool.peak = max(pool.peak, pool.running)
        try:
            await pool.gate.wait()
            if pool.fail is not None:
                raise pool.fail
            # Pass `capped` only when set: test_book swaps in a `fake_infos` with the old signature.
            extra = {"capped": True} if budget.key in pool.capped else {}
            return fake_infos(board, budget, truncated=pool.truncated, **extra)
        except asyncio.CancelledError:
            pool.cancelled += 1
            raise
        finally:
            pool.running -= 1

    async def analyse(self, board, budget, *, root_moves=None):
        return await self._search(board, budget)

    @asynccontextmanager
    async def stream(self, board, budget):
        infos = await self._search(board, budget)
        yield FakeStreamResult(infos)


class FakePool:
    def __init__(self, name: str = "batch") -> None:
        self.name = name
        self.engine_id = ENGINE_ID
        self.calls: list[tuple[str, str]] = []
        self.gate = asyncio.Event()
        self.gate.set()
        self.lease_gate = asyncio.Event()
        self.lease_gate.set()
        self.fail: BaseException | None = None
        self.truncated = False
        self.capped: set[str] = set()     # searches with these `budget_key`s hit the time cap
        self.cancelled = 0
        self.running = 0
        self.peak = 0
        self.leases = 0
        self.leased = 0
        self.queued = 0                   # leases waiting for an engine (at `lease_gate`)

    def submit(self, make_coro, *, timeout=None):
        async def run():
            self.queued += 1
            try:
                await self.lease_gate.wait()
            finally:
                self.queued -= 1
            self.leases += 1
            self.leased += 1
            try:
                return await make_coro(FakeHandle(self))
            finally:
                self.leased -= 1

        return asyncio.ensure_future(run())


class FakeEngines:

    engine_id = ENGINE_ID

    def __init__(self, calls: list[str] | None = None) -> None:
        self.chat = FakePool("chat")
        self.batch = FakePool("batch")
        self.calls = calls if calls is not None else []

    def close(self) -> None:
        self.calls.append("engines.close")


async def until(predicate, timeout: float = 2.0) -> None:
    """Waits (inside the running loop) until `predicate()` is true; fails the test after `timeout` seconds."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("조건이 제때 안 됐다")
        await asyncio.sleep(0.005)


def wait_until(cond, timeout: float = 3.0, step: float = 0.01) -> bool:
    """Polls `cond()` from a plain thread until it is true or `timeout` passes. Returns the last value."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()


async def drain(agen) -> list:
    return [item async for item in agen]


def memory_db() -> sqlite3.Connection:
    cx = sqlite3.connect(":memory:", isolation_level=None)
    cx.executescript(db.DDL)
    return cx


def temp_file(test: unittest.TestCase, name: str = "fake-engine.bin", data: str | bytes = b"fake engine") -> Path:
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    path = Path(tmp.name) / name
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    return path


def started_loop(test: unittest.TestCase) -> EngineLoop:
    loop = EngineLoop()
    loop.start()
    test.addCleanup(loop.stop)
    return loop


def quiet_engine_logs() -> None:
    """`setUpModule` for tests that kill engines on purpose: the warnings are noise."""
    logging.getLogger(engine_loop.__name__).setLevel(logging.ERROR)


def restore_engine_logs() -> None:
    logging.getLogger(engine_loop.__name__).setLevel(logging.NOTSET)



_pids = itertools.count(4_000_000)      # large enough not to clash with real pids


class FakeProtocol:
    """Imitates the `UciProtocol` side that EngineHandle touches; `mode` sets the search behaviour.

    ok: immediate result. hang: never answers; ends with EngineTerminatedError when the process dies. deaf: stuck in
    the start phase, not released even when the process dies (python-chess before `readyok`). queued: start queued
    (NEW) behind a stuck command; ends with EngineTerminatedError when the process dies. die: dies during the search.
    boom: ValueError. ok_then_die: dies after returning a result.
    """

    def __init__(self, mode: str = "ok") -> None:
        self.mode = mode
        self.returncode = asyncio.get_running_loop().create_future()
        self.quit_fails = False
        self.current: chess.engine.AnalysisResult | None = None
        self.next_command = None

    def exit(self, code: int) -> None:
        if self.returncode.done():
            return
        self.returncode.set_result(code)
        current, self.current = self.current, None
        if current is not None and not current._finished.done():     # already finished if wait() was cancelled
            current.set_exception(chess.engine.EngineTerminatedError("fake engine died"))

    async def analysis(self, board, limit, **kwargs):
        if self.returncode.done():
            raise chess.engine.EngineTerminatedError("engine process dead")
        if self.mode == "deaf":
            await asyncio.get_running_loop().create_future()
        if self.mode == "queued":
            self.next_command = SimpleNamespace(state=chess.engine.CommandState.NEW)
            try:
                await asyncio.shield(self.returncode)
            finally:
                self.next_command = None
            raise chess.engine.EngineTerminatedError("fake engine died while the command was queued")
        if self.mode == "die":
            self.exit(1)
            raise chess.engine.EngineTerminatedError("fake engine died")
        if self.mode == "boom":
            raise ValueError("boom")
        result = chess.engine.AnalysisResult(stop=lambda: None)
        if self.mode == "hang":
            self.current = result
            return result
        result.post({"mode": "ok", "depth": 1, "nodes": limit.nodes})
        result.set_finished(chess.engine.BestMove(None, None))
        if self.mode == "ok_then_die":
            self.exit(1)
        return result

    async def quit(self) -> None:
        if self.quit_fails:
            raise BrokenPipeError("fake quit failed")
        self.exit(0)


class FakeTransport:
    def __init__(self, protocol: FakeProtocol, killable: bool = True) -> None:
        self.protocol = protocol
        self.killable = killable
        self.kills = 0

    def kill(self) -> None:
        self.kills += 1
        if self.killable:
            self.protocol.exit(-9)

    def close(self) -> None:
        pass


def fake_handle(index: int, mode: str = "ok") -> EngineHandle:
    protocol = FakeProtocol(mode)
    return EngineHandle(index=index, threads=1, hash_mb=1, transport=FakeTransport(protocol),
                        protocol=protocol, pid=next(_pids))


class FakeProcessPool(EnginePool):

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.spawned: list[EngineHandle] = []
        self.attempts = 0
        self.fail_spawn_at: set[int] = set()        # spawn attempts with these numbers (from 0) fail
        self.spawn_gate: threading.Event | None = None

    async def _spawn(self, index: int) -> EngineHandle:
        attempt = self.attempts
        self.attempts += 1
        if self.spawn_gate is not None:
            await asyncio.to_thread(self.spawn_gate.wait, 5.0)
        if attempt in self.fail_spawn_at:
            raise OSError(f"fake spawn failure #{attempt}")
        handle = fake_handle(index)
        self.spawned.append(handle)
        return handle

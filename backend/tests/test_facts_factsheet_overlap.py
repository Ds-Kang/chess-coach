"""Running the fact sheet's after-move search and null-move probe in parallel.

Same sheet and cache keys as sequential, real overlap, sequential without an idle engine, cancelled or failed together.
Fake pool and temporary DB: neither the engine nor `data/tutor.db` is touched.
"""
from __future__ import annotations

import asyncio
import unittest
import zlib
from unittest import mock

from tests.api_harness import fresh_settings  # noqa: F401 - sets the temp DB environment variables first
from tests import engine_fakes
from tests.api_harness import SCHOLAR
from tests.engine_fakes import FakeEngines, FakeHandle, FakePool, until

import chess
import chess.engine

from chess_tutor import db
from chess_tutor.analysis import cache
from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis.engine_loop import BUDGETS
from chess_tutor.jobs import prewarm as PW
from chess_tutor.importers import import_pgn

CHAT = BUDGETS["chat"]
THREAT = BUDGETS["threat"]

# (position before my move, played move). Mixes cases with and without a published threat and in check (no probe).
CASES = [
    ("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3", "f1c4"),
    ("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", "c4f7"),
    ("rnbqkbnr/ppp2ppp/8/3pp3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 3", "e4d5"),
    ("r3k2r/ppp2ppp/2n5/3qp3/8/2N5/PPPP1PPP/R1BQ1RK1 b kq - 1 9", "d5c4"),
    ("rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2", "d8h4"),
    ("rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2", "f8c5"),
    ("4k3/8/8/8/8/8/4q3/4K3 w - - 0 1", "e1e2"),
    ("k5Nr/8/8/8/8/8/5P2/4K3 w - - 0 1", "g8f6"),     # if White passes, Rxg8 wins the knight
]


def deterministic_infos(board: chess.Board, budget, *, truncated: bool = False) -> list[dict]:
    """A score that differs per position but never changes (crc32 of pos_key). Lines are two moves long, so the
    threat after the best move unfolds too."""
    seed = zlib.crc32(cache.pos_key(board).encode("utf-8"))
    base = seed % 600 - 300
    infos = []
    for i, move in enumerate(list(board.legal_moves)[: budget.multipv], 1):
        probe = board.copy(stack=False)
        probe.push(move)
        reply = next(iter(probe.legal_moves), None)
        infos.append({"multipv": i,
                      "score": chess.engine.PovScore(chess.engine.Cp(base - 37 * i), board.turn),
                      "pv": [move] + ([reply] if reply is not None else []),
                      "depth": 14, "nodes": 1_000 if truncated else (budget.nodes or 0), "time": 0.1})
    return infos


class _SlowGate:
    """An open gate that yields to the loop once: a fake search that finishes on the spot leaves no room to overlap."""

    async def wait(self) -> None:
        await asyncio.sleep(0.005)


class _OverlapGate:
    """Holds each search until a second one is running (at most 1 s), so tests that expect overlap do not depend on a
    short sleep."""

    def __init__(self, pool: "SlowPool") -> None:
        self.pool = pool

    async def wait(self) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 1.0
        while self.pool.peak < 2 and loop.time() < deadline:
            await asyncio.sleep(0.002)


class SlowPool(FakePool):
    def __init__(self, name: str = "chat", *, expect_overlap: bool = False) -> None:
        super().__init__(name)
        self.gate = _OverlapGate(self) if expect_overlap else _SlowGate()


class _Stats:
    def __init__(self, available: int) -> None:
        self.available = available


class BusyPool(SlowPool):
    """A fake pool with a fixed `stats().available` (same name as the real `EnginePool.stats()`)."""

    def __init__(self, available: int) -> None:
        super().__init__("chat", expect_overlap=available > 0)
        self.available = available

    def stats(self) -> _Stats:
        return _Stats(self.available)


class _ChatFails(FakeHandle):
    async def _search(self, board, budget):
        if budget.name == "chat":
            await asyncio.sleep(0.01)          # let the probe enter the engine first
            raise RuntimeError("엔진이 죽었다")
        return await super()._search(board, budget)


class ChatFailsPool(FakePool):
    def submit(self, make_coro, *, timeout=None):
        async def run():
            return await make_coro(_ChatFails(self))

        return asyncio.ensure_future(run())


def without_cached(value):
    """A copy without the `cached` flags. A warm sheet differs only in those."""
    if isinstance(value, dict):
        return {k: without_cached(v) for k, v in value.items() if k != "cached"}
    if isinstance(value, list):
        return [without_cached(v) for v in value]
    return value


def stored_keys() -> list[tuple]:
    cx = db.connect()
    try:
        rows = cx.execute("SELECT pos_key, engine_id, budget_key, root_moves_key FROM evals").fetchall()
    finally:
        cx.close()
    return sorted(tuple(r) for r in rows)


async def build(pool, fen: str, uci: str, **kwargs) -> dict:
    board = chess.Board(fen)
    return await FS.build_factsheet_async(pool, board, board.turn, played_move=chess.Move.from_uci(uci),
                                          budget=CHAT, **kwargs)


class SameSheetTest(unittest.IsolatedAsyncioTestCase):
    """Sequential and overlapped sheets are byte-identical, and so are the engine searches and cache keys."""

    async def asyncSetUp(self) -> None:
        # Engine results and the sheet's `generated_at` are fixed; the rest comes from search results.
        for patcher in (mock.patch.object(engine_fakes, "fake_infos", deterministic_infos),
                        mock.patch.object(FS.time, "time", return_value=1_700_000_000.0)):
            self.enterContext(patcher)

    async def asyncTearDown(self) -> None:
        self.assertEqual(cache.flights_in_progress(), 0)

    async def run_all(self, overlap: bool) -> tuple[list[dict], list, list, int]:
        fresh_settings()                          # empty cache each time: both search from scratch
        pool = SlowPool(expect_overlap=overlap)
        sheets = [await build(pool, fen, uci, overlap_threats=overlap) for fen, uci in CASES]
        return sheets, sorted(pool.calls), stored_keys(), pool.peak

    async def test_concurrent_equals_sequential(self) -> None:
        seq_sheets, seq_calls, seq_keys, seq_peak = await self.run_all(False)
        conc_sheets, conc_calls, conc_keys, conc_peak = await self.run_all(True)
        self.assertEqual(seq_peak, 1)
        self.assertEqual(conc_peak, 2)
        for seq, conc in zip(seq_sheets, conc_sheets):
            self.assertEqual(seq, conc)
            self.assertEqual(repr(seq), repr(conc))   # down to key order
        self.assertEqual(seq_calls, conc_calls)
        self.assertEqual(seq_keys, conc_keys)
        # Not an empty-vs-empty comparison: there are sheets with and without a published threat.
        published = [s["threats"]["before_my_move"] is not None for s in seq_sheets]
        self.assertIn(True, published)
        self.assertIn(False, published)
        self.assertIn(THREAT.key, {budget_key for _pos, budget_key in seq_calls})

    async def test_warm_sheet_makes_no_engine_call(self) -> None:
        fresh_settings()
        pool = FakePool("chat")
        fen, uci = CASES[0]
        cold = await build(pool, fen, uci)
        searched = len(pool.calls)
        warm = await build(pool, fen, uci)
        self.assertEqual(len(pool.calls), searched)
        self.assertTrue(warm["engine"]["cached"])
        self.assertEqual(without_cached(cold), without_cached(warm))


class OverlapPolicyTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()

    async def asyncTearDown(self) -> None:
        self.assertEqual(cache.flights_in_progress(), 0)

    async def test_overlaps_when_an_engine_is_free(self) -> None:
        pool = BusyPool(available=1)
        await build(pool, *CASES[0])
        self.assertEqual(pool.peak, 2)

    async def test_runs_in_order_when_no_engine_is_free(self) -> None:
        pool = BusyPool(available=0)
        board = chess.Board(CASES[0][0])
        after = board.copy()
        after.push_uci(CASES[0][1])
        await build(pool, *CASES[0])
        self.assertEqual(pool.peak, 1)
        # Sequential order: base → after the played move → null-move probe (baseline, after the null move).
        self.assertEqual([budget for _pos, budget in pool.calls], [CHAT.key, CHAT.key, THREAT.key, THREAT.key])
        self.assertEqual(pool.calls[1][0], cache.pos_key(after))

    async def test_overlap_can_be_turned_off(self) -> None:
        pool = SlowPool()
        await build(pool, *CASES[0], overlap_threats=False)
        self.assertEqual(pool.peak, 1)

    async def test_prewarm_keeps_one_engine_per_worker(self) -> None:
        """In prewarm each worker uses only one engine (`PREWARM_WORKERS` = batch engine cap)."""
        gid = import_pgn(SCHOLAR).id
        runner = PW.PrewarmRunner(FakeEngines())
        with mock.patch.object(PW, "build_factsheet_async", wraps=FS.build_factsheet_async) as spy:
            handle = await runner.start(gid)
            await handle.task
        await runner.shutdown()
        self.assertEqual(handle.state, "done")
        self.assertTrue(spy.call_args_list)
        for call in spy.call_args_list:
            self.assertIs(call.kwargs.get("overlap_threats"), False)


class CancelTest(unittest.IsolatedAsyncioTestCase):
    """Cancellation reaches both searches (the fact-sheet route relies on it)."""

    def setUp(self) -> None:
        fresh_settings()

    async def asyncTearDown(self) -> None:
        self.assertEqual(cache.flights_in_progress(), 0)

    async def warm_base(self, pool: FakePool, fen: str) -> None:
        board = chess.Board(fen)
        await cache.analyse_cached(pool, board, CHAT, board.turn)

    async def test_cancel_stops_both_searches(self) -> None:
        pool = FakePool("chat")
        fen, uci = CASES[0]
        await self.warm_base(pool, fen)
        pool.gate.clear()
        task = asyncio.ensure_future(build(pool, fen, uci))
        await until(lambda: pool.running == 2)    # after the played move + null-move probe baseline
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await until(lambda: pool.running == 0)
        self.assertEqual(pool.cancelled, 2)
        self.assertEqual(cache.flights_in_progress(), 0)

    async def test_cancel_leaves_a_search_someone_else_waits_for(self) -> None:
        """If the live stream waits on the same after-move position, that search keeps running; only the probe is
        cancelled."""
        pool = FakePool("chat")
        fen, uci = CASES[0]
        await self.warm_base(pool, fen)
        after = chess.Board(fen)
        after.push_uci(uci)
        pool.gate.clear()
        stream = asyncio.ensure_future(cache.analyse_cached(pool, after, CHAT, chess.WHITE))
        await until(lambda: pool.running == 1)
        task = asyncio.ensure_future(build(pool, fen, uci))
        await until(lambda: pool.running == 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await until(lambda: pool.running == 1)
        self.assertEqual(pool.cancelled, 1)
        self.assertFalse(stream.done())
        pool.gate.set()
        analysis = await stream
        self.assertIsNotNone(analysis.best)

    async def test_failure_cancels_the_other_search_and_keeps_the_error(self) -> None:
        good = FakePool("chat")
        fen, uci = CASES[0]
        await self.warm_base(good, fen)
        pool = ChatFailsPool("chat")
        pool.gate.clear()                         # the probe is held inside the engine
        with self.assertRaisesRegex(RuntimeError, "엔진이 죽었다"):
            await build(pool, fen, uci)
        self.assertEqual(pool.running, 0)
        self.assertEqual(pool.cancelled, 1)
        self.assertEqual(cache.flights_in_progress(), 0)


if __name__ == "__main__":
    unittest.main()

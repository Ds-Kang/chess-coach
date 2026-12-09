"""Engine cache keys' Hash suffix, and sharing of base and chat results (lookup and single flight).

Neither the engine nor `data/tutor.db` is touched.
"""
from __future__ import annotations

import asyncio
import dataclasses
import tempfile
import unittest
from pathlib import Path

from tests.api_harness import fresh_settings  # noqa: F401 - sets the temp DB env vars first
from tests.engine_fakes import ENGINE_ID, FakeEngines, FakePool, drain, memory_db, until, waiters

import chess
import chess.engine

from chess_tutor.analysis import cache, engine_loop
from chess_tutor.analysis.engine_loop import (BUDGETS, KEY_HASH_MB, SHARED_BUDGETS, EngineLoop, EnginePool,
                                              pool_engine_id, shared_budget_keys)
from chess_tutor.api.analysis import _stream_analysis
from chess_tutor.api.deps import budget_for

BASE, CHAT, THREAT = BUDGETS["base"], BUDGETS["chat"], BUDGETS["threat"]
P1 = chess.Board("8/2k5/8/3p4/8/2N5/5K2/8 w - - 0 1")
P2 = chess.Board("8/8/3k4/8/1r6/8/4KP2/8 b - - 0 1")
P3 = chess.Board("2k5/8/8/8/8/8/1Q6/6K1 w - - 0 1")


def stored(board: chess.Board, budget, *, cp_white: int, engine_id: str = ENGINE_ID) -> cache.Analysis:
    """A result made as if measured with `budget` (first legal move, score `cp_white`)."""
    move = next(iter(board.legal_moves))
    info = {"multipv": 1, "score": chess.engine.PovScore(chess.engine.Cp(cp_white), chess.WHITE),
            "pv": [move], "depth": 20, "nodes": budget.nodes or 0, "time": 0.5}
    return cache.build_analysis([info], board, budget, engine_id, chess.WHITE)


def put(cx, board, budget, *, cp_white: int, engine_id: str = ENGINE_ID) -> None:
    assert cache.put(stored(board, budget, cp_white=cp_white, engine_id=engine_id), conn=cx)


def cp_of(analysis: cache.Analysis | None) -> int | None:
    return None if analysis is None else analysis.lines_white[0]["cp_white"]


class HashKeyTest(unittest.TestCase):
    def test_default_hash_keeps_the_old_id(self):
        """Existing rows were measured with 256 MB, so the default must keep their key."""
        self.assertEqual(KEY_HASH_MB, 256)
        self.assertEqual(pool_engine_id("sf-abc", 1, 256), "sf-abc/T1")

    def test_other_hash_sizes_get_a_suffix(self):
        self.assertEqual(pool_engine_id("sf-abc", 1, 64), "sf-abc/T1/H64")
        self.assertEqual(pool_engine_id("sf-abc", 1, 1024), "sf-abc/T1/H1024")
        self.assertEqual(pool_engine_id("sf-abc", 4, 16), "sf-abc/T4/H16")

    def test_pool_engine_id_follows_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "stockfish.exe"
            exe.write_bytes(b"not really an engine")
            fp = engine_loop.engine_fingerprint(exe)
            loop = EngineLoop()                      # not started; the pool constructor spawns no engine.
            default = EnginePool("chat", 1, loop=loop, exe=exe)
            small = EnginePool("chat", 1, loop=loop, exe=exe, hash_mb=64)
        self.assertEqual(default.engine_id, f"{fp}/T1")
        self.assertEqual(small.engine_id, f"{fp}/T1/H64")

    def test_rows_of_another_hash_are_not_read(self):
        cx = memory_db()
        put(cx, P1, CHAT, cp_white=30, engine_id="sf-test/T1")
        self.assertIsNone(cache.get(cache.pos_key(P1), "sf-test/T1/H64", CHAT.key, conn=cx))
        self.assertEqual(cp_of(cache.get(cache.pos_key(P1), "sf-test/T1", CHAT.key, conn=cx)), 30)


class ShareGroupTest(unittest.TestCase):
    def test_base_and_chat_share_both_ways(self):
        self.assertEqual(SHARED_BUDGETS, ("base", "chat"))
        self.assertEqual(shared_budget_keys(BASE.key), (BASE.key, CHAT.key))
        self.assertEqual(shared_budget_keys(CHAT.key), (CHAT.key, BASE.key))
        self.assertEqual(BASE.cache_keys, (BASE.key, CHAT.key))
        self.assertEqual(BASE.flight_key, CHAT.flight_key)

    def test_other_budgets_read_only_their_own_key(self):
        for name in ("threat", "screen", "style_deep"):
            budget = BUDGETS[name]
            self.assertEqual(budget.cache_keys, (budget.key,), name)
            self.assertEqual(budget.flight_key, budget.key, name)
            self.assertNotEqual(budget.flight_key, BASE.flight_key, name)

    def test_multipv_override_does_not_share(self):
        """chat with `multipv=1` has another shape than base (3 lines), so it must not read base."""
        one_line = budget_for("chat", 1)
        self.assertEqual(one_line.cache_keys, (one_line.key,))
        self.assertNotEqual(one_line.flight_key, CHAT.flight_key)

    def test_shapes_must_match(self):
        """Sharing turns itself off when the node budgets differ."""
        changed = {**BUDGETS, "base": dataclasses.replace(BASE, nodes=1_000_000)}
        original = engine_loop.BUDGETS
        try:
            engine_loop.BUDGETS = changed
            groups = engine_loop._share_groups()
        finally:
            engine_loop.BUDGETS = original
        self.assertEqual(groups[CHAT.key], (CHAT.key,))
        self.assertEqual(groups[changed["base"].key], (changed["base"].key,))


class SharedLookupTest(unittest.TestCase):
    def test_get_reads_base_for_chat_and_chat_for_base(self):
        cx = memory_db()
        put(cx, P1, BASE, cp_white=41)
        put(cx, P2, CHAT, cp_white=-17)
        chat_hit = cache.get(cache.pos_key(P1), ENGINE_ID, CHAT.key, conn=cx, budget_name="chat")
        base_hit = cache.get(cache.pos_key(P2), ENGINE_ID, BASE.key, conn=cx, budget_name="base")
        self.assertEqual((cp_of(chat_hit), cp_of(base_hit)), (41, -17))
        # It looks like a result of the requested budget.
        self.assertEqual((chat_hit.budget_key, chat_hit.budget), (CHAT.key, "chat"))
        self.assertEqual((base_hit.budget_key, base_hit.budget), (BASE.key, "base"))
        self.assertTrue(chat_hit.cached and base_hit.cached)

    def test_own_key_wins_when_both_exist(self):
        cx = memory_db()
        put(cx, P1, BASE, cp_white=10)
        put(cx, P1, CHAT, cp_white=20)
        self.assertEqual(cp_of(cache.get(cache.pos_key(P1), ENGINE_ID, BASE.key, conn=cx)), 10)
        self.assertEqual(cp_of(cache.get(cache.pos_key(P1), ENGINE_ID, CHAT.key, conn=cx)), 20)

    def test_no_leak_to_other_budgets(self):
        cx = memory_db()
        put(cx, P1, BASE, cp_white=10)
        put(cx, P1, CHAT, cp_white=20)
        key = cache.pos_key(P1)
        for name in ("threat", "screen", "style_deep"):
            self.assertIsNone(cache.get(key, ENGINE_ID, BUDGETS[name].key, conn=cx), name)
            self.assertEqual(cache.get_many([key], ENGINE_ID, BUDGETS[name].key, conn=cx), {}, name)
        self.assertIsNone(cache.get(key, ENGINE_ID, budget_for("chat", 1).key, conn=cx))
        put(cx, P3, THREAT, cp_white=5)
        self.assertIsNone(cache.get(cache.pos_key(P3), ENGINE_ID, CHAT.key, conn=cx))
        self.assertIsNone(cache.get(cache.pos_key(P3), ENGINE_ID, BASE.key, conn=cx))

    def test_root_moves_and_engine_still_separate(self):
        cx = memory_db()
        put(cx, P1, BASE, cp_white=10)
        key = cache.pos_key(P1)
        self.assertIsNone(cache.get(key, ENGINE_ID, CHAT.key, "c3d5", conn=cx))
        self.assertIsNone(cache.get(key, "sf-other/T1", CHAT.key, conn=cx))

    def test_get_many_both_ways_and_prefers_own_key(self):
        cx = memory_db()
        put(cx, P1, BASE, cp_white=10)
        put(cx, P2, CHAT, cp_white=20)
        put(cx, P3, BASE, cp_white=31)            # both, with different values to tell the rows apart
        put(cx, P3, CHAT, cp_white=32)
        keys = [cache.pos_key(b) for b in (P1, P2, P3)]
        as_chat = cache.get_many(keys, ENGINE_ID, CHAT.key, conn=cx, budget_name="chat")
        as_base = cache.get_many(list(reversed(keys)), ENGINE_ID, BASE.key, conn=cx, budget_name="base")
        self.assertEqual([cp_of(as_chat[k]) for k in keys], [10, 20, 32])
        self.assertEqual([cp_of(as_base[k]) for k in keys], [10, 20, 31])
        self.assertEqual({a.budget_key for a in as_chat.values()}, {CHAT.key})
        self.assertEqual({a.budget_key for a in as_base.values()}, {BASE.key})

    def test_broken_own_row_falls_back_to_the_shared_row_in_get_and_get_many(self):
        cx = memory_db()
        put(cx, P1, BASE, cp_white=10)
        put(cx, P1, CHAT, cp_white=20)
        cx.execute("UPDATE evals SET multipv_json='{broken' WHERE budget_key=?", (CHAT.key,))
        key = cache.pos_key(P1)
        self.assertEqual(cp_of(cache.get(key, ENGINE_ID, CHAT.key, conn=cx)), 10)
        self.assertEqual(cp_of(cache.get_many([key], ENGINE_ID, CHAT.key, conn=cx)[key]), 10)
        self.assertEqual(cp_of(cache.get(key, ENGINE_ID, BASE.key, conn=cx)), 10)

    def test_put_still_writes_its_own_key(self):
        cx = memory_db()
        put(cx, P1, CHAT, cp_white=20)
        rows = cx.execute("SELECT budget_key FROM evals").fetchall()
        self.assertEqual(rows, [(CHAT.key,)])


class SharedFlightTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()

    async def asyncTearDown(self) -> None:
        self.assertEqual(cache.flights_in_progress(), 0)

    async def test_game_pass_result_serves_the_fact_sheet_and_back(self):
        pool = FakePool()
        await cache.analyse_cached(pool, P1, BASE, chess.WHITE)         # base pass
        hit = await cache.analyse_cached(pool, P1, CHAT, chess.BLACK)    # then prewarm / fact sheet
        self.assertTrue(hit.cached)
        self.assertEqual((hit.budget, hit.budget_key, hit.my_color), ("chat", CHAT.key, chess.BLACK))
        await cache.analyse_cached(pool, P2, CHAT, chess.WHITE)
        back = await cache.analyse_cached(pool, P2, BASE, chess.WHITE)
        self.assertTrue(back.cached)
        self.assertEqual(pool.calls, [(cache.pos_key(P1), BASE.key), (cache.pos_key(P2), CHAT.key)])

    async def test_threat_probe_is_not_served_from_base(self):
        pool = FakePool()
        await cache.analyse_cached(pool, P1, BASE, chess.WHITE)
        probe = await cache.analyse_cached(pool, P1, THREAT, chess.WHITE)
        self.assertFalse(probe.cached)
        self.assertEqual(len(pool.calls), 2)

    async def test_chat_joins_a_running_base_search_in_the_same_pool(self):
        """The prewarm (chat, batch pool) joins a running base search of the same pool, even before its lease."""
        pool = FakePool("batch")
        pool.lease_gate.clear()
        game_pass = asyncio.create_task(cache.analyse_cached(pool, P1, BASE, chess.WHITE))
        await until(lambda: waiters(pool, P1, BASE) == 1)
        prewarm = asyncio.create_task(cache.analyse_cached(pool, P1, CHAT, chess.BLACK))
        await until(lambda: waiters(pool, P1, CHAT) == 2)
        pool.lease_gate.set()
        base_result, chat_result = await asyncio.gather(game_pass, prewarm)
        self.assertEqual(pool.calls, [(cache.pos_key(P1), BASE.key)])
        self.assertEqual(base_result.lines_white, chat_result.lines_white)
        self.assertEqual((chat_result.budget, chat_result.budget_key), ("chat", CHAT.key))
        self.assertEqual((base_result.budget, base_result.budget_key), ("base", BASE.key))
        self.assertEqual(chat_result.my_color, chess.BLACK)

    async def test_base_joins_a_running_chat_search(self):
        pool = FakePool("batch")
        pool.gate.clear()
        prewarm = asyncio.create_task(cache.analyse_cached(pool, P2, CHAT, chess.WHITE))
        await until(lambda: pool.running == 1)
        game_pass = asyncio.create_task(cache.analyse_cached(pool, P2, BASE, chess.WHITE))
        await until(lambda: waiters(pool, P2, BASE) == 2)
        pool.gate.set()
        chat_result, base_result = await asyncio.gather(prewarm, game_pass)
        self.assertEqual(len(pool.calls), 1)
        self.assertEqual(base_result.budget_key, BASE.key)
        self.assertEqual(chat_result.lines_white, base_result.lines_white)

    async def test_base_reruns_when_the_joined_chat_search_hit_its_shorter_cap(self):
        """Chat (t10) hit its cap; the joined base (t15) could have used up to 15 s, so it runs its own search."""
        pool = FakePool("batch")
        pool.capped = {CHAT.key}
        pool.gate.clear()
        prewarm = asyncio.create_task(cache.analyse_cached(pool, P2, CHAT, chess.WHITE))
        await until(lambda: pool.running == 1)
        game_pass = asyncio.create_task(cache.analyse_cached(pool, P2, BASE, chess.WHITE))
        await until(lambda: waiters(pool, P2, BASE) == 2)
        pool.gate.set()
        chat_result, base_result = await asyncio.gather(prewarm, game_pass)
        self.assertTrue(chat_result.time_capped)
        self.assertFalse(chat_result.exact)
        self.assertFalse(base_result.time_capped)
        self.assertTrue(base_result.exact)
        self.assertEqual(base_result.budget_key, BASE.key)
        self.assertEqual(pool.calls, [(cache.pos_key(P2), CHAT.key), (cache.pos_key(P2), BASE.key)])
        # The re-measured base result is stored, and the next chat call reads it.
        again = await cache.analyse_cached(pool, P2, CHAT, chess.WHITE)
        self.assertTrue(again.cached and again.exact)
        self.assertEqual(len(pool.calls), 2)

    async def test_chat_keeps_the_exact_base_result_it_joined(self):
        pool = FakePool("batch")
        pool.gate.clear()
        game_pass = asyncio.create_task(cache.analyse_cached(pool, P3, BASE, chess.WHITE))
        await until(lambda: pool.running == 1)
        sheet = asyncio.create_task(cache.analyse_cached(pool, P3, CHAT, chess.WHITE))
        await until(lambda: waiters(pool, P3, CHAT) == 2)
        pool.gate.set()
        base_result, chat_result = await asyncio.gather(game_pass, sheet)
        self.assertTrue(chat_result.exact)
        self.assertFalse(chat_result.time_capped)
        self.assertEqual(chat_result.budget_key, CHAT.key)
        self.assertEqual(len(pool.calls), 1)

    async def test_chat_does_not_rerun_after_a_capped_base_search(self):
        """Chat (t10) joined a base search that hit the longer cap (t15); alone it would have been cut earlier, so no re-run."""
        pool = FakePool("batch")
        pool.capped = {BASE.key}
        pool.gate.clear()
        game_pass = asyncio.create_task(cache.analyse_cached(pool, P1, BASE, chess.WHITE))
        await until(lambda: pool.running == 1)
        sheet = asyncio.create_task(cache.analyse_cached(pool, P1, CHAT, chess.WHITE))
        await until(lambda: waiters(pool, P1, CHAT) == 2)
        pool.gate.set()
        _, chat_result = await asyncio.gather(game_pass, sheet)
        self.assertTrue(chat_result.time_capped)
        self.assertEqual(len(pool.calls), 1)

    async def test_chat_pool_joins_a_started_base_search_of_the_batch_pool(self):
        batch, chat = FakePool("batch"), FakePool("chat")
        batch.gate.clear()
        game_pass = asyncio.create_task(cache.analyse_cached(batch, P1, BASE, chess.WHITE))
        await until(lambda: batch.running == 1)
        sheet = asyncio.create_task(cache.analyse_cached(chat, P1, CHAT, chess.WHITE))
        await until(lambda: waiters(batch, P1, CHAT) == 2)
        batch.gate.set()
        await asyncio.gather(game_pass, sheet)
        self.assertEqual((len(batch.calls), len(chat.calls)), (1, 0))

    async def test_queued_base_search_of_another_pool_is_not_joined(self):
        """A search of another pool is joined only once it has its engine lease, shared budgets too."""
        batch, chat = FakePool("batch"), FakePool("chat")
        batch.lease_gate.clear()
        game_pass = asyncio.create_task(cache.analyse_cached(batch, P1, BASE, chess.WHITE))
        await until(lambda: waiters(batch, P1, BASE) == 1)
        live = await cache.analyse_cached(chat, P1, CHAT, chess.WHITE)
        self.assertFalse(live.cached)
        self.assertEqual((len(batch.calls), len(chat.calls)), (0, 1))
        batch.lease_gate.set()
        await game_pass

    async def test_threat_does_not_join_a_running_base_search(self):
        pool = FakePool()
        pool.gate.clear()
        game_pass = asyncio.create_task(cache.analyse_cached(pool, P1, BASE, chess.WHITE))
        await until(lambda: pool.running == 1)
        probe = asyncio.create_task(cache.analyse_cached(pool, P1, THREAT, chess.WHITE))
        await until(lambda: pool.running == 2)
        pool.gate.set()
        await asyncio.gather(game_pass, probe)
        self.assertEqual(sorted(k for _, k in pool.calls), sorted([BASE.key, THREAT.key]))

    async def test_stream_joins_a_started_base_search_and_reports_chat(self):
        engines = FakeEngines()
        engines.batch.gate.clear()
        game_pass = asyncio.create_task(cache.analyse_cached(engines.batch, P3, BASE, chess.WHITE))
        await until(lambda: engines.batch.running == 1)
        stream = asyncio.create_task(drain(_stream_analysis(engines, P3, CHAT, chess.WHITE)))
        await until(lambda: waiters(engines.batch, P3, CHAT) == 2)
        engines.batch.gate.set()
        events, _ = await asyncio.gather(stream, game_pass)
        self.assertEqual([e[0] for e in events], ["done"])
        self.assertEqual(events[0][1]["budget_key"], CHAT.key)
        self.assertEqual((len(engines.batch.calls), len(engines.chat.calls)), (1, 0))

    async def test_stream_reads_a_stored_base_result(self):
        engines = FakeEngines()
        await cache.analyse_cached(engines.batch, P2, BASE, chess.WHITE)
        events = await drain(_stream_analysis(engines, P2, CHAT, chess.BLACK))
        self.assertEqual([e[0] for e in events], ["done"])
        self.assertTrue(events[0][1]["cached"])
        self.assertEqual(len(engines.chat.calls), 0)

    async def test_prewarmed_graph_reads_game_pass_rows(self):
        """The eval graph (`get_many`, chat key) also reads positions only the base pass measured."""
        pool = FakePool()
        for board in (P1, P2):
            await cache.analyse_cached(pool, board, BASE, chess.WHITE)
        found = await asyncio.to_thread(cache.get_many, [cache.pos_key(P1), cache.pos_key(P2)],
                                        ENGINE_ID, CHAT.key, "", budget_name="chat")
        self.assertEqual(set(found), {cache.pos_key(P1), cache.pos_key(P2)})


if __name__ == "__main__":
    unittest.main()

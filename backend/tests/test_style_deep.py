"""Playstyle deep analysis. Temporary DB, fake engines (a pool returning scripted scores and lines) and synthetic games only.

Covers budgets and planning, classification wiring (judgement, then `tactics_section` for inaccuracies or worse), the job
(at most 2 concurrent searches, no half-written game on cancel, resume with 0 engine calls for cached games, versions),
aggregation, the cache-aware estimate, and the API (shapes, 503/409, shutdown order: cancel before the pools close)."""
from __future__ import annotations

import tests.api_harness  # noqa: F401,I001 - before chess_tutor (temp DB environment)

import asyncio
import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import chess
import chess.engine
from fastapi.testclient import TestClient

from chess_tutor import db
from chess_tutor.analysis import cache
from chess_tutor.analysis.engine_loop import BUDGETS
from chess_tutor.api.app import create_app
from chess_tutor.card import select
from chess_tutor.locales.ko import render as render_ko
from chess_tutor.style import aggregate, deep, deep_aggregate, deep_db, store
from chess_tutor.style.extract import STYLE_FEATURES_VERSION
from tests.api_harness import BASE_URL, fresh_settings, patch_engines
from tests.engine_fakes import ENGINE_ID, FakeHandle, FakePool, until

# Black (me) puts the queen in front of the knight with 2...Qh4??. After 3.Nxh4, 3...Nc6 is already −9 and is not
# judged (`unjudged`).
QUEEN_BLUNDER = "1. e4 e5 2. Nf3 Qh4 3. Nxh4 Nc6"
REFUTATION = ["f3h4", "b8c6", "f1c4", "g8f6", "e1g1", "f8c5", "d2d3", "d7d6"]
BEST_BEFORE = ["b8c6", "f1c4", "f8c5", "c2c3", "g8f6", "d2d4", "e5d4", "c3d4"]
QUIET_MOVES = "1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O 6. Nf3 h6"


def insert_game(gid: str, moves: str, *, my_color: str = "black", end_time: int = 1_700_000_000,
                time_class: str = "bullet", result: str = "loss") -> None:
    pgn = f'[Event "Synthetic"]\n[White "a"]\n[Black "b"]\n[Result "*"]\n[TimeControl "60"]\n\n{moves} *\n'
    with db.write() as conn:
        conn.execute(
            "INSERT INTO games (id, source, source_id, end_time, time_class, time_control, rated, white_name, "
            "white_rating, black_name, black_rating, my_color, result, termination, plies, pgn, analyzable) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (gid, "synthetic", gid, end_time, time_class, "60", 1, "a", 800, "b", 790, my_color, result,
             "resign", len(moves.split()) - moves.count("."), pgn, 1))
    store.index_games([gid])


def boards_of(gid: str) -> list[chess.Board]:
    row = db.query_one("SELECT * FROM games WHERE id=?", (gid,))
    plan = deep.plan_game(row)
    return plan.boards


def script_for_blunder(boards: list[chess.Board]) -> dict[str, tuple[int, list[str]]]:
    """Before 2...Qh4 white is +0.3 (best line = Italian), after it +9 (refutation = Nxh4 …). Still +9 after 3.Nxh4."""
    return {
        cache.pos_key(boards[3]): (30, BEST_BEFORE),
        cache.pos_key(boards[4]): (900, REFUTATION),
        cache.pos_key(boards[5]): (900, ["b8c6", "f1c4"]),
        cache.pos_key(boards[6]): (900, ["f1c4"]),
    }


def scripted_infos(board: chess.Board, budget, script: dict) -> list[dict]:
    cp, pv = script.get(cache.pos_key(board), (0, None))
    if pv is None:
        pv = [next(iter(board.legal_moves)).uci()]
    return [{"multipv": 1, "score": chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
             "pv": [chess.Move.from_uci(u) for u in pv], "depth": 18, "nodes": budget.nodes or 0, "time": 0.1}]


class ScriptedHandle(FakeHandle):
    async def _search(self, board, budget):
        pool = self.pool
        pool.calls.append((cache.pos_key(board), budget.key))
        pool.running += 1
        pool.peak = max(pool.peak, pool.running)
        try:
            await pool.gate.wait()
            if pool.fail is not None:
                raise pool.fail
            return scripted_infos(board, budget, pool.script)
        except asyncio.CancelledError:
            pool.cancelled += 1
            raise
        finally:
            pool.running -= 1


class ScriptedPool(FakePool):
    def __init__(self, script: dict | None = None) -> None:
        super().__init__("batch")
        self.script = script or {}

    def submit(self, make_coro, *, timeout=None):
        async def run():
            await self.lease_gate.wait()
            return await make_coro(ScriptedHandle(self))

        return asyncio.ensure_future(run())


class ScriptedEngines:
    engine_id = ENGINE_ID

    def __init__(self, script: dict | None = None, calls: list[str] | None = None) -> None:
        self.chat = ScriptedPool(script)
        self.chat.name = "chat"
        self.batch = ScriptedPool(script)
        self.calls = calls if calls is not None else []

    def close(self) -> None:
        self.calls.append("engines.close")


def deep_rows(gid: str) -> list[dict]:
    return db.query('SELECT ply, label, "drop", motif_refutation, motif_missed, subtype, phase, clock_state, '
                    "detail_json, version FROM style_deep WHERE game_id=? ORDER BY ply", (gid,))


# Budgets and plans

class BudgetAndPlanTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()

    def test_budget_goes_through_build_limit(self) -> None:
        spec = deep.budget()
        self.assertIs(spec, BUDGETS["style_deep"])
        self.assertEqual(spec.key, "d16/t3/mpv1")
        limit = spec.limit
        self.assertEqual((limit.nodes, limit.time, limit.depth), (None, 3.0, 16))
        self.assertEqual(spec.multipv, 1)
        self.assertEqual(len({b.key for b in BUDGETS.values()}), len(BUDGETS))     # no key shared with another budget

    def test_positions_are_before_and_after_my_moves_without_finished_games(self) -> None:
        # Scholar's mate against black (me): my moves are plies 2, 4, 6. The final position (mate) is not searched.
        insert_game("scholar", "1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7#")
        plan = deep.plan_game(db.query_one("SELECT * FROM games WHERE id='scholar'"))
        self.assertEqual(plan.owner_moves, [1, 3, 5])
        self.assertEqual(plan.positions, [1, 2, 3, 4, 5, 6])
        insert_game("white", "1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7#", my_color="white", result="win")
        plan = deep.plan_game(db.query_one("SELECT * FROM games WHERE id='white'"))
        self.assertEqual(plan.owner_moves, [0, 2, 4, 6])
        self.assertEqual(plan.positions, [0, 1, 2, 3, 4, 5, 6])           # 7 (the mated position) is left out

    def test_clock_state_is_the_clock_before_the_move(self) -> None:
        board = chess.Board()
        boards = [board.copy()]
        for uci in ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4"):
            board.push_uci(uci)
            boards.append(board.copy())
        plies = [SimpleNamespace(clock_s=c) for c in (58.0, 59.0, 7.0, 50.0, 5.0)]
        # White (me), base 60 s → threshold 6 s. The first move uses the base time, later moves the clock after my
        # previous move (58, 7).
        self.assertEqual(deep.clock_states(plies, boards, chess.WHITE, 60), {0: "ok", 2: "ok", 4: "ok"})
        plies = [SimpleNamespace(clock_s=c) for c in (58.0, 59.0, 5.5, 50.0, 3.0)]
        self.assertEqual(deep.clock_states(plies, boards, chess.WHITE, 60), {0: "ok", 2: "ok", 4: "low"})
        self.assertEqual(deep.clock_states(plies, boards, chess.BLACK, 60), {1: "ok", 3: "ok"})
        no_clock = [SimpleNamespace(clock_s=None)] * 5
        self.assertEqual(deep.clock_states(no_clock, boards, chess.WHITE, 60), {0: None, 2: None, 4: None})
        self.assertEqual(deep.clock_states(plies, boards, chess.WHITE, None), {0: None, 2: None, 4: None})


# Classification wiring

def analyses_for(plan: deep.GamePlan, script: dict) -> dict[int, cache.Analysis]:
    spec = deep.budget()
    return {i: cache.build_analysis(scripted_infos(plan.boards[i], spec, script), plan.boards[i], spec, ENGINE_ID,
                                    chess.WHITE) for i in plan.positions}


class ClassifyTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        insert_game("qb", QUEEN_BLUNDER)
        self.plan = deep.plan_game(db.query_one("SELECT * FROM games WHERE id='qb'"))
        self.script = script_for_blunder(self.plan.boards)

    def test_blunder_gets_the_same_tactic_as_the_fact_sheet(self) -> None:
        rows = {r["ply"]: r for r in deep.classify_game(self.plan, analyses_for(self.plan, self.script))}
        self.assertEqual(sorted(rows), [2, 4, 6])
        self.assertEqual(rows[2]["label"], "ok")
        self.assertIsNone(rows[2]["motif_refutation"])                   # good moves get no motif check
        blunder = rows[4]
        self.assertEqual(blunder["label"], "blunder")
        self.assertAlmostEqual(blunder["drop"], 8.7)
        self.assertEqual(blunder["motif_refutation"], "hanging")
        self.assertEqual(blunder["subtype"], "moved_into_attack")
        self.assertEqual(blunder["detail"]["ref"]["move_san"], "Nxh4")
        self.assertEqual(blunder["detail"]["san"], "Qh4")
        # The best line (Italian exchange) keeps material level — the abstention is recorded as is.
        self.assertEqual(blunder["motif_missed"], "no_material")
        self.assertEqual(blunder["detail"]["missed"]["why"], "no_material")
        self.assertEqual(blunder["phase"], "opening")
        self.assertEqual(rows[6]["label"], "unjudged")                   # already −9: not judged
        self.assertIsNone(rows[6]["motif_refutation"])

    def test_wiring_matches_tactics_section_directly(self) -> None:
        """Same input, same result as the fact sheet's `tactics_section` (the rules are not duplicated)."""
        from chess_tutor.analysis.factsheet import tactics_section
        from chess_tutor.jobs.runner import judge_played
        analyses = analyses_for(self.plan, self.script)
        b, a = self.plan.boards[3], self.plan.boards[4]
        verdict = judge_played(board_before=b, move=self.plan.moves[3], board_after=a, before=analyses[3],
                               after=analyses[4], standard_start=True)
        direct = tactics_section(b, chess.BLACK, analyses[3].for_color(chess.BLACK), self.plan.moves[3],
                                 analyses[4].for_color(chess.BLACK), verdict, [])
        row = deep.classify_move(self.plan, 3, analyses[3], analyses[4])
        self.assertEqual(row["motif_refutation"], deep.code_of(direct["refutation"]))
        self.assertEqual(row["motif_missed"], deep.code_of(direct["missed"]))

    def test_not_the_difference_is_stored_as_the_abstention(self) -> None:
        # If the best line loses the same queen too (script: best = …Qh4 Nxh4, the played move differs), the material in
        # the refutation is not this move's fault.
        code = deep.code_of({"motif": "none", "why": "not_the_difference", "gain": 9, "line_plies": 8})
        self.assertEqual(code, "not_the_difference")
        self.assertEqual(deep.code_of({"motif": "fork", "gain": 3}), "fork")
        self.assertIsNone(deep.code_of(None))

    def test_a_classifier_error_keeps_the_label_and_stays_silent(self) -> None:
        analyses = analyses_for(self.plan, self.script)
        with mock.patch.object(deep, "tactics_section", side_effect=IndexError("boom")):
            row = deep.classify_move(self.plan, 3, analyses[3], analyses[4])
        self.assertEqual(row["label"], "blunder")
        self.assertIsNone(row["motif_refutation"])
        self.assertIsNone(row["motif_missed"])
        self.assertEqual(row["detail"]["tactics_error"], "IndexError")

    def test_short_no_material_line_is_its_own_bucket(self) -> None:
        self.assertEqual(deep.line_code({"motif": "none", "why": "no_material", "gain": 0, "line_plies": 2}),
                         "short_line")
        self.assertEqual(deep.line_code({"motif": "none", "why": "no_material", "gain": 0, "line_plies": 8}),
                         "no_material")
        self.assertEqual(deep.line_code({"motif": "none", "why": "material_unexplained", "gain": 3,
                                         "line_plies": 3}), "material_unexplained")
        self.assertEqual(deep.line_code({"motif": "hanging", "gain": 3, "line_plies": 2}), "hanging")

    def test_failed_search_leaves_the_move_unlabelled(self) -> None:
        analyses = analyses_for(self.plan, self.script)
        analyses[4] = None
        rows = {r["ply"]: r for r in deep.classify_game(self.plan, analyses)}
        self.assertIsNone(rows[4]["label"])
        self.assertIsNone(rows[4]["motif_refutation"])


# Job: cap, cancel, resume, version

def seed_games() -> dict[str, tuple[int, list[str]]]:
    """A fresh DB with three queen-blunder games and a quiet draw; returns the engine script for the blunder."""
    fresh_settings()
    for i in range(3):
        insert_game(f"q{i}", QUEEN_BLUNDER, end_time=1_700_000_000 + i)
    insert_game("quiet", QUIET_MOVES, my_color="white", end_time=1_600_000_000, result="draw")
    return script_for_blunder(boards_of("q0"))


class RunnerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.script = seed_games()

    def test_candidates_are_the_report_scope_newest_first(self) -> None:
        insert_game("blitz", QUEEN_BLUNDER, time_class="blitz", end_time=1_800_000_000)
        insert_game("unrated", QUEEN_BLUNDER, end_time=1_800_000_001)
        insert_game("broken", QUEEN_BLUNDER, end_time=1_800_000_002)
        insert_game("same-time", QUEEN_BLUNDER, end_time=1_700_000_002)
        insert_game("old-version", QUEEN_BLUNDER, end_time=1_800_000_003)
        with db.write() as conn:
            conn.execute("UPDATE games SET rated = 0 WHERE id = 'unrated'")
            conn.execute("UPDATE style_features SET version = version - 1 WHERE game_id = 'old-version'")
        store.write_features([("broken", {"version": STYLE_FEATURES_VERSION, "my_color": "black", "error": "X"})])
        nonstandard = json.loads(db.query_one("SELECT features_json FROM style_features WHERE game_id='q0'")[
            "features_json"])
        insert_game("from-fen", QUEEN_BLUNDER, end_time=1_800_000_004)
        store.write_features([("from-fen", {**nonstandard, "standard": False})])
        picked = [g["game_id"] for g in deep.candidates("bullet")]
        expected = [g["game_id"] for g in aggregate.class_games(store.load_records("bullet"), "bullet")][::-1]
        self.assertEqual(picked, expected)
        self.assertEqual(picked, ["same-time", "q2", "q1", "q0", "quiet"])      # same time: reverse id order

    def test_runs_with_at_most_two_searches_and_writes_per_game(self) -> None:
        async def main():
            engines = ScriptedEngines(self.script)
            pool = engines.batch
            pool.gate.clear()
            runner = deep.DeepRunner(engines)
            job = await runner.start("bullet", 50)
            await until(lambda: pool.running == 2, timeout=5.0)
            await asyncio.sleep(0.05)
            self.assertEqual(pool.peak, 2)
            self.assertEqual(job.state, "running")
            self.assertEqual(engines.chat.calls, [])                   # the chat pool is not touched
            pool.gate.set()
            await job.task
            return job, pool

        job, pool = asyncio.run(main())
        self.assertEqual(job.state, "done")
        self.assertEqual((job.games_total, job.games_done, job.games_skipped), (4, 4, 0))
        self.assertLessEqual(pool.peak, 2)
        self.assertTrue(all(key == deep.budget().key for _pos, key in pool.calls))
        # The same position (three games with the same moves) is searched once — the cache shares it.
        self.assertEqual(len(pool.calls), len(set(pool.calls)))
        self.assertEqual(job.positions_done, job.positions_total)
        self.assertEqual(job.positions_total, len({p for p, _k in pool.calls}))
        rows = deep_rows("q1")
        self.assertEqual([r["ply"] for r in rows], [2, 4, 6])
        self.assertEqual(rows[1]["motif_refutation"], "hanging")
        self.assertTrue(all(r["version"] == deep.STYLE_DEEP_VERSION for r in rows))
        marker = db.query_one("SELECT * FROM style_deep_games WHERE game_id='q1'")
        self.assertEqual((marker["moves"], marker["failed"], marker["version"]), (3, 0, deep.STYLE_DEEP_VERSION))

    def test_resume_costs_no_engine_and_skips_finished_games(self) -> None:
        async def run_once(engines):
            runner = deep.DeepRunner(engines)
            job = await runner.start("bullet", 50)
            await job.task
            return job

        first = ScriptedEngines(self.script)
        asyncio.run(run_once(first))
        second = ScriptedEngines(self.script)
        job = asyncio.run(run_once(second))
        self.assertEqual(second.batch.calls, [])
        self.assertEqual((job.games_skipped, job.positions_total), (4, 0))

        # Clearing only the game markers (rows and cache kept) means a rerun uses the engine 0 times (cache hits).
        with db.write() as conn:
            conn.execute("DELETE FROM style_deep_games WHERE game_id='q0'")
        third = ScriptedEngines(self.script)
        job = asyncio.run(run_once(third))
        self.assertEqual(third.batch.calls, [])
        self.assertEqual((job.games_skipped, job.games_done), (3, 4))

    def test_cancel_stops_the_engine_and_keeps_only_finished_games(self) -> None:
        async def main():
            engines = ScriptedEngines(self.script)
            pool = engines.batch
            runner = deep.DeepRunner(engines)
            job = await runner.start("bullet", 50)
            await until(lambda: job.games_done >= 1, timeout=5.0)
            pool.gate.clear()
            await until(lambda: pool.running > 0, timeout=5.0)
            await runner.cancel()
            return job, pool

        job, pool = asyncio.run(main())
        self.assertEqual(job.state, "cancelled")
        self.assertGreaterEqual(pool.cancelled, 1)                     # the cancel reached the search
        written = {r["game_id"] for r in db.query("SELECT game_id FROM style_deep_games")}
        rows = {r["game_id"] for r in db.query("SELECT DISTINCT game_id FROM style_deep")}
        self.assertEqual(rows, written)                                # no rows for a half-analysed game
        self.assertEqual(len(written), job.games_done)
        self.assertLess(job.games_done, 4)

        # Running again analyses only the remaining games (cached positions use the engine 0 times).
        cached = {r["pos_key"] for r in db.query("SELECT pos_key FROM evals WHERE budget_key=?", (deep.budget().key,))}
        self.assertTrue(cached)
        engines = ScriptedEngines(self.script)

        async def resume():
            job = await deep.DeepRunner(engines).start("bullet", 50)
            await job.task
            return job

        again = asyncio.run(resume())
        self.assertEqual(again.state, "done")
        self.assertEqual(again.games_skipped, len(written))
        self.assertFalse(cached & {p for p, _k in engines.batch.calls})

    def test_one_failing_game_does_not_stop_the_job(self) -> None:
        real = deep.classify_game

        def flaky(plan, analyses):
            if plan.game_id == "q1":
                raise ValueError("broken game")
            return real(plan, analyses)

        async def main():
            job = await deep.DeepRunner(ScriptedEngines(self.script)).start("bullet", 50)
            await job.task
            return job

        with mock.patch.object(deep, "classify_game", flaky):
            job = asyncio.run(main())
        self.assertEqual((job.state, job.games_failed, job.games_done), ("done", 1, 3))
        self.assertNotIn("q1", {r["game_id"] for r in db.query("SELECT game_id FROM style_deep_games")})
        self.assertNotIn("q1", deep.done_ids(["q1"], deep.budget().key))      # the next run analyses it again

    def test_a_changed_owner_colour_is_redone(self) -> None:
        async def run_once():
            job = await deep.DeepRunner(ScriptedEngines(self.script)).start("bullet", 50)
            await job.task
            return job

        asyncio.run(run_once())
        self.assertIn("q0", deep.done_ids(["q0"], deep.budget().key))
        with db.write() as conn:
            conn.execute("UPDATE style_deep_games SET my_color = 'white' WHERE game_id = 'q0'")
        self.assertNotIn("q0", deep.done_ids(["q0"], deep.budget().key))
        self.assertNotIn("q0", {g["game_id"] for g in deep.load_games("bullet", deep.budget().key)})

    def test_elapsed_stops_when_the_job_ends(self) -> None:
        async def main():
            job = await deep.DeepRunner(ScriptedEngines(self.script)).start("bullet", 50)
            await job.task
            first = job.row()["elapsed_s"]
            await asyncio.sleep(0.15)
            return first, job.row()["elapsed_s"]

        first, later = asyncio.run(main())
        self.assertEqual(first, later)

    def test_double_cancel_waits_for_the_game_write(self) -> None:
        started, release, finished = threading.Event(), threading.Event(), threading.Event()
        real = deep.write_game

        def slow_write(*args, **kwargs):
            started.set()
            release.wait(5)
            real(*args, **kwargs)
            finished.set()

        async def main():
            job = await deep.DeepRunner(ScriptedEngines(self.script)).start("bullet", 50)
            await until(started.is_set, timeout=5.0)
            job.task.cancel()
            await asyncio.sleep(0.02)
            job.task.cancel()                                  # a second cancel cannot cut the write either
            await asyncio.sleep(0.05)
            self.assertFalse(job.task.done())
            release.set()
            await asyncio.gather(job.task, return_exceptions=True)
            return job

        with mock.patch.object(deep, "write_game", slow_write):
            job = asyncio.run(main())
        self.assertTrue(finished.is_set())
        self.assertEqual(job.state, "cancelled")
        self.assertEqual(len(db.query("SELECT game_id FROM style_deep_games")), 1)

    def test_cancelling_the_cancel_caller_propagates(self) -> None:
        started, release = threading.Event(), threading.Event()
        real = deep.write_game

        def slow_write(*args, **kwargs):
            started.set()
            release.wait(5)
            real(*args, **kwargs)

        async def main():
            runner = deep.DeepRunner(ScriptedEngines(self.script))
            job = await runner.start("bullet", 50)
            await until(started.is_set, timeout=5.0)
            caller = asyncio.create_task(runner.cancel())
            await asyncio.sleep(0.05)
            caller.cancel()
            try:
                with self.assertRaises(asyncio.CancelledError):
                    await caller
                self.assertFalse(job.task.done())              # the game write is still running
            finally:
                release.set()
            await asyncio.gather(job.task, return_exceptions=True)
            return job

        with mock.patch.object(deep, "write_game", slow_write):
            job = asyncio.run(main())
        self.assertEqual(job.state, "cancelled")

    def test_old_version_rows_are_redone_and_hidden_from_the_report(self) -> None:
        async def run_once():
            job = await deep.DeepRunner(ScriptedEngines(self.script)).start("bullet", 50)
            await job.task

        asyncio.run(run_once())
        with db.write() as conn:
            conn.execute("UPDATE style_deep_games SET version = version - 1 WHERE game_id = 'q0'")
        self.assertEqual(len(deep.load_games("bullet", deep.budget().key)), 3)
        self.assertNotIn("q0", deep.done_ids(["q0", "q1"], deep.budget().key))
        asyncio.run(run_once())
        self.assertEqual(len(deep.load_games("bullet", deep.budget().key)), 4)

    def test_estimate_counts_only_games_left(self) -> None:
        est = deep.estimate("bullet", deep.budget().key)
        self.assertEqual(est["eligible"], 4)
        first = est["choices"][0]
        self.assertEqual((first["requested"], first["games"], first["todo"]), (50, 4, 4))
        self.assertEqual(first["seconds"], round(first["searches"] * deep.SECONDS_PER_POSITION / deep.DEEP_WORKERS
                                                 + 4 * deep.RECLASSIFY_SECONDS_PER_GAME))

        async def run_once():
            job = await deep.DeepRunner(ScriptedEngines(self.script)).start("bullet", 50)
            await job.task

        asyncio.run(run_once())
        self.assertEqual(deep.estimate("bullet", deep.budget().key)["choices"][0]["todo"], 0)

    def test_busy_with_another_class_and_closed_after_shutdown(self) -> None:
        async def main():
            engines = ScriptedEngines(self.script)
            engines.batch.gate.clear()
            runner = deep.DeepRunner(engines)
            job = await runner.start("bullet", 50)
            self.assertIs(await runner.start("bullet", 100), job)      # the same time class returns the running job
            with self.assertRaises(deep.DeepBusy):
                await runner.start("blitz", 50)
            await until(lambda: engines.batch.running > 0, timeout=5.0)
            await runner.shutdown()
            self.assertEqual(job.state, "cancelled")
            with self.assertRaises(deep.DeepClosed):
                await runner.start("bullet", 50)

        asyncio.run(main())


# Pre-start estimate: counts only positions not in the cache

class CacheAwareEstimateTest(unittest.TestCase):
    """A rerun after a version bump needs 0 engine searches. Clearing the cache adds those back to the count."""

    def setUp(self) -> None:
        self.script = seed_games()
        self.key = deep.budget().key
        ids = ["q2", "q1", "q0", "quiet"]
        rows = deep.fetch_rows(ids)
        plans = [deep.plan_game(rows[gid]) for gid in ids]
        self.distinct = list(dict.fromkeys(k for p in plans for k in p.keys()))
        self.plies = sum(len(p.moves) for p in plans)

    def run_deep(self) -> None:
        async def main():
            job = await deep.DeepRunner(ScriptedEngines(self.script)).start("bullet", 50)
            await job.task

        asyncio.run(main())

    def bump_version(self) -> None:
        """Same as a version bump: the markers of analysed games become the old version (rows and cache kept)."""
        with db.write() as conn:
            conn.execute("UPDATE style_deep_games SET version = version - 1")

    def first(self, *, engine_id: str | None = ENGINE_ID) -> dict:
        return deep.estimate("bullet", self.key, engine_id=engine_id)["choices"][0]

    def test_never_run_games_count_plies_without_replaying(self) -> None:
        with mock.patch.object(deep, "plan_game", side_effect=AssertionError("되짚으면 안 된다")):
            first = self.first()
        self.assertEqual((first["todo"], first["positions"], first["searches"]), (4, self.plies, self.plies))
        self.assertEqual(db.query("SELECT COUNT(*) AS n FROM style_deep_keys")[0]["n"], 0)

    def test_the_job_leaves_keys_for_every_planned_game(self) -> None:
        self.run_deep()
        keys = deep.load_keys(["q0", "quiet"])
        self.assertEqual(set(keys), {"q0", "quiet"})
        rows = deep.fetch_rows(["quiet"])
        self.assertEqual(keys["quiet"], deep.plan_game(rows["quiet"]).keys())

    def test_fully_cached_after_a_version_bump(self) -> None:
        self.run_deep()
        self.bump_version()
        with mock.patch.object(deep, "plan_game", side_effect=AssertionError("키는 남아 있다")):
            first = self.first()
        self.assertEqual((first["todo"], first["positions"], first["searches"]), (4, len(self.distinct), 0))
        self.assertEqual(first["seconds"], round(4 * deep.RECLASSIFY_SECONDS_PER_GAME))

    def test_partly_cached(self) -> None:
        self.run_deep()
        self.bump_version()
        gone = self.distinct[:10]
        with db.write() as conn:
            conn.executemany("DELETE FROM evals WHERE pos_key = ?", [(k,) for k in gone])
        first = self.first()
        self.assertEqual((first["positions"], first["searches"], first["kind"]), (len(self.distinct), 10, "search"))
        self.assertEqual(first["seconds"], round(10 * deep.SECONDS_PER_POSITION / deep.DEEP_WORKERS
                                                 + 4 * deep.RECLASSIFY_SECONDS_PER_GAME))

    def test_empty_cache(self) -> None:
        self.run_deep()
        self.bump_version()
        with db.write() as conn:
            conn.execute("DELETE FROM evals")
        first = self.first()
        self.assertEqual((first["positions"], first["searches"]), (len(self.distinct), len(self.distinct)))

    def test_other_engine_or_no_engine_counts_every_position(self) -> None:
        self.run_deep()
        self.bump_version()
        self.assertEqual(self.first(engine_id="sf-other/T1")["searches"], len(self.distinct))
        self.assertEqual(self.first(engine_id=None)["searches"], len(self.distinct))

    def drop_keys(self) -> None:
        """Like a game analysed before keys were stored: marked as analysed but without keys."""
        with db.write() as conn:
            conn.execute("DELETE FROM style_deep_keys")

    def test_stale_games_are_handed_out_not_replayed(self) -> None:
        """The estimate (GET) does not replay games. It returns the games to fill, counts them by plies, and the choice is
        `pending`."""
        self.run_deep()
        self.bump_version()
        self.drop_keys()
        to_fill: list[str] = []
        with mock.patch.object(deep, "plan_game", side_effect=AssertionError("GET 안에서 되짚으면 안 된다")):
            est = deep.estimate("bullet", self.key, engine_id=ENGINE_ID, to_fill=to_fill)
        first = est["choices"][0]
        self.assertEqual(sorted(to_fill), ["q0", "q1", "q2", "quiet"])
        self.assertEqual(est["pending"], 4)
        self.assertEqual((first["pending"], first["kind"], first["searches"]), (True, "pending", self.plies))
        # A game whose fill failed is not handed out again; it is counted by plies but is not `pending`.
        est = deep.estimate("bullet", self.key, engine_id=ENGINE_ID, skip_fill={"q0", "q1", "q2", "quiet"})
        self.assertEqual((est["pending"], est["choices"][0]["pending"]), (0, False))
        # Without an engine the cache is not consulted, so there is nothing to fill.
        to_fill.clear()
        self.assertEqual(deep.estimate("bullet", self.key, to_fill=to_fill)["pending"], 0)
        self.assertEqual(to_fill, [])

    def test_background_fill_makes_the_estimate_exact(self) -> None:
        self.run_deep()
        self.bump_version()
        self.drop_keys()

        async def main():
            filler = deep.KeyFiller(pause_s=0.0)
            to_fill: list[str] = []
            await asyncio.to_thread(deep.estimate, "bullet", self.key, engine_id=ENGINE_ID, to_fill=to_fill)
            self.assertTrue(filler.request(to_fill))
            self.assertFalse(filler.request(to_fill))              # already running: no new start
            await filler.wait()
            return filler

        filler = asyncio.run(main())
        self.assertEqual((filler.filled, filler.pending, filler.failed, filler.runs), (4, 0, set(), 1))
        est = deep.estimate("bullet", self.key, engine_id=ENGINE_ID)
        self.assertEqual((est["pending"], est["choices"][0]["searches"], est["choices"][0]["kind"]),
                         (0, 0, "reclassify"))

    def test_background_fill_yields_between_games(self) -> None:
        """After each replayed game the event loop runs and the filler sleeps `pause_s` before the next (the thread does
        not hog the GIL)."""
        self.run_deep()
        self.drop_keys()
        log: list[str] = []
        starts: list[float] = []
        real = deep.plan_keys

        def plan(row):
            log.append("plan")
            starts.append(time.perf_counter())
            return real(row)

        async def main():
            filler = deep.KeyFiller(chunk=2, pause_s=0.05)
            stop = asyncio.Event()

            async def ticker():
                while not stop.is_set():
                    log.append("tick")
                    await asyncio.sleep(0)

            tick = asyncio.create_task(ticker())
            filler.request(["q0", "q1", "q2", "quiet"])
            await filler.wait()
            stop.set()
            await tick

        with mock.patch.object(deep, "plan_keys", plan):
            asyncio.run(main())
        plans = [i for i, item in enumerate(log) if item == "plan"]
        self.assertEqual(len(plans), 4)
        self.assertTrue(all("tick" in log[a + 1:b] for a, b in zip(plans, plans[1:])))
        # Windows timers tick at 15.6 ms, so the 0.05 s pause can end up to a tick early (0.027 s seen). Without the
        # pause the gap is one game (about 9 ms).
        self.assertGreaterEqual(min(b - a for a, b in zip(starts, starts[1:])), 0.02)

    def test_shutdown_waits_for_the_game_in_flight_and_writes_it(self) -> None:
        self.run_deep()
        self.drop_keys()
        started, release = threading.Event(), threading.Event()
        real = deep.plan_keys

        def slow(row):
            if row["id"] == "q1":
                started.set()
                release.wait(5.0)
            return real(row)

        async def main():
            runner = deep.DeepRunner(ScriptedEngines(self.script))
            runner.keys.request(["q2", "q1", "q0"])
            await asyncio.to_thread(started.wait, 5.0)
            asyncio.get_running_loop().call_later(0.05, release.set)
            await runner.shutdown()
            self.assertFalse(runner.keys.running)
            self.assertFalse(runner.keys.request(["quiet"]))       # not started after shutdown
            return runner

        with mock.patch.object(deep, "plan_keys", slow):
            runner = asyncio.run(main())
        self.assertEqual(set(deep.load_keys(["q0", "q1", "q2"])), {"q2", "q1"})   # stopped before q0 started
        self.assertEqual(runner.keys.filled, 2)

    def test_a_failing_game_is_given_up_for_this_process(self) -> None:
        self.run_deep()
        self.drop_keys()
        real = deep.plan_keys

        def flaky(row):
            if row["id"] == "q1":
                raise ValueError("broken game")
            return real(row)

        async def main():
            filler = deep.KeyFiller(pause_s=0.0)
            filler.request(["q0", "q1"])
            await filler.wait()
            filler.request(["q1"])
            return filler

        with mock.patch.object(deep, "plan_keys", flaky):
            filler = asyncio.run(main())
        self.assertEqual((filler.failed, filler.filled, filler.runs), ({"q1"}, 1, 1))

    def test_keys_of_another_plan_version_are_stale(self) -> None:
        """When the `plan_game` rules change (`PLAN_VERSION`), stored keys are not used but rebuilt."""
        self.run_deep()
        self.bump_version()
        self.assertEqual(len(deep.load_keys(["q0", "quiet"])), 2)
        with mock.patch.object(deep_db, "PLAN_VERSION", deep_db.PLAN_VERSION + 1):
            self.assertEqual(deep.load_keys(["q0", "quiet"]), {})
            to_fill: list[str] = []
            first = deep.estimate("bullet", self.key, engine_id=ENGINE_ID, to_fill=to_fill)["choices"][0]
            self.assertEqual((first["kind"], len(to_fill)), ("pending", 4))
            deep.store_key_rows([deep.plan_keys(r) for r in deep.fetch_rows(to_fill).values()])
            self.assertEqual(len(deep.load_keys(["q0", "quiet"])), 2)
        # Rows with a NULL plan_version are stale too.
        with db.write() as conn:
            conn.execute("UPDATE style_deep_keys SET plan_version = NULL")
        self.assertEqual(deep.load_keys(["q0"]), {})

    def test_choice_kind_thresholds(self) -> None:
        few = deep.FEW_SEARCHES
        kind = deep.choice_kind
        self.assertEqual(kind(0, 0, 0.0, 0.0), "done")
        self.assertEqual(kind(4, 10, 9.0, 1.0, pending=True), "pending")
        self.assertEqual(kind(4, 0, 0.0, 0.4), "reclassify")
        self.assertEqual(kind(200, few, few * 0.09, 21.0), "few_searches")
        self.assertEqual(kind(200, few + 1, (few + 1) * 0.09, 21.0), "few_searches")   # search time < reclassify time
        self.assertEqual(kind(10, few + 1, (few + 1) * 0.09, 0.4), "search")
        self.assertEqual(kind(200, 300, 27.0, 21.0), "search")

    def test_estimate_marks_a_nearly_cached_choice(self) -> None:
        self.run_deep()
        self.bump_version()
        with db.write() as conn:
            conn.executemany("DELETE FROM evals WHERE pos_key = ?", [(k,) for k in self.distinct[:3]])
        first = self.first()
        self.assertEqual((first["searches"], first["kind"]), (3, "few_searches"))
        # The few searches left are usually positions that hit the cap, so they count at the cap time (3 s); counting
        # less gave 0.86x the actual.
        self.assertEqual(first["seconds"], round(3 * deep.budget().time_s + 4 * deep.RECLASSIFY_SECONDS_PER_GAME))

    def test_refill_after_the_status_call_does_not_replay_finished_games(self) -> None:
        """If filling finishes while a status query computes its estimate, games that query passes again are not
        replayed."""
        self.run_deep()
        self.drop_keys()

        async def main():
            filler = deep.KeyFiller(pause_s=0.0)
            filler.request(["q0", "q1"])
            await filler.wait()
            filler.request(["q0", "q1"])                         # the late request from the same query
            await filler.wait()
            return filler

        with mock.patch.object(deep, "plan_keys", wraps=deep.plan_keys) as plan:
            filler = asyncio.run(main())
        self.assertEqual((plan.call_count, filler.replayed, filler.filled, filler.runs), (2, 2, 2, 2))

    def test_write_failures_give_up_after_the_cap(self) -> None:
        """If keys keep failing to store (`store_key_rows` returns 0), the game is given up after `KEY_FILL_MAX_TRIES`
        tries and `pending` ends."""
        self.run_deep()
        self.bump_version()
        self.drop_keys()

        async def main():
            filler = deep.KeyFiller(pause_s=0.0)
            for _ in range(deep.KEY_FILL_MAX_TRIES):
                to_fill: list[str] = []
                est = deep.estimate("bullet", self.key, engine_id=ENGINE_ID, to_fill=to_fill, skip_fill=filler.failed)
                self.assertEqual(est["pending"], 4)
                filler.request(to_fill)
                await filler.wait()
            return filler

        with mock.patch.object(deep, "store_key_rows", return_value=0):
            filler = asyncio.run(main())
        self.assertEqual(filler.failed, {"q0", "q1", "q2", "quiet"})
        est = deep.estimate("bullet", self.key, engine_id=ENGINE_ID, skip_fill=filler.failed)
        self.assertEqual((est["pending"], est["choices"][0]["kind"]), (0, "search"))   # counted by plies

    def test_read_failures_give_up_after_the_cap(self) -> None:
        self.run_deep()
        self.drop_keys()

        async def main():
            filler = deep.KeyFiller(pause_s=0.0)
            for _ in range(deep.KEY_FILL_MAX_TRIES):
                self.assertNotIn("q0", filler.failed)
                filler.request(["q0"])
                await filler.wait()
            return filler

        with mock.patch.object(deep, "fetch_rows", side_effect=RuntimeError("database is locked")):
            filler = asyncio.run(main())
        self.assertEqual(filler.failed, {"q0"})

    def test_the_latest_request_is_filled_first(self) -> None:
        """Games of the time class being viewed (the last status query) go to the front of the queue (blitz once waited
        11 s behind bullet)."""
        self.run_deep()
        self.drop_keys()
        order: list[str] = []
        started, release = threading.Event(), threading.Event()
        real = deep.plan_keys

        def gated(row):
            order.append(row["id"])
            if row["id"] == "q2":
                started.set()
                release.wait(5.0)
            return real(row)

        async def main():
            filler = deep.KeyFiller(chunk=1, pause_s=0.0)
            filler.request(["q2", "q1", "q0"])                   # viewing bullet
            await asyncio.to_thread(started.wait, 5.0)
            filler.request(["quiet", "q0"])                      # switched to blitz (shared games move up front)
            release.set()
            await filler.wait()

        with mock.patch.object(deep, "plan_keys", gated):
            asyncio.run(main())
        self.assertEqual(order, ["q2", "quiet", "q0", "q1"])

    def test_keys_of_another_owner_colour_are_not_used(self) -> None:
        self.run_deep()
        with db.write() as conn:
            conn.execute("DELETE FROM style_deep_games")
            conn.execute("UPDATE style_deep_keys SET my_color = 'white' WHERE game_id = 'q0'")
        self.assertNotIn("q0", deep.load_keys(["q0", "q1"]))
        first = self.first()
        # q0 has no keys and no analysed marker, so it counts by plies (6). Every other game is in the cache.
        self.assertEqual(first["searches"], 6)

    def test_running_eta_counts_reclassifying_the_games_left(self) -> None:
        job = deep.DeepJob(id="j", time_class="bullet", requested=50, state="running", games_total=4, games_done=1)
        self.assertEqual(job.eta(), (round(3 * deep.RECLASSIFY_SECONDS_PER_GAME, 1), "prior"))

    def test_the_report_scope_runs_once_with_all_cached(self) -> None:
        """A rerun estimated at 0 really does not use the engine."""
        self.run_deep()
        self.bump_version()
        self.assertEqual(self.first()["searches"], 0)
        engines = ScriptedEngines(self.script)

        async def main():
            job = await deep.DeepRunner(engines).start("bullet", 50)
            await job.task
            return job

        job = asyncio.run(main())
        self.assertEqual((job.state, job.games_done, job.positions_total), ("done", 4, 0))
        self.assertEqual(engines.batch.calls, [])


# Aggregation

def _row(ply: int, label: str, ref: str | None = None, missed: str | None = None, *, phase: str = "middlegame",
         clock: str | None = "ok", ref_detail: dict | None = None, missed_detail: dict | None = None) -> dict:
    return {"ply": ply, "label": label, "drop": 1.0, "motif_refutation": ref, "motif_missed": missed,
            "subtype": None, "phase": phase, "clock_state": clock,
            "detail": {"san": "Nf3", "ref": ref_detail, "missed": missed_detail}}


QUIET = {"motif": "none", "why": "no_material", "gain": 0, "line_plies": 8}


class AggregateTest(unittest.TestCase):
    def test_motifs_under_ten_cases_are_not_named(self) -> None:
        games = []
        for g in range(10):
            rows = [_row(2, "blunder", "hanging", "no_material"), _row(4, "ok"), _row(6, "ok")]
            if g < 9:
                rows.append(_row(8, "mistake", "fork", "no_material"))            # 9 cases: unnamed
            rows.append(_row(10, "inaccuracy", "no_material", "no_material", ref_detail=QUIET, missed_detail=QUIET))
            games.append({"game_id": f"g{g}", "end_time": 1_700_000_000 + g, "rows": rows})
        out = deep_aggregate.build(games)
        names = [m["motif"] for m in out["suffered"]["motifs"]]
        self.assertEqual(names, ["hanging"])
        self.assertNotIn("fork", json.dumps(out))                      # the name appears nowhere
        self.assertEqual(out["suffered"]["rare"], {"k": 9, "kinds": 1, "share": 9 / 29})
        self.assertEqual(out["suffered"]["n"], 29)
        self.assertEqual(out["suffered"]["motifs"][0]["k"], 10)
        self.assertEqual(out["suffered"]["abstain"]["no_material"]["k"], 10)
        self.assertEqual(len(out["suffered"]["motifs"][0]["examples"]), deep_aggregate.EXAMPLES_MAX)
        self.assertEqual(out["suffered"]["motifs"][0]["examples"][0]["game_id"], "g9")        # most recent game first
        self.assertEqual(out["missed"]["motifs"], [])
        self.assertEqual(out["quiet"]["k"], 10)
        self.assertEqual(out["games"], 10)
        self.assertEqual((out["from"], out["to"]), (1_700_000_000, 1_700_000_009))
        self.assertEqual(out["moves"], 49)
        self.assertAlmostEqual(out["labels"]["blunder"]["per100"], 10 / 49 * 100)
        self.assertAlmostEqual(out["labels"]["errors"]["per100"], 29 / 49 * 100)

    def test_hanging_subtype_other_includes_events_without_a_subtype(self) -> None:
        games = []
        for g in range(12):
            row = _row(2, "blunder", "hanging", "no_material")
            row["subtype"] = "ignored_threat" if g < 10 else None
            games.append({"game_id": f"g{g}", "end_time": g, "rows": [row]})
        hanging = deep_aggregate.build(games)["suffered"]["motifs"][0]
        self.assertEqual(hanging["subtypes"], {"named": {"ignored_threat": 10}, "other": 2})

    def test_quiet_matches_the_review_card_rule(self) -> None:
        cases = [QUIET, {**QUIET, "gain": 1}, {**QUIET, "line_plies": 4}, {**QUIET, "why": "material_unexplained"},
                 {"motif": "hanging", "gain": 3, "line_plies": 8}, None]
        for item in cases:
            self.assertEqual(deep_aggregate.quiet_line(item), select.quiet_line(item), item)
        self.assertTrue(deep_aggregate.is_quiet(_row(2, "mistake", ref_detail=QUIET, missed_detail=None)))
        self.assertFalse(deep_aggregate.is_quiet(_row(2, "mistake", ref_detail=QUIET,
                                                      missed_detail={"motif": "fork", "gain": 3, "line_plies": 8})))

    def test_unjudged_and_failed_moves_are_outside_the_rates(self) -> None:
        rows = [_row(2, "mistake", "no_material", None), _row(4, "unjudged"), _row(6, "ok")]
        rows.append({**_row(8, "ok"), "label": None})
        out = deep_aggregate.build([{"game_id": "a", "end_time": 1, "rows": rows},
                                    {"game_id": "b", "end_time": 2, "rows": [_row(2, "ok"), _row(4, "ok")]}])
        self.assertEqual((out["moves"], out["unjudged"], out["failed"]), (4, 1, 1))
        self.assertAlmostEqual(out["labels"]["mistake"]["per100"], 25.0)

    def test_clock_comparison_needs_enough_moves(self) -> None:
        few = [{"game_id": "a", "end_time": 1, "rows": [_row(2, "mistake", clock="low"), _row(4, "ok")]}]
        self.assertFalse(deep_aggregate.build(few)["clock"]["comparable"])
        games = []
        for g in range(20):
            rows = [_row(2 * k, "ok", clock="ok") for k in range(1, 5)]
            rows += [_row(20, "blunder" if g % 2 else "ok", clock="low"), _row(22, "ok", clock="low")]
            games.append({"game_id": f"g{g}", "end_time": g, "rows": rows})
        clock = deep_aggregate.build(games)["clock"]
        self.assertTrue(clock["comparable"])
        self.assertAlmostEqual(clock["low"]["serious"]["per100"], 25.0)
        self.assertEqual(clock["ok"]["serious"]["per100"], 0.0)

    def test_empty(self) -> None:
        self.assertEqual(deep_aggregate.build([]), {"available": False, "games": 0})


# API

class ApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = fresh_settings()
        for i in range(2):
            insert_game(f"q{i}", QUEEN_BLUNDER, end_time=1_700_000_000 + i)
        self.script = script_for_blunder(boards_of("q0"))

    def client(self) -> TestClient:
        return TestClient(create_app(self.settings), base_url=BASE_URL)

    def test_full_cycle(self) -> None:
        engines = ScriptedEngines(self.script)
        with patch_engines(engines), self.client() as client:
            status = client.get("/api/style/deep/status", params={"time_class": "bullet"}).json()
            self.assertTrue(status["engine"])
            self.assertIsNone(status["job"])
            self.assertEqual(status["budget_key"], "d16/t3/mpv1")
            self.assertEqual([c["requested"] for c in status["estimate"]["choices"]], [50, 100, 200])
            self.assertEqual(client.get("/api/style/deep/report", params={"time_class": "bullet"}).json()["games"], 0)
            self.assertEqual(engines.batch.calls, [])                  # opening the page alone does not start it

            self.assertEqual(client.post("/api/style/deep", json={"time_class": "bullet", "games": 70}).status_code,
                             400)
            self.assertEqual(client.post("/api/style/deep", json={"time_class": "daily", "games": 50}).status_code,
                             400)
            job = client.post("/api/style/deep", json={"time_class": "bullet", "games": 50}).json()
            self.assertIn(job["state"], ("queued", "running", "done"))
            for _ in range(400):
                status = client.get("/api/style/deep/status", params={"time_class": "bullet"}).json()
                if status["job"]["state"] == "done":
                    break
            self.assertEqual(status["job"]["state"], "done")
            report = client.get("/api/style/deep/report", params={"time_class": "bullet"}).json()
            self.assertEqual(report["games"], 2)
            self.assertEqual(report["suffered"]["rare"]["k"], 2)          # 2 hanging-piece cases: unnamed
            self.assertEqual(report["suffered"]["motifs"], [])
            self.assertEqual(client.post("/api/style/deep/cancel").json()["job"]["state"], "done")

    def test_status_hands_stale_keys_to_the_background(self) -> None:
        """Version bumped but no keys. The status query does not replay games and answers `pending`; keys fill in the
        background, then it is "reclassify without engine searches"."""
        engines = ScriptedEngines(self.script)
        with patch_engines(engines), self.client() as client:
            client.post("/api/style/deep", json={"time_class": "bullet", "games": 50})
            for _ in range(400):
                if client.get("/api/style/deep/status", params={"time_class": "bullet"}).json()["job"]["state"] == "done":
                    break
            with db.write() as conn:
                conn.execute("UPDATE style_deep_games SET version = version - 1")
                conn.execute("DELETE FROM style_deep_keys")
            with mock.patch.object(deep, "plan_game", wraps=deep.plan_game) as plan:
                first = client.get("/api/style/deep/status", params={"time_class": "bullet"}).json()["estimate"]
                self.assertEqual((first["pending"], first["choices"][0]["kind"]), (2, "pending"))
                for _ in range(400):
                    est = client.get("/api/style/deep/status", params={"time_class": "bullet"}).json()["estimate"]
                    if est["pending"] == 0:
                        break
                self.assertEqual(plan.call_count, 2)               # once per game, in the background
            self.assertEqual((est["choices"][0]["kind"], est["choices"][0]["searches"]), ("reclassify", 0))

    def test_named_motifs_carry_the_review_card_name(self) -> None:
        from chess_tutor.api import style_deep as api
        block = {"suffered": {"motifs": [{"motif": "hanging"}]}, "missed": {"motifs": [{"motif": "fork"}]}}
        out = api._with_names(block)
        self.assertEqual(out["suffered"]["motifs"][0]["name"], render_ko.MOTIF_KO["hanging"]["name"])
        self.assertEqual(out["missed"]["motifs"][0]["name"], "포크")

    def test_no_engine_is_503_but_report_reads(self) -> None:
        with patch_engines(None), self.client() as client:
            self.assertEqual(client.post("/api/style/deep", json={"time_class": "bullet", "games": 50}).status_code,
                             503)
            self.assertFalse(client.get("/api/style/deep/status", params={"time_class": "bullet"}).json()["engine"])
            self.assertEqual(client.get("/api/style/deep/report", params={"time_class": "bullet"}).status_code, 200)

    def test_other_class_is_409(self) -> None:
        engines = ScriptedEngines(self.script)
        engines.batch.gate.clear()
        with patch_engines(engines), self.client() as client:
            client.post("/api/style/deep", json={"time_class": "bullet", "games": 50})
            response = client.post("/api/style/deep", json={"time_class": "blitz", "games": 50})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["code"], "deep_busy")
            running = client.get("/api/style/deep/status", params={"time_class": "bullet"}).json()
            self.assertIsNone(running["estimate"])                     # no estimate while running
            cancelled = client.post("/api/style/deep/cancel").json()["job"]
            self.assertEqual(cancelled["state"], "cancelled")

    def test_shutdown_cancels_before_the_pools_close(self) -> None:
        calls: list[str] = []
        engines = ScriptedEngines(self.script, calls)
        engines.batch.gate.clear()
        with patch_engines(engines), self.client() as client:
            client.post("/api/style/deep", json={"time_class": "bullet", "games": 50})
            runner = client.app.state.tutor.style_deep
            real = runner.shutdown

            async def recording():
                await real()
                calls.append(f"deep.shutdown:{runner.current.state}")

            runner.shutdown = recording
            for _ in range(200):
                if engines.batch.running:
                    break
                client.get("/api/style/deep/status", params={"time_class": "bullet"})
        self.assertEqual(calls, ["deep.shutdown:cancelled", "engines.close"])
        self.assertGreaterEqual(engines.batch.cancelled, 1)


if __name__ == "__main__":
    unittest.main()

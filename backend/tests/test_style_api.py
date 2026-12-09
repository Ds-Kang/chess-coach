"""Playstyle indexer, storage and API. Temporary DB, fake engines and synthetic games only.

Indexer: computes missing rows, skips current ones, recomputes on a version change, writes the running chunk and stops on
cancel, and closes before the engine pools on shutdown. API: shapes, a wrong `time_class` is 400, classes under 150
games are unavailable, the cap on examples.
"""
from __future__ import annotations

import tests.api_harness  # noqa: F401,I001 - before chess_tutor (temp DB environment)

import asyncio
import json
import multiprocessing
import os
import signal
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from fastapi.testclient import TestClient

from chess_tutor import db
from chess_tutor.api.app import create_app
from chess_tutor.style import store
from chess_tutor.style.extract import STYLE_FEATURES_VERSION, extract_game
from chess_tutor.api import style as style_api
from chess_tutor.style import indexer as indexer_mod
from chess_tutor.style.indexer import StyleIndexer
from tests.api_harness import BASE_URL, FakeEngines, client, fresh_settings, patch_engines

# White leaves the knight hanging with 3.Ng5 (one episode), black misses Qxg5 three times (`test_style_extract`).
HANG_MOVES = "1. e4 e5 2. Nf3 Nc6 3. Ng5 a6 4. a3 h6 5. a4 b6"


def insert_game(gid: str, *, moves: str = HANG_MOVES, time_class: str = "bullet", rated: int = 1,
                my_color: str | None = "white", result: str | None = "win", end_time: int = 1_700_000_000,
                analyzable: int = 1) -> None:
    pgn = f'[Event "Synthetic"]\n[White "a"]\n[Black "b"]\n[Result "*"]\n[TimeControl "60+1"]\n\n{moves} *\n'
    with db.write() as conn:
        conn.execute(
            "INSERT INTO games (id, source, source_id, end_time, time_class, time_control, rated, white_name, "
            "white_rating, black_name, black_rating, my_color, result, termination, plies, pgn, analyzable) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (gid, "synthetic", gid, end_time, time_class, "60+1", rated, "a", 800, "b", 790, my_color, result,
             "resign", 10, pgn, analyzable))


def insert_many(n: int, *, prefix: str = "g", precompute: bool = True, **kw) -> None:
    """Inserts `n` games; with `precompute`, stores the features computed once (no waiting for the indexer)."""
    for i in range(n):
        insert_game(f"{prefix}{i:04d}", end_time=1_700_000_000 + i, **kw)
    if precompute:
        row = db.query_one("SELECT * FROM games WHERE id = ?", (f"{prefix}0000",))
        features = extract_game(row)
        store.write_features((f"{prefix}{i:04d}", features) for i in range(n))


class StoreTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()

    def test_targets_are_finished_analyzable_owner_games(self) -> None:
        insert_game("mine")
        insert_game("daily-unrated", time_class="daily", rated=0)      # scope is the aggregator's call; still computed
        insert_game("not-mine", my_color=None)
        insert_game("unfinished", result=None)
        insert_game("variant", analyzable=0)
        self.assertEqual(store.counts(), {"total": 2, "done": 0})
        self.assertEqual(sorted(store.missing_ids()), ["daily-unrated", "mine"])
        self.assertEqual(store.index_games(["mine", "not-mine"]), 1)
        self.assertEqual(store.counts(), {"total": 2, "done": 1})
        rows = store.load_records()
        self.assertEqual([r["game_id"] for r in rows], ["mine"])
        self.assertEqual(rows[0]["features"]["sides"]["me"]["hang"], 1)

    def test_stale_version_and_colour_are_missing(self) -> None:
        insert_game("a")
        insert_game("b")
        store.index_games(["a", "b"])
        self.assertEqual(store.missing_ids(), [])
        with db.write() as conn:
            conn.execute("UPDATE style_features SET version = ? WHERE game_id = 'a'", (STYLE_FEATURES_VERSION - 1,))
            conn.execute("UPDATE games SET my_color = 'black' WHERE id = 'b'")
        self.assertEqual(sorted(store.missing_ids()), ["a", "b"])
        self.assertEqual(store.load_records(), [])          # stale rows are not used in the report

    def test_a_failing_game_writes_an_error_row(self) -> None:
        insert_game("broken")
        with mock.patch.object(store, "extract_game", side_effect=RuntimeError("boom")):
            self.assertEqual(store.index_games(["broken"]), 1)
        self.assertEqual(store.missing_ids(), [])           # not picked up again
        saved = json.loads(db.scalar("SELECT features_json FROM style_features WHERE game_id='broken'"))
        self.assertEqual(saved["error"], "RuntimeError")
        self.assertEqual(store.load_records()[0]["features"]["error"], "RuntimeError")


class IndexerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        fresh_settings()

    async def asyncTearDown(self) -> None:
        db.close()

    async def test_computes_missing_rows_in_chunks_and_then_stops(self) -> None:
        insert_many(7, precompute=False)
        indexer = StyleIndexer(chunk=3, pause_s=0)
        calls: list[int] = []
        real = store.index_games

        def counting(ids, stop=None):
            calls.append(len(ids))
            return real(ids, stop)

        with mock.patch.object(store, "index_games", counting):
            first = await indexer.status()
            self.assertEqual((first["state"], first["total"], first["version"]), ("running", 7, STYLE_FEATURES_VERSION))
            await indexer.wait()
        self.assertEqual(calls, [3, 3, 1])
        self.assertEqual(await indexer.status(), {"state": "done", "done": 7, "total": 7,
                                                  "version": STYLE_FEATURES_VERSION})
        self.assertEqual((indexer.runs, indexer.computed), (1, 7))

    async def test_skips_current_rows_and_recomputes_after_a_version_bump(self) -> None:
        insert_many(3)
        indexer = StyleIndexer(pause_s=0)
        self.assertEqual((await indexer.status())["state"], "done")
        self.assertEqual(indexer.runs, 0)                    # nothing missing: not started
        with db.write() as conn:
            conn.execute("UPDATE style_features SET version = 0 WHERE game_id = 'g0001'")
        status = await indexer.status()
        self.assertEqual((status["state"], status["done"]), ("running", 2))
        self.assertFalse(indexer.ensure_started())           # already running: not started again (idempotent)
        await indexer.wait()
        self.assertEqual((indexer.runs, indexer.computed), (1, 1))
        self.assertEqual(db.scalar("SELECT version FROM style_features WHERE game_id = 'g0001'"),
                         STYLE_FEATURES_VERSION)

    async def test_picks_up_games_imported_while_running(self) -> None:
        insert_many(2, precompute=False)
        indexer = StyleIndexer(chunk=1, pause_s=0)
        real = store.index_games
        added = []

        def adding(ids, stop=None):
            if not added:
                added.append(True)
                insert_game("late", end_time=1)
            return real(ids, stop)

        with mock.patch.object(store, "index_games", adding):
            await indexer.status()
            await indexer.wait()
        self.assertEqual(store.counts(), {"total": 3, "done": 3})

    async def test_cancel_during_the_write_waits_for_it(self) -> None:
        """Worker path: a cancel during a write still has `shutdown()` return after the write, with `computed` right."""
        started, finished = threading.Event(), threading.Event()

        def slow_write(items):
            started.set()
            time.sleep(0.4)
            finished.set()
            return len(items)

        indexer = StyleIndexer(use_worker=False)
        pool = ThreadPoolExecutor(max_workers=1)        # instead of a worker process (the computation is fake)
        with mock.patch.object(store, "fetch_rows", lambda ids: [{"id": i} for i in ids]), \
                mock.patch.object(store, "compute_json", lambda row: "{}"), \
                mock.patch.object(store, "write_computed", slow_write):
            indexer._task = asyncio.ensure_future(indexer._index_in_process(pool, ["a", "b", "c"]))
            await asyncio.to_thread(started.wait, 5)
            await indexer.shutdown()
            self.assertTrue(finished.is_set())
            self.assertEqual(indexer.computed, 3)
            self.assertTrue(indexer._task.cancelled())
        pool.shutdown(wait=True)

    async def test_shutdown_stops_the_thread_and_writes_what_it_finished(self) -> None:
        insert_many(4, precompute=False)
        indexer = StyleIndexer(chunk=4, pause_s=0)
        entered = threading.Event()
        finished = threading.Event()
        real = store.index_games

        def slow(ids, stop=None):
            entered.set()
            stop.wait(5)                                     # released only by the stop signal
            done = real(ids[:1])                             # writes up to the current game only
            finished.set()
            return done

        with mock.patch.object(store, "index_games", slow):
            await indexer.status()
            await asyncio.to_thread(entered.wait, 5)
            await indexer.shutdown()
        self.assertTrue(finished.is_set())                   # waited for the thread to finish
        self.assertFalse(indexer.running)
        self.assertEqual(store.counts()["done"], 1)
        self.assertFalse(indexer.ensure_started())           # not started after shutdown
        self.assertEqual((await indexer.status())["state"], "idle")


class ProcessIndexerTest(unittest.IsolatedAsyncioTestCase):
    """With many games missing, features are computed in worker processes (not holding the server's GIL). The result
    is byte-identical to the thread computation."""

    async def asyncSetUp(self) -> None:
        fresh_settings()

    async def asyncTearDown(self) -> None:
        db.close()

    async def test_worker_process_writes_the_same_rows(self) -> None:
        insert_many(3, precompute=False)
        insert_game("broken", moves="1. e4 e5")
        with db.write() as conn:      # a game with no moves still gets an (empty) feature row — same in the worker
            conn.execute("UPDATE games SET pgn = NULL WHERE id = 'broken'")
        indexer = StyleIndexer(chunk=2, pause_s=0, process_min=0, use_worker=True)
        await indexer.status()
        await indexer.wait()
        self.assertTrue(indexer.used_process)
        self.assertIsNone(indexer.error)
        self.assertEqual(store.counts(), {"total": 4, "done": 4})
        stored = {r["game_id"]: r["features_json"] for r in db.query("SELECT * FROM style_features")}
        for row in db.query("SELECT * FROM games"):
            self.assertEqual(stored[row["id"]], store.compute_json(row), row["id"])
        self.assertEqual(multiprocessing.active_children(), [])          # workers are closed when the round ends

    async def test_shutdown_mid_run_leaves_no_worker(self) -> None:
        insert_many(40, precompute=False)
        indexer = StyleIndexer(chunk=5, pause_s=0, process_min=0, use_worker=True)
        await indexer.status()
        deadline = time.monotonic() + 60
        while store.counts()["done"] < 5:
            self.assertLess(time.monotonic(), deadline)
            await asyncio.sleep(0.05)
        await indexer.shutdown()
        self.assertFalse(indexer.running)
        self.assertEqual(multiprocessing.active_children(), [])
        done = store.counts()["done"]
        self.assertGreaterEqual(done, 5)
        self.assertEqual(done, indexer.computed)                         # everything computed was written


class WorkerHygieneTest(unittest.TestCase):
    """Workers use `spawn` and do not import the engine or the API. During tests only the tests that want them start
    them."""

    def test_worker_is_spawned_and_light(self) -> None:
        worker = indexer_mod.new_worker()
        try:
            self.assertEqual(worker._mp_context.get_start_method(), "spawn")
            modules = set(worker.submit(indexer_mod.loaded_modules).result(timeout=60))
            sigint = worker.submit(signal.getsignal, signal.SIGINT).result(timeout=60)
        finally:
            worker.shutdown(wait=True)
        self.assertIn("chess_tutor.style.store", modules)
        self.assertEqual(sigint, signal.SIG_IGN)            # Ctrl+C is the parent's job
        for heavy in ("chess_tutor.analysis.engine_loop", "chess_tutor.api", "chess_tutor.llm", "fastapi", "uvicorn"):
            self.assertNotIn(heavy, modules)
        self.assertEqual(multiprocessing.active_children(), [])

    def test_no_worker_during_unittest_unless_asked(self) -> None:
        self.assertEqual(os.environ.get(indexer_mod.WORKER_ENV), "0")      # tests/api_harness.py
        self.assertFalse(StyleIndexer().use_worker)
        self.assertTrue(StyleIndexer(use_worker=True).use_worker)
        settings = fresh_settings()
        insert_many(30, precompute=False)                                   # > PROCESS_MIN_GAMES
        with client(settings) as c:
            c.get("/api/style/status")
            deadline = time.monotonic() + 60
            while c.get("/api/style/status").json()["state"] != "done":
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            self.assertFalse(c.app.state.tutor.style.used_process)

    def test_worker_is_closed_before_the_pools(self) -> None:
        """Shuts the app down mid-indexing with workers on: the indexer shutdown (workers closed) comes before the
        engine pools close."""
        settings = fresh_settings()
        insert_many(400, precompute=False)        # shut down while workers run
        calls: list[str] = []
        engines = FakeEngines(calls)
        real = StyleIndexer.shutdown

        async def recording(self_):
            calls.append("style.shutdown")
            await real(self_)
            calls.append(f"workers={len(multiprocessing.active_children())}")

        with mock.patch.dict(os.environ, {indexer_mod.WORKER_ENV: "1"}), patch_engines(engines), \
                mock.patch.object(StyleIndexer, "shutdown", recording):
            with TestClient(create_app(settings), base_url=BASE_URL) as c:
                c.get("/api/style/status")
                deadline = time.monotonic() + 60
                while not multiprocessing.active_children():
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.01)
                self.assertTrue(c.app.state.tutor.style.used_process)
        self.assertEqual(calls, ["style.shutdown", "workers=0", "engines.close"])


class ReportCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        style_api.report_cache.clear()

    def test_repeated_reports_hit_the_cache_until_rows_change(self) -> None:
        settings = fresh_settings()
        insert_many(150)
        cache = style_api.report_cache
        with client(settings) as c, \
                mock.patch.object(style_api.aggregate, "build_report", wraps=style_api.aggregate.build_report) as built:
            first = c.get("/api/style/report", params={"time_class": "bullet"}).json()
            again = c.get("/api/style/report", params={"time_class": "bullet"}).json()
            self.assertEqual(first, again)
            self.assertEqual((built.call_count, cache.hits), (1, 1))
            c.get("/api/style/report", params={"time_class": "rapid"})          # other time class: computed apart
            self.assertEqual(built.call_count, 2)

            # New rows trigger a recompute.
            insert_game("new", end_time=1_800_000_000)
            store.index_games(["new"])
            third = c.get("/api/style/report", params={"time_class": "bullet"}).json()
            self.assertEqual(built.call_count, 3)
            self.assertEqual(third["overview"]["games"], 151)

            # Rewriting the same number of rows in the same second (same computed_at and row count) is told apart by the
            # write count.
            store.index_games(["new"])
            c.get("/api/style/report", params={"time_class": "bullet"})
            self.assertEqual(built.call_count, 4)
            # indexing is not cached.
            self.assertEqual(c.get("/api/style/report", params={"time_class": "bullet"}).json()["indexing"]["done"],
                             151)
            self.assertEqual(built.call_count, 4)

    def test_version_is_part_of_the_key(self) -> None:
        settings = fresh_settings()
        insert_many(150)
        with client(settings) as c:
            c.get("/api/style/report", params={"time_class": "bullet"})
            with mock.patch.object(style_api, "STYLE_FEATURES_VERSION", STYLE_FEATURES_VERSION + 1), \
                    mock.patch.object(style_api.aggregate, "build_report",
                                      wraps=style_api.aggregate.build_report) as built:
                c.get("/api/style/report", params={"time_class": "bullet"})
            self.assertEqual(built.call_count, 1)


class StyleApiTest(unittest.TestCase):
    def setUp(self) -> None:
        style_api.report_cache.clear()

    def test_partial_index_marks_the_report_and_hides_changes(self) -> None:
        settings = fresh_settings()
        insert_many(150)
        insert_many(5, prefix="late", precompute=False)       # games not computed yet
        with client(settings) as c, \
                mock.patch.object(StyleIndexer, "ensure_started", lambda self_: False), \
                mock.patch.object(style_api.aggregate, "change_rows",
                                  lambda games, size: [{"key": "hang_episodes", "kind": "worsened"}]):
            body = c.get("/api/style/report", params={"time_class": "bullet"}).json()
            self.assertTrue(body["partial"])
            self.assertEqual(body["changes"], [])
            self.assertEqual((body["indexing"]["done"], body["indexing"]["total"]), (150, 155))
            store.index_games(store.missing_ids())
            body = c.get("/api/style/report", params={"time_class": "bullet"}).json()
            self.assertFalse(body["partial"])
            self.assertEqual(body["changes"], [{"key": "hang_episodes", "kind": "worsened"}])

    def test_status_and_report_shapes(self) -> None:
        settings = fresh_settings()
        insert_many(150)
        insert_many(20, prefix="r", time_class="rapid")
        insert_many(10, prefix="u", rated=0)                 # unrated games are not in the report
        with client(settings) as c:
            status = c.get("/api/style/status").json()
            self.assertEqual(status, {"state": "done", "done": 180, "total": 180, "version": STYLE_FEATURES_VERSION})
            r = c.get("/api/style/report", params={"time_class": "bullet"})
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertEqual(set(body), {"time_class", "available", "min_games", "available_classes", "indexing",
                                         "overview", "metrics", "periods", "changes", "openings", "highlights",
                                         "loss_causes", "partial"})
            self.assertFalse(body["partial"])
            self.assertTrue(body["available"])
            self.assertEqual(body["available_classes"], [
                {"time_class": "bullet", "games": 150, "available": True},
                {"time_class": "blitz", "games": 0, "available": False},
                {"time_class": "rapid", "games": 20, "available": False},
            ])
            self.assertEqual(body["indexing"]["state"], "done")
            self.assertEqual((body["overview"]["games"], body["overview"]["score"]), (150, 1.0))
            metrics = {m["key"]: m for m in body["metrics"]}
            self.assertEqual(metrics["hang_episodes"]["value"], 20.0)           # 1 episode in 5 moves
            self.assertEqual(metrics["missed_capture"]["opp"]["value"], 60.0)   # 3 in the opponent's 5 moves
            self.assertEqual(set(body["openings"]), {"white", "black"})
            self.assertEqual(len(body["periods"]), 1)

            rapid = c.get("/api/style/report", params={"time_class": "RAPID"}).json()
            self.assertEqual((rapid["time_class"], rapid["available"], rapid["metrics"]), ("rapid", False, []))
            self.assertIsNone(rapid["loss_causes"])
            self.assertEqual(set(body["loss_causes"]), {"me", "opp"})

    def test_bad_parameters(self) -> None:
        settings = fresh_settings()
        with client(settings) as c:
            for params in ({}, {"time_class": "daily"}, {"time_class": "x"}):
                r = c.get("/api/style/report", params=params)
                self.assertEqual((r.status_code, r.json()["code"]), (400, "bad_time_class"), params)
            r = c.get("/api/style/examples", params={"time_class": "bullet", "kind": "fork"})
            self.assertEqual((r.status_code, r.json()["code"]), (400, "bad_kind"))
            r = c.get("/api/style/examples", params={"time_class": "bullet", "kind": "hang", "scope": "week"})
            self.assertEqual((r.status_code, r.json()["code"]), (400, "bad_scope"))

    def test_examples_limit_and_order(self) -> None:
        settings = fresh_settings()
        insert_many(150)
        insert_many(149, prefix="b", time_class="blitz")
        with client(settings) as c:
            rows = c.get("/api/style/examples", params={"time_class": "bullet", "kind": "hang"}).json()
            self.assertEqual(len(rows), 12)
            self.assertEqual([r["game_id"] for r in rows[:2]], ["g0149", "g0148"])          # most recent games first
            # A time class whose report is unavailable (149 games) has no examples either.
            self.assertEqual(c.get("/api/style/examples", params={"time_class": "blitz", "kind": "hang"}).json(), [])
            # A non-integer limit is a 422 from FastAPI validation.
            r = c.get("/api/style/examples", params={"time_class": "bullet", "kind": "hang", "limit": "x"})
            self.assertEqual(r.status_code, 422)
            self.assertEqual({k: rows[0][k] for k in ("ply", "played_uci", "better_uci", "my_color", "opp_rating")},
                             {"ply": 5, "played_uci": "f3g5", "better_uci": None, "my_color": "white",
                              "opp_rating": 790})
            many = c.get("/api/style/examples", params={"time_class": "bullet", "kind": "hang", "limit": 500}).json()
            self.assertEqual(len(many), 48)
            one = c.get("/api/style/examples", params={"time_class": "bullet", "kind": "hang", "limit": 0}).json()
            self.assertEqual(len(one), 1)
            self.assertEqual(c.get("/api/style/examples", params={"time_class": "bullet",
                                                                  "kind": "missed_mate1"}).json(), [])
            # Subtype and habit example kinds are accepted too. 3.Ng5 leaves the moved knight hanging.
            moved = c.get("/api/style/examples", params={"time_class": "bullet", "kind": "moved_into_attack"}).json()
            self.assertEqual([(r["game_id"], r["ply"], r["played_uci"]) for r in moved[:2]],
                             [("g0149", 5, "f3g5"), ("g0148", 5, "f3g5")])
            for kind in ("ignored_threat", "kingside_pawn_push", "uncastled_open_center"):
                r = c.get("/api/style/examples", params={"time_class": "bullet", "kind": kind})
                self.assertEqual((r.status_code, r.json()), (200, []), kind)

    def test_first_visit_starts_indexing(self) -> None:
        settings = fresh_settings()
        insert_many(5, precompute=False)
        with client(settings) as c:
            first = c.get("/api/style/report", params={"time_class": "bullet"}).json()
            self.assertEqual(first["indexing"]["total"], 5)
            self.assertFalse(first["available"])
            deadline = time.monotonic() + 30
            while c.get("/api/style/status").json()["state"] != "done":
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
        self.assertEqual(store.counts(), {"total": 5, "done": 5})

    def test_indexer_stops_before_the_pools_close(self) -> None:
        settings = fresh_settings()
        insert_many(3, precompute=False)
        calls: list[str] = []
        engines = FakeEngines(calls)
        real = StyleIndexer.shutdown

        async def recording(self_):
            calls.append("style.shutdown")
            await real(self_)
            calls.append(f"style.running={self_.running}")

        with patch_engines(engines), mock.patch.object(StyleIndexer, "shutdown", recording):
            with TestClient(create_app(settings), base_url=BASE_URL) as c:
                self.assertEqual(c.get("/api/style/status").status_code, 200)
        self.assertEqual(calls, ["style.shutdown", "style.running=False", "engines.close"])

    def test_works_without_engines(self) -> None:
        settings = fresh_settings()
        insert_many(2)
        with client(settings, engines=None) as c:
            self.assertEqual(c.get("/api/style/status").json()["state"], "done")


if __name__ == "__main__":
    unittest.main()

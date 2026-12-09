"""Job runner, SSE and lifespan: FEN-start base pass, orphan job cleanup, sibling cancellation and shutdown guarantees,
duplicate jobs, the first-subscription gap, SSE cleanup, dev experiment cleanup order."""
from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
import unittest
from unittest import mock

from tests.api_harness import (
    BASE_URL,
    FROM_POSITION,
    LONGER,
    SCHOLAR,
    FakeEngines,
    client,
    fresh_settings,
    insert_job_row,
    patch_engines,
    ring_events,
)

from fastapi.testclient import TestClient  # noqa: E402

from chess_tutor import db  # noqa: E402
from chess_tutor.analysis import cache  # noqa: E402
from chess_tutor.api import jobs as jobs_api  # noqa: E402
from chess_tutor.api import sse  # noqa: E402
from chess_tutor.api.app import create_app  # noqa: E402
from chess_tutor.importers import import_pgn  # noqa: E402
from chess_tutor.jobs import runner as runner_mod  # noqa: E402
from chess_tutor.jobs.runner import JobHandle, JobRunner  # noqa: E402
from tests.engine_fakes import until  # noqa: E402


async def _instant_analysis(*_args, **_kwargs):
    return None          # no engine: "could not measure" → unjudged row


async def _slow_analysis(*_args, **_kwargs):
    await asyncio.sleep(30)


class RunnerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.game_id = import_pgn(SCHOLAR).id
        self.runner = JobRunner(FakeEngines())

    async def asyncTearDown(self) -> None:
        await self.runner.shutdown()

    async def test_from_position_pass_judges_every_ply(self) -> None:
        gid = import_pgn(FROM_POSITION).id
        with mock.patch.object(cache, "analyse_cached", _instant_analysis):
            handle = await self.runner.start_game_pass(gid)
            await handle.task
        self.assertEqual(handle.state, "done")
        self.assertEqual(handle.total, 6)
        n = await asyncio.to_thread(db.scalar, "SELECT COUNT(*) FROM judgements WHERE game_id=?", (gid,))
        self.assertEqual(n, 6)

    async def test_concurrent_posts_share_one_job(self) -> None:
        with mock.patch.object(cache, "analyse_cached", _slow_analysis):
            a, b = await asyncio.gather(self.runner.start_game_pass(self.game_id),
                                        self.runner.start_game_pass(self.game_id))
            self.assertIs(a, b)
            self.assertEqual(len([h for h in self.runner.all() if h.target == self.game_id]), 1)

    async def test_automatic_pass_cancels_other_automatic_passes_only(self) -> None:
        other = import_pgn(FROM_POSITION).id
        with mock.patch.object(cache, "analyse_cached", _slow_analysis):
            first = await self.runner.start_game_pass(self.game_id, auto=True)
            manual = await self.runner.start_game_pass(other)
            await asyncio.sleep(0.05)
            third_game = import_pgn(LONGER).id
            latest = await self.runner.start_game_pass(third_game, auto=True)
            await until(lambda: not first.live)
            self.assertEqual(first.state, "cancelled")
            self.assertTrue(manual.live)
            self.assertTrue(latest.live)
            # The same game again returns the live job, automatic or not.
            self.assertIs(await self.runner.start_game_pass(third_game, auto=True), latest)

    async def test_manual_request_keeps_an_automatic_pass_from_being_cancelled(self) -> None:
        other = import_pgn(FROM_POSITION).id
        with mock.patch.object(cache, "analyse_cached", _slow_analysis):
            first = await self.runner.start_game_pass(self.game_id, auto=True)
            self.assertIs(await self.runner.start_game_pass(self.game_id), first)
            await self.runner.start_game_pass(other, auto=True)
            await asyncio.sleep(0.05)
            self.assertTrue(first.live)

    async def test_task_cancelled_before_it_starts_ends_cancelled(self) -> None:
        with mock.patch.object(cache, "analyse_cached", _slow_analysis):
            handle = await self.runner.start_game_pass(self.game_id)
            handle.task.cancel()             # before its first step: `_run_game_pass` never runs
            await until(lambda: not handle.live)
        self.assertEqual(handle.state, "cancelled")
        self.assertTrue(handle.ring.closed)
        self.assertEqual(ring_events(handle.ring)[-1].name, "done")
        self.assertIsNone(self.runner.live_for(self.game_id))

        async def stored() -> str:
            row = await asyncio.to_thread(db.query_one, "SELECT state FROM jobs WHERE id=?", (handle.id,))
            return row["state"]
        for _ in range(100):
            if await stored() == "cancelled":
                break
            await asyncio.sleep(0.01)
        self.assertEqual(await stored(), "cancelled")

    async def test_failed_insert_releases_the_slot(self) -> None:
        def broken(_handle):
            raise sqlite3.OperationalError("database is locked")

        with mock.patch.object(runner_mod, "_insert_job", broken):
            with self.assertRaises(sqlite3.OperationalError):
                await self.runner.start_game_pass(self.game_id)
        self.assertIsNone(self.runner.live_for(self.game_id))
        self.assertEqual(self.runner.all(), [])
        with mock.patch.object(cache, "analyse_cached", _instant_analysis):
            handle = await self.runner.start_game_pass(self.game_id)
            await handle.task
        self.assertEqual(handle.state, "done")

    async def test_sibling_failure_cancels_the_rest_and_final_state_sticks(self) -> None:
        real = runner_mod._write_progress

        def flaky(job_id, done, row):
            if row is not None and row[1] == 1:
                raise sqlite3.OperationalError("disk I/O error")
            time.sleep(0.2)                  # a sibling's write arriving late
            real(job_id, done, row)

        with mock.patch.object(cache, "analyse_cached", _instant_analysis), \
                mock.patch.object(runner_mod, "_write_progress", flaky):
            handle = await self.runner.start_game_pass(self.game_id)
            await asyncio.gather(handle.task, return_exceptions=True)
            await asyncio.sleep(0.5)         # let the cancelled sibling's thread finish its write
        self.assertEqual(handle.state, "failed")
        self.assertIn("OperationalError", handle.error or "")
        self.assertTrue(handle.ring.closed)
        self.assertEqual(ring_events(handle.ring)[-1].name, "done")
        row = await asyncio.to_thread(db.query_one, "SELECT state FROM jobs WHERE id=?", (handle.id,))
        self.assertEqual(row["state"], "failed")

    async def test_second_cancel_during_final_write_still_closes_the_stream(self) -> None:
        entered = threading.Event()
        real = runner_mod._update_job

        def slow_update(job_id, **fields):
            if fields.get("state") == "cancelled":
                entered.set()
                time.sleep(0.3)
            real(job_id, **fields)

        with mock.patch.object(cache, "analyse_cached", _slow_analysis), \
                mock.patch.object(runner_mod, "_update_job", slow_update):
            handle = await self.runner.start_game_pass(self.game_id)
            await asyncio.sleep(0.05)
            handle.task.cancel()
            await until(entered.is_set)
            handle.task.cancel()             # once more while `finally` waits for its last write
            with self.assertRaises(asyncio.CancelledError):
                await handle.task
        self.assertTrue(handle.ring.closed)
        self.assertEqual(ring_events(handle.ring)[-1].name, "done")

    async def test_cancel_waits_for_the_job_and_returns_its_state(self) -> None:
        with mock.patch.object(cache, "analyse_cached", _slow_analysis):
            handle = await self.runner.start_game_pass(self.game_id)
            await asyncio.sleep(0.05)
            self.assertEqual(await self.runner.cancel(handle.id), "cancelled")
        self.assertTrue(handle.task.done())

    async def test_cancelling_the_caller_mid_wait_propagates(self) -> None:
        entered, release = threading.Event(), threading.Event()
        real = runner_mod._update_job

        def slow_update(job_id, **fields):
            if fields.get("state") == "cancelled":
                entered.set()
                release.wait(5)
            real(job_id, **fields)

        with mock.patch.object(cache, "analyse_cached", _slow_analysis), \
                mock.patch.object(runner_mod, "_update_job", slow_update):
            handle = await self.runner.start_game_pass(self.game_id)
            await asyncio.sleep(0.05)
            caller = asyncio.create_task(self.runner.cancel(handle.id))
            await until(entered.is_set)
            caller.cancel()
            try:
                with self.assertRaises(asyncio.CancelledError):
                    await caller
                self.assertFalse(handle.task.done())       # the job's final write is still running
            finally:
                release.set()
            await asyncio.gather(handle.task, return_exceptions=True)
        self.assertEqual(handle.state, "cancelled")


class JobStreamTest(unittest.IsolatedAsyncioTestCase):
    async def test_first_subscriber_does_not_lose_events_after_snapshot(self) -> None:
        handle = JobHandle(id="job_x", kind="game_pass", target="g", params={}, total=10)
        handle.state = "running"
        events = jobs_api._job_events(handle, None)
        name, _data, seq = await events.__anext__()
        self.assertEqual((name, seq), ("snapshot", 0))
        handle.ring.publish("progress", {"done": 1})     # progress published while the snapshot is being sent
        handle.ring.publish("progress", {"done": 2})
        nxt = await asyncio.wait_for(events.__anext__(), 1)
        self.assertEqual(nxt.seq, 1)
        await events.aclose()


class SseCleanupTest(unittest.IsolatedAsyncioTestCase):
    """The source's `finally` runs right away, without an "already running" RuntimeError."""

    async def test_close_during_heartbeat_runs_source_finally_without_error(self) -> None:
        ran: list[str] = []

        async def source():
            try:
                await asyncio.sleep(30)          # waiting for the engine
                yield ("done", {})
            finally:
                ran.append("finally")

        stream = sse._guarded(source(), 0.01)
        with self.assertNoLogs("chess_tutor.api.sse", "DEBUG"):
            self.assertEqual(await stream.__anext__(), sse.HEARTBEAT_LINE)
            await stream.aclose()
        self.assertEqual(ran, ["finally"])

    async def test_client_disconnect_runs_source_finally_without_error(self) -> None:
        ran: list[str] = []

        async def source():
            try:
                yield ("depth", {"d": 6})
                await asyncio.sleep(30)
                yield ("done", {})
            finally:
                ran.append("finally")

        first_body = asyncio.Event()

        async def send(message):
            if message["type"] == "http.response.body" and message.get("body"):
                first_body.set()

        async def receive():
            await first_body.wait()
            return {"type": "http.disconnect"}

        response = sse.sse_response(source())
        with self.assertNoLogs("chess_tutor.api.sse", "DEBUG"):
            await asyncio.wait_for(
                response({"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send), 5)
            await asyncio.sleep(0)
        self.assertEqual(ran, ["finally"])


class LifespanTest(unittest.TestCase):
    def test_orphaned_jobs_are_recovered_even_without_engines(self) -> None:
        settings = fresh_settings()
        insert_job_row("job_stale", "g1", "running")
        with client(settings, engines=None) as c:
            self.assertIsNone(c.app.state.tutor.engines)
            row = db.query_one("SELECT state, error FROM jobs WHERE id='job_stale'")
        self.assertEqual(row["state"], "failed")

    def test_dev_experiments_shut_down_before_engines(self) -> None:
        from chess_tutor.dev import experiments

        for failing in (False, True):
            calls: list[str] = []

            def shutdown_all() -> None:
                calls.append("dev.shutdown_all")
                if failing:
                    raise RuntimeError("test")

            settings = fresh_settings(dev=True)
            with patch_engines(FakeEngines(calls)), \
                    mock.patch.object(experiments, "shutdown_all", shutdown_all, create=True):
                app = create_app(settings)
                self.assertTrue(getattr(app.state, "dev_mounted", False))
                with TestClient(app, base_url=BASE_URL):
                    pass
            self.assertEqual(calls, ["dev.shutdown_all", "engines.close"], failing)


if __name__ == "__main__":
    unittest.main()

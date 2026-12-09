"""Import routes: POST validation (400), the same id for the same account, SSE order and replay, cancellation, the
account list and deletion, cleanup of running imports on lifespan shutdown.

No network (fake servers are plugged into the runner's `transport`). No Stockfish.
"""
from __future__ import annotations

import asyncio
import os
import time
import unittest
from unittest import mock

from tests.import_fakes import (
    CREATED,
    NO_ENV_USER,
    FakeChesscom,
    FakeLichess,
    both_transport,
    chesscom_game,
    forever,
    lichess_game,
)
from tests.api_harness import BASE_URL, FakeEngines, fresh_settings, open_client, patch_engines, sse_events

from fastapi.testclient import TestClient  # noqa: E402

from chess_tutor import db  # noqa: E402
from chess_tutor.api import imports as imports_api  # noqa: E402
from chess_tutor.api.app import create_app  # noqa: E402
from chess_tutor.importers import accounts  # noqa: E402
from chess_tutor.jobs.imports import ImportRunner  # noqa: E402

class ImportApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = fresh_settings()
        self.c = open_client(self, self.settings, patches=(mock.patch.dict(os.environ, NO_ENV_USER),))
        self.runner: ImportRunner = self.c.app.state.tutor.imports

    def _wait(self, import_id: str, timeout: float = 5.0) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            snap = self.c.get(f"/api/imports/{import_id}").json()
            if snap["state"] not in ("queued", "running") or time.monotonic() > deadline:
                return snap
            time.sleep(0.02)

    def test_post_validates_before_any_request(self) -> None:
        fake = FakeLichess([])
        self.runner.transport = fake.transport()
        cases = [({"platform": "lichess", "username": "a"}, "bad_username"),
                 ({"platform": "chesscom", "username": "ab"}, "bad_username"),
                 ({"platform": "lichess", "username": "../../api/account"}, "bad_username"),
                 ({"platform": "lichess", "username": "a b"}, "bad_username"),
                 ({"platform": "lichess"}, "bad_username"),
                 ({"platform": "fics", "username": "alice"}, "bad_platform"),
                 ({"username": "alice"}, "bad_platform")]
        for body, code in cases:
            r = self.c.post("/api/imports", json=body)
            self.assertEqual(r.status_code, 400, body)
            self.assertEqual(r.json()["code"], code, body)
            self.assertTrue(r.json()["message"])
        self.assertIn("2~30자", self.c.post("/api/imports", json=cases[0][0]).json()["message"])
        self.assertEqual(fake.requests, [])
        self.assertEqual(self.runner.all(), [])

    def test_same_account_gets_the_same_import_until_it_ends(self) -> None:
        blocked = FakeChesscom({}, block={"/pub/player/alice/games/archives"})
        self.runner.transport = both_transport(FakeLichess([], hold=forever), blocked)
        first = self.c.post("/api/imports", json={"platform": "lichess", "username": "Alice"}).json()
        second = self.c.post("/api/imports", json={"platform": "lichess", "username": "ALICE"}).json()
        self.assertEqual(first["import_id"], second["import_id"])
        self.assertIn(first["state"], ("queued", "running"))
        other = self.c.post("/api/imports", json={"platform": "chesscom", "username": "alice"}).json()
        self.assertNotEqual(other["import_id"], first["import_id"])

        r = self.c.post(f"/api/imports/{first['import_id']}/cancel")
        self.assertEqual(r.json(), {"state": "cancelled"})
        snap = self.c.get(f"/api/imports/{first['import_id']}").json()
        self.assertEqual(snap["state"], "cancelled")
        self.assertIsNotNone(snap["finished_at"])
        third = self.c.post("/api/imports", json={"platform": "lichess", "username": "alice"}).json()
        self.assertNotEqual(third["import_id"], first["import_id"])

    def test_finished_at_uses_the_module_clock(self) -> None:
        self.runner.transport = FakeLichess([], hold=forever).transport()
        with mock.patch("chess_tutor.jobs.imports.clock", lambda: 1_000_000.0):
            body = {"platform": "lichess", "username": "Alice"}
            import_id = self.c.post("/api/imports", json=body).json()["import_id"]
            self.c.post(f"/api/imports/{import_id}/cancel")
            self.assertEqual(self.c.get(f"/api/imports/{import_id}").json()["finished_at"], 1_000_000)

    def test_snapshot_shape(self) -> None:
        self.runner.transport = FakeLichess([], hold=forever).transport()
        import_id = self.c.post("/api/imports", json={"platform": "lichess", "username": "Alice"}).json()["import_id"]
        snap = self.c.get(f"/api/imports/{import_id}").json()
        self.assertEqual(set(snap), {"import_id", "platform", "username", "state", "phase", "phase_text", "done",
                                     "total", "inserted", "skipped", "failed", "started_at", "finished_at", "error",
                                     "full", "auto"})
        self.assertEqual((snap["platform"], snap["username"], snap["phase"], snap["total"], snap["error"]),
                         ("lichess", "Alice", "stream", None, None))
        self.assertFalse(snap["full"])                                   # default is new games only

    def test_full_flag_reaches_the_import(self) -> None:
        self.runner.transport = FakeLichess([], hold=forever).transport()
        body = {"platform": "lichess", "username": "Alice", "full": True}
        import_id = self.c.post("/api/imports", json=body).json()["import_id"]
        self.assertTrue(self.c.get(f"/api/imports/{import_id}").json()["full"])

    def test_sse_stream_ends_with_done_and_every_event_has_an_id(self) -> None:
        self.runner.transport = FakeLichess([lichess_game("aaaaAAAA")]).transport()
        import_id = self.c.post("/api/imports", json={"platform": "lichess", "username": "alice"}).json()["import_id"]
        r = self.c.get(f"/api/imports/{import_id}/events")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/event-stream"))
        events = sse_events(r.text)
        self.assertEqual(events[0][1], "snapshot")
        self.assertEqual(events[-1][1], "done")
        self.assertIn('"state":"done"', events[-1][2])
        self.assertTrue(all(seq is not None for seq, _name, _data in events))

    def test_failed_import_streams_error_then_done(self) -> None:
        self.runner.transport = FakeLichess([], users=()).transport()
        import_id = self.c.post("/api/imports", json={"platform": "lichess", "username": "ghost"}).json()["import_id"]
        snap = self._wait(import_id)
        self.assertEqual(snap["state"], "failed")
        self.assertEqual(snap["error"], {"code": "user_not_found",
                                         "message": "그 아이디의 공개 게임을 찾지 못했어요."})
        # Attaching to a finished import gives the snapshot (with the error) and done.
        events = sse_events(self.c.get(f"/api/imports/{import_id}/events").text)
        self.assertEqual([name for _seq, name, _data in events], ["snapshot", "done"])
        # Replaying from the start gives error → done in that order.
        events = sse_events(self.c.get(f"/api/imports/{import_id}/events",
                                       headers={"Last-Event-ID": "0"}).text)
        self.assertEqual([name for _seq, name, _data in events][-2:], ["error", "done"])

    def test_accounts_list_and_delete(self) -> None:
        months = {"2024-01": [chesscom_game("u1"), chesscom_game("u2")]}
        self.runner.transport = FakeChesscom(months).transport()
        import_id = self.c.post("/api/imports", json={"platform": "chesscom", "username": "Alice"}).json()["import_id"]
        self.assertEqual(self._wait(import_id)["state"], "done")

        listed = self.c.get("/api/accounts").json()["accounts"]
        self.assertEqual(len(listed), 1)
        self.assertEqual({k: listed[0][k] for k in ("platform", "username", "games")},
                         {"platform": "chesscom", "username": "Alice", "games": 2})
        self.assertEqual(set(listed[0]), {"platform", "username", "added_at", "last_import_at",
                                          "fetched_from", "fetched_until", "games"})
        self.assertEqual(listed[0]["fetched_from"], 1_704_067_200)               # 2024-01-01 00:00 UTC
        self.assertGreaterEqual(listed[0]["last_import_at"], listed[0]["fetched_until"])
        self.assertIsNotNone(listed[0]["last_import_at"])

        self.assertEqual(self.c.delete("/api/accounts/chesscom/ALICE").json(), {"removed": True})
        self.assertEqual(self.c.delete("/api/accounts/chesscom/alice").json(), {"removed": False})
        self.assertEqual(self.c.get("/api/accounts").json(), {"accounts": []})
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM games"), 2)            # games stay
        self.assertEqual(self.c.delete("/api/accounts/fics/alice").status_code, 400)
        self.assertEqual(self.c.delete("/api/accounts/lichess/a").json()["code"], "bad_username")

    def test_delete_cancels_a_running_import_of_that_account(self) -> None:
        self.runner.transport = FakeLichess([], hold=forever).transport()
        import_id = self.c.post("/api/imports", json={"platform": "lichess", "username": "alice"}).json()["import_id"]
        self.assertEqual(self.c.delete("/api/accounts/lichess/alice").json(), {"removed": False})
        self.assertEqual(self.c.get(f"/api/imports/{import_id}").json()["state"], "cancelled")

    def test_unknown_import_is_404(self) -> None:
        for method, path in (("get", "/api/imports/imp_nope"), ("get", "/api/imports/imp_nope/events"),
                             ("post", "/api/imports/imp_nope/cancel")):
            r = getattr(self.c, method)(path)
            self.assertEqual(r.status_code, 404, path)
            self.assertEqual(r.json()["code"], "not_found")

    def test_cross_site_post_is_refused(self) -> None:
        r = self.c.post("/api/imports", json={"platform": "lichess", "username": "alice"},
                        headers={"sec-fetch-site": "cross-site"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.runner.all(), [])


class ImportLifespanTest(unittest.TestCase):
    def test_shutdown_cancels_running_imports_quickly(self) -> None:
        settings = fresh_settings()
        with patch_engines(FakeEngines()), mock.patch.dict(os.environ, NO_ENV_USER):
            client = TestClient(create_app(settings), base_url=BASE_URL)
            client.__enter__()
            runner = client.app.state.tutor.imports
            runner.transport = FakeLichess([], hold=forever).transport()
            import_id = client.post("/api/imports", json={"platform": "lichess", "username": "alice"}).json()["import_id"]
            handle = runner.get(import_id)
            started = time.monotonic()
            client.__exit__(None, None, None)
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, 5.0)
        self.assertEqual(handle.state, "cancelled")
        self.assertTrue(handle.ring.closed)


class ImportStreamOrderTest(unittest.IsolatedAsyncioTestCase):
    """Stream order is checked by driving the generator directly (TestClient collects the whole response first)."""

    def setUp(self) -> None:
        fresh_settings()
        self.enterContext(mock.patch.dict(os.environ, NO_ENV_USER))

    async def test_snapshot_then_progress_then_done(self) -> None:
        gate = asyncio.Event()

        async def hold(_request) -> None:
            await gate.wait()

        games = [lichess_game("aaaaAAAA", created=CREATED), lichess_game("bbbbBBBB", created=CREATED + 1)]
        runner = ImportRunner(transport=FakeLichess(games, hold=hold).transport())
        try:
            handle = runner.start("lichess", "alice")
            events = imports_api._import_events(handle, None)
            name, snapshot, seq = await events.__anext__()
            self.assertEqual(name, "snapshot")
            self.assertIn(snapshot["state"], ("queued", "running"))
            gate.set()
            rest = [event async for event in events]
            names = [event.name for event in rest]
            self.assertEqual(names[-1], "done")
            self.assertIn("progress", names)
            self.assertNotIn("error", names)
            self.assertEqual(rest[-1].data["state"], "done")
            self.assertEqual((rest[-1].data["inserted"], rest[-1].data["done"]), (2, 2))
            seqs = [event.seq for event in rest]
            self.assertEqual(seqs, sorted(seqs))
            self.assertGreater(seqs[0], seq)

            # Reconnecting (Last-Event-ID) gets only what came after.
            replay = [event async for event in imports_api._import_events(handle, str(seqs[0]))]
            self.assertEqual([e.seq for e in replay], seqs[1:])

            # Asking for events beyond the buffer gives stream_gap → snapshot → done.
            gap = [event async for event in imports_api._import_events(handle, "99999")]
            self.assertEqual([e[0] for e in gap], ["error", "snapshot", "done"])
            self.assertEqual(gap[0][1]["code"], "stream_gap")
        finally:
            await runner.shutdown()

    async def test_second_import_on_the_same_platform_waits(self) -> None:
        gate = asyncio.Event()

        async def hold(_request) -> None:
            await gate.wait()

        runner = ImportRunner(transport=FakeLichess([], users=("alice", "bob"), hold=hold).transport())
        try:
            first = runner.start("lichess", "alice")
            await asyncio.sleep(0.05)
            second = runner.start("lichess", "bob")
            await asyncio.sleep(0.05)
            self.assertEqual((first.state, second.state), ("running", "queued"))
            self.assertIn("기다리는 중", second.phase_text)
            gate.set()
            await asyncio.gather(first.task, second.task)
            self.assertEqual((first.state, second.state), ("done", "done"))
            self.assertEqual({a["username"] for a in accounts.list_accounts()}, {"alice", "bob"})
        finally:
            await runner.shutdown()

    async def test_start_is_atomic_for_the_same_account(self) -> None:
        runner = ImportRunner(transport=FakeLichess([], hold=forever).transport())
        try:
            a = runner.start("lichess", "alice")
            b = runner.start("lichess", "Alice")
            self.assertIs(a, b)
            self.assertEqual(len(runner.all()), 1)
        finally:
            await runner.shutdown()


if __name__ == "__main__":
    unittest.main()

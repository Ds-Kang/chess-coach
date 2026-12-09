"""Automatic checks: `ImportRunner.sync` and `POST /api/accounts/sync`.

Saved accounts start new-games-only (`auto`) imports with a 5-minute `cooldown` (no HTTP request) and `running` reuse;
failed and hand-started imports count as checks. No network. One test clock drives both `jobs.imports.clock` and the
times `accounts` stores (`last_import_at`); it starts from now and only moves forward.
"""
from __future__ import annotations

import asyncio
import os
import time
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from tests.import_fakes import (
    CREATED,
    NO_ENV_USER,
    FakeChesscom,
    FakeLichess,
    SleepRecorder,
    both_transport,
    chesscom_game,
    forever,
    lichess_game,
)
from tests.api_harness import fresh_settings, open_client

from chess_tutor import db  # noqa: E402
from chess_tutor.importers import accounts, chesscom_api, lichess_api  # noqa: E402
from chess_tutor.jobs import imports as imports_mod  # noqa: E402
from chess_tutor.jobs.imports import SYNC_COOLDOWN_S, ImportRunner  # noqa: E402

def _month(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m")


def _month_start(ts: int) -> int:
    d = datetime.fromtimestamp(ts, timezone.utc)
    return int(datetime(d.year, d.month, 1, tzinfo=timezone.utc).timestamp())


class SyncRunnerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.enterContext(mock.patch.dict(os.environ, NO_ENV_USER))
        self.now = int(time.time())
        self.enterContext(mock.patch.object(imports_mod, "clock", lambda: self.now))
        # `accounts` stamps `last_import_at` itself. On real time, a registration slower than a second puts it ahead
        # of the test clock, and a check due after `SYNC_COOLDOWN_S + 1` falls in the cooldown.
        self.enterContext(mock.patch.object(accounts, "time", SimpleNamespace(time=lambda: self.now)))
        self.runner = ImportRunner()

    async def asyncTearDown(self) -> None:
        await self.runner.shutdown()

    async def _finish(self, *handles) -> None:
        await asyncio.gather(*(h.task for h in handles), return_exceptions=True)

    def _fakes(self) -> tuple[FakeLichess, FakeChesscom]:
        start = _month_start(self.now)
        self.this_month = _month(self.now)
        earlier = _month(start - 86_400)
        lichess = FakeLichess([lichess_game("aaaaAAAA", created=CREATED)])
        chesscom = FakeChesscom({
            earlier: [chesscom_game("old1", end_time=start - 5 * 86_400)],
            self.this_month: [chesscom_game("cur1", end_time=max(start + 60, self.now - 7200))],
        })
        self.runner.transport = both_transport(lichess, chesscom)
        return lichess, chesscom

    async def _register(self) -> tuple[FakeLichess, FakeChesscom]:
        """First registration: both accounts are fetched once from the start (the usual import)."""
        lichess, chesscom = self._fakes()
        first = [self.runner.start("lichess", "Alice"), self.runner.start("chesscom", "alice")]
        await self._finish(*first)
        self.assertEqual([h.state for h in first], ["done", "done"])
        self.assertEqual([h.auto for h in first], [False, False])
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM games"), 3)
        return lichess, chesscom

    async def test_sync_starts_incremental_imports_and_inserts_only_new_games(self) -> None:
        lichess, chesscom = await self._register()
        # Each site has one new game, and the cooldown has passed.
        lichess.games.append(lichess_game("bbbbBBBB", created=self.now * 1000))
        chesscom.months[self.this_month].append(chesscom_game("cur2", end_time=self.now + 60))
        self.now += SYNC_COOLDOWN_S + 1
        lichess.requests.clear()
        chesscom.requests.clear()

        result = await self.runner.sync()
        self.assertEqual([(r["platform"], r["username"], r["reason"]) for r in result],
                         [("chesscom", "alice", None), ("lichess", "Alice", None)])
        self.assertTrue(all(r["import_id"] for r in result))
        self.assertTrue(all(r["state"] in ("queued", "running") for r in result))
        self.assertTrue(all(r["last_checked_at"] == self.now for r in result))
        handles = [self.runner.get(r["import_id"]) for r in result]
        self.assertTrue(all(h.auto and not h.full for h in handles))
        await self._finish(*handles)

        self.assertEqual([(h.state, h.inserted) for h in handles], [("done", 1), ("done", 1)])
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM games"), 5)
        # New games only: Lichess from `since`, Chess.com does not request last month again once fully fetched.
        self.assertEqual(len(lichess.requests), 1)
        self.assertEqual(lichess.requests[0].url.params.get("since"), str(CREATED))
        self.assertEqual(chesscom.month_requests(), [self.this_month])

    async def test_second_sync_within_the_cooldown_makes_no_request(self) -> None:
        lichess, chesscom = await self._register()
        self.now += SYNC_COOLDOWN_S - 1
        lichess.requests.clear()
        chesscom.requests.clear()
        result = await self.runner.sync()
        self.assertEqual([(r["state"], r["import_id"], r["reason"]) for r in result],
                         [("skipped", None, "cooldown")] * 2)
        self.assertTrue(all(r["last_checked_at"] is not None for r in result))
        await asyncio.sleep(0.05)
        self.assertEqual((lichess.requests, chesscom.requests), ([], []))
        self.assertTrue(all(not h.live for h in self.runner.all()))

    async def test_forced_sync_skips_the_cooldown(self) -> None:
        await self._register()
        self.now += SYNC_COOLDOWN_S - 1
        result = await self.runner.sync(force=True)
        self.assertTrue(all(r["reason"] is None and r["import_id"] for r in result))

    async def test_sync_after_a_restart_respects_the_last_import_time(self) -> None:
        lichess, chesscom = await self._register()
        await self.runner.shutdown()
        self.runner = ImportRunner(transport=both_transport(lichess, chesscom))      # a fresh server with empty memory
        lichess.requests.clear()
        chesscom.requests.clear()
        result = await self.runner.sync()
        self.assertEqual([r["reason"] for r in result], ["cooldown", "cooldown"])
        self.assertEqual((lichess.requests, chesscom.requests), ([], []))

    async def test_running_import_is_reported_with_its_id(self) -> None:
        _lichess, chesscom = await self._register()
        self.now += SYNC_COOLDOWN_S + 1
        self.runner.transport = both_transport(FakeLichess([], hold=forever), chesscom)
        manual = self.runner.start("lichess", "alice")
        result = {r["platform"]: r for r in await self.runner.sync()}
        self.assertEqual((result["lichess"]["reason"], result["lichess"]["import_id"]), ("running", manual.id))
        self.assertIn(result["lichess"]["state"], ("queued", "running"))
        self.assertFalse(manual.auto)                         # a manual start stays manual
        self.assertEqual(len([h for h in self.runner.all() if h.live and h.platform == "lichess"]), 1)

    async def test_failed_auto_check_still_sets_the_cooldown(self) -> None:
        lichess, chesscom = await self._register()
        cursor_before = accounts.load_cursor("lichess", "alice")
        self.now += SYNC_COOLDOWN_S + 1
        lichess.statuses = [429, 429]                         # back off and retry → 429 again → rate_limited
        chesscom.script = {"/pub/player/alice/games/archives": [503, 503, 503, 503, 503]}
        sleeps = SleepRecorder()

        with mock.patch.object(lichess_api, "sleep", sleeps), mock.patch.object(chesscom_api, "sleep", sleeps):
            result = await self.runner.sync()
            handles = [self.runner.get(r["import_id"]) for r in result]
            await self._finish(*handles)
        self.assertEqual([h.state for h in handles], ["failed", "failed"])
        self.assertEqual({h.error["code"] for h in handles if h.error}, {"rate_limited", "upstream"})
        self.assertEqual(accounts.load_cursor("lichess", "alice"), cursor_before)   # cursor unchanged

        lichess.requests.clear()
        chesscom.requests.clear()
        self.now += 10
        again = await self.runner.sync()
        self.assertEqual([r["reason"] for r in again], ["cooldown", "cooldown"])
        self.assertEqual((lichess.requests, chesscom.requests), ([], []))
        self.now += SYNC_COOLDOWN_S
        later = await self.runner.sync()
        self.assertEqual([r["reason"] for r in later], [None, None])
        await self._finish(*(self.runner.get(r["import_id"]) for r in later))

    async def test_manual_import_counts_as_a_check(self) -> None:
        lichess, _chesscom = await self._register()
        self.now += SYNC_COOLDOWN_S + 1
        lichess.statuses = [503]                              # a failed manual import still counts as a check
        manual = self.runner.start("lichess", "alice")
        await self._finish(manual)
        self.assertEqual(manual.state, "failed")
        lichess.requests.clear()
        result = {r["platform"]: r for r in await self.runner.sync()}
        self.assertEqual(result["lichess"]["reason"], "cooldown")
        self.assertEqual(result["lichess"]["last_checked_at"], self.now)
        self.assertIsNone(result["chesscom"]["reason"])       # the other account's cooldown has passed
        self.assertEqual(lichess.requests, [])
        await self._finish(self.runner.get(result["chesscom"]["import_id"]))

    async def test_account_deleted_during_sync_is_not_resurrected(self) -> None:
        lichess, chesscom = await self._register()
        self.now += SYNC_COOLDOWN_S + 1
        lichess.requests.clear()
        chesscom.requests.clear()
        real_targets = accounts.sync_targets

        def targets_then_delete() -> list[dict]:
            rows = real_targets()                          # the DELETE finished after the list was read
            accounts.remove_account("lichess", "alice")
            return rows

        with mock.patch.object(accounts, "sync_targets", targets_then_delete):
            result = {r["platform"]: r for r in await self.runner.sync()}
        gone = self.runner.get(result["lichess"]["import_id"])
        await self._finish(gone, self.runner.get(result["chesscom"]["import_id"]))
        self.assertEqual((gone.state, gone.error, gone.auto), ("cancelled", None, True))
        self.assertEqual(lichess.requests, [])                 # stopped without a single request
        self.assertFalse(accounts.account_exists("lichess", "alice"))
        self.assertEqual([a["platform"] for a in accounts.list_accounts()], ["chesscom"])
        self.assertEqual(accounts.load_cursor("lichess", "alice"), {})

    async def test_sync_reports_the_last_outcome(self) -> None:
        lichess, chesscom = await self._register()
        rows = {r["platform"]: r for r in await self.runner.sync()}       # cooldown: reports the registration result
        self.assertEqual((rows["lichess"]["last_state"], rows["lichess"]["last_new"]), ("done", 1))
        self.now += SYNC_COOLDOWN_S + 1
        lichess.statuses = [503]
        lichess.games.append(lichess_game("bbbbBBBB", created=self.now * 1000))
        started = await self.runner.sync()
        await self._finish(*(self.runner.get(r["import_id"]) for r in started))
        self.now += 5
        rows = {r["platform"]: r for r in await self.runner.sync()}
        self.assertEqual([r["reason"] for r in rows.values()], ["cooldown", "cooldown"])
        self.assertEqual((rows["lichess"]["last_state"], rows["lichess"]["last_new"]), ("failed", 0))
        self.assertEqual((rows["chesscom"]["last_state"], rows["chesscom"]["last_new"]), ("done", 0))
        # After a server restart the result is unknown: done if it ever ran to the end (game count unknown).
        await self.runner.shutdown()
        self.runner = ImportRunner(transport=both_transport(lichess, chesscom))
        rows = {r["platform"]: r for r in await self.runner.sync()}
        self.assertEqual((rows["lichess"]["last_state"], rows["lichess"]["last_new"]), ("done", None))

    async def test_no_saved_accounts_gives_an_empty_list(self) -> None:
        self.assertEqual(await self.runner.sync(), [])


class SyncApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = fresh_settings()
        self.c = open_client(self, self.settings, patches=(mock.patch.dict(os.environ, NO_ENV_USER),))
        self.runner: ImportRunner = self.c.app.state.tutor.imports

    def test_empty(self) -> None:
        self.assertEqual(self.c.post("/api/accounts/sync").json(), {"accounts": []})

    def test_auto_flag_and_manual_takeover(self) -> None:
        accounts.add_account("lichess", "Alice")             # saved account (never fetched yet)
        self.runner.transport = FakeLichess([], hold=forever).transport()
        [row] = self.c.post("/api/accounts/sync").json()["accounts"]
        self.assertEqual(set(row), {"platform", "username", "state", "import_id", "reason", "last_checked_at",
                                    "last_state", "last_new"})
        self.assertEqual((row["last_state"], row["last_new"]), (None, None))         # no finished check
        self.assertEqual((row["platform"], row["username"], row["reason"]), ("lichess", "Alice", None))
        snap = self.c.get(f"/api/imports/{row['import_id']}").json()
        self.assertTrue(snap["auto"])
        self.assertFalse(snap["full"])

        # Calling again returns the running one's id (checked before the cooldown).
        [again] = self.c.post("/api/accounts/sync").json()["accounts"]
        self.assertEqual((again["reason"], again["import_id"]), ("running", row["import_id"]))

        # A manual press gets the same id, and that import becomes manual (shown with a progress bar).
        manual = self.c.post("/api/imports", json={"platform": "lichess", "username": "alice"}).json()
        self.assertEqual(manual["import_id"], row["import_id"])
        self.assertFalse(self.c.get(f"/api/imports/{row['import_id']}").json()["auto"])

    def test_cross_site_sync_is_refused(self) -> None:
        accounts.add_account("lichess", "Alice")
        r = self.c.post("/api/accounts/sync", headers={"sec-fetch-site": "cross-site"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.runner.all(), [])


if __name__ == "__main__":
    unittest.main()

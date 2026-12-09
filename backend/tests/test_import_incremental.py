"""Ranges already fetched are not requested again: the range record, second-import request counts, games played today,
failures and cancels never extending the range, full refetch, and adding the columns to an old DB.

No network (the fake server counts requests); time is fixed by swapping `jobs.imports.clock`.
"""
from __future__ import annotations

import asyncio
import os
import threading
import unittest
from datetime import datetime, timezone
from unittest import mock

from tests.import_fakes import (
    CREATED,
    NO_ENV_USER,
    FakeChesscom,
    FakeLichess,
    SleepRecorder,
    chesscom_game,
    chesscom_month_path,
    lichess_game,
)
from tests.api_harness import fresh_settings

from chess_tutor import db  # noqa: E402
from chess_tutor.importers import accounts, chesscom_api, chesscom_local  # noqa: E402
from chess_tutor.jobs import imports as imports_mod  # noqa: E402
from chess_tutor.jobs.imports import ImportRunner  # noqa: E402

ARCHIVES = "/pub/player/alice/games/archives"
HOUR = 3600
DAY = 24 * HOUR


def _ts(*args: int) -> int:
    return int(datetime(*args, tzinfo=timezone.utc).timestamp())


NOW = _ts(2026, 3, 10, 12)        # noon, March 10 (UTC)


def _fetched_range(platform: str, username: str) -> tuple[int | None, int | None]:
    """`(fetched_from, fetched_until)` as `GET /api/accounts` lists it; `(None, None)` without the account."""
    for account in accounts.list_accounts():
        if account["platform"] == platform and account["username"].lower() == username:
            return account["fetched_from"], account["fetched_until"]
    return None, None


class _RunnerCase(unittest.IsolatedAsyncioTestCase):
    platform = "chesscom"

    def setUp(self) -> None:
        fresh_settings()
        self.enterContext(mock.patch.dict(os.environ, NO_ENV_USER))
        self.runner: ImportRunner | None = None
        self.now = NOW
        self.enterContext(mock.patch.object(imports_mod, "clock", lambda: self.now))

    async def asyncTearDown(self) -> None:
        if self.runner is not None:
            await self.runner.shutdown()

    async def _run(self, fake, *, at: int | None = None, full: bool = False, username: str = "Alice"):
        if at is not None:
            self.now = at
        if self.runner is not None:
            await self.runner.shutdown()
        self.runner = ImportRunner(transport=fake.transport())
        handle = self.runner.start(self.platform, username, full=full)
        await asyncio.gather(handle.task, return_exceptions=True)
        return handle


class ChesscomIncrementalTest(_RunnerCase):
    platform = "chesscom"

    def _fake(self) -> FakeChesscom:
        return FakeChesscom({
            "2025-12": [chesscom_game("d1", end_time=_ts(2025, 12, 3))],
            "2026-01": [chesscom_game("j1", end_time=_ts(2026, 1, 9)),
                        chesscom_game("j2", end_time=_ts(2026, 1, 31, 23, 50))],
            "2026-02": [chesscom_game("f1", end_time=_ts(2026, 2, 14))],
            "2026-03": [chesscom_game("m1", end_time=_ts(2026, 3, 2)),
                        chesscom_game("m2", end_time=NOW - 2 * HOUR)],
        })

    async def test_first_import_records_the_range(self) -> None:
        fake = self._fake()
        handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(fake.month_requests(), ["2025-12", "2026-01", "2026-02", "2026-03"])
        self.assertEqual(handle.inserted, 6)
        self.assertEqual(_fetched_range("chesscom", "alice"), (_ts(2025, 12, 1), NOW))
        [account] = accounts.list_accounts()
        self.assertEqual((account["fetched_from"], account["fetched_until"]), (_ts(2025, 12, 1), NOW))
        # Every month but the current one is closed (February ended more than a day ago). For the current month only the
        # time it was read in full is recorded.
        self.assertEqual(accounts.load_cursor("chesscom", "alice"),
                         {"months_done": ["2025-12", "2026-01", "2026-02"], "partial": {"2026-03": NOW}})

    async def test_second_import_asks_only_for_the_current_month_and_picks_up_today(self) -> None:
        fake = self._fake()
        await self._run(fake)
        fake.requests.clear()
        # Evening of the same day: one more game was played meanwhile.
        fake.months["2026-03"].append(chesscom_game("m3", end_time=NOW + 3 * HOUR))
        handle = await self._run(fake, at=NOW + 5 * HOUR)
        self.assertEqual(handle.state, "done", handle.error)
        # One list call + the current month once. The closed months (Dec, Jan, Feb) were never requested.
        self.assertEqual(fake.requests, [ARCHIVES, chesscom_month_path("2026-03")])
        # m1 (March 2) is inside the fetched period, so it is not read. m2 (2 hours before the fetch) is inside the
        # late-game margin (one day), so it is read again and skipped as a duplicate. Only the new game m3 goes in.
        self.assertEqual((handle.total, handle.inserted, handle.skipped), (1, 1, 1))
        self.assertIsNotNone(db.query_one("SELECT id FROM games WHERE id='chesscom:m3'"))
        self.assertEqual(_fetched_range("chesscom", "alice"), (_ts(2025, 12, 1), NOW + 5 * HOUR))

    async def test_previous_month_is_fetched_once_more_only_right_after_it_ends(self) -> None:
        fake = self._fake()
        # First fetch early on March 1: February ended less than a day ago.
        first = _ts(2026, 3, 1, 6)
        await self._run(fake, at=first)
        self.assertEqual(accounts.load_cursor("chesscom", "alice"),
                         {"months_done": ["2025-12", "2026-01"], "partial": {"2026-02": first, "2026-03": first}})
        fake.requests.clear()
        # A February game showed up late. The next import fetches February once more and records it as closed.
        fake.months["2026-02"].append(chesscom_game("f2", end_time=_ts(2026, 2, 28, 23, 59)))
        handle = await self._run(fake, at=_ts(2026, 3, 5))
        self.assertEqual(fake.month_requests(), ["2026-02", "2026-03"])
        self.assertEqual(handle.inserted, 1)
        self.assertIn("2026-02", accounts.load_cursor("chesscom", "alice")["months_done"])
        fake.requests.clear()
        await self._run(fake, at=_ts(2026, 3, 6))
        self.assertEqual(fake.month_requests(), ["2026-03"])

    async def test_failed_import_does_not_move_the_range(self) -> None:
        fake = self._fake()
        await self._run(fake)
        before = accounts.list_accounts()[0]
        fake.script = {chesscom_month_path("2026-03"): [503] * 4}
        with mock.patch.object(chesscom_api, "sleep", SleepRecorder()):
            handle = await self._run(fake, at=NOW + DAY)
        self.assertEqual((handle.state, handle.error["code"]), ("failed", "upstream"))
        after = accounts.list_accounts()[0]
        self.assertEqual((after["fetched_from"], after["fetched_until"], after["last_import_at"]),
                         (before["fetched_from"], before["fetched_until"], before["last_import_at"]))

    async def test_failed_first_import_records_no_range(self) -> None:
        fake = self._fake()
        fake.script = {chesscom_month_path("2026-03"): [503] * 4}
        with mock.patch.object(chesscom_api, "sleep", SleepRecorder()):
            handle = await self._run(fake)
        self.assertEqual(handle.state, "failed")
        self.assertEqual(_fetched_range("chesscom", "alice"), (None, None))
        # Months stored in full remain as the resume point — importing again does not request them.
        fake.script = {}
        fake.requests.clear()
        handle = await self._run(fake, at=NOW + HOUR)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(fake.month_requests(), ["2026-03"])
        self.assertEqual(_fetched_range("chesscom", "alice"), (_ts(2025, 12, 1), NOW + HOUR))

    async def test_full_refetch_asks_for_every_month_and_keeps_the_record(self) -> None:
        fake = self._fake()
        await self._run(fake)
        fake.requests.clear()
        handle = await self._run(fake, at=NOW + HOUR, full=True)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertTrue(handle.full)
        self.assertTrue(handle.snapshot()["full"])
        self.assertEqual(fake.month_requests(), ["2025-12", "2026-01", "2026-02", "2026-03"])
        self.assertEqual((handle.inserted, handle.skipped), (0, 6))
        self.assertEqual(_fetched_range("chesscom", "alice"), (_ts(2025, 12, 1), NOW + HOUR))
        self.assertEqual(accounts.load_cursor("chesscom", "alice"),
                         {"months_done": ["2025-12", "2026-01", "2026-02"], "partial": {"2026-03": NOW + HOUR}})

    async def test_missing_month_is_requested_again_and_not_counted_as_fetched(self) -> None:
        """A listed month that 404s once does not lose its games for good."""
        fake = self._fake()
        fake.script = {chesscom_month_path("2026-01"): [404]}
        with self.assertLogs("chess_tutor.jobs.imports", "WARNING"):
            handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(handle.inserted, 4)                             # the two January games are missing
        # The fetched period stops before the failed month (January). January is recorded nowhere.
        self.assertEqual(_fetched_range("chesscom", "alice"), (_ts(2025, 12, 1), _ts(2026, 1, 1)))
        self.assertNotIn("2026-01", accounts.load_cursor("chesscom", "alice")["months_done"])

        fake.requests.clear()
        handle = await self._run(fake, at=NOW + HOUR)
        self.assertEqual(handle.state, "done", handle.error)
        # January is requested again (not skipped) and both games go in. December and February, stored in full, are not.
        self.assertEqual(fake.month_requests(), ["2026-01", "2026-03"])
        self.assertEqual(handle.inserted, 2)
        self.assertIsNotNone(db.query_one("SELECT id FROM games WHERE id='chesscom:j1'"))
        self.assertIsNotNone(db.query_one("SELECT id FROM games WHERE id='chesscom:j2'"))
        self.assertEqual(_fetched_range("chesscom", "alice"), (_ts(2025, 12, 1), NOW + HOUR))
        self.assertIn("2026-01", accounts.load_cursor("chesscom", "alice")["months_done"])

    async def test_gone_month_is_never_requested_again(self) -> None:
        """A 410 month counts as fetched and is not requested again, not even by a full re-fetch; logged once."""
        fake = self._fake()
        fake.script = {chesscom_month_path("2026-01"): [410]}
        with self.assertLogs("chess_tutor.jobs.imports", "WARNING") as logs:
            handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(len([r for r in logs.records if "410" in r.getMessage()]), 1)
        self.assertEqual(handle.inserted, 4)
        # Not a gap: the fetched range runs to now, as for a finished month.
        self.assertEqual(_fetched_range("chesscom", "alice"), (_ts(2025, 12, 1), NOW))
        self.assertEqual(accounts.load_cursor("chesscom", "alice"),
                         {"months_done": ["2025-12", "2026-02"], "partial": {"2026-03": NOW}, "gone": ["2026-01"]})

        fake.requests.clear()
        with self.assertNoLogs("chess_tutor.jobs.imports", "WARNING"):
            handle = await self._run(fake, at=NOW + HOUR)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(fake.month_requests(), ["2026-03"])

        fake.requests.clear()
        handle = await self._run(fake, at=NOW + 2 * HOUR, full=True)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(fake.month_requests(), ["2025-12", "2026-02", "2026-03"])
        self.assertEqual(accounts.load_cursor("chesscom", "alice")["gone"], ["2026-01"])

    async def test_gone_archive_list_fails_as_upstream(self) -> None:
        fake = self._fake()
        fake.script = {ARCHIVES: [410]}
        handle = await self._run(fake)
        self.assertEqual((handle.state, handle.error["code"]), ("failed", "upstream"))
        self.assertEqual(fake.requests, [ARCHIVES])


class LichessIncrementalTest(_RunnerCase):
    platform = "lichess"

    async def test_range_and_since(self) -> None:
        games = [lichess_game("aaaaAAAA", created=CREATED), lichess_game("bbbbBBBB", created=CREATED + 5000)]
        fake = FakeLichess(games)
        handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertNotIn("since", fake.requests[0].url.params)
        self.assertEqual(_fetched_range("lichess", "alice"), (CREATED // 1000, NOW))

        # A game played after that. The next request asks only from since (earlier dates are not requested).
        games.append(lichess_game("ccccCCCC", created=(NOW + HOUR) * 1000))
        handle = await self._run(fake, at=NOW + 2 * HOUR)
        self.assertEqual(len(fake.requests), 2)
        self.assertEqual(fake.requests[1].url.params["since"], str(CREATED + 5000))
        self.assertEqual(handle.inserted, 1)
        self.assertEqual(_fetched_range("lichess", "alice"), (CREATED // 1000, NOW + 2 * HOUR))

    async def test_failure_does_not_move_the_range(self) -> None:
        fake = FakeLichess([lichess_game("aaaaAAAA")])
        await self._run(fake)
        fake.statuses = [503]
        handle = await self._run(fake, at=NOW + DAY)
        self.assertEqual((handle.state, handle.error["code"]), ("failed", "upstream"))
        self.assertEqual(_fetched_range("lichess", "alice"), (CREATED // 1000, NOW))

    async def test_full_refetch_ignores_since_but_never_moves_the_cursor_back(self) -> None:
        fake = FakeLichess([lichess_game("aaaaAAAA", created=CREATED)])
        await self._run(fake)
        accounts.save_cursor("lichess", "alice", {"since_ms": CREATED + 99_000})
        handle = await self._run(fake, at=NOW + HOUR, full=True)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertNotIn("since", fake.requests[-1].url.params)
        self.assertEqual(accounts.load_cursor("lichess", "alice"), {"since_ms": CREATED + 99_000})
        self.assertEqual(_fetched_range("lichess", "alice"), (CREATED // 1000, NOW + HOUR))


OLD_ACCOUNTS_DDL = """CREATE TABLE accounts (
  platform TEXT NOT NULL, username TEXT NOT NULL, username_lc TEXT NOT NULL,
  added_at INTEGER, last_import_at INTEGER, cursor_json TEXT,
  PRIMARY KEY (platform, username_lc))"""


class MigrationTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.enterContext(mock.patch.dict(os.environ, NO_ENV_USER))

    def _old_database(self) -> None:
        """A DB from before the fetched-period columns: one Chess.com account imported in full, one Lichess account
        stopped halfway."""
        db.init_db()
        with db.write() as conn:
            conn.execute("DROP TABLE accounts")
            conn.execute(OLD_ACCOUNTS_DDL)
            conn.execute("INSERT INTO accounts VALUES ('chesscom','Alice','alice',1,?,?)",
                         (NOW - DAY, '{"months_done": ["2025-12", "2026-01"]}'))
            conn.execute("INSERT INTO accounts VALUES ('lichess','Alice','alice',1,NULL,'{\"since_ms\": 5}')")
        chesscom_local.insert_game(chesscom_local.parse_game(chesscom_game("old1", end_time=_ts(2025, 12, 3)),
                                                             me={"alice"}))
        chesscom_local.insert_game(chesscom_local.parse_game(chesscom_game("old2", end_time=_ts(2026, 2, 3)),
                                                             me={"alice"}))

    def test_old_database_gets_the_columns_once_with_backfill(self) -> None:
        self._old_database()
        db.init_db()
        db.init_db()                                                     # the second call does nothing
        columns = [r["name"] for r in db.query("PRAGMA table_info(accounts)")]
        self.assertEqual(columns.count("fetched_from"), 1)
        self.assertEqual(columns.count("fetched_until"), 1)
        rows = {r["platform"]: r for r in accounts.list_accounts()}
        # Account imported in full: end = the old last_import_at, start = the earliest game.
        self.assertEqual((rows["chesscom"]["fetched_from"], rows["chesscom"]["fetched_until"]),
                         (_ts(2025, 12, 3), NOW - DAY))
        # An account never imported to the end has no period.
        self.assertEqual((rows["lichess"]["fetched_from"], rows["lichess"]["fetched_until"]), (None, None))

    def test_concurrent_init_does_not_fail(self) -> None:
        self._old_database()
        db.close()
        errors: list[BaseException] = []

        def worker() -> None:
            try:
                db.init_db()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
            finally:
                db.close()

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual([r["name"] for r in db.query("PRAGMA table_info(accounts)")].count("fetched_until"), 1)

    async def test_migrated_chesscom_account_skips_only_recorded_months(self) -> None:
        self._old_database()
        db.init_db()
        fake = FakeChesscom({
            "2025-12": [chesscom_game("old1", end_time=_ts(2025, 12, 3))],
            "2026-01": [],
            "2026-02": [chesscom_game("old2", end_time=_ts(2026, 2, 3))],
            "2026-03": [chesscom_game("new1", end_time=NOW - HOUR)],
        })
        with mock.patch.object(imports_mod, "clock", lambda: NOW):
            runner = ImportRunner(transport=fake.transport())
            handle = runner.start("chesscom", "alice")
            await asyncio.gather(handle.task, return_exceptions=True)
            await runner.shutdown()
        self.assertEqual(handle.state, "done", handle.error)
        # The migrated record does not count its last month (February) as complete (it may have been a 404), so it is
        # fetched once more; the recorded December and January are not requested.
        self.assertEqual(fake.month_requests(), ["2026-02", "2026-03"])
        self.assertEqual(handle.inserted, 1)
        fake.requests.clear()
        with mock.patch.object(imports_mod, "clock", lambda: NOW + HOUR):
            runner = ImportRunner(transport=fake.transport())
            handle = runner.start("chesscom", "alice")
            await asyncio.gather(handle.task, return_exceptions=True)
            await runner.shutdown()
        self.assertEqual(fake.month_requests(), ["2026-03"])

    def test_account_table_missing_entirely_is_still_created(self) -> None:
        db.init_db()
        with db.write() as conn:
            conn.execute("DROP TABLE accounts")
        db.init_db()
        columns = {r["name"] for r in db.query("PRAGMA table_info(accounts)")}
        self.assertTrue({"fetched_from", "fetched_until", "cursor_json"} <= columns)

if __name__ == "__main__":
    unittest.main()

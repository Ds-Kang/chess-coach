"""Chess.com username imports: archive list, months, inserts, skipping stored months, retries, cancel and resume.

No network (`httpx.MockTransport`); the fake server fails requests that leave api.chess.com.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

import httpx

from tests.import_fakes import NO_ENV_USER, FakeChesscom, SleepRecorder, chesscom_game, chesscom_month_path
from tests.api_harness import fresh_settings, ring_events

from chess_tutor import db  # noqa: E402
from chess_tutor.api.app import create_app  # noqa: E402
from chess_tutor.importers import accounts, chesscom_api  # noqa: E402
from chess_tutor.importers.remote import USER_AGENT  # noqa: E402
from chess_tutor.jobs.imports import ImportRunner  # noqa: E402

ARCHIVES = "/pub/player/alice/games/archives"


def _current_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


class ChesscomUrlTest(unittest.TestCase):
    def test_month_urls_must_have_the_archive_shape(self) -> None:
        self.assertEqual(chesscom_api.month_of("https://api.chess.com/pub/player/Alice/games/2024/05"),
                         ("https://api.chess.com/pub/player/alice/games/2024/05", "2024-05"))
        for bad in ("https://evil.example.com/pub/player/alice/games/2024/05",
                    "http://api.chess.com/pub/player/alice/games/2024/05",
                    "https://api.chess.com.evil.example/pub/player/alice/games/2024/05",
                    "https://api.chess.com/pub/player/alice/games/2024/13",
                    "https://api.chess.com/pub/player/alice/games/2024/05/pgn",
                    "https://api.chess.com/pub/player/../games/2024/05",
                    "https://api.chess.com/pub/player/alice/games/2024/05?next=https://evil.example",
                    "file:///etc/passwd"):
            self.assertIsNone(chesscom_api.month_of(bad), bad)

    def test_month_bounds_and_finality_wrap_the_year(self) -> None:
        now = datetime(2026, 1, 15, tzinfo=timezone.utc)
        self.assertEqual(chesscom_api.month_start("2025-12"), int(datetime(2025, 12, 1, tzinfo=timezone.utc).timestamp()))
        self.assertEqual(chesscom_api.month_end("2025-12"), int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()))
        # A closed month = a month that ended at least a day (LATE_S) ago.
        self.assertTrue(chesscom_api.month_is_final("2025-11", now))
        self.assertTrue(chesscom_api.month_is_final("2025-12", now))
        self.assertFalse(chesscom_api.month_is_final("2026-01", now))
        early = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)                  # noon on New Year's Day
        self.assertFalse(chesscom_api.month_is_final("2025-12", early))
        self.assertTrue(chesscom_api.month_is_final("2025-12", datetime(2026, 1, 2, tzinfo=timezone.utc)))

    def test_plan_skips_only_final_done_months(self) -> None:
        now = datetime(2026, 9, 27, tzinfo=timezone.utc)
        months = ("2024-02", "2024-01", "2026-08", "2026-09")
        urls = [f"https://api.chess.com/pub/player/alice/games/{m[:4]}/{m[5:]}" for m in months]
        with self.assertLogs("chess_tutor.importers.chesscom_api", "WARNING"):
            plan, already = chesscom_api.plan_months(urls + ["https://evil.example/x"],
                                                     {"2024-01", "2026-08", "2026-09"}, now=now)
        # The current month (September) is fetched even though it is recorded: it is not over yet. August is closed.
        self.assertEqual([m for _url, m in plan], ["2024-02", "2026-09"])
        self.assertEqual(already, 2)
        # A month with no record is fetched however old it is (so a month that 404'd or stopped halfway is not lost).
        plan, already = chesscom_api.plan_months(urls, set(), now=now)
        self.assertEqual([m for _url, m in plan], ["2024-01", "2024-02", "2026-08", "2026-09"])
        self.assertEqual(already, 0)
        # A month that answered 410 is skipped whether or not it is over.
        plan, already = chesscom_api.plan_months(urls, set(), now=now, gone={"2024-01", "2026-09"})
        self.assertEqual([m for _url, m in plan], ["2024-02", "2026-08"])
        self.assertEqual(already, 2)

    def test_user_agent_names_the_app_version_and_a_contact(self) -> None:
        product, _, comment = USER_AGENT.partition(" ")
        self.assertEqual(product, f"chess-coach/{create_app(fresh_settings()).version}")
        self.assertIn("+https://github.com/Ds-Kang/chess-coach)", comment)

    def test_partial_after(self) -> None:
        self.assertEqual(chesscom_api.partial_after({"2026-09": 100_000}, "2026-09"), 100_000 - chesscom_api.LATE_S)
        self.assertIsNone(chesscom_api.partial_after({"2026-09": 100_000}, "2026-08"))
        self.assertIsNone(chesscom_api.partial_after({"2026-09": "x"}, "2026-09"))
        self.assertIsNone(chesscom_api.partial_after({"2026-09": True}, "2026-09"))


class IngestMonthTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()

    def test_cancel_flag_stops_before_the_next_game(self) -> None:
        body = json.dumps({"games": [chesscom_game("u1"), chesscom_game("u2")]}).encode()
        flag = threading.Event()
        flag.set()
        result = chesscom_api.ingest_month(body, frozenset({"alice"}), flag)
        self.assertEqual((result.inserted, result.complete), (0, False))
        result = chesscom_api.ingest_month(body, frozenset({"alice"}), threading.Event())
        self.assertEqual((result.inserted, result.skipped, result.complete), (2, 0, True))

    def test_after_drops_games_that_ended_inside_the_fetched_range(self) -> None:
        body = json.dumps({"games": [chesscom_game("u1", end_time=1000), chesscom_game("u2", end_time=2000),
                                     chesscom_game("u3", end_time=3000)]}).encode()
        result = chesscom_api.ingest_month(body, frozenset({"alice"}), after=2000)
        # u1 and u2 are neither read nor counted. Only u3 goes in.
        self.assertEqual((result.inserted, result.skipped, result.complete), (1, 0, True))
        self.assertEqual([r["id"] for r in db.query("SELECT id FROM games")], ["chesscom:u3"])


class ChesscomRunnerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.enterContext(mock.patch.dict(os.environ, NO_ENV_USER))
        self.runner: ImportRunner | None = None

    async def asyncTearDown(self) -> None:
        if self.runner is not None:
            await self.runner.shutdown()

    async def _run(self, fake: FakeChesscom, username: str = "Alice"):
        if self.runner is not None:
            await self.runner.shutdown()
        self.runner = ImportRunner(transport=fake.transport())
        handle = self.runner.start("chesscom", username)
        await asyncio.gather(handle.task, return_exceptions=True)
        return handle

    def _fake(self, **kwargs) -> FakeChesscom:
        months = {
            "2024-01": [chesscom_game("u1"), chesscom_game("u2", white="bob", black="alice",
                                                           white_result="win", black_result="resigned")],
            "2024-02": [chesscom_game("u3")],
            _current_month(): [chesscom_game("u4")],
        }
        return FakeChesscom(months, **kwargs)

    async def test_archives_then_months_then_rows(self) -> None:
        fake = self._fake(extra_archive_urls=(
            "https://evil.example.com/pub/player/alice/games/2024/03",
            "https://api.chess.com/pub/player/alice/games/2024/13",
        ))
        with self.assertLogs("chess_tutor.importers.chesscom_api", "WARNING"):
            handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual((handle.phase, handle.done, handle.total), ("finish", 3, 3))
        self.assertEqual((handle.inserted, handle.skipped, handle.failed), (4, 0, 0))
        # One list call + three months. URLs of another shape (other host, month 13) were not called.
        self.assertEqual(fake.requests[0], ARCHIVES)
        self.assertEqual(fake.month_requests(), ["2024-01", "2024-02", _current_month()])

        rows = {r["id"]: r for r in db.query("SELECT id, my_color, result, termination FROM games")}
        self.assertEqual(len(rows), 4)
        self.assertEqual((rows["chesscom:u1"]["my_color"], rows["chesscom:u1"]["result"]), ("white", "win"))
        self.assertEqual((rows["chesscom:u2"]["my_color"], rows["chesscom:u2"]["result"],
                          rows["chesscom:u2"]["termination"]), ("black", "loss", "resign"))

        [account] = accounts.list_accounts()
        self.assertEqual((account["platform"], account["username"], account["games"]), ("chesscom", "Alice", 4))
        self.assertIsNotNone(account["last_import_at"])
        # The current month is not marked complete (games can arrive late). Only the time it was read in full is kept.
        cursor = accounts.load_cursor("chesscom", "alice")
        self.assertEqual(cursor["months_done"], ["2024-01", "2024-02"])
        self.assertEqual(list(cursor["partial"]), [_current_month()])

    async def test_reimport_skips_completed_months(self) -> None:
        fake = self._fake()
        await self._run(fake)
        fake.requests.clear()
        fake.months[_current_month()].append(chesscom_game("u5", end_time=int(time.time()) + 60))
        handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(fake.month_requests(), [_current_month()])
        # u4 (ended inside the fetched period) is not read. Only the new game u5 goes in.
        self.assertEqual((handle.total, handle.inserted, handle.skipped), (1, 1, 0))

    async def test_requests_use_our_user_agent_and_lowercase_path(self) -> None:
        seen: list[httpx.Request] = []
        fake = self._fake()
        inner = fake.handler

        async def spy(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return await inner(request)

        self.runner = ImportRunner(transport=httpx.MockTransport(spy))
        handle = self.runner.start("chesscom", "ALICE")
        await asyncio.gather(handle.task, return_exceptions=True)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertTrue(all(r.headers["user-agent"] == USER_AGENT for r in seen))
        self.assertEqual(seen[0].url.path, ARCHIVES)

    async def test_unknown_user_is_user_not_found(self) -> None:
        handle = await self._run(self._fake(), "nobody")
        self.assertEqual((handle.state, handle.error["code"]), ("failed", "user_not_found"))
        self.assertEqual(accounts.list_accounts(), [])

    async def test_429_honours_retry_after_then_backs_off(self) -> None:
        fake = self._fake(script={ARCHIVES: [httpx.Response(429, headers={"Retry-After": "7"}), 503]})
        sleeper = SleepRecorder()
        with mock.patch.object(chesscom_api, "sleep", sleeper):
            handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(sleeper.waits, [7.0, 4.0])
        # Report the wait so the screen does not look frozen.
        labels = [e.data["phase_text"] for e in ring_events(handle.ring) if e.name == "progress"]
        self.assertTrue(any("7초" in label for label in labels), labels)

    async def test_retry_after_is_capped(self) -> None:
        fake = self._fake(script={ARCHIVES: [httpx.Response(429, headers={"Retry-After": "600"})]})
        sleeper = SleepRecorder()
        with mock.patch.object(chesscom_api, "sleep", sleeper):
            await self._run(fake)
        self.assertEqual(sleeper.waits, [60.0])

    async def test_gives_up_after_four_tries(self) -> None:
        for status, code in ((429, "rate_limited"), (502, "upstream")):
            fake = self._fake(script={ARCHIVES: [status] * 4})
            sleeper = SleepRecorder()
            with mock.patch.object(chesscom_api, "sleep", sleeper):
                handle = await self._run(fake)
            self.assertEqual((handle.state, handle.error["code"]), ("failed", code))
            self.assertEqual(sleeper.waits, [2.0, 4.0, 8.0])
            self.assertEqual(fake.requests, [ARCHIVES] * 4)

    async def test_forbidden_is_upstream_without_retry(self) -> None:
        fake = self._fake(script={ARCHIVES: [403]})
        handle = await self._run(fake)
        self.assertEqual((handle.state, handle.error["code"]), ("failed", "upstream"))
        self.assertEqual(len(fake.requests), 1)

    async def test_network_error_is_network(self) -> None:
        async def broken(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        self.runner = ImportRunner(transport=httpx.MockTransport(broken))
        handle = self.runner.start("chesscom", "alice")
        await asyncio.gather(handle.task, return_exceptions=True)
        self.assertEqual((handle.state, handle.error["code"]), ("failed", "network"))

    async def test_missing_month_is_skipped_and_not_marked_done(self) -> None:
        fake = self._fake(script={chesscom_month_path("2024-01"): [404]})
        with self.assertLogs("chess_tutor.jobs.imports", "WARNING"):
            handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(handle.inserted, 2)
        self.assertEqual(accounts.load_cursor("chesscom", "alice")["months_done"], ["2024-02"])

    async def test_cancel_keeps_finished_months_and_resumes(self) -> None:
        current = _current_month()
        fake = self._fake(block={chesscom_month_path(current)})
        self.runner = ImportRunner(transport=fake.transport())
        handle = self.runner.start("chesscom", "alice")
        for _ in range(300):
            if chesscom_month_path(current) in fake.requests:
                break
            await asyncio.sleep(0.01)
        self.assertIn(chesscom_month_path(current), fake.requests)
        self.assertEqual(await self.runner.cancel(handle.id), "cancelled")
        self.assertTrue(handle.task.done())
        self.assertEqual([e.name for e in ring_events(handle.ring)][-1], "done")
        self.assertEqual(ring_events(handle.ring)[-1].data["state"], "cancelled")
        self.assertEqual(accounts.load_cursor("chesscom", "alice"), {"months_done": ["2024-01", "2024-02"]})
        self.assertIsNone(accounts.list_accounts()[0]["last_import_at"])

        fake.block.clear()
        fake.requests.clear()
        handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(fake.month_requests(), [current])


if __name__ == "__main__":
    unittest.main()

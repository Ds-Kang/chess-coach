"""Lichess username imports: NDJSON → `Game` mapping, filtering unfinished games, `since` resume, 404 and 429.

No network (`httpx.MockTransport`). Temporary DBs only.
"""
from __future__ import annotations

import asyncio
import json
import os
import unittest
from unittest import mock

import httpx

from tests.import_fakes import (
    CREATED,
    FROM_POSITION_FEN,
    FROM_POSITION_MOVES,
    NO_ENV_USER,
    REPETITION,
    FakeLichess,
    SleepRecorder,
    lichess_game,
)
from tests.api_harness import fresh_settings, ring_events

from chess_tutor import db  # noqa: E402
from chess_tutor.importers import accounts, lichess_api, plies_of, start_board_of  # noqa: E402
from chess_tutor.importers.remote import USER_AGENT  # noqa: E402
from chess_tutor.jobs import imports as imports_mod  # noqa: E402
from chess_tutor.jobs.imports import ImportRunner  # noqa: E402


class LichessMappingTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.enterContext(mock.patch.dict(os.environ, NO_ENV_USER))

    def test_standard_game_maps_every_column(self) -> None:
        game = lichess_api.parse_game(lichess_game("abcdEFGH"), me=frozenset({"alice"}))
        self.assertEqual(game.id, "lichess:abcdEFGH")
        self.assertEqual((game.source, game.source_id), ("lichess", "abcdEFGH"))
        self.assertEqual(game.url, "https://lichess.org/abcdEFGH")
        self.assertEqual(game.end_time, (CREATED + 300_000) // 1000)
        self.assertEqual((game.time_class, game.time_control, game.rated), ("blitz", "300+3", 1))
        self.assertEqual((game.white_name, game.black_name), ("Alice", "Bob"))
        self.assertEqual((game.white_rating, game.black_rating), (1500, 1480))
        self.assertEqual((game.my_color, game.result, game.termination), ("white", "win", "checkmate"))
        self.assertEqual(game.eco, "C23")
        self.assertEqual(game.opening_name, "Bishop's Opening: Scholar's Mate")
        self.assertEqual(game.opening_family, "Bishop's Opening")
        self.assertEqual((game.plies, game.analyzable), (7, 1))

    def test_result_is_my_pov_or_white_pov(self) -> None:
        raw = lichess_game("abcdEFGH")
        self.assertEqual(lichess_api.parse_game(raw, me=frozenset({"bob"})).result, "loss")
        not_mine = lichess_api.parse_game(raw, me=frozenset())
        self.assertIsNone(not_mine.my_color)
        self.assertEqual(not_mine.result, "win")               # white's side

    def test_speed_to_time_class(self) -> None:
        cases = {"ultraBullet": "bullet", "bullet": "bullet", "blitz": "blitz", "rapid": "rapid",
                 "classical": "classical", "correspondence": "daily"}
        for speed, expected in cases.items():
            game = lichess_api.parse_game(lichess_game("abcdEFGH", speed=speed), me=frozenset())
            self.assertEqual(game.time_class, expected, speed)

    def test_correspondence_time_control_is_days(self) -> None:
        raw = lichess_game("abcdEFGH", speed="correspondence", clock=None, days=3)
        self.assertEqual(lichess_api.parse_game(raw, me=frozenset()).time_control, "1/259200")

    def test_status_to_termination(self) -> None:
        cases = {"mate": "checkmate", "resign": "resign", "outoftime": "timeout",
                 "timeout": "abandon", "cheat": None, "unknownFinish": None}
        for status, expected in cases.items():
            game = lichess_api.parse_game(lichess_game("abcdEFGH", status=status), me=frozenset())
            self.assertEqual(game.termination, expected, status)
        stalemate = lichess_game("abcdEFGH", status="stalemate", winner=None, result="1/2-1/2")
        self.assertEqual(lichess_api.parse_game(stalemate, me=frozenset()).termination, "draw_stalemate")

    def test_draw_reason_comes_from_the_final_board(self) -> None:
        repeated = lichess_game("abcdEFGH", status="draw", winner=None, result="1/2-1/2", moves=REPETITION)
        game = lichess_api.parse_game(repeated, me=frozenset())
        self.assertEqual((game.result, game.termination), ("draw", "draw_repetition"))
        agreed = lichess_game("abcdEFGH", status="draw", winner=None, result="1/2-1/2",
                              moves="1. e4 e5 2. Nf3 Nc6")
        self.assertIsNone(lichess_api.parse_game(agreed, me=frozenset()).termination)

    def test_flag_against_bare_king_is_an_insufficient_draw(self) -> None:
        raw = lichess_game("abcdEFGH", status="outoftime", winner=None, result="1/2-1/2")
        game = lichess_api.parse_game(raw, me=frozenset())
        self.assertEqual((game.result, game.termination), ("draw", "draw_insufficient"))

    def test_unfinished_games_are_skipped(self) -> None:
        for status in ("created", "started", "aborted", "noStart"):
            self.assertIsNone(lichess_api.parse_game(lichess_game("abcdEFGH", status=status), me=frozenset()))

    def test_variants(self) -> None:
        chess960 = lichess_game("abcdEFGH", variant="chess960")
        self.assertEqual(lichess_api.parse_game(chess960, me=frozenset()).analyzable, 0)
        atomic = lichess_game("abcdEFGH", variant="atomic")
        self.assertEqual(lichess_api.parse_game(atomic, me=frozenset()).analyzable, 0)
        with_fen = lichess_game("abcdEFGH", variant="fromPosition", fen=FROM_POSITION_FEN,
                                moves=FROM_POSITION_MOVES, opening=None)
        game = lichess_api.parse_game(with_fen, me=frozenset())
        self.assertEqual((game.analyzable, game.plies), (1, 6))
        self.assertEqual(start_board_of(game.to_row()).fen(), FROM_POSITION_FEN)
        without_fen = lichess_game("abcdEFGH", variant="fromPosition", opening=None)
        self.assertEqual(lichess_api.parse_game(without_fen, me=frozenset()).analyzable, 0)

    def test_clocks_become_plies_through_plies_from_node(self) -> None:
        game = lichess_api.parse_game(lichess_game("abcdEFGH"), me=frozenset())
        plies = plies_of(game.to_row())
        self.assertEqual(len(plies), 7)
        self.assertEqual([p.clock_s for p in plies[:3]], [300.0, 300.0, 298.0])
        self.assertEqual(plies[2].spent_s, 5.0)                 # 300 - 298 + increment 3
        self.assertEqual(plies[-1].san, "Qxf7#")

    def test_bad_game_id_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            lichess_api.parse_game(lichess_game("../../etc"), me=frozenset())

    def test_ingest_line_outcomes(self) -> None:
        me = frozenset({"alice"})
        line = json.dumps(lichess_game("abcdEFGH"))
        self.assertEqual(lichess_api.ingest_line(line, me), ("inserted", CREATED))
        self.assertEqual(lichess_api.ingest_line(line, me), ("skipped", CREATED))
        self.assertEqual(lichess_api.ingest_line(json.dumps(lichess_game("zzzzZZZZ", status="aborted")), me)[0],
                         "unfinished")
        self.assertEqual(lichess_api.ingest_line(json.dumps(lichess_game("yyyyYYYY", status="started")), me)[0],
                         "ongoing")
        with self.assertLogs("chess_tutor.importers.lichess_api", "WARNING"):
            self.assertEqual(lichess_api.ingest_line("{not json", me), ("failed", None))
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM games"), 1)


class LichessRunnerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.enterContext(mock.patch.dict(os.environ, NO_ENV_USER))

    async def asyncTearDown(self) -> None:
        if getattr(self, "runner", None) is not None:
            await self.runner.shutdown()

    async def _run(self, fake: FakeLichess, username: str = "Alice"):
        self.runner = ImportRunner(transport=fake.transport())
        handle = self.runner.start("lichess", username)
        try:
            await handle.task
        except BaseException:  # noqa: BLE001 - the cancel test ends with CancelledError
            pass
        return handle

    async def test_import_inserts_finished_games_and_remembers_the_account(self) -> None:
        games = [lichess_game("aaaaAAAA", created=CREATED),
                 lichess_game("bbbbBBBB", created=CREATED + 1000, status="aborted"),
                 lichess_game("ccccCCCC", created=CREATED + 2000, white="Bob", black="alice",
                              winner="white", result="1-0")]
        fake = FakeLichess(games)
        handle = await self._run(fake)
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual((handle.done, handle.inserted, handle.skipped, handle.failed), (3, 2, 0, 0))
        self.assertEqual(handle.phase, "finish")

        request = fake.requests[0]
        self.assertEqual(request.url.path, "/api/games/user/Alice")
        self.assertEqual(request.headers["accept"], "application/x-ndjson")
        self.assertEqual(request.headers["user-agent"], USER_AGENT)
        params = dict(request.url.params)
        self.assertEqual(params, {"pgnInJson": "true", "clocks": "true", "opening": "true", "sort": "dateAsc"})

        rows = {r["id"]: r for r in db.query("SELECT id, my_color, result FROM games")}
        self.assertEqual(set(rows), {"lichess:aaaaAAAA", "lichess:ccccCCCC"})
        self.assertEqual((rows["lichess:ccccCCCC"]["my_color"], rows["lichess:ccccCCCC"]["result"]),
                         ("black", "loss"))
        [account] = accounts.list_accounts()
        self.assertEqual((account["platform"], account["username"], account["games"]), ("lichess", "Alice", 2))
        self.assertIsNotNone(account["last_import_at"])
        self.assertEqual(accounts.load_cursor("lichess", "alice"), {"since_ms": CREATED + 2000})

        names = [e.name for e in ring_events(handle.ring)]
        self.assertEqual(names[-1], "done")
        self.assertIn("progress", names)
        self.assertTrue(handle.ring.closed)

    async def test_reimport_asks_only_for_newer_games(self) -> None:
        games = [lichess_game("aaaaAAAA", created=CREATED), lichess_game("bbbbBBBB", created=CREATED + 5000)]
        fake = FakeLichess(games)
        await self._run(fake)
        await self.runner.shutdown()
        games.append(lichess_game("ccccCCCC", created=CREATED + 9000))
        handle = await self._run(fake)
        self.assertEqual(fake.requests[-1].url.params["since"], str(CREATED + 5000))
        # The game at the since value (bbbb) comes again but is skipped as a duplicate.
        self.assertEqual((handle.inserted, handle.skipped), (1, 1))
        self.assertEqual(accounts.load_cursor("lichess", "alice"), {"since_ms": CREATED + 9000})

    async def test_cursor_stops_at_an_ongoing_game(self) -> None:
        games = [lichess_game("aaaaAAAA", created=CREATED),
                 lichess_game("bbbbBBBB", created=CREATED + 1000, status="started", winner=None, result="*"),
                 lichess_game("ccccCCCC", created=CREATED + 2000)]
        handle = await self._run(FakeLichess(games))
        self.assertEqual(handle.inserted, 2)
        # The game in progress must be fetched again once it ends, so the cursor stays before it.
        self.assertEqual(accounts.load_cursor("lichess", "alice"), {"since_ms": CREATED})
        self.assertIsNone(db.query_one("SELECT id FROM games WHERE id='lichess:bbbbBBBB'"))

    async def test_unknown_user_fails_without_remembering_it(self) -> None:
        handle = await self._run(FakeLichess([], users=()), "nobody")
        self.assertEqual(handle.state, "failed")
        self.assertEqual(handle.error["code"], "user_not_found")
        self.assertEqual(handle.error["message"], "그 아이디의 공개 게임을 찾지 못했어요.")
        self.assertEqual(accounts.list_accounts(), [])
        names = [e.name for e in ring_events(handle.ring)]
        self.assertEqual(names[-2:], ["error", "done"])

    async def test_429_waits_a_minute_and_retries_once(self) -> None:
        sleeper = SleepRecorder()
        with mock.patch.object(lichess_api, "sleep", sleeper):
            handle = await self._run(FakeLichess([lichess_game("aaaaAAAA")], statuses=[429]))
        self.assertEqual(handle.state, "done", handle.error)
        self.assertEqual(sleeper.waits, [60.0])
        self.assertEqual(handle.inserted, 1)

    async def test_second_429_is_rate_limited(self) -> None:
        sleeper = SleepRecorder()
        fake = FakeLichess([lichess_game("aaaaAAAA")], statuses=[429, 429])
        with mock.patch.object(lichess_api, "sleep", sleeper):
            handle = await self._run(fake)
        self.assertEqual((handle.state, handle.error["code"]), ("failed", "rate_limited"))
        self.assertEqual(len(fake.requests), 2)

    async def test_server_error_is_upstream(self) -> None:
        handle = await self._run(FakeLichess([lichess_game("aaaaAAAA")], statuses=[503]))
        self.assertEqual((handle.state, handle.error["code"]), ("failed", "upstream"))

    async def test_partial_cursor_is_saved_when_cancelled(self) -> None:
        games = [lichess_game(f"g{i:03d}AAAA", created=CREATED + i) for i in range(5)]

        async def slow_body():
            for index, game in enumerate(games):
                yield (json.dumps(game) + "\n").encode()
                if index == 2:
                    await asyncio.sleep(30)          # stalls mid-stream

        async def handler(request):
            return httpx.Response(200, content=slow_body())

        self.runner = ImportRunner(transport=httpx.MockTransport(handler))
        handle = self.runner.start("lichess", "alice")
        for _ in range(200):
            if handle.done >= 3:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(handle.done, 3)
        state = await self.runner.cancel(handle.id)
        self.assertEqual(state, "cancelled")
        self.assertEqual(ring_events(handle.ring)[-1].name, "done")
        self.assertEqual(accounts.load_cursor("lichess", "alice"), {"since_ms": CREATED + 2})
        self.assertIsNone(accounts.list_accounts()[0]["last_import_at"])   # did not run to the end

    async def test_cursor_is_saved_every_n_games(self) -> None:
        games = [lichess_game(f"g{i:03d}AAAA", created=CREATED + i) for i in range(5)]
        saved: list[dict] = []
        real = accounts.save_cursor

        def spy(platform, username, cursor):
            saved.append(dict(cursor))
            real(platform, username, cursor)

        with mock.patch.object(imports_mod, "CURSOR_EVERY", 2), \
                mock.patch.object(accounts, "save_cursor", spy):
            await self._run(FakeLichess(games))
        self.assertEqual(saved, [{"since_ms": CREATED + 1}, {"since_ms": CREATED + 3},
                                 {"since_ms": CREATED + 4}])


if __name__ == "__main__":
    unittest.main()

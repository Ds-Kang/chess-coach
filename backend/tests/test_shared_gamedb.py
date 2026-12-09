"""Whether gamedb.fetch_game_row returns the same `games` row api/deps.py and jobs/runner.py read today.

Temporary DBs only (`fresh_settings` points CHESS_TUTOR_DB to a temporary folder and checks the path).
"""
from __future__ import annotations

from tests.api_harness import CHESS960, FROM_POSITION, SCHOLAR, fresh_settings  # noqa: I001

import unittest

from chess_tutor import db, gamedb
from chess_tutor.api.deps import load_game_row
from chess_tutor.api.errors import ApiError
from chess_tutor.importers import import_pgn
from chess_tutor.jobs.runner import _load_game


class FetchGameRowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = fresh_settings()
        self.addCleanup(db.close)
        self.ids = {name: import_pgn(pgn).id
                    for name, pgn in (("scholar", SCHOLAR), ("from_position", FROM_POSITION),
                                      ("chess960", CHESS960))}

    def test_same_row_as_deps_and_runner(self):
        for name in ("scholar", "from_position"):
            gid = self.ids[name]
            with self.subTest(game=name):
                row = gamedb.fetch_game_row(gid)
                self.assertIsInstance(row, dict)
                self.assertEqual(row, load_game_row(gid))
                self.assertEqual(row, _load_game(gid)[0])
                self.assertEqual(list(row), list(load_game_row(gid)))   # column order too

    def test_columns_are_the_whole_games_table(self):
        columns = [r["name"] for r in db.query("PRAGMA table_info(games)")]
        self.assertEqual(list(gamedb.fetch_game_row(self.ids["scholar"])), columns)

    def test_not_analyzable_row_is_returned_as_is(self):
        """Whether a game is analysable is the caller's call. deps returns the row and runner answers 400."""
        gid = self.ids["chess960"]
        row = gamedb.fetch_game_row(gid)
        self.assertEqual(row, load_game_row(gid))
        self.assertEqual(row["analyzable"], 0)
        with self.assertRaises(ApiError):
            _load_game(gid)

    def test_missing_is_none(self):
        self.assertIsNone(gamedb.fetch_game_row("no-such-game"))
        with self.assertRaises(ApiError):
            load_game_row("no-such-game")
        with self.assertRaises(ApiError):
            _load_game("no-such-game")

    def test_uses_the_temp_db(self):
        self.assertNotEqual(db.db_path().name, "tutor.db")
        self.assertIn("chess-tutor-api-tests-", str(db.db_path()))


if __name__ == "__main__":
    unittest.main()

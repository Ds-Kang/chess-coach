"""My accounts (`accounts`): `my_usernames` = environment variable ∪ accounts; adding an account fixes old games' `my_color` and results.

Temporary DBs only. No network.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.import_fakes import chesscom_game, lichess_game
from tests.api_harness import fresh_settings

from chess_tutor import db  # noqa: E402
from chess_tutor.importers import (  # noqa: E402
    accounts,
    chesscom_local,
    detect_my_color,
    import_pgn,
    lichess_api,
    my_usernames,
)


def _pgn(white: str, black: str, result: str) -> str:
    return (f'[Event "Casual"]\n[White "{white}"]\n[Black "{black}"]\n[Result "{result}"]\n\n'
            f"1. e4 e5 2. Nf3 Nc6 {result}\n")


def _row(game_id: str) -> dict:
    return db.query_one("SELECT my_color, result FROM games WHERE id=?", (game_id,))


class AccountsTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.enterContext(mock.patch.dict(os.environ, {"CHESS_TUTOR_USERNAME": ""}))

    def test_my_usernames_is_env_union_accounts(self) -> None:
        self.assertEqual(my_usernames(), frozenset())
        accounts.add_account("lichess", "DaVe")
        with mock.patch.dict(os.environ, {"CHESS_TUTOR_USERNAME": "Zed, yan"}):
            self.assertEqual(my_usernames(), frozenset({"zed", "yan", "dave"}))
        self.assertEqual(detect_my_color("x", "DAVE"), "black")
        self.assertEqual(detect_my_color("Yan", "x", frozenset({"yan", "q"})), "white")
        self.assertIsNone(detect_my_color("a", "b", []))

    def test_adding_an_account_relabels_old_games_to_my_pov(self) -> None:
        a = import_pgn(_pgn("Carol", "Dave", "1-0")).id       # win from white's side → loss for black (me)
        b = import_pgn(_pgn("Dave", "Erin", "0-1")).id        # white (me), loss stays
        c = import_pgn(_pgn("Frank", "dave", "1/2-1/2")).id   # a draw is not flipped
        d = import_pgn(_pgn("Gina", "Hank", "1-0")).id        # someone else's game
        with mock.patch.dict(os.environ, {"CHESS_TUTOR_USERNAME": "Ivan"}):
            e = import_pgn(_pgn("Ivan", "Dave", "0-1")).id    # already my game (white). Left alone
        self.assertEqual(_row(a), {"my_color": None, "result": "win"})

        self.assertTrue(accounts.add_account("lichess", "DAVE"))
        self.assertEqual(_row(a), {"my_color": "black", "result": "loss"})
        self.assertEqual(_row(b), {"my_color": "white", "result": "loss"})
        self.assertEqual(_row(c), {"my_color": "black", "result": "draw"})
        self.assertEqual(_row(d), {"my_color": None, "result": "win"})
        self.assertEqual(_row(e), {"my_color": "white", "result": "loss"})

        # Adding twice counts once. A game already fixed is not flipped again.
        self.assertFalse(accounts.add_account("lichess", "dave"))
        self.assertEqual(_row(a), {"my_color": "black", "result": "loss"})
        self.assertEqual(accounts.relabel_my_games(["dave"]), 0)

    def test_list_counts_games_of_that_platform(self) -> None:
        accounts.add_account("lichess", "Alice")
        accounts.add_account("chesscom", "alice")
        lichess_api.ingest_line(json.dumps(lichess_game("aaaaAAAA")), frozenset({"alice"}))
        import_pgn(_pgn("alice", "zz", "1-0"))                   # source=pgn is not counted
        listed = {(r["platform"], r["username"]): r for r in accounts.list_accounts()}
        self.assertEqual(listed[("lichess", "Alice")]["games"], 1)
        self.assertEqual(listed[("chesscom", "alice")]["games"], 0)
        self.assertIsNone(listed[("lichess", "Alice")]["last_import_at"])
        self.assertIsInstance(listed[("lichess", "Alice")]["added_at"], int)

    def test_remove_keeps_games_and_cursor_does_not_resurrect(self) -> None:
        import_pgn(_pgn("Carol", "Dave", "1-0"))
        accounts.add_account("chesscom", "dave")
        self.assertTrue(accounts.remove_account("chesscom", "DAVE"))
        self.assertFalse(accounts.remove_account("chesscom", "dave"))
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM games"), 1)
        self.assertEqual(db.scalar("SELECT my_color FROM games"), "black")
        accounts.save_cursor("chesscom", "dave", {"months_done": ["2024-01"]})
        self.assertEqual(accounts.list_accounts(), [])
        self.assertEqual(accounts.load_cursor("chesscom", "dave"), {})

    def test_broken_cursor_means_start_over(self) -> None:
        accounts.add_account("lichess", "alice")
        with db.write() as conn:
            conn.execute("UPDATE accounts SET cursor_json='{oops' WHERE username_lc='alice'")
        with self.assertLogs("chess_tutor.importers.accounts", "WARNING"):
            self.assertEqual(accounts.load_cursor("lichess", "alice"), {})

    def test_old_database_without_the_table_still_works(self) -> None:
        with db.write() as conn:
            conn.execute("DROP TABLE accounts")
        self.assertEqual(accounts.account_usernames(), frozenset())
        self.assertIsNone(detect_my_color("a", "b"))
        db.init_db()                                             # created on the next start (additive DDL)
        self.assertEqual(db.query("SELECT * FROM accounts"), [])

    def test_username_rules(self) -> None:
        self.assertEqual(accounts.normalize_username("lichess", "  Al "), "Al")
        self.assertIsNone(accounts.normalize_username("chesscom", "Al"))        # 3 characters minimum
        self.assertEqual(accounts.normalize_username("chesscom", "a_b-c"), "a_b-c")
        self.assertIsNone(accounts.normalize_username("lichess", "x" * 31))
        self.assertIsNone(accounts.normalize_username("chesscom", "x" * 26))
        for bad in ("../etc", "a b", "a/b", "a?b=1", "héllo", "", None):
            self.assertIsNone(accounts.normalize_username("lichess", bad), bad)
        self.assertIsNone(accounts.normalize_username("fics", "alice"))
        self.assertEqual(accounts.normalize_platform(" Lichess "), "lichess")
        self.assertIsNone(accounts.normalize_platform("fics"))

    def test_load_all_reads_my_usernames_once(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "2024-01.json").write_text(
            json.dumps({"games": [chesscom_game("u1"), chesscom_game("u2")]}), encoding="utf-8")
        with mock.patch.object(chesscom_local, "my_usernames", return_value=frozenset({"alice"})) as spy:
            summary = chesscom_local.load_all(directory=folder)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(summary["inserted"], 2)
        self.assertEqual(db.scalar("SELECT COUNT(*) FROM games WHERE my_color='white'"), 2)


if __name__ == "__main__":
    unittest.main()

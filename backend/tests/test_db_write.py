"""`db.write()`: a failed COMMIT rolls back, so the connection is not left inside a transaction."""
from __future__ import annotations

import sqlite3
import unittest
from unittest import mock

from chess_tutor import db


class _Conn:
    """Records statements; COMMIT fails like a busy or constraint-failing commit."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def execute(self, sql: str, *_args):
        self.sql.append(sql)
        if sql == "COMMIT":
            raise sqlite3.OperationalError("database is locked")


class WriteTest(unittest.TestCase):
    def test_failed_commit_rolls_back(self) -> None:
        conn = _Conn()
        with mock.patch.object(db, "connect", return_value=conn):
            with self.assertRaises(sqlite3.OperationalError):
                with db.write():
                    pass
        self.assertEqual(conn.sql, ["BEGIN IMMEDIATE", "COMMIT", "ROLLBACK"])


if __name__ == "__main__":
    unittest.main()

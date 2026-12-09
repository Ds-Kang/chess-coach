"""Accounts imported by username ("my accounts", the `accounts` table): they define "me" (`model.my_usernames()`) and
remember what was fetched, so a re-import fetches only what is new. The resume point `cursor_json` decides what is
re-requested; `fetched_from`/`fetched_until` (UTC epoch seconds, written only after a complete import) are for display.
Adding an account relabels its games with empty `my_color` (a NULL-colour `result` is White's view, so Black flips)."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from typing import Iterable

from .. import db

log = logging.getLogger(__name__)

PLATFORMS = ("lichess", "chesscom")
PLATFORM_NAMES = {"lichess": "Lichess", "chesscom": "Chess.com"}

# They go into URL paths as is, so they are checked before any request.
USERNAME_PATTERNS = {
    "chesscom": re.compile(r"[A-Za-z0-9_-]{3,25}"),
    "lichess": re.compile(r"[A-Za-z0-9_-]{2,30}"),
}


def normalize_platform(platform: str | None) -> str | None:
    value = (platform or "").strip().lower()
    return value if value in PLATFORMS else None


def normalize_username(platform: str, username: str | None) -> str | None:
    """Strips whitespace and checks the shape; returns the name (case kept) or None."""
    pattern = USERNAME_PATTERNS.get(platform)
    value = (username or "").strip()
    if pattern is None or not pattern.fullmatch(value):
        return None
    return value


def account_usernames() -> frozenset[str]:
    """All account usernames (lowercase); cheap, because `my_usernames()` may call it per game. Empty, without creating
    a DB file, if there is no DB or table yet."""
    if not db.db_path().exists():
        return frozenset()
    try:
        rows = db.query("SELECT username_lc FROM accounts")
    except sqlite3.OperationalError:
        return frozenset()
    return frozenset(row["username_lc"] for row in rows)


def list_accounts() -> list[dict]:
    """The `accounts` of `GET /api/accounts`; `games` counts the games that username played on that platform."""
    return db.query(
        "SELECT a.platform, a.username, a.added_at, a.last_import_at, a.fetched_from, a.fetched_until, "
        "(SELECT COUNT(*) FROM games g WHERE g.source = a.platform "
        " AND (lower(trim(g.white_name)) = a.username_lc OR lower(trim(g.black_name)) = a.username_lc)"
        ") AS games "
        "FROM accounts a ORDER BY a.platform, a.added_at, a.username_lc"
    )


def account_exists(platform: str, username: str) -> bool:
    """Whether the account row exists (so the automatic sync does not revive a removed account)."""
    return db.scalar("SELECT 1 FROM accounts WHERE platform=? AND username_lc=?",
                     (platform, username.lower())) is not None


def sync_targets() -> list[dict]:
    """Accounts the automatic sync (`ImportRunner.sync`) checks: `platform, username, last_import_at`."""
    return db.query("SELECT platform, username, last_import_at FROM accounts "
                    "ORDER BY platform, added_at, username_lc")


def load_cursor(platform: str, username: str) -> dict:
    """Resume point; an empty dict (start from the beginning) if the account is missing or the JSON is broken."""
    raw = db.scalar("SELECT cursor_json FROM accounts WHERE platform=? AND username_lc=?",
                    (platform, username.lower()))
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except ValueError:
        log.warning("Could not read the resume point. Fetching from the start: %s/%s", platform, username)
        return {}
    return value if isinstance(value, dict) else {}


def relabel_my_games(names: Iterable[str]) -> int:
    """Marks games with an empty `my_color` played by `names` as mine; returns the rows changed. If both sides are
    mine, White wins (as in `detect_my_color`)."""
    lowered = sorted({name.strip().lower() for name in names if name and name.strip()})
    if not lowered:
        return 0
    marks = ",".join("?" for _ in lowered)
    with db.write() as conn:
        white = conn.execute(
            f"UPDATE games SET my_color='white' "
            f"WHERE my_color IS NULL AND lower(trim(white_name)) IN ({marks})", lowered).rowcount
        # Flip the result from White's view to Black's.
        black = conn.execute(
            f"UPDATE games SET my_color='black', "
            f"result = CASE result WHEN 'win' THEN 'loss' WHEN 'loss' THEN 'win' ELSE result END "
            f"WHERE my_color IS NULL AND lower(trim(black_name)) IN ({marks})", lowered).rowcount
    return (white or 0) + (black or 0)


def add_account(platform: str, username: str) -> bool:
    """Remembers the account (unchanged if it exists) and relabels that username's games; True if newly added. One
    transaction, so it is never added without relabelling."""
    with db.write() as conn:
        cursor = conn.execute(
            "INSERT INTO accounts (platform, username, username_lc, added_at) VALUES (?,?,?,?) "
            "ON CONFLICT(platform, username_lc) DO NOTHING",
            (platform, username, username.lower(), int(time.time())))
        relabel_my_games([username])
    return bool(cursor.rowcount)


def remove_account(platform: str, username: str) -> bool:
    """Forgets the account. Games and `my_color` are kept. True if it existed."""
    with db.write() as conn:
        cursor = conn.execute("DELETE FROM accounts WHERE platform=? AND username_lc=?",
                              (platform, username.lower()))
    return bool(cursor.rowcount)


def save_cursor(platform: str, username: str, cursor: dict) -> None:
    """Writes the resume point. Does nothing if the account was removed."""
    with db.write() as conn:
        conn.execute("UPDATE accounts SET cursor_json=? WHERE platform=? AND username_lc=?",
                     (json.dumps(cursor, ensure_ascii=False, sort_keys=True),
                      platform, username.lower()))


def finish_import(platform: str, username: str, *, fetched_until: int | None = None,
                  fetched_from: int | None = None) -> int:
    """Called when an import finished completely: relabels once more and records `last_import_at` and the fetched
    range (`fetched_until` = when the import started). The range only widens; None leaves that end as is."""
    with db.write() as conn:
        changed = relabel_my_games([username])
        row = conn.execute("SELECT fetched_from, fetched_until FROM accounts WHERE platform=? AND username_lc=?",
                           (platform, username.lower())).fetchone()
        old_from, old_until = (row[0], row[1]) if row is not None else (None, None)
        new_from = min((v for v in (old_from, fetched_from) if v is not None), default=None)
        new_until = max((v for v in (old_until, fetched_until) if v is not None), default=None)
        conn.execute("UPDATE accounts SET last_import_at=?, fetched_from=?, fetched_until=? "
                     "WHERE platform=? AND username_lc=?",
                     (int(time.time()), new_from, new_until, platform, username.lower()))
    return changed


__all__ = [
    "PLATFORMS", "PLATFORM_NAMES", "USERNAME_PATTERNS",
    "normalize_platform", "normalize_username",
    "account_usernames", "list_accounts", "account_exists", "sync_targets", "load_cursor",
    "relabel_my_games", "add_account", "remove_account", "save_cursor", "finish_import",
]

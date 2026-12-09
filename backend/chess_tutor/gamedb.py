"""Reads one `games` row, shared by `api/deps.py` and `jobs/runner.py`.

Synchronous (like `db`): callers use `asyncio.to_thread(fetch_game_row, game_id)`. Turning a miss into 404 or checking
`analyzable` is the caller's job.
"""
from __future__ import annotations

from . import db


def fetch_game_row(game_id: str) -> dict | None:
    """One `games` row (all columns) as a dict, or None."""
    return db.query_one("SELECT * FROM games WHERE id=?", (game_id,))


__all__ = ["fetch_game_row"]

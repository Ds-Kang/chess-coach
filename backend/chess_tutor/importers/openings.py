"""The opening family of a game whose source names none (a pasted PGN, a Chess.com game without `ECOUrl`, a Lichess
game without an opening), from the same book the review card names openings with (`analysis/book.py`), and the
startup pass that fills it in for stored games. No engine."""
from __future__ import annotations

import itertools
import logging
from typing import Any, Iterable

import chess
import chess.pgn

from .. import db
from ..analysis.book import family_of, game_family, get_book, is_standard_board
from .pgnio import read_pgn

log = logging.getLogger(__name__)

FAMILY_FILL_KEY = "fill_opening_family"
"""Key in the `meta` table. The value is `family_fill_marker()`."""

FAMILY_FILL_VERSION = "1"
"""Bump when `derived_family` changes, so stored games without a family are looked at again."""


def derived_family(start: chess.Board, moves: Iterable[chess.Move], *, opening: str | None = None,
                   eco: str | None = None) -> str:
    """The family of the deepest named book position the moves reach from `start`, else the family of the `Opening`
    tag (`opening`), else the one family the book gives the `eco` code; "" without any of them."""
    try:
        boards = [start.copy(stack=False)]
        for move in itertools.islice(moves, get_book().max_ply):
            board = boards[-1].copy(stack=False)
            board.push(move)
            boards.append(board)
        family = game_family(boards, standard_start=is_standard_board(start))
    except Exception:  # noqa: BLE001 - a broken score still falls back to the tags
        log.warning("Could not look up the opening in the book.", exc_info=True)
        family = ""
    return family or family_of(opening) or get_book().eco_family(eco)


def node_family(node_game: chess.pgn.Game | None, *, eco: str | None = None) -> str:
    """`derived_family` of a parsed game's main line, with its `Opening` tag and `eco` (else its `ECO` tag)."""
    if node_game is None:
        return ""
    headers = node_game.headers
    opening, eco = headers.get("Opening"), eco or headers.get("ECO")
    try:
        start = node_game.board()
    except Exception:  # noqa: BLE001 - a broken [FEN] header: no book, the tags still count
        return family_of(opening) or get_book().eco_family(eco)
    return derived_family(start, node_game.mainline_moves(), opening=opening, eco=eco)


def family_fill_marker() -> str:
    return f"{FAMILY_FILL_VERSION}:{get_book().digest}"


def fill_opening_families() -> dict[str, Any]:
    """Sync. Gives every stored game with an empty `opening_family` its `derived_family`; returns `{"games",
    "filled", "skipped"}`. Records `family_fill_marker()` in `meta` and skips itself while it matches."""
    db.init_db()
    summary: dict[str, Any] = {"games": 0, "filled": 0, "skipped": False}
    marker = family_fill_marker()
    if db.meta_get(FAMILY_FILL_KEY) == marker:
        summary["skipped"] = True
        return summary
    rows = db.query("SELECT id, pgn, eco FROM games WHERE COALESCE(opening_family, '') = ''")
    updates = []
    for row in rows:
        summary["games"] += 1
        family = node_family(read_pgn(row["pgn"] or ""), eco=row["eco"])
        if family:
            updates.append((family, row["id"]))
    if updates:
        with db.write() as conn:
            conn.executemany("UPDATE games SET opening_family = ? WHERE id = ? AND COALESCE(opening_family, '') = ''",
                             updates)
        summary["filled"] = len(updates)
    db.meta_set(FAMILY_FILL_KEY, marker)
    if rows:
        log.info("Filled in opening families: games %d · filled %d", summary["games"], summary["filled"])
    return summary


__all__ = ["FAMILY_FILL_KEY", "FAMILY_FILL_VERSION", "derived_family", "family_fill_marker", "fill_opening_families",
           "node_family"]

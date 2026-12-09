"""PGN reading shared by every import path, and inserting one game row. Plies are not stored: `plies_of()` parses the
PGN when a game opens, because expanding every game's plies would multiply the DB size."""
from __future__ import annotations

import io
import logging
from typing import Any, Mapping

import chess
import chess.pgn

from ..db import write
from .model import INSERT_GAME_SQL, Game, Ply, parse_time_control

log = logging.getLogger(__name__)


def read_pgn(pgn: str) -> chess.pgn.Game | None:
    """Reads one PGN game; None if it cannot be read."""
    if not pgn or not pgn.strip():
        return None
    try:
        return chess.pgn.read_game(io.StringIO(pgn))
    except Exception:  # noqa: BLE001 - one broken PGN must not stop the whole load
        log.warning("Could not read the PGN.", exc_info=True)
        return None


def plies_from_node(node_game: chess.pgn.Game, time_control: str | None = None) -> list[Ply]:
    """Parsed game to a list of `Ply`. `spent_s` = the same colour's previous clock minus the current clock plus the
    increment (first move: the base time); `clock_s` and `spent_s` are None in games without clocks."""
    base_s, increment_s = parse_time_control(
        time_control if time_control is not None else node_game.headers.get("TimeControl"))

    try:
        board = node_game.board()
    except Exception:  # noqa: BLE001 - variant headers etc.
        log.warning("Could not build the start position.", exc_info=True)
        return []

    prev_clock: dict[str, float | None] = {
        "white": float(base_s) if base_s is not None else None,
        "black": float(base_s) if base_s is not None else None,
    }
    out: list[Ply] = []
    for index, node in enumerate(node_game.mainline(), start=1):
        move = node.move
        if move is None:
            break
        side = "white" if board.turn == chess.WHITE else "black"
        try:
            san = board.san(move)
        except Exception:  # noqa: BLE001 - PGN with an illegal move
            log.warning("Stopping at an illegal move: ply %d", index)
            break
        uci = move.uci()
        board.push(move)

        clock = node.clock()
        clock_s = float(clock) if clock is not None else None
        spent_s: float | None = None
        before = prev_clock[side]
        if clock_s is not None and before is not None:
            spent = before - clock_s + increment_s
            # Daily games refill the clock every move, which gives negatives.
            spent_s = round(max(spent, 0.0), 1)
        if clock_s is not None:
            prev_clock[side] = clock_s

        out.append(Ply(ply=index, san=san, uci=uci, fen_after=board.fen(),
                       clock_s=clock_s, spent_s=spent_s, side=side))
    return out


def parse_plies(pgn: str, time_control: str | None = None) -> list[Ply]:
    """PGN string to a list of `Ply`."""
    node_game = read_pgn(pgn)
    if node_game is None:
        return []
    return plies_from_node(node_game, time_control)


def plies_of(game_row: Mapping[str, Any]) -> list[Ply]:
    """All plies of a `games` row (`sqlite3.Row` or dict), for the detail view."""
    return parse_plies(game_row["pgn"] or "", game_row["time_control"])


def start_board_of(game_row: Mapping[str, Any]) -> chess.Board:
    """The position before the first move of a `games` row (replaying `plies_of()` starts here): the standard start
    unless the PGN has `[SetUp "1"]` / `[FEN ...]`. Only headers are read; unreadable means the standard start."""
    pgn = game_row["pgn"] or ""
    try:
        headers = chess.pgn.read_headers(io.StringIO(pgn)) if pgn.strip() else None
        if headers is not None:
            return headers.board()
    except Exception:  # noqa: BLE001 - with broken headers plies_of() also gives only what it read
        log.warning("Could not read the start position. Using the standard start.", exc_info=True)
    return chess.Board()


def insert_game(game: Game) -> bool:
    """Inserts one game and commits. False, leaving it untouched, if it already exists (`UNIQUE(source, source_id)`
    and the `id` primary key)."""
    with write() as conn:
        cursor = conn.execute(INSERT_GAME_SQL, game.to_row())
        return bool(cursor.rowcount)


__all__ = ["read_pgn", "plies_from_node", "parse_plies", "plies_of", "start_board_of", "insert_game"]

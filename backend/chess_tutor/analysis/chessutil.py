"""Shared python-chess helpers: piece tables, colour names, replaying lines. Imports only `chess` (no import cycles).
Table key order is the fact sheet's key order: `features.material_diff` fills `counts` in `PIECE_VALUE` order."""
from __future__ import annotations

from typing import Any, Iterable, Sequence

import chess

PIECE_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
               chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
"""The king is 0, so material is unaffected by it."""

PIECE_NAME_EN = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
                 chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}

def color_name(c: chess.Color) -> str:
    return "white" if c == chess.WHITE else "black"


def color_sign(c: chess.Color) -> int:
    return 1 if c == chess.WHITE else -1


def material_points(board: chess.Board, color: chess.Color) -> int:
    return sum(PIECE_VALUE[pt] * chess.popcount(board.pieces_mask(pt, color)) for pt in PIECE_VALUE)


def pass_turn(board: chess.Board) -> chess.Board:
    """A stackless copy with the side to move switched. A null move cannot go over UCI and tangles SAN, so the board
    is rebuilt from the FEN. No check guard."""
    probe = board.copy(stack=False)
    probe.push(chess.Move.null())
    return chess.Board(probe.fen())


def captured_square(board: chess.Board, move: chess.Move) -> chess.Square:
    if board.is_en_passant(move):
        return chess.square(chess.square_file(move.to_square), chess.square_rank(move.from_square))
    return move.to_square


def moves_from_uci(ucis: Iterable[str]) -> list[chess.Move]:
    """Stops at the first unreadable string; legality is not checked."""
    out = []
    for u in ucis:
        try:
            out.append(chess.Move.from_uci(u))
        except ValueError:
            break
    return out


def walk(board: chess.Board, moves: Sequence[chess.Move], plies: int) -> tuple[chess.Board, int]:
    """(End board, plies actually followed); stops at an illegal move. Keeps the move stack (castling is read from it
    in `features.king_safety`), so never send this board to the engine."""
    probe = board.copy()
    followed = 0
    for move in list(moves)[:plies]:
        if move not in probe.legal_moves:
            break
        probe.push(move)
        followed += 1
    return probe, followed


def replay(start: chess.Board,
           line: Iterable[str | chess.Move]) -> tuple[list[chess.Board], list[chess.Move], chess.Board, bool]:
    """Follow the legal prefix of `line` from `start` (not modified). Returns (n+1 stackless boards, the n moves, the
    end board **with** `start`'s stack, whether the whole line was legal)."""
    board = start.copy()
    boards = [board.copy(stack=False)]
    moves: list[chess.Move] = []
    for item in line:
        try:
            move = chess.Move.from_uci(item) if isinstance(item, str) else item
        except ValueError:
            return boards, moves, board, False
        if move not in board.legal_moves:
            return boards, moves, board, False
        board.push(move)
        moves.append(move)
        boards.append(board.copy(stack=False))
    return boards, moves, board, True


def pv_strings(board: chess.Board, pv: Sequence[chess.Move], plies: int) -> tuple[list[str], list[str]]:
    """The first `plies` PV moves as SAN and UCI lists, cut at the first illegal move."""
    probe = board.copy(stack=False)
    sans: list[str] = []
    ucis: list[str] = []
    for move in list(pv)[:plies]:
        if move not in probe.legal_moves:
            break
        sans.append(probe.san(move))
        ucis.append(move.uci())
        probe.push(move)
    return sans, ucis


def replay_plies(plies: Iterable[Any],
                 start: chess.Board | None = None) -> tuple[list[chess.Board], list[chess.Move]]:
    """n+1 stackless boards and n moves for plies with `.uci`. `start` is the position before the first move: a
    `[FEN]` game replayed from the standard start makes the first move illegal."""
    board = start.copy(stack=False) if start is not None else chess.Board()
    boards, moves, _, _ = replay(board, (item.uci for item in plies))
    return boards, moves


def claimed_draw_rule(result: str | None, termination: str | None, final: chess.Board, *,
                      history_complete: bool = True) -> str | None:
    """`"repetition"` or `"fifty"` when the game ended with its last move in such a draw, else None.

    `final` must carry the move stack (`replay_plies` boards have none and always answer no). The board decides: a
    recorded `termination` is trusted only for threefold repetition when `history_complete=False` (FEN start).
    """
    outcome = final.outcome(claim_draw=False)
    if outcome is not None:
        # Already over on the board (fivefold, 75 moves): same rule, so it must not pass into the best set.
        if outcome.termination == chess.Termination.FIVEFOLD_REPETITION:
            return "repetition"
        if outcome.termination == chess.Termination.SEVENTYFIVE_MOVES:
            return "fifty"
        return None
    if result != "draw":
        return None
    if final.is_repetition(3):
        return "repetition"
    if final.is_fifty_moves():
        return "fifty"
    if not history_complete and termination == "draw_repetition":
        return "repetition"
    return None


def is_standard_start(board: chess.Board) -> bool:
    return board.fen() == chess.STARTING_FEN


__all__ = [
    "PIECE_VALUE", "PIECE_NAME_EN",
    "color_name", "color_sign", "material_points", "pass_turn", "captured_square",
    "moves_from_uci", "walk", "pv_strings", "replay", "replay_plies", "claimed_draw_rule", "is_standard_start",
]

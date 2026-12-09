"""Static exchange (SEE), material and mate in 1; no engine. Shared by `style/extract.py` and `analysis/motifs.py`.
SEE (`swap`): cheapest attacker first, either side may stop, the king captures only on undefended squares. The first
capture must be legal (the caller uses `generate_legal_captures`); pins after it are ignored."""
from __future__ import annotations

import chess

from .chessutil import PIECE_VALUE as VALUE
from .chessutil import material_points

SWAP_VALUE = {**VALUE, chess.KING: 100}


def material(board: chess.Board, color: chess.Color) -> int:
    return material_points(board, color) - material_points(board, not color)


def swap(board: chess.Board, square: chess.Square, side: chess.Color) -> int:
    """Best `side` gets by capturing on `square` and continuing the exchange (>= 0, may stop). **Changes the board
    temporarily and restores it**: call it on a board without a stack (`set_piece_at` clears the stack)."""
    attackers = board.attackers_mask(side, square)
    if not attackers:
        return 0
    best_from, best_value = None, 1000
    for frm in chess.scan_forward(attackers):
        value = SWAP_VALUE[board.piece_type_at(frm)]
        if value < best_value:
            best_from, best_value = frm, value
    target = board.piece_at(square)
    mover = board.remove_piece_at(best_from)
    board.set_piece_at(square, mover)
    if mover.piece_type == chess.KING and board.attackers_mask(not side, square):
        board.set_piece_at(square, target)
        board.set_piece_at(best_from, mover)
        return 0
    rest = swap(board, square, not side)
    board.set_piece_at(square, target)
    board.set_piece_at(best_from, mover)
    return max(0, SWAP_VALUE[target.piece_type] - rest)


def immediate_gain(board: chess.Board, move: chess.Move) -> int:
    if board.is_en_passant(move):
        gain = 1
    else:
        captured = board.piece_type_at(move.to_square)
        gain = VALUE[captured] if captured else 0
    if move.promotion:
        gain += VALUE[move.promotion] - 1
    return gain


def capture_net(board: chess.Board, move: chess.Move) -> int:
    after = board.copy(stack=False)
    after.push(move)
    return immediate_gain(board, move) - swap(after, move.to_square, after.turn)


def best_see_capture(board: chess.Board) -> int:
    """Max (gain - recapture exchange) over the side to move's legal captures, 0 if none. After a move it is the
    opponent's threat."""
    best = 0
    for move in board.generate_legal_captures():
        if immediate_gain(board, move) <= best:
            continue
        net = capture_net(board, move)
        if net > best:
            best = net
    return best


def mate_in_one(board: chess.Board) -> chess.Move | None:
    """The side to move's first mate in 1 in legal move order, or None."""
    for move in board.legal_moves:
        if board.gives_check(move):
            board.push(move)
            mated = board.is_checkmate()
            board.pop()
            if mated:
                return move
    return None


__all__ = ["VALUE", "SWAP_VALUE", "material", "swap", "immediate_gain", "capture_net", "best_see_capture",
           "mate_in_one"]

"""Hand-made claimed-draw endgames and builders shared by `test_claimed_draw` and `test_gamefacts` (a helper)."""
from __future__ import annotations

import chess

from chess_tutor.analysis import cache
from chess_tutor.analysis.engine_loop import BUDGETS

# Endgame where white is well ahead with two rooks. White keeps giving check.
START = "8/8/5k2/3R3p/8/2K5/1R6/8 w - - 0 1"
LOOP = "Rd6+ Kf5 Rd5+ Kf6 Rd6+ Kf5 Rd5+ Kf6"
WIN_REPEATS = LOOP + " Rd6+"          # 9 plies: winning white's Rd6+ makes a third repetition → white allows a draw
LOSER_REPEATS = LOOP                  # 8 plies: losing black repeats the start a third time → black saves a draw
MID_REPETITION = LOOP + " Rb6+ Ke7 Rh6"   # occurred three times midway, but the game went on
# Rook endgame with the fifty-move clock at 99 plies. One rook move makes 100 plies (fifty moves).
FIFTY_START = "8/8/3k4/3r4/8/3RK3/8/8 w - - 99 80"
FIFTY_MOVE = "Rc3"
STALEMATE_START = "7k/8/6K1/8/8/8/8/5Q2 w - - 0 1"
STALEMATE_MOVE = "Qf7"

ENGINE = "sf-test/T1"
BUDGET = BUDGETS["base"]


def pgn(fen: str, sans: str, result: str, termination: str | None = None) -> str:
    board = chess.Board(fen)
    moves = []
    for san in sans.split():
        if board.turn == chess.WHITE:
            moves.append(f"{board.fullmove_number}.")
        elif not moves:
            moves.append(f"{board.fullmove_number}...")
        moves.append(san)
        board.push_san(san)
    tags = [("Event", "Composed"), ("White", "W"), ("Black", "B"), ("Result", result),
            ("FEN", fen), ("SetUp", "1")]
    if termination:
        tags.append(("Termination", termination))
    head = "\n".join(f'[{k} "{v}"]' for k, v in tags)
    return f"{head}\n\n{' '.join(moves)} {result}\n"


def analysis(board: chess.Board, cp_white: int) -> cache.Analysis:
    """One analysis line for the position before the played move (first legal move, white-view cp). Engine stand-in."""
    move = next(iter(board.legal_moves))
    return cache.Analysis(
        pos_key=cache.pos_key(board), engine_id=ENGINE, budget=BUDGET.name, budget_key=BUDGET.key,
        depth=20, nodes=800_000, time_ms=900, exact=True,
        lines_white=[{"rank": 1, "san": board.san(move), "uci": move.uci(), "cp_white": cp_white,
                      "mate_white": None, "pv_san": [board.san(move)], "pv_uci": [move.uci()]}])

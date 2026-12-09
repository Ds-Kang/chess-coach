"""analysis/chessutil.py: parity with the tables and helpers in features, threats, see and cache, and the invariants of
its move walkers (`moves_from_uci`, `walk`, `replay_plies`).

Tables are checked for key order and key types too: the fact sheet's key order follows the table order.
"""
from __future__ import annotations

import tests.api_harness  # noqa: F401,I001 - sets up the temp DB environment before chess_tutor is imported

import random
import unittest
from types import SimpleNamespace

import chess

from chess_tutor.analysis import cache, chessutil as U, features, threats
from chess_tutor.analysis.see import material

FEN_START = "8/8/3k4/8/8/8/4P3/R3K2R w KQ - 0 1"
"""A non-standard start. Replayed from the standard start, the first move is already illegal."""

SCHOLAR = ["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"]
FEN_LINE = ["h1h8", "d6d7", "h8h7", "d7e6", "e2e4", "e6f6", "e1g1"]


def _random_game(rng: random.Random, plies: int, start: chess.Board | None = None) -> list[str]:
    board = chess.Board() if start is None else start.copy()
    out = []
    for _ in range(plies):
        moves = list(board.legal_moves)
        if not moves:
            break
        move = rng.choice(moves)
        out.append(move.uci())
        board.push(move)
    return out


def _uci_lists() -> list[list[str]]:
    rng = random.Random(77)
    lists = [
        [], SCHOLAR, FEN_LINE,
        ["e2e4", "zz", "e7e5"],               # stops at an unparsable string
        ["e2e4", "e7e5", "e1e8"],             # parses but is illegal
        ["0000", "e2e4"],                     # a null move parses (it is not legal)
        ["e7e8q", "a1a1", "", "e2e4"],
        ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "e1g1"],   # castling stays on the stack
    ]
    lists += [_random_game(rng, rng.randint(1, 60)) for _ in range(20)]
    return lists


def _board_state(board: chess.Board) -> tuple:
    return board.fen(), list(board.move_stack)


class TableParityTest(unittest.TestCase):
    def assertSameTable(self, mine: dict, *originals: dict) -> None:
        for original in originals:
            self.assertEqual(list(mine.items()), list(original.items()))
            self.assertEqual([type(k) for k in mine], [type(k) for k in original])

    def test_piece_value(self):
        self.assertSameTable(U.PIECE_VALUE, features.PIECE_VALUE, threats.PIECE_VALUE)

    def test_piece_names(self):
        self.assertSameTable(U.PIECE_NAME_EN, threats.PIECE_NAME_EN)

    def test_colors(self):
        for color in (chess.WHITE, chess.BLACK):
            sign = U.color_sign(color)
            # Same sign as cache._pov_cp uses.
            self.assertEqual(cache._pov_cp(100, None, color)[0], sign * 100)
        self.assertEqual((U.color_name(chess.WHITE), U.color_name(chess.BLACK)), ("white", "black"))
        self.assertEqual((U.color_sign(chess.WHITE), U.color_sign(chess.BLACK)), (1, -1))


class MaterialParityTest(unittest.TestCase):
    def test_material_points(self):
        rng = random.Random(5)
        boards = [chess.Board(), chess.Board(FEN_START)]
        for _ in range(30):
            board = chess.Board()
            for uci in _random_game(rng, rng.randint(10, 120)):
                board.push_uci(uci)
            boards.append(board)
        for board in boards:
            for me in (chess.WHITE, chess.BLACK):
                with self.subTest(fen=board.fen(), me=me):
                    diff = U.material_points(board, me) - U.material_points(board, not me)
                    self.assertEqual(diff, material(board, me))
                    md = features.material_diff(board, me)
                    self.assertEqual(U.material_points(board, chess.WHITE), md["white_points"])
                    self.assertEqual(U.material_points(board, chess.BLACK), md["black_points"])
                    self.assertEqual(diff, md["diff"])


class MoveWalkParityTest(unittest.TestCase):
    def test_moves_from_uci(self):
        for ucis in _uci_lists():
            with self.subTest(ucis=ucis):
                self.assertEqual(U.moves_from_uci(iter(ucis)), U.moves_from_uci(ucis))

    def test_walk(self):
        starts = [chess.Board(), chess.Board(FEN_START)]
        stacked = chess.Board()
        for uci in ("e2e4", "e7e5", "g1f3"):
            stacked.push_uci(uci)
        starts.append(stacked)                   # a board with a stack: the copy carries the stack too
        for start in starts:
            for ucis in _uci_lists():
                moves = U.moves_from_uci(ucis)
                for plies in (0, 1, 4, 10, 200):
                    with self.subTest(start=start.fen(), ucis=ucis, plies=plies):
                        before = _board_state(start)
                        mine, n_mine = U.walk(start, moves, plies)
                        self.assertLessEqual(n_mine, min(plies, len(moves)))
                        self.assertEqual(list(mine.move_stack), list(start.move_stack) + moves[:n_mine])
                        self.assertEqual(_board_state(start), before)

    def test_replay_plies(self):
        rng = random.Random(11)
        cases: list[tuple[list[str], chess.Board | None]] = [
            (SCHOLAR, None), (SCHOLAR, chess.Board()), (FEN_LINE, chess.Board(FEN_START)),
            (FEN_LINE, None),                                  # FEN game from the standard start: stops at move 1
            (["e2e4", "zz", "e7e5"], None), (["e2e4", "e7e5", "e1e8"], None), ([], None),
            ([], chess.Board(FEN_START)),
        ]
        cases += [(_random_game(rng, rng.randint(1, 80)), None) for _ in range(15)]
        fen_board = chess.Board(FEN_START)
        cases += [(_random_game(rng, rng.randint(1, 40), fen_board), fen_board) for _ in range(5)]
        for ucis, start in cases:
            plies = [SimpleNamespace(uci=u) for u in ucis]
            with self.subTest(ucis=ucis, start=None if start is None else start.fen()):
                boards_m, moves_m = U.replay_plies(plies, start)
                self.assertEqual([m.uci() for m in moves_m], ucis[:len(moves_m)])
                for before, move, after in zip(boards_m, moves_m, boards_m[1:]):
                    self.assertIn(move, before.legal_moves)
                    pushed = before.copy(stack=False)
                    pushed.push(move)
                    self.assertEqual(_board_state(pushed.copy(stack=False)), _board_state(after))
                self.assertEqual(len(boards_m), len(moves_m) + 1)
        # The default argument (start omitted) is the standard start.
        plies = [SimpleNamespace(uci=u) for u in SCHOLAR]
        self.assertEqual([b.fen() for b in U.replay_plies(plies)[0]],
                         [b.fen() for b in U.replay_plies(plies, chess.Board())[0]])


if __name__ == "__main__":
    unittest.main()

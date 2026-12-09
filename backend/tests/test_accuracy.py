"""Move accuracy for the game list: win percentage, per-move accuracy, what is left out, the per-side mean. Expected
values are worked out by hand from the formulas in `analysis/accuracy.py`."""
from __future__ import annotations

import unittest

from chess_tutor.analysis.accuracy import game_accuracy, move_accuracy, row_accuracy, win_percent


def row(ply: int, before: float | None, after: float | None, label: str = "ok", *, rank: int | None = None,
        mate_before: int | None = None, mate_after: int | None = None) -> dict:
    return {"ply": ply, "label": label, "score_before": before, "score_after": after, "played_rank": rank,
            "mate_before": mate_before, "mate_after": mate_after}


class WinPercentTest(unittest.TestCase):
    def test_logistic_curve_in_the_movers_view(self):
        self.assertEqual(win_percent(0.0), 50.0)
        # +1 pawn: 50 + 50·(2 / (1 + e^−0.368208) − 1) = 50 + 50·(2 / 1.691963 − 1) = 59.10
        self.assertAlmostEqual(win_percent(1.0), 59.10, places=2)
        self.assertAlmostEqual(win_percent(-1.0), 40.90, places=2)
        # The ±10 clamp alone is not a mate: 97.54.
        self.assertAlmostEqual(win_percent(10.0), 97.54, places=2)

    def test_a_mate_is_all_or_nothing(self):
        self.assertEqual(win_percent(10.0, 3), 100.0)
        self.assertEqual(win_percent(-10.0, -2), 0.0)
        self.assertEqual(win_percent(10.0, 0), 100.0)        # mated the opponent on the board


class MoveAccuracyTest(unittest.TestCase):
    def test_hand_checked_drop(self):
        # +1 → −1: Δ = 59.10 − 40.90 = 18.21; 103.1668·e^(−0.04354·18.21) − 3.1669 = 103.1668·0.45261 − 3.1669
        self.assertAlmostEqual(move_accuracy(win_percent(1.0), win_percent(-1.0)), 43.53, places=2)
        # +0.5 → +0.3: Δ = 54.59 − 52.76 = 1.83 → 92.10
        self.assertAlmostEqual(move_accuracy(win_percent(0.5), win_percent(0.3)), 92.10, places=2)

    def test_no_drop_or_a_gain_is_full_and_the_floor_is_zero(self):
        self.assertAlmostEqual(move_accuracy(50.0, 50.0), 100.0, places=3)
        self.assertEqual(move_accuracy(40.0, 60.0), move_accuracy(50.0, 50.0))
        self.assertEqual(move_accuracy(100.0, 0.0), 0.0)     # 103.1668·e^−4.354 − 3.1669 < 0, clamped
        self.assertLessEqual(move_accuracy(50.0, 50.0), 100.0)


class RowAccuracyTest(unittest.TestCase):
    def test_left_out_moves(self):
        self.assertIsNone(row_accuracy(row(1, 0.3, -0.5), book=True))
        self.assertIsNone(row_accuracy(row(1, -6.0, -7.0, "unjudged")))
        self.assertIsNone(row_accuracy(row(1, None, None, "unjudged")))
        self.assertIsNone(row_accuracy(row(1, 0.3, None)))
        self.assertIsNone(row_accuracy(row(1, 0.3, 0.1, None)))

    def test_the_engines_top_move_scores_full(self):
        # The judging search can measure a small drop for MultiPV rank 1; the label is then ok and it counts as best.
        self.assertEqual(row_accuracy(row(1, 0.6, 0.1, "ok", rank=1)), 100.0)
        # Outside rank 1, or a bad label, the drop counts.
        self.assertLess(row_accuracy(row(1, 0.6, 0.1, "ok", rank=2)), 100.0)
        self.assertLess(row_accuracy(row(1, 0.6, -2.0, "blunder", rank=1)), 50.0)


class GameAccuracyTest(unittest.TestCase):
    def test_hand_checked_game(self):
        rows = [
            row(1, 0.3, 0.3, rank=1),                    # White, top move: 100
            row(2, -0.3, -0.4, rank=1),                  # Black, book: left out
            row(3, 1.0, -1.0, "mistake", rank=2),        # White: 43.53
            row(4, -6.0, -8.0, "unjudged"),              # Black, decided loss: left out
            row(5, 0.5, 0.3, rank=3),                    # White: 92.10
        ]
        # White: (100 + 43.53 + 92.10) / 3 = 78.54 → 78.5; Black has no counted move.
        self.assertEqual(game_accuracy(rows, book_plies={2}), {"white": 78.5, "black": None})

    def test_black_moves_first_after_a_fen_start(self):
        rows = [row(1, 1.0, -1.0, "mistake", rank=2), row(2, 0.3, 0.3, rank=1)]
        self.assertEqual(game_accuracy(rows, white_first=False), {"white": 100.0, "black": 43.5})

    def test_no_rows(self):
        self.assertEqual(game_accuracy([]), {"white": None, "black": None})


if __name__ == "__main__":
    unittest.main()

"""Judgement (severity) regression tests: pawn thresholds, decided-position relief, mate, negative drops, finished games."""
from __future__ import annotations

import unittest

import chess

from chess_tutor.analysis import severity as S
from chess_tutor.analysis.gamefacts import board_terminal
from chess_tutor.locales.ko import core as KO


class ThresholdTest(unittest.TestCase):
    """Inaccuracy ≥ 0.5, mistake ≥ 1, blunder ≥ 2 (pawns)."""

    def test_labels(self):
        cases = [(0.0, "ok"), (0.49, "ok"), (0.5, "inaccuracy"), (0.99, "inaccuracy"), (1.0, "mistake"),
                 (1.99, "mistake"), (2.0, "blunder"), (9.0, "blunder"), (-1.0, "ok")]
        for drop, label in cases:
            with self.subTest(drop=drop):
                self.assertEqual(S.label_for(drop), label)

    def test_judge_uses_rounded_drop(self):
        # 0.7 - 0.2 = 0.49999999999999994: without rounding it misses the threshold.
        self.assertLess(0.7 - 0.2, 0.5)
        self.assertEqual(S.label_for(0.7 - 0.2), "ok")
        j = S.judge(0.7, 0.2)
        self.assertEqual(j.drop, 0.5)
        self.assertEqual(j.label, "inaccuracy")

    def test_both_colours_use_the_mover_pov(self):
        """White or black, mover-POV scores give the same judgement (the caller sets the POV)."""
        white = S.judge(1.2, -0.9)                         # white's move: +1.2 → -0.9
        black = S.judge(0.3, -1.8)                         # black's move (black POV): +0.3 → -1.8
        self.assertEqual((white.label, white.drop), ("blunder", 2.1))
        self.assertEqual((black.label, black.drop), ("blunder", 2.1))
        self.assertEqual(S.judge(-0.4, -1.4).label, "mistake")

    def test_near_threshold_band_is_two_tenths(self):
        self.assertEqual(S.SIGMA, 0.1)
        for drop, near in [(0.29, False), (0.3, True), (0.7, True), (0.71, False), (0.79, False),
                           (0.8, True), (1.2, True), (1.21, False), (1.8, True), (2.2, True), (2.21, False)]:
            with self.subTest(drop=drop):
                self.assertEqual(S.near_threshold(drop), near)
        self.assertEqual(S.label_band(0.6), ["ok", "inaccuracy"])
        self.assertEqual(S.label_band(1.1), ["inaccuracy", "mistake"])
        self.assertEqual(S.label_band(1.5), ["mistake", "mistake"])

    def test_near_judgement_is_low_confidence(self):
        j = S.judge(0.2, -0.45)                            # drop 0.65
        self.assertTrue(j.near_threshold)
        self.assertEqual(j.confidence, "low")
        self.assertIn("단정하지 말 것", j.honesty_text)
        self.assertIn("±0.2", j.honesty_text)


class DecidedTest(unittest.TestCase):
    """Relief rule for already decided positions (|score| ≥ 5)."""

    def test_still_winning_is_not_a_mistake(self):
        j = S.judge(8.0, 5.2)                              # lost 2.8 pawns but still +5 or more
        self.assertEqual(j.label, "ok")
        self.assertEqual(j.decided, "winning")
        self.assertFalse(j.near_threshold)
        self.assertEqual(j.drop, 2.8)
        self.assertIn("이미 이긴", j.honesty_text)
        self.assertIn("실수로 치지 않는다", j.honesty_text)

    def test_throwing_away_a_decisive_advantage_is_judged(self):
        self.assertEqual(S.judge(6.0, 4.8).label, "mistake")       # below +5
        self.assertEqual(S.judge(5.5, 1.0).label, "blunder")
        j = S.judge(5.0, 4.9)                                      # 0.1 drop: below the threshold
        self.assertEqual(j.label, "ok")
        self.assertIsNone(j.decided)

    def test_already_lost_is_held(self):
        for after in (-5.0, -9.0, -10.0, -3.0):
            with self.subTest(after=after):
                j = S.judge(-5.0, after)
                self.assertEqual(j.label, "unjudged")
                self.assertEqual(j.label_band, ["unjudged", "unjudged"])
                self.assertEqual(j.decided, "losing")
                self.assertEqual(j.confidence, "none")
                self.assertIn("이미 진", j.honesty_text)

    def test_just_above_minus_five_is_judged(self):
        self.assertEqual(S.judge(-4.9, -7.0).label, "blunder")

    def test_decided_state(self):
        self.assertEqual(S.decided_state(5.0, 5.0), "winning")
        self.assertIsNone(S.decided_state(5.0, 4.99))
        self.assertIsNone(S.decided_state(4.99, 9.0))
        self.assertEqual(S.decided_state(-5.0, 3.0), "losing")
        self.assertIsNone(S.decided_state(-4.99, -9.0))


class MateTest(unittest.TestCase):
    """Mate counts as ±10 pawns. For the decided rule it is beyond ±5."""

    def test_mate_to_still_winning_is_not_a_mistake(self):
        before = S.pawns_from_cp_mate(None, 3)
        j = S.judge(before, 6.0, mate_before=3)
        self.assertEqual(j.label, "ok")
        self.assertEqual(j.decided, "winning")
        self.assertIn("M3", j.honesty_text)

    def test_mate_to_longer_mate_is_ok(self):
        j = S.judge(10.0, 10.0, mate_before=2, mate_after=5)
        self.assertEqual((j.label, j.drop), ("ok", 0.0))

    def test_losing_a_forced_mate_into_a_non_winning_position_is_a_blunder(self):
        j = S.judge(10.0, 0.4, mate_before=4)
        self.assertEqual(j.label, "blunder")
        self.assertIsNone(j.decided)
        self.assertEqual(j.drop, 9.6)

    def test_walking_into_mate_from_a_won_position(self):
        j = S.judge(7.0, -10.0, mate_after=-2, best_san="Qh7#", played_san="Kg1")
        self.assertEqual(j.label, "blunder")
        self.assertNotIn("이미 이긴", j.honesty_text)
        self.assertEqual(j.to_dict()["mate_after"], -2)

    def test_being_mated_already_is_held(self):
        j = S.judge(-10.0, -10.0, mate_before=-3, mate_after=-2)
        self.assertEqual(j.label, "unjudged")
        self.assertIn("−M3", j.honesty_text)


class NegativeDropTest(unittest.TestCase):
    """With drop < 0 the text does not say "the gap is small"."""

    def test_negative_drop_wording(self):
        text = KO.honesty(S.honesty_reason(-0.5, S.near_threshold(-0.5), 0.1))
        self.assertNotIn("차이가 작다", text)
        self.assertIn("못하지 않다", text)
        self.assertIn("0.5", text)
        self.assertNotIn("%", text)

    def test_negative_drop_judged_ok(self):
        """A negative drop is in the best-move set: it gets the instruction without numbers; the raw value stays."""
        j = S.judge(0.1, 0.6)
        self.assertEqual(j.label, "ok")
        self.assertTrue(j.in_best_set)
        self.assertEqual(j.honesty_text, KO.BEST_SET_HONESTY_KO)
        self.assertEqual(j.to_dict()["drop"], -0.5)

    def test_small_positive_drop(self):
        self.assertIn("차이가 작다", KO.honesty(S.honesty_reason(0.1, False, 0.3)))

    def test_clear_label_wording(self):
        text = S.judge(0.5, -1.0).honesty_text
        self.assertIn("평가가 1.5점 떨어져 '실수'다", text)


class DictShapeTest(unittest.TestCase):
    def test_to_dict_has_pawn_fields_only(self):
        d = S.judge(0.3, -0.9, mate_before=None, mate_after=None, ok_moves=["e4"]).to_dict()
        for key in ("drop", "score_before", "score_after", "mate_before", "mate_after", "decided"):
            self.assertIn(key, d)
        self.assertFalse([k for k in d if "wc" in k])
        self.assertEqual(d["drop"], 1.2)
        self.assertEqual(d["label"], "mistake")

    def test_ok_move_threshold(self):
        self.assertEqual(S.ok_move_threshold(0.3), -0.2)
        self.assertEqual(S.OK_MOVE_TOLERANCE, 0.5)


class TerminalTest(unittest.TestCase):
    """When the played move ends the game: mate ±10, draw 0."""

    def test_checkmate(self):
        board = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
        board.push_uci("h5f7")
        self.assertEqual(board_terminal(board).score_for(chess.WHITE), 10.0)
        self.assertEqual(board_terminal(board).score_for(chess.BLACK), -10.0)
        self.assertEqual(board_terminal(board).mate, 0)
        self.assertEqual(S.format_score(10.0, 0), "#")

    def test_stalemate(self):
        board = chess.Board("7k/8/6K1/8/8/8/8/5Q2 w - - 0 1")
        board.push_uci("f1f7")
        self.assertEqual(board_terminal(board).score_for(chess.WHITE), 0.0)
        self.assertIsNone(board_terminal(board).mate)

    def test_not_over(self):
        self.assertIsNone(board_terminal(chess.Board()))


if __name__ == "__main__":
    unittest.main()

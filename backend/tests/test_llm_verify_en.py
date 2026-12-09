"""The English verifier (`locale="en"`) on English counterparts of `tests/test_llm_verify.py`'s cases (move roles,
material claims, opponent and previous moves, piece units, blunder-check advice); the positions are hand-composed and
shared with the Korean tests.
"""
from __future__ import annotations

import unittest

import chess

from chess_tutor.llm.verify import verify
from tests.llm_sheets import (
    BISHOP_TAKES,
    BISHOP_UP,
    EVEN,
    KNIGHT_PAWNS,
    PAWN_RACE,
    PAWNS_ONLY,
    QUEEN_A4,
    QUEEN_B5,
    ROOK_D1,
    ROOK_PAWNS,
    composed_sheet,
    issue_pairs,
    ok_sheet,
    with_eval,
)


def kinds(text: str, sheet: dict, **kwargs) -> list[tuple[str, str | None]]:
    return issue_pairs(verify(text, sheet, locale="en", **kwargs))


class TableMixin:
    def check_table(self, sheet: dict, rows: list[tuple[str, list[tuple[str, str | None]]]]):
        for text, expected in rows:
            with self.subTest(text=text):
                self.assertEqual(kinds(text, sheet), expected)


class SanBeatsPieceWordTests(TableMixin, unittest.TestCase):
    """A SAN attached to a piece-word capture beats the capture guessed from the piece name."""

    def test_explicit_san_wins_over_the_inferred_capture(self):
        self.check_table(composed_sheet(QUEEN_A4), [
            ("Qa4 can take the pawn (Qxb7).", [("illegal_move", "Qxb7")]),
            ("Qa4 takes the pawn, namely Qxb7.", [("illegal_move", "Qxb7")]),
            ("Qa4 takes the pawn: Qxb7.", [("illegal_move", "Qxb7")]),
            # A SAN in another sentence may not be that capture's move: the guessed capture is checked as before.
            ("Qa4 can take a pawn. That is Qxb7.", [("unsupported_move", "Qxa7"), ("illegal_move", "Qxb7")]),
            ("Qxb7 takes the pawn.", [("illegal_move", "Qxb7")]),
            ("Qa4 takes the pawn (Qxa7).", [("unsupported_move", "Qxa7")]),
            ("Qa4 can take the pawn.", [("unsupported_move", "Qxa7")]),
        ])
        self.check_table(composed_sheet(QUEEN_A4, best=("Qxa7", "a4a7")), [
            ("Qa4 can take the pawn (Qxb7).", [("illegal_move", "Qxb7")]),
            ("Qa4 takes the pawn (Qxa7).", []),
            ("Qa4 can take the pawn.", []),
            ("The queen takes the pawn on a7.", []),
        ])

    def test_capture_words_must_agree_with_the_san(self):
        sheet = composed_sheet(QUEEN_A4, best=("Qxa7", "a4a7"))
        self.check_table(sheet, [
            ("Qxa7 takes the pawn on a7.", []),
            ("Qxa7 takes the pawn.", []),
            ("Qxa7 takes.", []),
            ("Qxa7 takes the pawn on b7.", [("piece_mismatch", "Qxa7")]),
            ("Qxa7 takes the knight.", [("piece_mismatch", "Qxa7")]),
            ("Qa4 takes the knight (Qxa7).", [("piece_mismatch", "Qxa7")]),
            ("Qxa7 takes the knight on b7.", [("piece_mismatch", "b7")]),     # no knight on b7: one square warning
        ])
        detail = verify("Qxa7 takes the pawn on b7.", sheet, locale="en")["issues"][0]["detail"]
        self.assertEqual(detail, "‘Qxa7 takes the pawn on b7’ — Qxa7 takes the pawn on a7.")

    def test_two_captures_compared_in_one_sentence(self):
        sheet = composed_sheet(QUEEN_B5, best=("Qxa7", "a4a7"), pv_san=["Qxa7", "Ke7", "Qxb5"])
        self.check_table(sheet, [
            ("Qa4 can take the pawn on b5, but Qxa7 is better.", []),
            ("Qa4 can take the pawn on b5, and Qxa7 is also good.", []),
            ("Qa4 can take a pawn, but Qxa7 is better.", []),
            ("Qa4 takes the pawn on b5 rather than Qxa7.", []),
            ("Qa4 takes the pawn on b5 (Qxa7 is better).", []),
            ("Qa4 takes the pawn on b5 (Qxa7 instead).", []),
            ("Qa4 takes the pawn on b5 (not Qxa7 but Qxb5).", []),
            ("Qa4 takes the pawn on b5 (Qxa7).", [("piece_mismatch", "Qxa7")]),
            ("Qa4 takes the pawn on b5 (Qxb5).", []),
            ("Qa4 can take the pawn on b5 here (Qxa7).", [("piece_mismatch", "Qxa7")]),
            ("Qa4 takes the pawn on b5, namely Qxa7.", [("piece_mismatch", "Qxa7")]),
            ("Qa4 takes the pawn on b5, that is, Qxa7.", [("piece_mismatch", "Qxa7")]),
            ("Qa4 takes the pawn on b5: Qxa7.", [("piece_mismatch", "Qxa7")]),
            ("Qa4 takes the pawn on b5, namely Qxb5.", []),
            ("Qxa7 takes the pawn on b5.", [("piece_mismatch", "Qxa7")]),
            ("Qxb5 takes the pawn on b5.", []),
        ])
        self.check_table(composed_sheet(QUEEN_B5, best=("Qxa7", "a4a7")), [
            ("Qa4 can take the pawn on b5, but Qxa7 is better.", [("unsupported_move", "Qxb5+")]),
        ])


class MaterialWithoutTheWordTests(TableMixin, unittest.TestCase):
    """A side and a count of points or pawns, without the word "material"."""

    def test_points_both_sides(self):
        self.check_table(composed_sheet(ROOK_D1), [          # White is 2 points up
            ("Right now White is 2 points ahead.", []),
            ("Black is 2 points behind.", []),
            ("I'm 2 points ahead.", []),
            ("My opponent is down 2 points.", []),
            ("Right now White is 4 points ahead.", [("material_mismatch", "White is 4 points ahead")]),
            ("Black is 2 points ahead.", [("material_mismatch", "Black is 2 points ahead")]),
            ("My opponent has 2 more points.", [("material_mismatch", "opponent has 2 more points")]),
        ])
        self.check_table(composed_sheet(ROOK_D1, viewer="black"), [
            ("I'm 2 points behind.", []),
            ("My opponent is up 2 points.", []),
            ("I'm 2 points ahead.", [("material_mismatch", "I'm 2 points ahead")]),
        ])
        detail = verify("Right now White is 4 points ahead.", composed_sheet(ROOK_D1), locale="en")["issues"][0]
        self.assertEqual(detail["detail"], "‘White is 4 points ahead’ — in this position, White is 2 points ahead.")

    def test_pawn_counts(self):
        self.check_table(composed_sheet(ROOK_PAWNS), [      # material White +3, Black has 2 more pawns
            ("Black has two more pawns.", []),
            ("Black has 2 extra pawns.", []),
            ("White is up three pawns.", []),                 # the material (+3) matches
            ("Black has one more pawn.", [("material_mismatch", "Black has one more pawn")]),
            ("White has an extra pawn.", [("material_mismatch", "White has an extra pawn")]),
        ])

    def test_positional_and_evaluation_leads_stay_unchecked(self):
        self.check_table(composed_sheet(ROOK_D1), [
            ("White is ahead.", []),
            ("I'm slightly ahead.", []),
            ("The eval is 4 points up.", []),
            ("4 points ahead.", []),
            ("In the evaluation, White is 4 points ahead.", []),
            ("The engine thinks White is 4 points ahead.", []),
            ("White is 4 points ahead (eval +4.1).", []),
        ])

    def test_decimal_point_is_not_a_sentence_end(self):
        self.check_table(composed_sheet(EVEN), [
            ("The eval is +2.3, so White is 2 points ahead.", []),
            ("Engine eval +2.3, that is, White is now 2 points ahead.", []),
            ("White is 2 points ahead (+2.3).", []),
            ("Material is level, but positionally White is 2 points ahead.", []),
            ("On activity, White is 2 points ahead.", []),
            ("Right now White is 2 points ahead. The engine agrees.", [("material_mismatch", "White is 2 points ahead")]),
        ])

    def test_questions_and_negations_are_not_claims(self):
        self.check_table(composed_sheet(EVEN), [
            ("Check whether White is 2 points ahead.", []),
            ("See if White is 2 points ahead.", []),
            ("It's hard to say that White is 2 points ahead.", []),
            ("I wouldn't say White is 2 points ahead.", []),
            ("Is White 2 points ahead?", []),
            ("White is 2 points ahead?", []),
            ("White is not 2 points ahead.", []),
            ("White isn't up 2 points.", []),
        ])
        # The negation counts only in the claim's own clause.
        self.check_table(composed_sheet(EVEN), [
            ("White is 9 points ahead, so it can't lose.", [("material_mismatch", "White is 9 points ahead")]),
            ("White is 9 points ahead, but it isn't over yet.", [("material_mismatch", "White is 9 points ahead")]),
            ("White is 9 points ahead and Black can't fight back.", [("material_mismatch", "White is 9 points ahead")]),
            ("It isn't over, but White is 9 points ahead.", [("material_mismatch", "White is 9 points ahead")]),
        ])

    def test_wing_pawn_majorities(self):
        self.check_table(composed_sheet(EVEN), [            # pawns: White a3, Black b7
            ("White has an extra pawn on the queenside.", []),
            ("On the kingside Black has two more pawns.", []),
            ("In the center White has one more pawn.", []),
            ("On the d-file Black has an extra pawn.", []),
            ("White has a queenside majority: White has an extra pawn there.", []),
            ("White has an extra pawn.", [("material_mismatch", "White has an extra pawn")]),
        ])

    def test_pawn_counts_are_never_the_evaluation(self):
        self.check_table(with_eval(1.2), [
            ("White is 1 point ahead.", []),
            ("White has an extra pawn.", [("material_mismatch", "White has an extra pawn")]),
            ("White is a pawn up.", [("material_mismatch", "White is a pawn up")]),
        ])

    def test_count_claim_may_be_the_evaluation(self):
        self.check_table(with_eval(1.9), [
            ("White is 2 points ahead.", []),
            ("Right now I'm 2 points ahead.", []),
            ("Black is 2 points behind.", []),
            ("White is 3 points ahead.", [("material_mismatch", "White is 3 points ahead")]),
            ("Black is 2 points ahead.", [("material_mismatch", "Black is 2 points ahead")]),
            # Saying "material" makes it material.
            ("White is 2 points ahead in material.", [("material_mismatch", "White is 2 points ahead in material")]),
            ("In material, White is 2 points ahead.", [("material_mismatch", "In material, White is 2 points ahead")]),
        ])
        self.check_table(with_eval(0.3), [("White is 2 points ahead.", [("material_mismatch", "White is 2 points ahead")])])
        self.check_table(with_eval(0.3, after=2.2), [("White is 2 points ahead.", [])])
        black = with_eval(1.9, fen=EVEN.replace(" w ", " b "), viewer="black")
        self.check_table(black, [("Black is 2 points ahead.", []),
                                 ("White is 2 points ahead.", [("material_mismatch", "White is 2 points ahead")])])

    def test_eval_values_in_another_sentence_do_not_hide_the_claim(self):
        self.check_table(composed_sheet(ROOK_D1), [
            ("The eval is +0.0. White is 4 points ahead.", [("material_mismatch", "White is 4 points ahead")]),
        ])

    def test_hedges_and_changes(self):
        self.check_table(composed_sheet(ROOK_D1), [
            ("White is 1.5 points ahead.", []),
            ("White is about 4 points ahead.", []),
            ("White is up roughly 4 points.", []),
            ("White is 4 points ahead or so.", []),
            ("White is 4 points or so ahead.", []),
            ("White is not 4 points ahead.", []),
            ("Is White 4 points ahead?", []),
            ("To win, White needs to be 4 points ahead.", []),
            ("You gave up the rook, so White is 4 points behind.", []),
            ("White's rook is worth 2 points more than Black's knight.", []),
            ("You will be up 4 points.", []),
        ])

    def test_another_position_uses_the_lines(self):
        line = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"])
        self.check_table(line, [
            ("After Rxd5, White is 5 points ahead.", []),
            ("At the end of the best line White is 6 points ahead.", []),
            ("At the end of the best line White is 9 points ahead.", [("material_mismatch", "White is 9 points ahead")]),
            ("With the best move you are 5 points ahead. With the move played you are 2 points ahead.", []),
            ("With the best move you are 5 points ahead. With the move played you are 9 points ahead.",
             [("material_mismatch", "you are 9 points ahead")]),
            ("After Rxd5, Black has an extra pawn.", []),
        ])

    def test_refutation_given_only_as_san(self):
        sheet = composed_sheet(ROOK_D1, played=("Ka2", "b1a2"))
        sheet["engine"]["played"]["refutation_san"] = ["Nc3+", "Kb2", "Nxd1+"]
        self.check_table(sheet, [
            ("You played Ka2; afterwards you are 3 points behind.", []),
            ("You played Ka2; afterwards you are 7 points ahead.", [("material_mismatch", "you are 7 points ahead")]),
        ])


class OpponentMovesTests(unittest.TestCase):
    """Tokens the answer calls the other side's moves are listed in `opponent_moves` when I could play them."""

    def sheet(self, viewer: str = "white") -> dict:
        sheet = composed_sheet(PAWN_RACE, viewer=viewer, best=("Nf3", "g1f3"))
        sheet["threats"] = {"before_my_move": {"moves_san": ["d5", "Nf3"], "gain": 1.0}}
        return sheet

    def test_opponent_tokens_that_i_could_play(self):
        sheet = self.sheet()
        result = verify("Your opponent's threat is d5.", sheet, locale="en")
        self.assertEqual((issue_pairs(result), result.get("opponent_moves")), ([], ["d5"]))
        result = verify("Your opponent's threat is Ne2.", sheet, locale="en")
        self.assertEqual((issue_pairs(result), result.get("opponent_moves")), ([("unsupported_move", "Ne2")], ["Ne2"]))
        result = verify("Your opponent's best move is d5. The best move is Nf3.", sheet, locale="en")
        self.assertEqual(result.get("opponent_moves"), ["d5"])

    def test_my_tokens_and_unplayable_tokens_are_not_listed(self):
        sheet = self.sheet()
        for text in ("The best move is Nf3.", "You played Nf3.", "Your opponent's threat is Kd7.", "Playing d5 is good."):
            with self.subTest(text=text):
                self.assertNotIn("opponent_moves", verify(text, sheet, locale="en"))

    def test_viewer_is_not_the_mover(self):
        sheet = self.sheet(viewer="black")
        self.assertNotIn("opponent_moves", verify("Your opponent's best move is Nf3.", sheet, locale="en"))
        self.assertEqual(verify("My threat is d5.", sheet, locale="en").get("opponent_moves"), ["d5"])


class PreviousMoveTests(unittest.TestCase):
    """The move that led to this board (from the board's move stack) is a reference move."""

    def board_and_sheet(self) -> tuple[chess.Board, dict]:
        board = chess.Board(BISHOP_TAKES)
        board.push_san("Bxc6")
        return board, composed_sheet(board.fen())

    def test_previous_move_is_a_reference(self):
        board, sheet = self.board_and_sheet()
        text = "Your opponent just played Bxc6, so you are now 3 points behind in material."
        self.assertEqual(kinds(text, sheet, board=board), [])
        self.assertEqual(kinds(text, sheet), [("illegal_move", "Bxc6")])

    def test_previous_move_keeps_the_present_anchor(self):
        board, sheet = self.board_and_sheet()
        sheet["engine"]["multipv"] = [{"rank": 1, "san": "Kd2", "uci": "e1d2", "score": 0.0, "pv_san": ["Kd2"],
                                       "pv_uci": ["e1d2"]}]
        self.assertEqual(kinds("Your opponent just played Bxc6, so you are now 2 points behind in material.", sheet,
                               board=board),
                         [("material_mismatch", "you are now 2 points behind in material")])

    def test_other_illegal_moves_are_still_flagged(self):
        board, sheet = self.board_and_sheet()
        self.assertEqual(kinds("Your opponent just played Bxd7.", sheet, board=board), [("illegal_move", "Bxd7")])
        sheet["engine"]["multipv"] = [{"rank": 1, "san": "Kd2", "uci": "e1d2", "score": 0.0, "pv_san": ["Kd2"],
                                       "pv_uci": ["e1d2"]}]
        self.assertEqual(kinds("The best move is Bxc6.", sheet, board=board), [("role_mismatch", "Bxc6")])


def detail(text: str, sheet: dict, **kwargs) -> str:
    return verify(text, sheet, locale="en", **kwargs)["issues"][0]["detail"]


class PieceUnitMaterialTests(TableMixin, unittest.TestCase):
    """Material claims in piece units. That piece's count or that much material must match."""

    def test_true_and_false_claims_both_sides(self):
        # ROOK_D1: White rook, Black knight, one pawn each — material White +2, White is up the exchange.
        self.check_table(composed_sheet(ROOK_D1), [
            ("White is up the exchange.", []),
            ("You're the exchange up.", []),
            ("Black is down the exchange.", []),
            ("Black has an extra knight.", []),
            ("You have one more rook.", []),
            ("You have a rook more.", []),
            ("Your opponent is a piece up.", []),
            ("You are down a piece.", []),
            ("White is down the exchange.", [("material_mismatch", "White is down the exchange")]),
            ("You're a knight up.", [("material_mismatch", "You're a knight up")]),
            ("White has an extra knight.", [("material_mismatch", "White has an extra knight")]),
            ("I have one fewer rook.", [("material_mismatch", "I have one fewer rook")]),
            ("White is a piece up.", [("material_mismatch", "White is a piece up")]),
            ("You are up a queen.", [("material_mismatch", "You are up a queen")]),
        ])
        self.check_table(composed_sheet(ROOK_D1, viewer="black"), [
            ("You are down the exchange.", []),
            ("You are up the exchange.", [("material_mismatch", "You are up the exchange")]),
        ])

    def test_both_readings(self):
        self.check_table(composed_sheet(KNIGHT_PAWNS), [
            ("White is a knight up.", []),                      # the knight count only (material is +2)
            ("White has one fewer bishop.", []),
        ])
        self.check_table(composed_sheet(BISHOP_UP), [
            ("White is a knight up.", []),                      # the material only (+3; the knights are equal)
            ("White is up a piece.", []),
            ("White is up a rook.", [("material_mismatch", "White is up a rook")]),
        ])

    def test_wording_answers_in_the_claim_unit(self):
        self.assertEqual(detail("You're a knight up.", composed_sheet(ROOK_D1)),
                         "‘You're a knight up’ — in this position, you have 1 fewer knight.")
        self.assertEqual(detail("You are up a queen.", composed_sheet(ROOK_D1)),
                         "‘You are up a queen’ — in this position, both sides have the same number of queens.")
        self.assertEqual(detail("White is down the exchange.", composed_sheet(ROOK_D1)),
                         "‘White is down the exchange’ — in this position, White is 2 points ahead.")

    def test_not_claims(self):
        line = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"])
        self.check_table(line, [
            ("Down the exchange.", []),
            ("You have a rook.", []),
            ("In the evaluation, White is up a queen.", []),
            ("White has an extra knight on the kingside.", []),
            ("Is White up a queen?", []),
            ("I wouldn't say White is up a queen.", []),
            ("White is not up a queen.", []),
            ("You gave up the rook, so you are down a queen.", []),
            ("After Rxd5, White is up a queen.", []),
            ("White will be up a queen.", []),
            ("The rook is behind a knight.", []),
        ])


class PawnCountWordingTests(unittest.TestCase):
    """A pawn-count warning answers in pawns, not points."""

    def test_pawn_count_is_answered_in_pawns(self):
        self.assertEqual(detail("Black has one extra pawn.", composed_sheet(ROOK_PAWNS)),
                         "‘Black has one extra pawn’ — in this position, Black has 2 more pawns.")
        self.assertEqual(detail("White has an extra pawn.", composed_sheet(EVEN)),
                         "‘White has an extra pawn’ — in this position, both sides have the same number of pawns.")
        self.assertEqual(detail("White has one more pawn.", composed_sheet(ROOK_PAWNS)),
                         "‘White has one more pawn’ — in this position, White has 2 fewer pawns.")


class PreviousOwnerTests(unittest.TestCase):
    """Who played the move that led to this board. The side not to move did."""

    def board_and_sheet(self, viewer: str = "white") -> tuple[chess.Board, dict]:
        board = chess.Board(BISHOP_TAKES)
        board.push_san("Bxc6")
        return board, composed_sheet(board.fen(), viewer=viewer)

    def test_wrong_owner_is_flagged_both_viewers(self):
        board, sheet = self.board_and_sheet()
        for text, expected in (("You just played Bxc6, so you are behind.", [("role_mismatch", "Bxc6")]),
                               ("I played Bxc6 earlier.", [("role_mismatch", "Bxc6")]),
                               ("Your move Bxc6 was good.", [("role_mismatch", "Bxc6")]),
                               ("Your opponent just played Bxc6.", []),
                               ("If you play Bxc6, you win.", [])):          # not a past move
            with self.subTest(text=text):
                self.assertEqual(kinds(text, sheet, board=board), expected)
        self.assertEqual(detail("You just played Bxc6.", sheet, board=board),
                         "Bxc6 wasn't your move: your opponent just played it.")
        board, sheet = self.board_and_sheet(viewer="black")
        self.assertEqual(kinds("You just played Bxc6.", sheet, board=board), [])
        self.assertEqual(detail("Your opponent just played Bxc6.", sheet, board=board),
                         "Bxc6 wasn't your opponent's move: you just played it.")


class BlunderCheckAdviceTests(TableMixin, unittest.TestCase):
    """A "blunder check" is advice, not a verdict on the move."""

    def test_advice_is_not_a_verdict(self):
        self.check_table(ok_sheet(ROOK_D1), [
            ("Do a quick blunder check before every move.", []),
            ("Blunder-checking every move helps. Check every move for blunders.", []),
            ("Make blunder checks a habit.", []),
            ("Do a blunder check. This move is a blunder.", [("tone", "blunder")]),
            ("This move is a blunder.", [("tone", "blunder")]),
        ])

    def test_a_check_that_reports_a_result_is_a_verdict(self):
        self.check_table(ok_sheet(ROOK_D1), [
            ("A blunder was confirmed.", [("tone", "blunder")]),
            ("Avoid blunders by checking every move.", []),
        ])


class PieceUnitRound1Tests(TableMixin, unittest.TestCase):
    """Developed, attacking or defending pieces are no material claim, and the value reading needs a piece imbalance."""

    def test_development_and_attack_counts_are_not_claims(self):
        self.check_table(composed_sheet(EVEN), [
            ("White has three more pieces developed.", []),
            ("You have one more piece developed than your opponent.", []),
            ("White has an extra piece in the attack.", []),
            ("Your opponent has two more pieces defending the king.", []),
            ("White has two more pieces aimed at f7.", []),
            ("You're down a knight's worth of time.", []),
            ("It feels like Black is a bishop down, because the bishop is stuck.", []),
            ("White has one more rook.", [("material_mismatch", "White has one more rook")]),
            # a context word counts only in the claim's own clause
            ("White is a piece up, so attack.", [("material_mismatch", "White is a piece up")]),
            ("The bishop is passive, but White is a piece up.", [("material_mismatch", "White is a piece up")]),
        ])

    def test_value_reading_needs_a_piece_imbalance(self):
        self.check_table(composed_sheet(PAWNS_ONLY), [
            ("Black is a knight up.", [("material_mismatch", "Black is a knight up")]),
            ("Black is a piece up.", [("material_mismatch", "Black is a piece up")]),
            ("White is down a bishop.", [("material_mismatch", "White is down a bishop")]),
            ("Black has three more pawns.", []),
        ])
        self.check_table(composed_sheet(BISHOP_UP), [("White is a knight up.", [])])


class OpponentRoleAfterTests(unittest.TestCase):
    """The role named after the token is the other side's move."""

    def test_role_after_the_token(self):
        sheet = OpponentMovesTests().sheet()
        self.assertEqual(verify("d5 is your opponent's best reply.", sheet, locale="en").get("opponent_moves"), ["d5"])
        self.assertEqual(verify("Ne2 is your opponent's threat.", sheet, locale="en").get("opponent_moves"), ["Ne2"])
        self.assertNotIn("opponent_moves",
                         verify("d5 is your opponent's best reply.", OpponentMovesTests().sheet("black"), locale="en"))


if __name__ == "__main__":
    unittest.main()

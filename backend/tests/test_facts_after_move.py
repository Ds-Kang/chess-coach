"""Static facts read the board the review shows: hanging pieces after the move, the best/played comparison at quiet
points, and the revealed depth of a real loss only. Positions from public games (Tal–Larsen 1965, the Opera game,
Réti–Tartakower 1910)."""
from __future__ import annotations

import unittest

import chess

from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis import features as F
from chess_tutor.card import select as S
from chess_tutor.locales.en import render as EN
from tests import card_corpus as CC

TAL_18 = "rqb2rk1/3nb1pp/p2p4/3P1pP1/1p1B1P2/3B1Q2/PPP4P/2K1R2R b - - 1 18"
TAL_22 = "rq4k1/1b2R1pp/p2p4/3PnrP1/1p1BQP1P/8/PPP5/2K4R b - - 2 22"
TAL_25 = "r4qk1/1b2R1pp/p2p4/3PP1P1/1p1B3P/5r2/PPP1Q3/2K4R b - - 4 25"
TAL_12 = "rqb2rk1/1p2bppp/p1nppn2/8/3NPPP1/2N1BQ2/PPP4P/2KR1B1R b - - 1 12"
TAL_4 = "r1bqkbnr/pp1ppppp/2n5/8/3NP3/8/PPP2PPP/RNBQKB1R b KQkq - 0 4"
OPERA_11 = "rn2kb1r/p3qppp/5n2/1p2p1B1/2B1P3/1Q6/PPP2PPP/R3K2R w KQkq - 0 11"
RETI_5 = "rnbqkb1r/pp2pppp/2p2n2/8/3PN3/3Q4/PPP2PPP/R1B1KBNR b KQkq - 2 5"
HANG_KNIGHT = "4k3/8/4p3/8/8/2N5/8/4K3 w - - 0 1"


def _squares(items: list[dict]) -> set[str]:
    return {h["square"] for h in items}


def _moves(board: chess.Board, sans: str) -> list[chess.Move]:
    probe = board.copy()
    out = []
    for san in sans.split():
        out.append(probe.parse_san(san))
        probe.push(out[-1])
    return out


def _texts(sheet: dict) -> list[str]:
    return [line["text"] for line in EN.render_fact_lines(sheet)]


class HangingAfterTheMoveTest(unittest.TestCase):

    def test_a_piece_the_move_defends_is_not_hanging(self):
        # 18...Rf7 defends the bishop on e7, which Re1 attacked before the move.
        board = chess.Board(TAL_18)
        self.assertIn("e7", _squares(F.hanging(board)))
        self.assertNotIn("e7", _squares(FS.review_hanging(board, board.parse_san("Rf7"))))

    def test_a_piece_the_move_captured_is_not_hanging(self):
        board = chess.Board(TAL_25)
        self.assertIn("e7", _squares(F.hanging(board)))
        hanging = FS.review_hanging(board, board.parse_san("Qxe7"))
        self.assertNotIn("e7", _squares(hanging))
        self.assertIn("f3", _squares(hanging))           # the rook Qxe7 left to Qe2 is

    def test_the_capturer_of_an_even_trade_is_not_hanging(self):
        # 12...Nxd4: Bxd4 takes back, the exchange is still going on.
        board = chess.Board(TAL_12)
        move = board.parse_san("Nxd4")
        after = board.copy()
        after.push(move)
        self.assertIn("d4", _squares(F.hanging(after)))
        self.assertNotIn("d4", _squares(FS.review_hanging(board, move)))

    def test_the_capturer_of_a_losing_capture_still_hangs(self):
        # Qxe5+ takes a pawn the f6 pawn defends: the queen is left en prise.
        board = chess.Board("4k3/8/5p2/4p3/3Q4/8/8/4K3 w - - 0 1")
        self.assertIn("e5", _squares(FS.review_hanging(board, board.parse_san("Qxe5+"))))

    def test_an_attacker_pinned_to_its_queen_does_not_count(self):
        # After 10...cxb5 the knight on f6 is pinned to the queen on e7 by Bg5: Nxe4 would give up the queen.
        self.assertNotIn("e4", _squares(F.hanging(chess.Board(OPERA_11))))
        unpinned = OPERA_11.replace("p3qppp/5n2", "p4ppp/4qn2")
        self.assertEqual({h["square"]: h["attackers"] for h in F.hanging(chess.Board(unpinned))}.get("e4"), ["f6"])

    def test_the_sheet_reads_the_board_after_the_move(self):
        board = chess.Board(TAL_18)
        sheet = CC.scripted(TAL_18, "Rf7", base=[("Bd8 Qh5 Nc5 Bxg7", -1.2), ("Rf7 h4 Nc5 g6", -4.0)],
                            after=("h4 Nc5 g6 hxg6 h5 g5", -4.0))
        self.assertEqual(sheet["tactics"]["hanging_basis"], "after_played")
        self.assertEqual(sheet["tactics"]["hanging"], FS.review_hanging(board, board.parse_san("Rf7")))
        self.assertFalse(any("bishop on e7 is under attack" in t for t in _texts(sheet)))


class QuietComparisonTest(unittest.TestCase):

    def test_the_walk_finishes_an_exchange(self):
        # 4...e6 Nc3 Nf6 Nxc6: the 4-ply point is between Nxc6 and bxc6.
        board = chess.Board(TAL_4)
        line = _moves(board, "e6 Nc3 Nf6 Nxc6 bxc6 e5 Nd5")
        end, plies, quiet = FS.walk_quiet(board, line, FS.DELTA_PLIES)
        self.assertEqual((plies, quiet), (5, True))
        self.assertEqual(F.material_diff(end, chess.BLACK)["diff"], 0)

    def test_a_line_cut_after_a_capture_is_not_quiet(self):
        # Réti–Tartakower 5...e5 dxe5 Qxd3: the PV stops before cxd3.
        board = chess.Board(RETI_5)
        self.assertFalse(FS.walk_quiet(board, _moves(board, "e5 dxe5 Qxd3"), FS.DELTA_PLIES)[2])
        self.assertTrue(FS.walk_quiet(board, _moves(board, "e5 dxe5 Qxd3 cxd3"), FS.DELTA_PLIES)[2])

    def test_a_book_move_has_no_difference_rows(self):
        sheet = CC.scripted(TAL_4, "e6", base=[("Nf6 Nc3 e5 Ndb5 d6 Bg5 a6", 0.2), ("e6 Nc3 Nf6 Nxc6 bxc6 e5", 0.1)],
                            after=("Nc3 Nf6 Nxc6 bxc6 e5 Nd5", 0.1))
        self.assertEqual(sheet["features"]["delta"], [])
        self.assertFalse(any(t.startswith("Material:") for t in _texts(sheet)))

    def test_a_line_that_mates_says_nothing_about_material(self):
        # The best line mates; Rxc1 wins a knight instead, so the played line is 3 points richer at a quiet point.
        fen = "6k1/5ppp/8/8/8/8/5PPP/1Rn3K1 w - - 0 1"
        sheet = CC.scripted(fen, "Rxc1", base=[("h3 Na2 Kh2 h6", "M5"), ("Rxc1 h6 h3 Kh7", 3.0)],
                            after=("h6 h3 Kh7", 3.0))
        self.assertIn(S.get(sheet, "engine", "judgement", "label"), ("mistake", "blunder"))
        self.assertEqual(sheet["features"]["delta_info"]["quiet"], {"best": True, "played": True})
        self.assertEqual(sheet["features"]["delta"], [])
        self.assertEqual([row["feature"] for row in F.delta(sheet["features"]["after_best_line"],
                                                             sheet["features"]["after_played_line"])], ["material"])

    def test_noise_rows_are_left_out(self):
        best = F.features_now(chess.Board(TAL_4), chess.BLACK)
        played = F.features_now(chess.Board(TAL_4.replace("2n5", "8").replace("r1bqkbnr", "r1bqkb1r")),
                                chess.BLACK)
        rows = {row["feature"] for row in F.delta(best, played)}
        self.assertTrue(rows <= set(F.DELTA_FEATURES))
        self.assertIn("material", rows)
        self.assertFalse(rows & {"space", "worst_piece", "hanging"})


class RevealedDepthTest(unittest.TestCase):

    def test_a_recapture_is_not_a_loss(self):
        # 25...Qxe7 Qxf3: White only takes back what Black just took.
        board = chess.Board(TAL_25)
        move = board.parse_san("Qxe7")
        after = board.copy()
        after.push(move)
        refutation = _moves(after, "Qxf3 dxe5 Re1 Rd8 Rxe5 Qf7 Qxf7+ Kxf7")
        self.assertIsNone(FS.revealed_depth(board, move, refutation, chess.BLACK))

    def test_a_piece_given_away_shows_on_the_reply(self):
        board = chess.Board(HANG_KNIGHT)
        move = board.parse_san("Nd5")
        after = board.copy()
        after.push(move)
        self.assertEqual(FS.revealed_depth(board, move, _moves(after, "exd5 Kd2 Kd7 Kd3 Kd6"), chess.WHITE), 1)

    def test_only_a_bad_move_gets_a_loss_or_a_tail(self):
        sheet = CC.scripted(TAL_25, "Qxe7", base=[("Qxe7 Qxf3 dxe5 Re1 Rd8 Rxe5", -1.0), ("Bxd5 Rxb7 Bxb7", -2.0)],
                            after=("Qxf3 dxe5 Re1 Rd8 Rxe5 Qf7 Qxf7+ Kxf7", -1.0))
        self.assertIsNone(sheet["depth_width"]["revealed_depth_plies"])
        width = [t for t in _texts(sheet) if "decent move" in t]
        self.assertEqual(width, ["There is only one decent move in this position."])

    def test_a_given_away_piece_is_named_by_the_principle_check(self):
        lost = CC.scripted(HANG_KNIGHT, "Nd5", base=[("Kd2 Kd7 Kd3", 2.5), ("Nd5 exd5 Kd2", -0.5)],
                           after=("exd5 Kd2 Kd7 Kd3 Kd6", -0.5))
        self.assertEqual(lost["depth_width"]["revealed_depth_plies"], 1)
        self.assertTrue(S.gave_away(lost))
        self.assertTrue(any("loss shows up as material about 1 move later" in t for t in _texts(lost)))

    def test_no_free_material_principle_on_a_best_move(self):
        # 22...Qf8 is the engine's best move; before it the rook on f5 hung, after it the bishop on b7 does.
        sheet = CC.scripted(TAL_22, "Qf8", base=[("Qf8 fxe5 Qxe7 Qxf5", 1.0), ("Rf7 Rxf7 Kxf7", -2.0)],
                            after=("fxe5 Rf4 Qe3 Qxe7 Qxf4 dxe5", 1.0))
        self.assertIn("b7", _squares(sheet["tactics"]["hanging"]))
        self.assertFalse(S.gave_away(sheet))
        plan = S.principle_plan(sheet)
        self.assertNotEqual((plan or {}).get("key"), "principle.no_free_material")


if __name__ == "__main__":
    unittest.main()

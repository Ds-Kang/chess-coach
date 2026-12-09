"""Tactical motifs and the "explains" rule (`analysis/motifs.py`). No engine or network.

Textbook positions (one per motif), branches of the explains rule, regression shapes for wrong answers, hanging
sub-kinds, static pins and mate in 1.
"""
from __future__ import annotations

import unittest

import chess

from chess_tutor.analysis import motifs as M
from chess_tutor.analysis.chessutil import replay
from tests.fact_helpers import ucis


def explain(fen: str, sans: str, **kw) -> dict:
    return M.explain_line(chess.Board(fen), ucis(fen, sans), **kw)


def refutation(fen_before: str, played_san: str, reply_sans: str) -> dict:
    """Explains the refutation line after the played move (attacker = the mover's opponent)."""
    before = chess.Board(fen_before)
    played = before.parse_san(played_san)
    after = before.copy()
    after.push(played)
    return M.explain_line(after, ucis(after.fen(), reply_sans), before_played=before, played_uci=played.uci())


TEXTBOOK = [
    ("fork", "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+ Kd7 Nxa8"),
    ("pin", "4k2p/8/2n5/8/3P4/8/8/4KB2 w - - 0 1", "Bb5 h6 d5 h5 dxc6"),
    ("pin", "3q2k1/6pp/5n2/6B1/4P3/8/8/6K1 w - - 0 1", "e5 Kh8 exf6 gxf6"),
    ("skewer", "3q4/8/8/3k4/8/8/8/1R2K3 w - - 0 1", "Rd1+ Ke4 Rxd8"),
    ("discovered_check", "3qk3/8/8/4N3/8/8/8/4R1K1 w - - 0 1", "Nc6+ Kf7 Nxd8+"),
    ("removal_of_defender", "6k1/5ppp/5n2/3b4/8/8/1B6/3R2K1 w - - 0 1", "Bxf6 gxf6 Rxd5"),
    ("overload", "3q2k1/3b1p1p/5bp1/1B6/8/5Q2/8/6K1 w - - 0 1", "Bxd7 Qxd7 Qxf6"),
    ("back_rank_mate", "6k1/5ppp/8/8/8/8/8/4R1K1 w - - 0 1", "Re8#"),
    ("trapped", "6k1/5ppp/8/8/8/8/bPK5/8 w - - 0 1", "b3 Kf8 Kb2 Ke7 Kxa2"),
    ("promotion", "8/P5k1/8/8/8/8/8/4K3 w - - 0 1", "a8=Q"),
    ("pinned_defender", "4k3/8/2n5/1B6/3b4/8/8/3R2K1 w - - 0 1", "Rxd4"),
    ("hanging", "4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1", "Qxd5"),
    ("none", "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3", "Bb5 a6 Ba4 Nf6"),
]


class TextbookTest(unittest.TestCase):
    def test_thirteen_textbook_positions(self):
        for want, fen, line in TEXTBOOK:
            with self.subTest(want=want, line=line):
                self.assertEqual(explain(fen, line)["motif"], want)

    def test_fork_fields(self):
        out = explain(*TEXTBOOK[0][1:])
        self.assertEqual(out["reason_key"], "fork")
        self.assertEqual(out["piece_square"], "c7")
        self.assertEqual(out["piece"], "N")
        self.assertEqual(out["target_squares"], ["a8", "e8"])
        self.assertEqual(out["target_pieces"], ["r", "k"])       # python-chess symbols: uppercase = white
        self.assertEqual((out["start_ply"], out["key_ply"], out["move_san"], out["move_uci"]), (0, 0, "Nc7+", "b5c7"))
        self.assertEqual(out["pre_uci"], [])
        self.assertEqual(out["captured"], "R")
        self.assertEqual(out["gain"], 5)
        self.assertEqual(out["line_plies"], 3)

    def test_pin_kinds_and_squares(self):
        absolute = explain(*TEXTBOOK[1][1:])
        self.assertEqual(absolute["reason_key"], "pin_absolute")
        self.assertEqual(absolute["target_squares"], ["c6", "e8"])
        relative = explain(*TEXTBOOK[2][1:])
        self.assertEqual(relative["reason_key"], "pin_relative")
        self.assertEqual(relative["target_pieces"], ["n", "q"])

    def test_discovered_check_points_at_the_revealed_piece(self):
        out = explain(*TEXTBOOK[4][1:])
        self.assertEqual(out["piece_square"], "e1")          # the rook whose line opened
        self.assertEqual(out["moved_square"], "c6")          # the knight that stepped aside
        self.assertEqual(out["captured"], "Q")

    def test_mate_has_distance(self):
        out = explain(*TEXTBOOK[7][1:])
        self.assertEqual(out["mate_in"], 1)
        self.assertIsNone(out["captured"])

    def test_removal_and_overload_start_at_the_lure(self):
        removal = explain(*TEXTBOOK[5][1:])
        self.assertEqual((removal["start_ply"], removal["move_san"]), (0, "Bxf6"))
        overload = explain(*TEXTBOOK[6][1:])
        self.assertEqual((overload["start_ply"], overload["move_san"]), (0, "Bxd7"))
        self.assertEqual(overload["target_squares"], ["f6", "d7"])     # the guarded square, the lured-to square

    def test_trapped_key_move_is_the_one_that_closes_the_net(self):
        out = explain(*TEXTBOOK[8][1:])
        self.assertEqual((out["key_ply"], out["move_san"], out["pre_uci"]), (2, "Kb2", ["b2b3", "g8f8"]))
        self.assertEqual(out["target_squares"], ["a2"])

    def test_empty_or_illegal_line_is_none(self):
        board = chess.Board()
        self.assertIsNone(M.explain_line(board, []))
        self.assertIsNone(M.explain_line(board, ["e7e5"]))
        with self.assertRaises(ValueError):
            M.explain_line(board, ["e2e4"], attacker=chess.BLACK)


class ExplainsRuleTest(unittest.TestCase):
    def test_window_motif_after_ply_four_is_not_named(self):
        """The same fork starting on the attacker's 6th ply is outside the window: material, but no name."""
        fen = "r3k3/7p/8/1N6/8/8/7P/4K3 w - - 0 1"
        out = explain(fen, "h3 h6 h4 Kd8 Kd2 Ke8 Nc7+ Kd7 Nxa8")
        # Nxa8 (ply 9) is a PV capture past the window end, so it counts toward material; the fork starts outside it.
        self.assertEqual((out["motif"], out["why"]), ("none", "material_unexplained"))
        self.assertEqual(explain(fen, "Nc7+ Kd7 Nxa8")["motif"], "fork")

    def test_gain_below_two_is_no_material_even_with_a_fork(self):
        out = explain("r3k3/8/8/1N6/8/8/8/1n2K3 w - - 0 1", "Nc7+ Kd7 Ke2 Kxc7")
        self.assertEqual((out["motif"], out["why"]), ("none", "no_material"))

    def test_fork_needs_its_target_to_fall(self):
        """There was a fork, but what was actually won is a different free piece → that piece (hanging) is the name."""
        out = explain("r3k3/7p/8/1N6/8/8/8/6Kn w - - 0 1", "Nc7+ Kd7 Kxh1 Rb8 Nb5 h6 Kg2 h5")
        self.assertEqual(out["motif"], "hanging")
        self.assertEqual(out["target_squares"], ["h1"])
        self.assertEqual((out["key_ply"], out["move_san"]), (2, "Kxh1"))

    def test_truncated_line_does_not_claim_the_next_capture(self):
        """A PV truncated by a hash hit (2 plies) does not make a gain or motif from a capture not yet played.

        Counting the trailing SEE capture (Nxa8) as the next capture would call this a fork.
        """
        out = explain("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+ Kd7")
        self.assertEqual((out["motif"], out["why"], out["gain"]), ("none", "no_material", 0))
        self.assertEqual(explain("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+ Kd7 Nxa8")["motif"], "fork")

    def test_truncated_discovered_attack_is_not_inflated(self):
        """The 2-ply PV `Bxh2+ Kf1` plus a trailing Qxd4 stop would read gain 4, "discovered attack: you lose the knight";
        really it is one pawn via Bxh2+ Kxh2 Qxd4. Neither may get a name."""
        fen = "3qk3/8/3b4/8/3N4/8/7P/6K1 b - - 0 1"
        short = explain(fen, "Bxh2+ Kf1")
        self.assertEqual((short["motif"], short["why"], short["gain"]), ("none", "no_material", 1))
        full = explain(fen, "Bxh2+ Kxh2 Qxd4")
        self.assertEqual((full["motif"], full["why"], full["gain"]), ("none", "no_material", 1))
        self.assertTrue(full["exchanged"])

    def test_material_unexplained_and_no_material_are_both_abstentions(self):
        quiet = explain(*TEXTBOOK[12][1:])
        self.assertEqual(quiet, {"motif": "none", "why": "no_material", "gain": 0, "line_plies": 4,
                                 "exchanged": False})
        self.assertIn(quiet["why"], M.ABSTAIN_WHY)

    def test_label_order_mate_first_then_hanging_then_earliest(self):
        found = [M._Found("fork", 2, 2, 2, [1]), M._Found("pin", 0, 0, 0, [2]),
                 M._Found("loose_material", 0, 0, 0, [3]), M._Found("hanging", 0, 0, 0, [4], net=3, static=True)]
        self.assertEqual(M._choose(found, gain=4).kind, "hanging")          # one hanging piece explains G−1 or more
        self.assertEqual(M._choose(found, gain=5).kind, "pin")              # otherwise the earliest
        self.assertEqual(M._choose(found + [M._Found("mate", 0, 0, 0, [5])], gain=5).kind, "mate")
        same_ply = [M._Found("pin", 2, 2, 2, [1]), M._Found("fork", 2, 2, 2, [2])]
        self.assertEqual(M._choose(same_ply, gain=5).kind, "fork")          # same ply: fork > pin
        minor = [M._Found("loose_material", 0, 0, 0, [1]), M._Found("trapped", 4, 4, 4, [2])]
        self.assertEqual(M._choose(minor, gain=5).kind, "trapped")         # minor motifs come last
        refine = [M._Found("hanging", 0, 0, 0, [7], net=3, static=True),
                  M._Found("recapture_allows_mate", 0, 0, 0, [7])]
        self.assertEqual(M._choose(refine, gain=3).kind, "recapture_allows_mate")

    def test_engine_mate_without_the_mate_in_the_line(self):
        out = M.explain_line(chess.Board("6k1/5ppp/8/8/8/8/8/4R1K1 w - - 0 1"), ["g1f1"], mate_in=2)
        self.assertEqual((out["motif"], out["reason_key"], out["mate_in"]), ("mate", "mate_engine", 2))
        far = M.explain_line(chess.Board("6k1/5ppp/8/8/8/8/8/4R1K1 w - - 0 1"), ["g1f1"], mate_in=7)
        self.assertEqual((far["motif"], far["reason_key"]), ("mate", "mate_far"))


class FailureCauseTest(unittest.TestCase):
    """Regression cases for five ways a line was misnamed: a far mate over a hanging queen, a pinned or checked
    "trapped" piece, a pawn in front of the queen as a pin, a zwischenzug, a discovered check."""

    def test_far_mate_does_not_beat_a_hanging_queen(self):
        out = explain("7k/p5pp/8/3q4/8/8/8/3Q2K1 w - - 0 1", "Qxd5 a6 Qd7 a5 Kf1 a4 Qd8#")
        self.assertEqual(out["motif"], "hanging")
        self.assertEqual(out["target_squares"], ["d5"])

    def test_trapped_not_while_in_check_or_pinned(self):
        pinned = chess.Board("7k/6n1/8/8/8/8/8/B5RK b - - 0 1")       # g7 knight: attacked and immobile, but pinned
        self.assertGreaterEqual(M.en_prise(pinned, chess.G7, chess.WHITE), 2)
        self.assertEqual(M.trapped(pinned, chess.WHITE), [])
        in_check = chess.Board("8/5ppp/4k3/8/8/1P6/bK6/4R3 b - - 0 1")
        free = chess.Board("8/5ppp/4k3/8/8/1P6/bK6/8 b - - 0 1")
        self.assertEqual([f.targets for f in M.trapped(free, chess.WHITE)], [[chess.A2]])
        self.assertEqual(M.trapped(in_check, chess.WHITE), [])

    def test_a_pawn_in_front_of_the_queen_is_not_pinned(self):
        board = chess.Board("3q2k1/8/5p2/6B1/8/8/8/6K1 w - - 0 1")
        self.assertEqual([f for f in M.line_pieces(board, chess.BLACK) if f.kind == "pin"], [])
        self.assertEqual(M.pins_on_board(board), [])

    def test_zwischenzug_before_taking_the_piece_en_prise(self):
        out = explain("4k3/8/8/3n4/8/8/8/3Q2K1 w - - 0 1", "Qh5+ Ke7 Qxd5")
        self.assertEqual(out["motif"], "hanging")
        self.assertEqual((out["start_ply"], out["key_ply"], out["move_san"]), (0, 2, "Qxd5"))
        self.assertEqual(out["pre_uci"], ["d1h5", "e8e7"])

    def test_discovered_check_realised_on_the_moved_pieces_target(self):
        out = explain(*TEXTBOOK[4][1:])
        self.assertEqual(out["motif"], "discovered_check")
        self.assertIn("d8", out["target_squares"])


class TightenedRulesTest(unittest.TestCase):

    def test_trade_started_by_the_played_move_is_not_hanging(self):
        """The played move started a trade (Nxc6 bxc6), so the mover lost nothing: not "hanging"."""
        before = "4k3/1p6/2n5/8/3N4/8/8/4K3 w - - 0 1"
        out = refutation(before, "Nxc6", "bxc6 Ke2 Kd7 Kd3 Kd6 Ke4 Ke6")
        self.assertEqual((out["motif"], out["why"]), ("none", "no_material"))
        board = chess.Board(before)
        board.push_san("Nxc6")
        after_only = M.explain_line(board, ucis(board.fen(), "bxc6 Ke2 Kd7 Kd3 Kd6 Ke4 Ke6"))
        self.assertEqual(after_only["motif"], "hanging")    # baseline = material after the move: reads as hanging

    def test_recapture_then_loose_pawns(self):
        """A move that ends the opponent's trade by recapturing (...gxf6), then two pawns are lost: loose material."""
        before = chess.Board("8/1pp1k1p1/5N2/8/8/8/8/1KR5 b - - 0 1")
        played = before.parse_san("gxf6")
        self.assertEqual(M.baseline_material(None, chess.WHITE, before, played.uci()), 5 - 3)
        out = refutation(before.fen(), "gxf6", "Rxc7+ Ke6 Rxb7")
        self.assertEqual(out["motif"], "loose_material")

    def test_recapturing_a_capturer_is_not_hanging(self):
        """Recapturing a piece that just captured is not hanging; the gain (the rook at the end) has no explanation: abstain."""
        out = explain("r5k1/8/8/6b1/8/1P6/8/1RB3K1 w - - 0 1", "Kh2 Bxc1 Rxc1 Ra4 bxa4")
        self.assertEqual((out["motif"], out["why"]), ("none", "material_unexplained"))

    def test_traded_back_is_not_hanging(self):
        out = explain("4r2k/2Nr2pp/8/8/8/8/PPPR2PP/6K1 b - - 0 1", "Rxd2 Nxe8 Rxc2 Nf6 Rxb2 h3 Rxa2 Kh1")
        self.assertEqual(out["motif"], "none")

    def test_pinned_attacker_does_not_make_a_piece_en_prise(self):
        board = chess.Board("4k3/8/8/b2n4/8/8/3R4/4K3 w - - 0 1")    # d2 rook pinned by the a5 bishop, can't take d5
        self.assertEqual(M.swap(board.copy(stack=False), chess.D5, chess.WHITE), 3)
        self.assertEqual(M.en_prise(board, chess.D5, chess.WHITE), 0)

    def test_one_square_exchange_is_not_overload(self):
        """Qxf6 Nxf6 Bxf6: a one-square exchange where the recapturing knight is taken again is a hanging queen (SEE 3),
        not an overload."""
        out = explain("4k3/8/3Q1q2/8/4n3/8/1B6/4K3 w - - 0 1", "Qxf6 Nxf6 Bxf6")
        self.assertEqual((out["motif"], out["target_squares"]), ("hanging", ["f6"]))

    def test_mate_threat_is_tied_to_what_it_forced(self):
        """Qe5 (threatening Qg7#) ... Qf6 (block) Qxf6: the threatening piece wins the blocker cleanly: mate threat.
        The mark is the king's square (g8), not the empty square the mating move would land on."""
        out = explain("3q2k1/5p1p/3Q2p1/8/4n3/8/1B6/6K1 w - - 0 1", "Qe5 Qf6 Qxf6 Nxf6 Bxf6")
        self.assertEqual((out["motif"], out["move_san"], out["target_squares"]), ("threatens_mate", "Qe5", ["g8"]))
        # An unrelated piece winning on an unrelated square is not a gain the threat produced.
        board = chess.Board("3q2k1/5p1p/3Q2p1/8/4n3/r7/1B6/6K1 w - - 0 1")
        moves = [board.parse_san(san) for san in ("Qe5",)]
        probe = board.copy()
        probe.push(moves[0])
        for san in ("Kf8", "Bxa3"):
            move = probe.parse_san(san)
            moves.append(move)
            probe.push(move)
        found = M._Found("threatens_mate", 0, 0, 0, [])
        self.assertFalse(M._threat_paid_off(found, moves, {chess.A3: 2}, window=3))
        parried = [moves[0], chess.Move.from_uci("d8f6"), chess.Move.from_uci("e5f6")]
        self.assertTrue(M._threat_paid_off(found, parried, {chess.F6: 2}, window=3))

    def test_mate_threat_with_a_later_key_move_has_no_hanging_target(self):
        """A mate threat has no target squares; with the key move not at ply 0, `_public` must not look up a hanging
        sub-kind and raise IndexError."""
        board = chess.Board("3q2k1/5p1p/3Q2p1/8/4n3/8/1B6/6K1 w - - 0 1")
        boards, moves, _, _ = replay(board, ["g1h1", "e4c5", "d6e5", "d8f6", "e5f6"])
        found = M._Found("threatens_mate", 2, 2, 2, [], marks=[chess.G8], piece=chess.D6, reason="threatens_mate")
        out = M._public(found, moves, boards, {}, 3, len(moves), None, None)
        self.assertEqual((out["motif"], out["key_ply"], out["move_san"], out["target_squares"]),
                         ("threatens_mate", 2, "Qe5", ["g8"]))
        self.assertNotIn("sub", out)

    def test_mate_marks_the_king_in_the_scene(self):
        """A mate's marked square is the king's square in the scene (just before the key move); the final mated square
        may be empty in that scene."""
        out = explain("7k/6pp/8/8/8/8/8/R5K1 w - - 0 1", "Ra8+")
        self.assertEqual((out["motif"], out["target_squares"], out["target_pieces"]), ("back_rank_mate", ["h8"], ["k"]))

    def test_overload_needs_a_forced_departure(self):
        """If the defender left voluntarily, not to recapture or answer a check, it is not an overload."""
        fen = "3q2k1/3b1p1p/5bp1/1B6/8/5Q2/8/6K1 w - - 0 1"
        self.assertEqual(explain(fen, "Bxd7 Qxd7 Qxf6")["motif"], "overload")
        out = explain(fen, "Kh1 Qa5 Qxf6")
        self.assertNotEqual(out["motif"], "overload")


def mirror_move(move: chess.Move) -> chess.Move:
    return chess.Move(chess.square_mirror(move.from_square), chess.square_mirror(move.to_square), move.promotion)


def mirrored(fen: str, line: list[str]) -> tuple[str, list[str]]:
    board = chess.Board(fen).mirror()
    return board.fen(), [mirror_move(chess.Move.from_uci(u)).uci() for u in line]


def both(case: tuple[str, str]) -> list[dict]:
    """`explain_line` for (FEN, SAN line) and for its colour-mirrored copy."""
    fen, sans = case
    line = ucis(fen, sans)
    flipped_fen, flipped = mirrored(fen, line)
    return [M.explain_line(chess.Board(fen), line), M.explain_line(chess.Board(flipped_fen), flipped)]


class HangingAtStartTest(unittest.TestCase):
    """"hanging" only applies to a piece already capturable with SEE >= 2 when the line starts."""

    # A defended rook is won for a knight after a check; nothing attacked the d2 rook at the start.
    DEFENDED_ROOK = ("5r2/6pk/8/7N/8/2N5/3r4/6K1 w - - 0 1", "Nf6+ Kg6 Nfe4 Rfd8 Nxd2 Rxd2 Kf1 Kf5")
    # The opponent ignores the queen attack (Rc1) and the queen falls on ply 4; it was not hanging at the start.
    IGNORED_QUEEN = ("6k1/5ppp/2q5/8/3n4/8/6PP/1R3BK1 w - - 0 1", "Rc1 Nf3+ gxf3 h6 Rxc6 Kh7 Kg2 g5")
    PLAIN = ("4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1", "Qxd5 Ke7 Ke2 Kf6 Ke3 Kg6 Kf4 Kh6")

    def test_defended_rook_won_after_a_check_is_not_hanging(self):
        for out in both(self.DEFENDED_ROOK):
            self.assertNotEqual(out["motif"], "hanging", out)
            self.assertGreaterEqual(out["gain"], 2)

    def test_queen_won_after_an_ignored_attack_is_not_hanging(self):
        for out in both(self.IGNORED_QUEEN):
            self.assertNotEqual(out["motif"], "hanging", out)
            self.assertGreaterEqual(out["gain"], 2)
            if out["motif"] == "none":
                self.assertEqual(out["why"], "material_unexplained")

    def test_a_plain_hanging_piece_is_still_named(self):
        for out in both(self.PLAIN):
            self.assertEqual((out["motif"], out["key_ply"]), ("hanging", 0))

    def test_subtype_never_contradicts_en_prise_at_start(self):
        before = chess.Board("4k3/8/2n5/3p4/8/8/3N4/4KB2 w - - 0 1")
        out = refutation(before.fen(), "Bc4", "dxc4 Nxc4 Kd7 Ke2 Ke6 Ke3")
        self.assertEqual((out["motif"], out["sub"]), ("hanging", "moved_into_attack"))
        after = before.copy()
        after.push_san("Bc4")
        self.assertGreaterEqual(M.en_prise(after, chess.parse_square(out["target_squares"][0]), chess.BLACK), 2)


class PrecisionAuditTest(unittest.TestCase):
    """Wrong-answer shapes from the rare-motif precision audit, plus correct cases of the same motifs.

    Positions rebuild the failure shapes from scratch; white and black are both checked (`mirrored`).
    """

    # Two captures in one c6 exchange counted separately gave "loose material"; the gain is mostly the free e7 bishop: abstain.
    LOOSE_TWICE = ("2r1r3/1p2b3/k1n5/3N3p/8/5B1K/2R5/2R5 w - - 0 1", "Nxe7 h4 Bxc6 Rxc6 Rxc6 bxc6 Rxc6+ Kb7")
    LOOSE_PAWNS = ("2r5/8/8/8/7K/2P1P3/k7/8 b - - 0 1", "Rxc3 Kg4 Rxe3 Kg5 Kb2 Kf6 Kc2 Kf7")
    # Two pawns are picked up and rooks traded; recapturing a rook the defender took first is not a "capture winning 2 or more".
    LOOSE_THEN_TRADE = ("k5r1/8/8/1p2p2p/8/3Q4/6R1/3K2R1 w - - 0 1", "Qxb5 h4 Qxe5 h3 Rg7 Rxg7 Rxg7 h2")
    # After taking the defender (e6 knight) the g5 queen is "won"; really it is a queen trade-back for ...Bxa4.
    REMOVAL_TRADE = ("7k/3b4/4n3/6q1/Q2N4/8/8/K7 w - - 0 1", "Nxe6 Bxa4 Nxg5 Kg8 Nf3 Kf7 Kb2 Ke6")
    # The rook takes the defending knight (-2) and wins the bishop (+3): 1 point; the gain of 2 came from the later Rxh5.
    REMOVAL_LATER = ("8/1p5k/2n5/4b2p/8/8/K7/2R1R3 w - - 0 1", "Rxc6 bxc6 Rxe5 Kg7 Rxh5 Kg6 Rh4 Kf5")
    REMOVAL_TEXTBOOK = (TEXTBOOK[5][1], TEXTBOOK[5][2])
    # Of the two pawns guarding the d4 queen only c5 is pinned (e5 recaptures), so the pin is unrelated to the gain.
    ONE_PINNED_OF_TWO = ("5k2/8/7p/1Np1p3/3q4/B7/7K/8 w - - 0 1", "Kh1 h5 Nxd4 exd4 Kh2 h4")
    ONLY_PINNED = ("5k2/6r1/8/1Np5/3q4/B7/7K/8 w - - 0 1", "Kh1 Rg6 Nxd4 Rg4 Kh2 Rxd4")
    # Before the trapped h1 knight is taken, black first wins the b4 knight (a trade); the gain of 2 is two pawns (e4, b7).
    TRAPPED_TRADE = ("8/1p6/7k/8/rN2p3/3BK3/7P/7n w - - 0 1", "Bxe4 Rxb4 Bxh1 Kg5 Bxb7 Kh4 Kf3 Kh3")
    TRAPPED_BISHOP = ("8/8/1p6/b7/7k/1PP5/8/4K3 w - - 0 1", "b4 Kh3 bxa5 bxa5 Kf2 Kh2 Kf3 Kh3")
    # The b4 knight and d6 queen both hang from the start; the pin after Bxb4 is not why material is gained.
    PIN_ON_HANGING = ("8/2p5/1p1q3k/2n5/1n6/7K/8/3RB3 w - - 0 1", "Bxb4 Kh5 Rxd6 cxd6 Kg3 Kg5 Kf3 Kf5")
    # Correct names that stay: recapturing a piece the attacker captured with is no trade; a skewer on a rook is a skewer.
    DISCOVERED_AFTER_RECAPTURE = ("1k6/3p4/4p3/R1N4b/8/7p/8/1K6 w - - 0 1", "Nxe6 Kc8 Kc2 dxe6 Rxh5 Kd7 Rxh3 Ke7")
    SKEWER_PARTLY_EN_PRISE = ("6r1/4Nk2/3P4/8/8/8/8/5B1K w - - 0 1", "Bc4+ Kf6 Bxg8 Kg7 Bd5 Kf6 Kg2 Ke5")
    # Two equal-value pieces hanging from the start: the one won first is the name (not square order, which differs per colour).
    TIE_KNIGHT_BISHOP = ("1b6/8/7k/8/3Q4/4n3/8/KR6 w - - 0 1", "Rxb8 Kg6 Qxe3")
    TIE_TWO_KNIGHTS = ("1n6/8/7k/8/3Q4/4n3/8/KR6 w - - 0 1", "Rxb8 Kg6 Qxe3")

    def test_one_exchange_is_not_counted_twice_as_loose_material(self):
        for out in both(self.LOOSE_TWICE):
            self.assertEqual((out["motif"], out.get("why"), out["gain"]), ("none", "material_unexplained", 4), out)

    def test_loose_pawns_are_still_named(self):
        black, white = both(self.LOOSE_PAWNS)
        self.assertEqual((black["motif"], black["target_squares"], black["gain"]), ("loose_material", ["c3", "e3"], 2))
        self.assertEqual((white["motif"], white["target_squares"], white["gain"]), ("loose_material", ["c6", "e6"], 2))

    def test_loose_pawns_then_a_rook_trade(self):
        for out in both(self.LOOSE_THEN_TRADE):
            self.assertEqual((out["motif"], out["key_ply"], out["gain"]), ("loose_material", 0, 2), out)

    def test_queen_recapture_is_not_removal_of_the_defender(self):
        for out in both(self.REMOVAL_TRADE):
            self.assertEqual((out["motif"], out.get("why"), out["gain"]), ("none", "material_unexplained", 3), out)

    def test_removal_must_win_by_itself(self):
        for out in both(self.REMOVAL_LATER):
            self.assertEqual((out["motif"], out.get("why"), out["gain"]), ("none", "material_unexplained", 2), out)

    def test_removal_of_the_defender_is_still_named(self):
        for out in both(self.REMOVAL_TEXTBOOK):
            self.assertEqual((out["motif"], out["key_ply"], out["captured"]), ("removal_of_defender", 0, "B"))

    def test_one_pinned_defender_among_others_is_not_pinned_defender(self):
        for out in both(self.ONE_PINNED_OF_TWO):
            self.assertEqual((out["motif"], out["captured"]), ("hanging", "Q"), out)

    def test_pinned_defender_when_every_defender_is_pinned(self):
        for out in both(self.ONLY_PINNED):
            self.assertEqual((out["motif"], out["key_ply"]), ("pinned_defender", 2), out)

    def test_trapped_piece_taken_after_a_trade_is_not_trapped(self):
        for out in both(self.TRAPPED_TRADE):
            self.assertEqual((out["motif"], out.get("why"), out["gain"]), ("none", "material_unexplained", 2), out)

    def test_trapped_bishop_is_still_named(self):
        for out in both(self.TRAPPED_BISHOP):
            self.assertEqual((out["motif"], out["captured"], out["key_ply"]), ("trapped", "B", 0), out)

    def test_pin_on_a_unit_already_en_prise_is_hanging(self):
        for out in both(self.PIN_ON_HANGING):
            self.assertEqual((out["motif"], out["captured"], out["key_ply"]), ("hanging", "Q", 2), out)

    def test_pin_is_still_named(self):
        for out in both((TEXTBOOK[1][1], TEXTBOOK[1][2])):
            self.assertEqual((out["motif"], out["reason_key"], out["captured"]), ("pin", "pin_absolute", "N"), out)

    def test_recapturing_the_capturer_is_not_a_trade(self):
        for out in both(self.DISCOVERED_AFTER_RECAPTURE):
            self.assertEqual((out["motif"], out["captured"]), ("discovered_attack", "B"), out)

    def test_skewer_beats_a_smaller_threat_on_the_same_piece(self):
        for out in both(self.SKEWER_PARTLY_EN_PRISE):
            self.assertEqual((out["motif"], out["captured"]), ("skewer", "R"), out)

    def test_equal_hanging_units_pick_the_same_one_for_both_colours(self):
        """Two equal-value hanging pieces: the one won first (b8/b1 on ply 0) is the name, and the marked square matches."""
        for case in (self.TIE_KNIGHT_BISHOP, self.TIE_TWO_KNIGHTS):
            white, black = both(case)
            self.assertEqual((white["motif"], white["key_ply"], white["target_squares"]), ("hanging", 0, ["b8"]))
            self.assertEqual((black["motif"], black["key_ply"], black["target_squares"]), ("hanging", 0, ["b1"]))
            self.assertEqual(white["captured"], black["captured"])

    def test_equal_hanging_units_keep_the_subtype_for_both_colours(self):
        """Same in a refutation line: after ...Ne3 (moved into attack), the first piece taken is the b8 bishop."""
        before = "1b6/8/7k/8/3Q2n1/8/8/KR6 b - - 0 1"
        out = refutation(before, "Ne3", "Rxb8 Kg6 Qxe3")
        board = chess.Board(before).mirror()
        played = board.parse_san("Ne6")
        after = board.copy()
        after.push(played)
        flipped = M.explain_line(after, ucis(after.fen(), "Rxb1 Kg3 Qxe6"), before_played=board,
                                 played_uci=played.uci())
        for res, square in ((out, "b8"), (flipped, "b1")):
            self.assertEqual((res["motif"], res.get("sub"), res["captured"], res["target_squares"]),
                             ("hanging", "ignored_threat", "B", [square]), res)

    def test_trade_before_helper(self):
        """Trade-back check: a preceding defender capture elsewhere of similar value counts; recapturing the attacker's capturer does not."""
        fen, sans = self.TRAPPED_TRADE
        boards, moves, _, _ = replay(chess.Board(fen), ucis(fen, sans))
        self.assertTrue(M._trade_before(2, moves, boards))        # Bxh1 after …Rxb4
        self.assertFalse(M._trade_before(0, moves, boards))
        fen, sans = self.DISCOVERED_AFTER_RECAPTURE
        boards, moves, _, _ = replay(chess.Board(fen), ucis(fen, sans))
        self.assertFalse(M._trade_before(4, moves, boards))       # Rxh5 after …dxe6 (recapturing Nxe6)


class PieceRealisationTest(unittest.TestCase):
    """Realisation follows the piece, not the square; intermezzos in trades; safe forks; strict back rank.

    Only the ideas of the Lichess puzzle tagger (AGPL) are borrowed; positions are rebuilt from scratch.
    """

    # b4 traps the a5 knight; it dies taking the c4 pawn (desperado), not on a5.
    TRAPPED_DESPERADO = ("8/1p6/7k/n2P4/2P5/3Q4/1P3K2/8 w - - 0 1", "b4 Nxc4 Qxc4 Kg5 Kg3 Kf5 Kh4 Ke5")
    # ...Nb4 threatens ...Qa2#. The queen blocks by taking the knight, but that queen is then taken on b4.
    THREAT_PARRIED_BY_CAPTURE = ("8/8/2n3k1/8/q7/8/1PPQ4/1KR5 b - - 0 1", "Nb4 Qxb4 Qxb4 Ka1 Kf5 Kb1 Ke4 Ka1")
    # Bxb7 Rxb7: the rook landed on b7 by capturing and was not hanging then. Next Nd6+ forks the king and that rook.
    FORK_AFTER_LANDING = ("1r2k3/1p6/8/7p/2N5/5B1K/8/8 w - - 0 1", "Bxb7 Rxb7 Nd6+ Kd7 Nxb7 Kc7 Na5 Kb6")
    # Nf6+ forks the h7 king and e8 rook but the g7 pawn takes it; the e1 rook wins the rook via the opened file: discovered attack.
    UNSAFE_FORK = ("4r3/6pk/8/8/4N3/K7/8/4R3 w - - 0 1", "Nf6+ gxf6 Rxe8 Kg6 Kb4 Kf5 Kc5 Kf4")
    UNSAFE_FORK_TAKES_ITSELF = ("4r3/6pk/8/8/4N3/K7/8/4R3 w - - 0 1", "Nf6+ Kh8 Nxe8 Kg8 Nd6 Kf8 Kb4 Kg8")
    # Re1 pins the e5 queen; it takes the pinning rook along the pin line and is taken at once (queen for rook).
    PINNED_TAKES_PINNER = ("4k3/8/8/p3q3/8/6P1/8/3Q1R1K w - - 0 1", "Re1 Qxe1+ Qxe1+ Kd7 Qe3 a4 Kg2 a3")
    # (position before the played move, played move, refutation line)
    # Inside the ...Qxd3 queen trade, Nxe7+ wins the rook (intermezzo) and the inserted knight is lost in the end (gain 2): abstain.
    INTERMEZZO = ("2k5/4r3/8/1q1N4/8/3Q4/2P5/K7 b - - 0 1", "Qxd3", "Nxe7+ Kd7 cxd3 Kxe7 Kb2 Kd6 Kc3 Kd5")
    # …Nxf3 gxf3 is a knight-for-knight trade. The gain came from the later fork — the f3 knight is not "hanging".
    FAIR_TRADE_THEN_FORK = ("4k3/1b6/8/4n3/2N5/5N2/K5P1/8 b - - 0 1", "Nxf3", "gxf3 Kf7 Nd6+ Ke7 Nxb7 Kd7 Na5 Kc7")
    # Nxe5 is free by SEE; regaining that knight with the e-file pin and ...d6 is a pin, not the end of a trade.
    FREE_PIECE_REGAINED_BY_PIN = ("4q2k/3p4/8/4b3/8/5N2/8/K3Q3 w - - 0 1", "Nxe5", "d6 Qc3 dxe5 Kb1 Kg8 Kc1 Kf8 Kd1")
    # A check wins the hanging rook (intermezzo), then the trade is recaptured; the hanging rook fully explains the gain of 5.
    INTERMEZZO_THAT_EXPLAINS = ("2k4r/8/8/8/6b1/5N2/4P3/QK6 b - - 0 1", "Bxf3", "Qxh8+ Kb7 exf3 Kc6 Kc2 Kd5 Kd3 Kc5")
    # The queen takes a defended pawn (a cheaper piece), so the recapture does not end a trade; the queen is the hanging piece.
    QUEEN_GRABS_DEFENDED_PAWN = ("1r5k/1p6/8/8/4Q3/8/8/2K5 w - - 0 1", "Qxb7", "Rxb7 Kd2 Kg7 Ke3 Kf6 Kf4 Ke6 Kg5")

    # One case per condition (removing it breaks the test). Nc7 forks the a8 rook and e6 queen, but the queen escapes with
    # check and Bd3 pins it: a pin, not a fork (an escaped target must move once and fall on the very next move).
    ESCAPED_TWICE = ("r7/7k/4q3/3N4/8/8/8/1K1R1B2 w - - 0 1", "Nc7 Qe4+ Bd3 Qxd3+ Rxd3 Rb8 Nb5 Kg6")
    ESCAPED_TAKEN_LATER = ("r7/7k/4q3/3N4/8/8/8/1K1R1B2 w - - 0 1", "Nc7 Qe4+ Bd3 Rg8 Bxe4+ Kh8 Kc2 Kg7")
    # The queen behind an existing relative pin is not followed; the Rg1 pin on ply 2 wins it.
    PIN_BEHIND_NOT_FOLLOWED = ("6k1/p7/8/R2n2q1/8/8/7K/4R3 w - - 0 1", "Kh1 a6 Rg1 Qxg1+ Kxg1 Ne3 Kf2 Nd5")
    # The rook that landed via ...Rxc6 hung to Nd4 on arrival (end of an exchange); the later Ba4 pin is not why it is won.
    LANDED_EN_PRISE = ("2r1k3/1p5p/2n5/3B4/3N4/8/7K/3B4 w - - 0 1", "Bxc6+ Rxc6 Ba4 h5 Nxc6 bxc6 Kg3 Kd7")
    # The d2 bishop hung from the start; even if trapped after Qxf6 and lost on g5, the hanging piece explains it.
    TRAPPED_BUT_HANGING_FROM_START = ("8/7k/5n2/6P1/2N5/P4Q2/1P1b1P2/1K1R4 w - - 0 1",
                                      "Qxf6 Bxg5 Qxg5 Kh8 Kc2 Kh7 Kd3 Kh8")

    def both_refutation(self, case):
        fen_before, played_san, reply_sans = case
        before = chess.Board(fen_before)
        played = before.parse_san(played_san)
        after = before.copy()
        after.push(played)
        line = ucis(after.fen(), reply_sans)
        flipped_fen, flipped = mirrored(after.fen(), line)
        flip_before = before.mirror()
        flip_played = mirror_move(played)
        return [M.explain_line(after, line, before_played=before, played_uci=played.uci()),
                M.explain_line(chess.Board(flipped_fen), flipped, before_played=flip_before,
                               played_uci=flip_played.uci())]

    def test_trapped_piece_that_dies_elsewhere_is_trapped(self):
        white, black = both(self.TRAPPED_DESPERADO)
        for out, square in ((white, "a5"), (black, "a4")):
            self.assertEqual((out["motif"], out["key_ply"], out["captured"], out["target_squares"]),
                             ("trapped", 0, "N", [square]), out)

    def test_mate_threat_parried_by_a_capture(self):
        """Taking, on its square, a defender that captured its way in to block is also a capture the threat produced."""
        for out in both(self.THREAT_PARRIED_BY_CAPTURE):
            self.assertEqual((out["motif"], out["key_ply"], out["gain"]), ("threatens_mate", 0, 6), out)

    def test_fork_of_a_piece_that_captured_into_place(self):
        for out in both(self.FORK_AFTER_LANDING):
            self.assertEqual((out["motif"], out["key_ply"], out["captured"]), ("fork", 2, "R"), out)

    def test_fork_needs_a_safe_forker_or_its_own_capture(self):
        for out in both(self.UNSAFE_FORK):
            self.assertEqual((out["motif"], out["key_ply"], out["captured"]), ("discovered_attack", 0, "R"), out)
        for out in both(self.UNSAFE_FORK_TAKES_ITSELF):
            self.assertEqual((out["motif"], out["key_ply"], out["captured"]), ("fork", 0, "R"), out)

    def test_pinned_piece_that_takes_the_pinner_and_dies(self):
        for out in both(self.PINNED_TAKES_PINNER):
            self.assertEqual((out["motif"], out["key_ply"], out["captured"]), ("pin", 0, "Q"), out)

    def test_intermezzo_in_a_trade_is_not_a_hanging_queen(self):
        """An intermezzo inside a queen trade is not "hanging queen"; abstain until there is an intermezzo motif."""
        for out in self.both_refutation(self.INTERMEZZO):
            self.assertEqual((out["motif"], out.get("why"), out["gain"]), ("none", "material_unexplained", 2), out)

    def test_a_fair_trade_is_not_hanging(self):
        for out in self.both_refutation(self.FAIR_TRADE_THEN_FORK):
            self.assertEqual((out["motif"], out["key_ply"], out["captured"]), ("fork", 2, "B"), out)

    def test_a_free_capture_regained_by_a_pin_stays_a_pin(self):
        for out in self.both_refutation(self.FREE_PIECE_REGAINED_BY_PIN):
            self.assertEqual((out["motif"], out["key_ply"], out["captured"]), ("pin", 0, "N"), out)

    def test_an_intermezzo_capture_that_explains_the_gain_is_hanging(self):
        """If the piece won by the intermezzo fully explains the gain, hanging is right; abstain only when net > gain + 1."""
        for out in self.both_refutation(self.INTERMEZZO_THAT_EXPLAINS):
            self.assertEqual((out["motif"], out.get("sub"), out["captured"], out["gain"]),
                             ("hanging", "ignored_threat", "R", 5), out)

    def test_a_capture_of_a_cheaper_piece_is_not_a_trade(self):
        for out in self.both_refutation(self.QUEEN_GRABS_DEFENDED_PAWN):
            self.assertEqual((out["motif"], out.get("sub"), out["captured"]), ("hanging", "moved_into_attack", "Q"), out)

    def test_an_escaped_target_must_fall_on_the_next_move_after_one_flight(self):
        for case in (self.ESCAPED_TWICE, self.ESCAPED_TAKEN_LATER):
            for out in both(case):
                self.assertEqual((out["motif"], out["key_ply"], out["captured"]), ("pin", 2, "Q"), out)

    def test_a_pin_follows_only_the_pinned_piece_along_its_line(self):
        white, black = both(self.PIN_BEHIND_NOT_FOLLOWED)
        for out, san in ((white, "Rg1"), (black, "Rg8")):
            self.assertEqual((out["motif"], out["key_ply"], out["move_san"], out["captured"]), ("pin", 2, san, "Q"), out)

    def test_a_target_en_prise_when_it_landed_is_an_exchange(self):
        for out in both(self.LANDED_EN_PRISE):
            self.assertEqual((out["motif"], out.get("why"), out["gain"]), ("none", "material_unexplained", 2), out)

    def test_an_escaped_target_hanging_from_the_start_is_not_trapped(self):
        for out in both(self.TRAPPED_BUT_HANGING_FROM_START):
            self.assertEqual((out["motif"], out["key_ply"], out["captured"]), ("hanging", 0, "N"), out)

    def followed(self, fen, sans, kind, target, flip=False):
        """Calls `_followed_hits` directly (one condition, no line context). `flip` swaps colours."""
        board = chess.Board(fen)
        line = ucis(fen, sans)
        if flip:
            fen, line = mirrored(fen, line)
            board, target = chess.Board(fen), chess.square_mirror(target)
        boards, moves, _, _ = replay(board, line)
        caps = [i for i in range(0, len(moves), 2) if boards[i].is_capture(moves[i])]
        clean = {i: M.capture_net(boards[i], moves[i]) >= M.MIN_GAIN and not M._trade_before(i, moves, boards)
                 for i in caps}
        found = M._Found(kind, 0, 0, 0, [target])
        return M._followed_hits(found, caps, moves, boards, clean, board.turn)

    def test_a_target_that_trades_itself_is_not_realised(self):
        """A target that flees capturing equal value and dies (queen takes queen, recaptured) is a trade: net - captured
        value < 2."""
        fen, sans = "3q3k/8/2n5/1B6/8/8/8/3Q1R1K w - - 0 1", "Bxc6 Qxd1 Rxd1"
        for flip in (False, True):
            self.assertEqual(self.followed(fen, sans, "discovered_attack", chess.D8, flip), [])
        # In the same line, if the queen dies after taking a rook (net 9 − 5) it is realised.
        hit = self.followed("3q3k/8/2n5/1B6/8/8/8/3R1R1K w - - 0 1", "Bxc6 Qxd1 Rxd1", "discovered_attack", chess.D8)
        self.assertEqual(hit, [(2, chess.QUEEN)])

    def test_an_escaped_target_needs_the_span_to_win_by_itself(self):
        fen, sans = "3q3k/8/8/8/Q1r5/8/3P4/3R3K w - - 0 1", "Kg1 Rxa4 Kh1 Qxd2 Rxd2"
        for flip in (False, True):
            self.assertEqual(self.followed(fen, sans, "trapped", chess.D8, flip), [])

    def test_the_owed_recapture_is_not_the_lost_piece(self):
        """A queen taken as the owed recapture of a trade is not the "lost piece" (`captured`); even if its square is a
        target, report the other target's value."""
        fen_before, played_san, reply_sans = self.INTERMEZZO
        before = chess.Board(fen_before)
        played = before.parse_san(played_san)
        after = before.copy()
        after.push(played)
        line = ucis(after.fen(), reply_sans)
        for flip in (False, True):
            b, mv, start, ln = before, played, after, line
            if flip:
                fen, ln = mirrored(after.fen(), line)
                b, start = before.mirror(), chess.Board(fen)
                mv = mirror_move(played)
            boards, moves, _, _ = replay(start, ln)
            owed = M._owed_recapture(b, mv.uci(), moves, boards)
            self.assertEqual(owed, 2)
            captures = {moves[i].to_square: (i, boards[i].piece_type_at(moves[i].to_square), moves[i])
                        for i in range(0, len(moves), 2) if boards[i].is_capture(moves[i])}
            found = M._Found("fork", 0, 0, 0, [moves[0].to_square, moves[2].to_square])
            out = M._public(found, moves, boards, captures, 2, len(moves), b, mv.uci(), owed=owed)
            self.assertEqual(out["captured"], "R")

    # Negative cases that break if a condition is reverted (both colours).
    # cxb4 traps the a5 knight and it dies taking c4, but black at once takes back the h5 knight; the gain is two later pawns.
    PAID_BACK_AFTER_DESPERADO = ("4k2r/1pp5/8/n2P3N/1pP5/2PQ4/5K2/8 w - - 0 1", "cxb4 Nxc4 Qxc4 Rxh5 Qxc7 Rh4 Qxb7 Kf8")
    # Relative pin Re1 -> e5 knight -> e8 queen; the knight leaves the pin line taking f3 (check) and is taken at once.
    PINNED_PIECE_LEAVES_THE_LINE = ("k3q3/8/8/4n3/8/3P1P2/6PK/4R3 w - - 0 1", "d4 Nxf3+ gxf3 Qd7 Kg3 Ka7 Kf4 Kb6")
    # Smothered mate: front squares blocked and luft would have saved the king, but no rook/queen checks along the back rank.
    SMOTHERED_NOT_BACK_RANK = ("6rk/6pp/3N4/8/8/8/8/K7 w - - 0 1", "Nf7#")
    # axb4 parries the ...Qa2# threat of ...Nb4; taking a rook that later arrives on b4 is not a capture the threat produced.
    PARRY_PIECE_LEFT_THE_SQUARE = ("8/4b3/2n1q1k1/8/3R4/P7/1PP5/1KR5 b - - 0 1", "Nb4 axb4 Kh5 b5 Kg6 Rb4 Bxb4 Ka1")

    def test_a_desperado_paid_back_at_once_is_not_realised(self):
        for out in both(self.PAID_BACK_AFTER_DESPERADO):
            self.assertEqual((out["motif"], out.get("why"), out["gain"]), ("none", "material_unexplained", 2), out)

    def test_a_relatively_pinned_piece_that_leaves_the_line_is_not_followed(self):
        for out in both(self.PINNED_PIECE_LEAVES_THE_LINE):
            self.assertEqual((out["motif"], out.get("why"), out["gain"]), ("none", "material_unexplained", 2), out)

    def test_back_rank_needs_a_check_along_the_rank(self):
        for out in both(self.SMOTHERED_NOT_BACK_RANK):
            self.assertEqual((out["motif"], out["mate_in"]), ("mate", 1), out)

    def test_a_parry_piece_that_left_the_square_is_not_followed(self):
        for out in both(self.PARRY_PIECE_LEFT_THE_SQUARE):
            self.assertEqual((out["motif"], out.get("why"), out["gain"]), ("none", "material_unexplained", 2), out)

    def test_paid_back_helper(self):
        """If the defender takes back equal value elsewhere right after a capture, that capture won nothing by itself."""
        fen, sans = PrecisionAuditTest.REMOVAL_TRADE                 # Nxe6 …Bxa4 (queen) Nxg5
        boards, moves, _, _ = replay(chess.Board(fen), ucis(fen, sans))
        self.assertTrue(M._paid_back(0, moves, boards))
        self.assertFalse(M._won_by_itself(0, 0, moves, boards, chess.WHITE))
        self.assertFalse(M._paid_back(2, moves, boards))

    def test_back_rank_mate_needs_a_luft_that_would_have_saved_the_king(self):
        """Back-rank mate: the king is checked along its back rank, every front square holds its own piece, and pushing
        one of those pawns a square would have made the move not mate. Whether front squares are attacked is not checked."""
        cases = (
            ("2k5/1ppp4/8/8/8/8/7K/4R3 w - - 0 1", "Re8#", "back_rank_mate"),   # all blocked; …b6 frees b7
            ("2k5/1ppp4/8/8/8/8/4Q2K/8 w - - 0 1", "Qe8#", "back_rank_mate"),  # queen eyes d7 — still back rank
            ("2k5/1ppp4/8/1B6/8/8/7K/4R3 w - - 0 1", "Re8#", "back_rank_mate"),  # bishop eyes d7 — …b6 saves
            ("2k5/1pp5/8/1B6/8/8/7K/4R3 w - - 0 1", "Re8#", "mate"),            # luft d7 exists, bishop covers it
            ("7k/1R4pp/7P/8/8/8/K7/3R4 w - - 0 1", "Rd8#", "mate"),            # …g6: rook covers g7; h-pawn stuck
            ("r7/1q1k4/8/4b3/8/8/6PP/7K b - - 0 1", "Ra1#", "mate"),           # g3/h3: Q and B cover g2/h2
        )
        for fen, san, want in cases:
            for out in both((fen, san)):
                self.assertEqual((out["motif"], out["mate_in"]), (want, 1), (fen, out))
        before = chess.Board("2k5/1ppp4/8/8/8/8/4Q2K/8 w - - 0 1")
        move = before.parse_san("Qe8#")
        self.assertTrue(M.is_back_rank_mate(before, move))
        self.assertTrue(M.is_back_rank_mate(before.mirror(), mirror_move(move)))
        self.assertFalse(M.is_back_rank_mate(before, before.parse_san("Qe7")))   # not mate


class HangingSubTest(unittest.TestCase):
    def test_moved_into_attack(self):
        out = refutation("4k3/8/8/3p4/8/8/8/4KB2 w - - 0 1", "Bc4", "dxc4 Ke2 Kd7")
        self.assertEqual((out["motif"], out["sub"], out["reason_key"]), ("hanging", "moved_into_attack",
                                                                         "hanging_moved_into_attack"))

    def test_ignored_threat(self):
        out = refutation("4k3/8/8/3p4/4N3/8/7P/4K3 w - - 0 1", "h3", "dxe4 Ke2 Kd7")
        self.assertEqual(out["sub"], "ignored_threat")

    def test_defender_moved_away(self):
        out = refutation("4k3/8/1b6/8/3N4/2P5/8/4K3 w - - 0 1", "c4", "Bxd4 Ke2 Ke7")
        self.assertEqual(out["sub"], "defender_moved_away")

    def test_line_opened(self):
        out = refutation("4k3/8/8/8/1b6/2N5/8/4R1K1 w - - 0 1", "Nd5", "Bxe1 Kf1 Bb4")
        self.assertEqual((out["motif"], out["sub"]), ("hanging", "line_opened"))

    def test_a_piece_that_moved_in_during_the_line_is_not_hanging(self):
        """A square the defender walked into during the line (...Qb6 Qxb6) is not "hanging"; something else forced that move."""
        out = explain("4k3/q7/8/8/8/8/1B6/3QK3 w - - 0 1", "Qd4 Qb6 Qxb6")
        self.assertEqual((out["motif"], out["why"]), ("none", "material_unexplained"))

    def test_no_sub_without_the_played_move(self):
        self.assertNotIn("sub", explain("4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1", "Qxd5"))


class StaticFactsTest(unittest.TestCase):
    def test_pins_on_board(self):
        pins = M.pins_on_board(chess.Board("4k3/8/2n5/1B6/8/8/8/4K3 w - - 0 1"))
        self.assertEqual(pins, [{
            "pinned_color": "black", "absolute": True,
            "pinner_square": "b5", "pinner_piece": "B",
            "pinned_square": "c6", "pinned_piece": "n",
            "behind_square": "e8", "behind_piece": "k",
        }])

    def test_relative_pin_and_no_skewer(self):
        pins = M.pins_on_board(chess.Board("3q2k1/8/5n2/6B1/8/8/8/6K1 w - - 0 1"))
        self.assertEqual([(p["pinned_square"], p["absolute"]) for p in pins], [("f6", False)])
        self.assertEqual(M.pins_on_board(chess.Board("3q4/8/8/3k4/8/8/8/3RK3 w - - 0 1")), [])   # a skewer is not a pin

    def test_mate_threats_both_sides(self):
        mover = M.mate_threats(chess.Board("6k1/5ppp/8/8/8/8/8/4R1K1 w - - 0 1"))
        self.assertEqual(mover, [{"color": "white", "to_move": True, "san": "Re8#", "uci": "e1e8"}])
        opponent = M.mate_threats(chess.Board("r5k1/5ppp/8/5N2/8/8/5PPP/6K1 w - - 0 1"))
        self.assertEqual(opponent, [{"color": "black", "to_move": False, "san": "Ra1#", "uci": "a8a1"}])
        self.assertEqual(M.mate_threats(chess.Board()), [])

    def test_explain_line_is_fast(self):
        """One 12-ply line takes ~1.5 ms (measured); two per fact sheet do not affect the 0.2 s budget."""
        import time
        fen = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"
        line = ucis(fen, "Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O")
        board = chess.Board(fen)
        start = time.perf_counter()
        for _ in range(20):
            M.explain_line(board, line)
        self.assertLess((time.perf_counter() - start) / 20, 0.05)


if __name__ == "__main__":
    unittest.main()

"""Playstyle feature extraction: SEE and exchanges, and a short hand-made game per flag, clock, castling and book.

No engine, network or DB. Every game is a hand-made synthetic line with expected values worked out by hand (comments).
The book reads the repo's `shared/openings` (lichess `chess-openings`, CC0) as is.
"""
from __future__ import annotations

import time
import unittest

import chess

from chess_tutor.analysis import book
from chess_tutor.analysis.chessutil import PIECE_VALUE
from chess_tutor.analysis.see import best_see_capture, immediate_gain, mate_in_one, material, swap
from chess_tutor.style import rules
from chess_tutor.style.extract import (
    EVENT_KINDS,
    STYLE_FEATURES_VERSION,
    best_capture_net,
    extract_game,
    forces_mate_in_two,
    loss_avoidable,
    mate_avoidable,
    phase_index,
    subtype_of,
    threat_capture,
)


def row(moves: str, color: str = "white", tc: str = "60", result: str = "win",
        termination: str = "resign") -> dict:
    """One synthetic game row (`games` shape). The moves are a hand-written line, nothing private."""
    pgn = (f'[Event "Synthetic"]\n[White "a"]\n[Black "b"]\n[Result "*"]\n[TimeControl "{tc}"]\n\n'
           f"{moves} *\n")
    return {"id": "synthetic", "pgn": pgn, "time_control": tc, "my_color": color, "white_rating": 800,
            "black_rating": 790, "result": result, "termination": termination}


def from_fen(fen: str, moves: str, color: str = "white") -> dict:
    """A synthetic game starting from `[FEN]` (no book — only the flags are checked)."""
    r = row(moves, color=color)
    r["pgn"] = r["pgn"].replace('[TimeControl "60"]', f'[TimeControl "60"]\n[SetUp "1"]\n[FEN "{fen}"]')
    return r


COUNTED_KINDS = ("hang", "material_loss", "missed_capture", "missed_mate1", "allowed_mate1")
"""Event kinds named like their counters (the habit events `kingside_pawn_push` and `uncastled_open_center` count as
`kingside_push` and `open_center`)."""


def events(features: dict, side: str, kind: str) -> list[tuple]:
    return [(e["ply"], e["played_uci"], e["better_uci"]) for e in features["sides"][side]["events"][kind]]


def stackless(fen: str) -> chess.Board:
    return chess.Board(fen).copy(stack=False)


# SEE

class SwapTest(unittest.TestCase):
    def test_values_match_the_shared_table(self) -> None:
        self.assertEqual({chess.piece_symbol(pt): v for pt, v in PIECE_VALUE.items() if pt != chess.KING},
                         rules.PIECE_VALUES)

    def test_battery_backs_up_the_first_capture(self) -> None:
        # White Rd2+Rd1 (battery) vs black Nd5 (guarded by Rd8): Rxd5 (+3) Rxd5 (−5) Rxd5 (+5) → white +3.
        self.assertEqual(swap(stackless("3r2k1/8/8/3n4/8/8/3R4/3R2K1 w - - 0 1"), chess.D5, chess.WHITE), 3)
        # With a single rook black's recapture wins the rook, so no capture (stand pat) → 0.
        self.assertEqual(swap(stackless("3r2k1/8/8/3n4/8/8/3R4/6K1 w - - 0 1"), chess.D5, chess.WHITE), 0)

    def test_xray_through_the_vacated_square(self) -> None:
        # If white Rb5 takes Nc5, b5 empties and black Ra5 sees c5 (x-ray) → +3 −5 → no capture.
        self.assertEqual(swap(stackless("6k1/8/8/rRn5/8/8/8/6K1 w - - 0 1"), chess.C5, chess.WHITE), 0)
        self.assertEqual(swap(stackless("6k1/8/8/1Rn5/8/8/8/6K1 w - - 0 1"), chess.C5, chess.WHITE), 3)

    def test_king_never_captures_onto_a_defended_square(self) -> None:
        # Kd4 eyes the e5 pawn but the f6 pawn guards it → 0. Without the guard, +1.
        self.assertEqual(swap(stackless("6k1/8/5p2/4p3/3K4/8/8/8 w - - 0 1"), chess.E5, chess.WHITE), 0)
        self.assertEqual(swap(stackless("6k1/8/8/4p3/3K4/8/8/8 w - - 0 1"), chess.E5, chess.WHITE), 1)

    def test_board_is_restored(self) -> None:
        board = stackless("3r2k1/8/8/3n4/8/8/3R4/3R2K1 w - - 0 1")
        before = board.fen()
        swap(board, chess.D5, chess.WHITE)
        self.assertEqual(board.fen(), before)

    def test_pinned_first_capturer_is_not_a_capture(self) -> None:
        # Nd2 seems able to take the queen on f3 but is pinned by Bb4 (king e1) → the first capture must be legal, so 0.
        pinned = stackless("6k1/8/8/8/1b6/5q2/3N4/4K3 w - - 0 1")
        self.assertEqual(best_see_capture(pinned), 0)
        self.assertEqual(best_capture_net(pinned), (None, None))
        free = stackless("6k1/8/8/8/8/5q2/3N4/4K3 w - - 0 1")
        self.assertEqual(best_see_capture(free), 9)
        self.assertEqual(best_capture_net(free), (9, chess.Move.from_uci("d2f3")))

    def test_gain_counts_en_passant_and_promotion(self) -> None:
        board = chess.Board("6k1/8/8/3pP3/8/8/8/6K1 w - d6 0 1")
        self.assertEqual(immediate_gain(board, chess.Move.from_uci("e5d6")), 1)
        board = chess.Board("1r4k1/P7/8/8/8/8/8/6K1 w - - 0 1")
        self.assertEqual(immediate_gain(board, chess.Move.from_uci("a7b8q")), 5 + 8)
        self.assertEqual(immediate_gain(board, chess.Move.from_uci("a7a8q")), 8)

    def test_mate_in_one_is_exact(self) -> None:
        board = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
        self.assertEqual(mate_in_one(board), chess.Move.from_uci("h5f7"))
        self.assertIsNone(mate_in_one(chess.Board()))

    def test_material_and_phase(self) -> None:
        self.assertEqual(material(chess.Board(), chess.WHITE), 0)
        board = chess.Board("4k3/8/8/8/8/8/8/QR2K3 w - - 0 1")
        self.assertEqual((material(board, chess.WHITE), material(board, chess.BLACK)), (14, -14))
        self.assertEqual(phase_index(chess.Board()), 0)
        self.assertEqual(phase_index(board), 2)               # 2 pieces ≤ 6


# Flags

class FlagTest(unittest.TestCase):
    def test_hanging_episode_merges_consecutive_flags(self) -> None:
        # 3.Ng5 is simply taken by Qd8 (d8-e7-f6-g5 is open). 4.a3 and 5.a4 leave it there → one episode, first ply 5.
        f = extract_game(row("1. e4 e5 2. Nf3 Nc6 3. Ng5 a6 4. a3 h6 5. a4 b6"))
        self.assertEqual(f["sides"]["me"]["hang"], 1)
        self.assertEqual(events(f, "me", "hang"), [(5, "f3g5", None)])
        # Black skipped Qxg5 all three times → 3 missed free captures (best capture d8g5).
        self.assertEqual(events(f, "opp", "missed_capture"),
                         [(6, "a7a6", "d8g5"), (8, "h7h6", "d8g5"), (10, "b7b6", "d8g5")])
        self.assertEqual(f["sides"]["opp"]["hang"], 0)
        # Seen as black's game, me and opponent swap.
        g = extract_game(row("1. e4 e5 2. Nf3 Nc6 3. Ng5 a6 4. a3 h6 5. a4 b6", color="black"))
        self.assertEqual(g["sides"]["me"]["missed_capture"], 3)
        self.assertEqual(g["sides"]["opp"]["hang"], 1)

    def test_material_loss_ignores_a_trade_the_owner_completes(self) -> None:
        # After 5.Be2 black takes the knight with Nxf3+ (−3) and white recaptures 6.Bxf3 (0). Looking at only 2 plies
        # would have flagged −3.
        f = extract_game(row("1. e4 e5 2. Nf3 Nf6 3. Nc3 Nc6 4. d3 Nd4 5. Be2 Nxf3+ 6. Bxf3 Be7"))
        self.assertEqual(f["sides"]["me"]["material_loss"], 0)
        self.assertEqual(f["sides"]["opp"]["material_loss"], 0)
        self.assertEqual(f["final_balance"], 0)
        self.assertEqual(f["sides"]["me"]["hang"], 0)

    def test_real_material_loss_and_sustained_deficit(self) -> None:
        # 3.Qxf7+?? Kxf7: gives the queen for a pawn. 0 before the move → −8 after my next move (4.Nf3).
        f = extract_game(row("1. e4 e5 2. Qh5 Nc6 3. Qxf7+ Kxf7 4. Nf3 d6"))
        self.assertEqual(events(f, "me", "material_loss"), [(5, "h5f7", None)])
        self.assertEqual(events(f, "me", "hang"), [(5, "h5f7", None)])
        self.assertEqual((f["final_balance"], f["deficit_index"], f["lead_index"]), (-8, 6, None))
        g = extract_game(row("1. e4 e5 2. Qh5 Nc6 3. Qxf7+ Kxf7 4. Nf3 d6", color="black"))
        self.assertEqual((g["final_balance"], g["lead_index"], g["deficit_index"]), (8, 6, None))

    def test_mate_in_one_missed_and_allowed(self) -> None:
        # 3...Nf6 and 4...a6 allowed Qxf7#; white missed it once with 4.d3, then played 5.Qxf7#.
        f = extract_game(row("1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. d3 a6 5. Qxf7#"))
        me, opp = f["sides"]["me"], f["sides"]["opp"]
        self.assertEqual((me["mate1_chances"], me["missed_mate1"]), (2, 1))
        self.assertEqual(events(f, "me", "missed_mate1"), [(7, "d2d3", "h5f7")])
        self.assertEqual(events(f, "opp", "allowed_mate1"), [(6, "g8f6", None), (8, "a7a6", None)])
        self.assertEqual(me["allowed_mate1"], 0)
        # A capture that mates has net gain 99, so it is also a missed capture. The mating move has no flag.
        self.assertEqual(events(f, "me", "missed_capture"), [(7, "d2d3", "h5f7")])
        self.assertTrue(all(e["ply"] != 9 for kind in EVENT_KINDS for e in me["events"][kind]))

    def test_event_counts_equal_counters(self) -> None:
        f = extract_game(row("1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. d3 a6 5. Qxf7#"))
        for side in ("me", "opp"):
            for kind in COUNTED_KINDS:
                self.assertEqual(len(f["sides"][side]["events"][kind]), f["sides"][side][kind], (side, kind))
            for event in f["sides"][side]["events"]["allowed_mate1"]:
                self.assertEqual(set(event), {"ply", "fen_before", "played_uci", "better_uci"})
                chess.Board(event["fen_before"])                    # a parseable FEN
        self.assertEqual(set(EVENT_KINDS) - set(COUNTED_KINDS), {"kingside_pawn_push", "uncastled_open_center"})


# Unavoidable cases and mating lines are not counted

# White Rd1, black Nd5 (free). But Rxd5 empties the first rank: ...Re1#.
BACK_RANK = "4r1k1/5ppp/8/3n4/8/8/5PPP/3R2K1 w - - 0 1"
# The a2 pawn could take the b3 knight for free, but white played Re8+ Rxe8 Rxe8# (forced mate in 2).
MATE_IN_TWO = "2r3k1/5ppp/8/8/8/1n6/P3RPPP/4R1K1 w - - 0 1"
# Black has only three moves (g6, g5, gxh6) and all allow Rb8#.
FORCED_MATE = "7k/5Kpp/7P/8/8/8/8/1R6 b - - 0 1"
# Ne3 is pinned by Re8 and the d4 pawn attacks it. No white move saves the knight (every king move nets −3).
PINNED_KNIGHT = "4r1k1/8/8/8/3p4/4N3/8/4K3 w - - 0 1"


class AvoidabilityTest(unittest.TestCase):
    def test_a_capture_that_allows_mate_is_not_a_free_capture(self) -> None:
        board = stackless(BACK_RANK)
        self.assertEqual(best_capture_net(board), (3, chess.Move.from_uci("d1d5")))
        self.assertEqual(best_capture_net(board, mate_guard=True), (-99, chess.Move.from_uci("d1d5")))
        # At 1.h3, Rxd5 allows mate, so it is not a missed capture. After 1.h3 the king has luft and 2.Rxd5 is played.
        f = extract_game(from_fen(BACK_RANK, "1. h3 Kf8 2. Rxd5 Ke7"))
        self.assertEqual(f["sides"]["me"]["missed_capture"], 0)

    def test_a_forced_mate_in_two_is_not_a_missed_capture(self) -> None:
        board = stackless(MATE_IN_TWO)
        self.assertTrue(forces_mate_in_two(board, chess.Move.from_uci("e2e8")))
        self.assertFalse(forces_mate_in_two(board, chess.Move.from_uci("a2b3")))
        f = extract_game(from_fen(MATE_IN_TWO, "1. Re8+ Rxe8 2. Rxe8#"))
        self.assertEqual(f["sides"]["me"]["missed_capture"], 0)
        self.assertEqual(f["sides"]["me"]["hang"], 0)
        self.assertEqual(f["sides"]["me"]["material_loss"], 0)

    def test_allowed_mate_only_counts_when_avoidable(self) -> None:
        board = stackless(FORCED_MATE)
        self.assertFalse(mate_avoidable(board, chess.Move.from_uci("g7g6")))
        f = extract_game(from_fen(FORCED_MATE, "1... g6 2. Rb8#", color="black"))
        self.assertEqual((f["sides"]["me"]["allowed_mate1"], f["sides"]["me"]["allowed_mate1_forced"]), (0, 1))
        self.assertEqual(f["sides"]["opp"]["mate1_chances"], 1)
        # An avoidable allowance still counts (...g6 etc. instead of 3...Nf6).
        g = extract_game(row("1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. d3 a6 5. Qxf7#"))
        self.assertEqual((g["sides"]["opp"]["allowed_mate1"], g["sides"]["opp"]["allowed_mate1_forced"]), (2, 0))

    def test_unavoidable_hang_and_loss_are_counted_separately(self) -> None:
        board = stackless(PINNED_KNIGHT)
        self.assertFalse(loss_avoidable(board, chess.Move.from_uci("e1d2")))
        f = extract_game(from_fen(PINNED_KNIGHT, "1. Kd2 dxe3+ 2. Kd3 Kf7 3. Kc4 Kf6"))
        me = f["sides"]["me"]
        self.assertEqual((me["hang"], me["hang_unavoidable"], me["events"]["hang"]), (0, 1, []))
        self.assertEqual((me["material_loss"], me["material_loss_unavoidable"]), (0, 1))
        # An avoidable hanging piece still counts (there are many alternatives to 3.Ng5).
        h = extract_game(row("1. e4 e5 2. Nf3 Nc6 3. Ng5 a6 4. a3 h6 5. a4 b6"))
        self.assertEqual((h["sides"]["me"]["hang"], h["sides"]["me"]["hang_unavoidable"]), (1, 0))


# Subtypes, missed captures in decided games, habits

def subtypes(features: dict, side: str, kind: str) -> list[tuple]:
    return [(e["ply"], e["played_uci"], e["subtype"]) for e in features["sides"][side]["events"][kind]]


def lost(features: dict, side: str, kind: str) -> list[tuple]:
    """Per event: (square of the lost piece, square of the opponent piece capturing or attacking it)."""
    return [(e["lost_square"], e["attacker_square"]) for e in features["sides"][side]["events"][kind]]


class SubtypeTest(unittest.TestCase):
    def test_moved_into_attack_both_colours(self) -> None:
        # 3.Ng5 is simply taken by Qxg5 — the moved knight is the piece at stake.
        f = extract_game(row("1. e4 e5 2. Nf3 Nc6 3. Ng5 a6 4. a3 h6 5. a4 b6"))
        self.assertEqual(subtypes(f, "me", "hang"), [(5, "f3g5", "moved_into_attack")])
        self.assertEqual(lost(f, "me", "hang"), [("g5", "d8")])                     # Qd8 attacks g5
        self.assertEqual(f["sides"]["me"]["hang_subtypes"], {"moved_into_attack": 1, "ignored_threat": 0, "other": 0})
        # Black: 2...Ng4 hangs on the Qd1-g4 diagonal (e2 and f3 are empty).
        g = extract_game(row("1. e4 Nf6 2. d3 Ng4 3. a3 a6 4. Be2 Nf6", color="black"))
        self.assertEqual(subtypes(g, "me", "hang"), [(4, "f6g4", "moved_into_attack")])
        # 3.Qxf7+?? Kxf7: the capturing queen was taken. The hanging piece and the actual loss share a subtype.
        h = extract_game(row("1. e4 e5 2. Qh5 Nc6 3. Qxf7+ Kxf7 4. Nf3 d6"))
        self.assertEqual(subtypes(h, "me", "hang"), [(5, "h5f7", "moved_into_attack")])
        self.assertEqual(subtypes(h, "me", "material_loss"), [(5, "h5f7", "moved_into_attack")])
        self.assertEqual(lost(h, "me", "material_loss"), [("f7", "e8")])            # the Kxf7 that actually took it

    def test_ignored_threat_both_colours(self) -> None:
        # 2...e4 attacks the f3 knight (+2 even if the pawn is recaptured by a pawn); white plays 3.a4 and loses 2 after
        # 3...exf3 4.exf3.
        f = extract_game(row("1. Nf3 e5 2. a3 e4 3. a4 exf3 4. exf3 a6"))
        self.assertEqual(subtypes(f, "me", "hang"), [(5, "a3a4", "ignored_threat")])
        self.assertEqual(subtypes(f, "me", "material_loss"), [(5, "a3a4", "ignored_threat")])
        self.assertEqual((lost(f, "me", "hang"), lost(f, "me", "material_loss")), ([("f3", "e4")], [("f3", "e4")]))
        self.assertEqual(f["sides"]["me"]["material_loss_subtypes"],
                         {"moved_into_attack": 0, "ignored_threat": 1, "other": 0})
        # Black: 2.e5 attacks the f6 knight, yet 2...a6.
        g = extract_game(row("1. e4 Nf6 2. e5 a6 3. exf6 exf6 4. a3 a5", color="black"))
        self.assertEqual(subtypes(g, "me", "hang"), [(4, "a7a6", "ignored_threat")])
        self.assertEqual(lost(g, "me", "hang"), [("f6", "e5")])
        self.assertEqual(subtypes(g, "me", "material_loss"), [(4, "a7a6", "ignored_threat")])

    def test_other_when_a_defender_moves_away(self) -> None:
        # Only the b2 pawn guards Nc3 (Bb4 attacks it), and 1.b3 moves it away. The knight was not hanging before.
        f = extract_game(from_fen("6k1/8/8/8/1b6/2N5/PP6/6K1 w - - 0 1", "1. b3 Bxc3 2. Kf2 Kf7"))
        self.assertEqual(subtypes(f, "me", "hang"), [(1, "b2b3", "other")])
        self.assertEqual(subtypes(f, "me", "material_loss"), [(1, "b2b3", "other")])
        self.assertEqual(lost(f, "me", "material_loss"), [("c3", "b4")])
        g = extract_game(from_fen("6k1/pp6/2n5/1B6/8/8/8/6K1 b - - 0 1", "1... b6 2. Bxc6 Kf7 3. Kf2", color="black"))
        self.assertEqual(subtypes(g, "me", "hang"), [(1, "b7b6", "other")])
        self.assertEqual(subtypes(g, "me", "material_loss"), [(1, "b7b6", "other")])

    def test_threat_square_and_subtype_rules(self) -> None:
        board = stackless("6k1/8/8/8/1b6/2N5/PP6/6K1 w - - 0 1")
        after = board.copy(stack=False)
        after.push(chess.Move.from_uci("b2b3"))
        self.assertEqual(threat_capture(after, {chess.B3}).to_square, chess.C3)
        self.assertEqual(subtype_of(board, chess.Move.from_uci("b2b3"), chess.C3), "other")
        self.assertEqual(subtype_of(board, chess.Move.from_uci("b2b3"), None), "other")     # it was not a capture
        self.assertEqual(subtype_of(board, chess.Move.from_uci("c3d5"), chess.D5), "moved_into_attack")
        before = board.fen()
        subtype_of(board, chess.Move.from_uci("g1f1"), chess.C3)
        self.assertEqual(board.fen(), before)                                        # the saved board is not modified
        # For castling, the rook's destination also counts as a moved-to square.
        castle = stackless("4k3/8/8/8/8/8/5PPP/4K2R w K - 0 1")
        self.assertEqual(subtype_of(castle, chess.Move.from_uci("e1g1"), chess.F1), "moved_into_attack")
        # On equal net gain (black Qe4 attacks both unguarded Nb1 and Nh4) the moved piece wins, then the lower square
        # index.
        tie = stackless("k6K/8/8/8/4q2N/8/8/1N6 b - - 0 1")
        self.assertEqual(threat_capture(tie, {chess.H4}).to_square, chess.H4)
        self.assertEqual(threat_capture(tie, {chess.B1}).to_square, chess.B1)
        self.assertEqual(threat_capture(tie, set()).to_square, chess.B1)
        self.assertIsNone(threat_capture(stackless("k6K/8/8/8/8/8/8/8 b - - 0 1"), set()))


class DecidedCaptureTest(unittest.TestCase):
    def test_missed_capture_is_not_counted_when_already_five_up(self) -> None:
        # White Q+R vs black N (+11): missing Qxd5 twice is counted separately, not in the metric. Black's move (Kh8)
        # counts as usual.
        f = extract_game(from_fen("6k1/8/8/3n4/8/8/8/1R1Q2K1 w - - 0 1", "1. Kh1 Kh8 2. Kg1 Kg8"))
        me = f["sides"]["me"]
        self.assertEqual((me["missed_capture"], me["missed_capture_decided"], me["events"]["missed_capture"]),
                         (0, 2, []))
        # White Q vs black R+N (+1): the same miss counts.
        g = extract_game(from_fen("r5k1/8/8/3n4/8/8/8/3Q2K1 w - - 0 1", "1. Kh1 Kh8 2. Kg1 Kg8"))
        self.assertEqual((g["sides"]["me"]["missed_capture"], g["sides"]["me"]["missed_capture_decided"]), (2, 0))
        self.assertEqual(events(g, "me", "missed_capture"), [(1, "g1h1", "d1d5"), (3, "h1g1", "d1d5")])
        # Black to move (material from the mover's side): black Q+R vs white N.
        h = extract_game(from_fen("1r1q2k1/8/8/8/3N4/8/8/6K1 b - - 0 1", "1... Kh8 2. Kh1 Kg8 3. Kg1", color="black"))
        self.assertEqual((h["sides"]["me"]["missed_capture"], h["sides"]["me"]["missed_capture_decided"]), (0, 2))
        self.assertEqual(rules.CAPTURE_DECIDED, 5)


# White traded the d-pawn without castling (measured after move 12, a4; 13.Ng5?? hxg5 loses 3). Black 6...O-O.
OPEN_CENTER = ("1. e4 e5 2. d4 exd4 3. Qxd4 Nc6 4. Qe3 Nf6 5. Nc3 Be7 6. Bd2 O-O 7. Nf3 d6 8. Bd3 Be6 9. a3 a6 "
               "10. h3 h6 11. b3 b6 12. a4 a5 13. Ng5 hxg5 14. Rb1 Rb8")
# Black traded the d-pawn and did not castle (move 12, ...Rb8). White 6.O-O.
OPEN_CENTER_BLACK = ("1. e4 d5 2. exd5 Qxd5 3. Nc3 Qa5 4. Nf3 Nf6 5. Be2 Bg4 6. O-O Nc6 7. d3 e6 8. h3 Bh5 "
                     "9. a3 a6 10. b3 b6 11. a4 h6 12. Bb2 Rb8 13. Re1 Rh7")
# After white 4.O-O, my 4th move is 8.g4. After black 5...O-O, 16...g6 comes after the 10-move window (to ply 30).
KINGSIDE = ("1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O Nf6 5. d3 O-O 6. Nc3 d6 7. h3 h6 8. g4 a6 9. a3 a5 "
            "10. Rb1 Rb8 11. Ra1 Ra8 12. Rb1 Rb8 13. Ra1 Ra8 14. Rb1 Rb8 15. Ra1 Ra8 16. Rb1 g6")
# From a FEN, short castling then king shuffles filling 11 moves (ply 21).
SHUFFLE = " Ke7 3. Kh1 Kd7 4. Kg1 Ke7 5. Kh1 Kd7 6. Kg1 Ke7 7. Kh1 Kd7 8. Kg1 Ke7 9. Kh1 Kd7 10. Kg1 Ke7 11. Kh1"


class HabitTest(unittest.TestCase):
    def test_uncastled_open_center_both_colours(self) -> None:
        f = extract_game(row(OPEN_CENTER))
        self.assertEqual(f["sides"]["me"]["open_center"], {"flag": True, "loss": True})
        self.assertEqual(events(f, "me", "uncastled_open_center"), [(23, "a3a4", None)])     # my 12th move
        self.assertEqual(f["sides"]["opp"]["open_center"], {"flag": False, "loss": False})      # castled
        self.assertEqual(f["sides"]["opp"]["events"]["uncastled_open_center"], [])
        g = extract_game(row(OPEN_CENTER, color="black"))                                       # same game, I am black
        self.assertEqual((g["sides"]["me"]["open_center"], g["sides"]["opp"]["open_center"]),
                         ({"flag": False, "loss": False}, {"flag": True, "loss": True}))
        h = extract_game(row(OPEN_CENTER_BLACK, color="black"))
        self.assertEqual(h["sides"]["me"]["open_center"], {"flag": True, "loss": False})
        self.assertEqual(events(h, "me", "uncastled_open_center"), [(24, "a8b8", None)])
        self.assertEqual(h["sides"]["opp"]["open_center"]["flag"], False)

    def test_open_center_needs_the_enemy_queen_and_move_thirteen(self) -> None:
        shuffle = " ".join(f"{i}. {'Kf1' if i % 2 else 'Ke1'} {'Kd8' if i % 2 else 'Ke8'}" for i in range(1, 13))
        # No white pawns on the d and e files and no castling. Flagged if the opponent's queen is on, not otherwise.
        queen = extract_game(from_fen("q3k3/8/8/8/8/8/PPP2PPP/R3K2R w KQ - 0 1", shuffle + " 13. Kf1"))
        self.assertEqual(queen["sides"]["me"]["open_center"], {"flag": True, "loss": False})
        bare = extract_game(from_fen("4k3/8/8/8/8/8/PPP2PPP/R3K2R w KQ - 0 1", shuffle + " 13. Kf1"))
        self.assertEqual(bare["sides"]["me"]["open_center"], {"flag": False, "loss": False})
        # A king that walked to the g-file without castling is not "in the centre" (move 12, Kg1); the f-file king above
        # (Kf1/Ke1 shuffle) was flagged.
        walk = " ".join(f"{i}. {'Kf1' if i % 2 else 'Kg1'} {'Kd8' if i % 2 else 'Ke8'}" for i in range(1, 13))
        g_file = extract_game(from_fen("q3k3/8/8/8/8/8/PPP2PPP/R3K3 w Q - 0 1", walk + " 13. Kf1"))
        self.assertEqual(g_file["sides"]["me"]["open_center"], {"flag": False, "loss": False})
        self.assertEqual(rules.OPEN_CENTER_KING_FILES, (2, 3, 4, 5))
        # Not measured without my 13th move.
        short = extract_game(from_fen("q3k3/8/8/8/8/8/PPP2PPP/R3K2R w KQ - 0 1", shuffle))
        self.assertIsNone(short["sides"]["me"]["open_center"])
        self.assertEqual(short["sides"]["me"]["events"]["uncastled_open_center"], [])

    def test_kingside_pawn_push_after_castling_both_colours(self) -> None:
        f = extract_game(row(KINGSIDE))
        self.assertEqual(f["sides"]["me"]["kingside_push"], {"flag": True, "ply": 15})
        self.assertEqual(events(f, "me", "kingside_pawn_push"), [(15, "g2g4", None)])
        self.assertEqual(f["sides"]["opp"]["kingside_push"], {"flag": False, "ply": None})   # g6 is outside the window
        g = extract_game(row(KINGSIDE, color="black"))
        self.assertEqual((g["sides"]["me"]["kingside_push"], g["sides"]["opp"]["kingside_push"]),
                         ({"flag": False, "ply": None}, {"flag": True, "ply": 15}))
        # A game that does not fill the window (10 moves after castling) is not measured.
        short = extract_game(row(KINGSIDE[:KINGSIDE.index(" 9. a3")]))
        self.assertEqual((short["sides"]["me"]["kingside_push"], short["sides"]["opp"]["kingside_push"]), (None, None))
        self.assertEqual(short["sides"]["me"]["events"]["kingside_pawn_push"], [])
        # Long castling is out of scope.
        long = extract_game(row("1. d4 d5 2. Nc3 Nc6 3. Bf4 Bf5 4. Qd2 Qd7 5. O-O-O O-O-O"))
        self.assertIsNone(long["sides"]["me"]["kingside_push"])

    def test_kingside_push_needs_the_enemy_queen_and_a_non_capture(self) -> None:
        moves = "1. O-O Kd7 2. g4" + SHUFFLE
        with_queen = extract_game(from_fen("1q2k3/8/8/8/8/8/5PPP/4K2R w K - 0 1", moves))
        self.assertEqual(with_queen["sides"]["me"]["kingside_push"], {"flag": True, "ply": 3})
        no_queen = extract_game(from_fen("4k3/8/8/8/8/8/5PPP/4K2R w K - 0 1", moves))
        self.assertEqual(no_queen["sides"]["me"]["kingside_push"], {"flag": False, "ply": None})
        capture = extract_game(from_fen("1q2k3/8/8/8/8/7p/5PPP/4K2R w K - 0 1", "1. O-O Kd7 2. gxh3" + SHUFFLE))
        self.assertEqual(capture["sides"]["me"]["kingside_push"], {"flag": False, "ply": None})


# Clock, castling, book and game facts

CLOCKED = ("1. e4 {[%clk 0:00:59]} e5 {[%clk 0:00:58]} 2. Nf3 {[%clk 0:00:30]} Nc6 {[%clk 0:00:05.5]} "
           "3. Bb5 {[%clk 0:00:04]} a6 {[%clk 0:00:03]}")


def shuffle_with_clocks(white_step: int, black_step: int, moves: int = 12) -> str:
    """A synthetic line of knight shuffles. Each move white spends `white_step` s, black `black_step` s (base 60 s)."""
    cycle = ["Nf3", "Nf6", "Ng1", "Ng8"]
    parts, white, black = [], 60, 60
    for i in range(moves * 2):
        if i % 2 == 0:
            white -= white_step
            parts.append(f"{i // 2 + 1}. {cycle[i % 4]} {{[%clk 0:00:{white:02d}]}}")
        else:
            black -= black_step
            parts.append(f"{cycle[i % 4]} {{[%clk 0:00:{black:02d}]}}")
    return " ".join(parts)


class ClockAndHabitTest(unittest.TestCase):
    def test_time_trouble_entry_is_the_first_ply_below_ten_percent(self) -> None:
        f = extract_game(row(CLOCKED))                       # base 60 s → under 6 s
        self.assertEqual(f["sides"]["me"]["tt"], {"ply": 5, "balance": 0})     # 4 s
        self.assertEqual(f["sides"]["opp"]["tt"], {"ply": 4, "balance": 0})    # 5.5 s
        self.assertEqual(f["sides"]["me"]["seconds"]["opening"], [1.0, 29.0, 26.0])
        self.assertEqual(f["sides"]["me"]["clock_moves"], 3)
        self.assertIsNone(f["sides"]["me"]["opening_clock_share"])               # fewer than 10 moves

    def test_no_time_trouble_without_a_base_time(self) -> None:
        f = extract_game(row(CLOCKED, tc="-"))
        self.assertIsNone(f["sides"]["me"]["tt"])
        self.assertIsNone(f["base"])

    def test_opening_clock_share_uses_the_first_ten_own_moves(self) -> None:
        f = extract_game(row(shuffle_with_clocks(2, 1)))
        self.assertAlmostEqual(f["sides"]["me"]["opening_clock_share"], round(20 / 60, 4))
        self.assertAlmostEqual(f["sides"]["opp"]["opening_clock_share"], round(10 / 60, 4))

    def test_castling_read_from_the_move_itself(self) -> None:
        f = extract_game(row("1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O Nf6 5. d3 O-O"))
        self.assertEqual(f["sides"]["me"]["castle"], {"ply": 7, "side": "K"})
        self.assertEqual(f["sides"]["opp"]["castle"], {"ply": 10, "side": "K"})
        g = extract_game(row("1. d4 d5 2. Nc3 Nc6 3. Bf4 Bf5 4. Qd2 Qd7 5. O-O-O O-O-O", color="black"))
        self.assertEqual(g["sides"]["me"]["castle"], {"ply": 10, "side": "Q"})
        self.assertEqual(g["sides"]["opp"]["castle"], {"ply": 9, "side": "Q"})
        h = extract_game(row("1. e4 e5 2. Ke2 Ke7"))
        self.assertIsNone(h["sides"]["me"]["castle"])

    def test_book_exit_and_lichess_family(self) -> None:
        book.set_book_for_tests(None)                        # the repo's real book
        # After the Scandinavian main line (6 plies), 4.Qh5 is out of book (same line as `test_book`).
        f = extract_game(row("1. e4 d5 2. exd5 Qxd5 3. Nc3 Qa5 4. Qh5 Nf6"))
        self.assertEqual((f["book"]["plies"], f["book"]["left_by"]), (6, "me"))
        self.assertEqual(f["book"]["family"], "Scandinavian Defense")
        self.assertTrue(f["book"]["name"].startswith("Scandinavian Defense"))
        g = extract_game(row("1. e4 d5 2. exd5 Qxd5 3. Nc3 Qa5 4. Qh5 Nf6", color="black"))
        self.assertEqual(g["book"]["left_by"], "opp")

    def test_non_standard_start_has_no_book(self) -> None:
        r = row("1... d5 2. exd5 Qxd5")
        r["pgn"] = r["pgn"].replace('[TimeControl "60"]', '[TimeControl "60"]\n[SetUp "1"]\n'
                                    '[FEN "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"]')
        f = extract_game(r)
        self.assertFalse(f["standard"])
        self.assertEqual((f["book"]["plies"], f["book"]["family"]), (0, None))
        self.assertEqual(f["plies"], 3)

    def test_game_facts(self) -> None:
        f = extract_game(row("1. e4 e5 2. Nf3 Nc6", tc="180+2", result="loss", termination="timeout"))
        self.assertEqual(f["version"], STYLE_FEATURES_VERSION)
        self.assertEqual((f["base"], f["inc"], f["time_control"]), (180, 2, "180+2"))
        self.assertEqual((f["result"], f["termination"], f["my_rating"], f["opp_rating"]),
                         ("loss", "timeout", 800, 790))
        self.assertEqual((f["plies"], f["end_phase"], f["my_color"]), (4, "opening", "white"))
        b = extract_game(row("1. e4 e5", color="black"))
        self.assertEqual((b["my_rating"], b["opp_rating"]), (790, 800))

    def test_rejects_games_without_an_owner(self) -> None:
        r = row("1. e4 e5")
        r["my_color"] = None
        with self.assertRaises(ValueError):
            extract_game(r)

    def test_deterministic_and_fast(self) -> None:
        moves = "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O Nf6 5. d3 O-O 6. Nc3 d6 7. Bg5 h6 8. Bh4 g5 9. Bg3 Bg4"
        first = extract_game(row(moves))
        t0 = time.perf_counter()
        for _ in range(5):
            self.assertEqual(extract_game(row(moves)), first)
        self.assertLess((time.perf_counter() - t0) / 5, 0.5)   # measured: a few ms. Loose cap (machines differ)


if __name__ == "__main__":
    unittest.main()

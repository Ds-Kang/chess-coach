"""Deterministic feature regression tests: hanging pieces, castling, pawn weaknesses."""
from __future__ import annotations

import unittest

import chess

from chess_tutor.analysis import features as F


def _push(board: chess.Board, *sans: str) -> chess.Board:
    for san in sans:
        board.push_san(san)
    return board


class HangingPinnedAttackerTest(unittest.TestCase):
    """An illegal capture by an absolutely pinned piece does not count as an attacker."""

    def _labels(self, fen):
        return {h["label"]: h["attackers"] for h in F.hanging(chess.Board(fen))}

    def test_pinned_attacker_side_to_move(self):
        # White Nd2 is pinned by black Bb4. Nxe4 is illegal, so Re4 is not a hanging piece.
        self.assertNotIn("Re4", self._labels("7k/8/8/8/1b2r3/8/3N4/4K3 w - - 0 1"))

    def test_pinned_attacker_not_to_move(self):
        self.assertNotIn("Re4", self._labels("7k/8/8/8/1b2r3/8/3N4/4K3 b - - 0 1"))

    def test_unpinned_attacker_counts(self):
        self.assertEqual(self._labels("7k/8/8/8/4r3/8/3N4/4K3 w - - 0 1").get("Re4"), ["d2"])

    def test_pinned_piece_can_take_along_pin_line(self):
        # White Re2 is pinned by black Re8 but can still take Re8 along the pin line.
        self.assertEqual(self._labels("4r2k/8/8/8/8/8/4R3/4K3 b - - 0 1").get("Re8"), ["e2"])

    def test_side_in_check_cannot_take_elsewhere(self):
        # White is in check (black Qe8 → e1), so Nd2xb3 is illegal. Black Nb3 is not a hanging piece.
        labels = self._labels("4q2k/8/8/8/8/1n6/3N4/4K3 w - - 0 1")
        self.assertNotIn("Nb3", labels)


class CastledTest(unittest.TestCase):
    """Whether a side castled comes from the move stack; None when unknown."""

    def test_endgame_king_on_g1_without_history_is_unknown(self):
        board = chess.Board("8/5k2/8/8/8/8/5PPP/6K1 w - - 0 50")
        ks = F.king_safety(board)["white"]
        self.assertIsNone(ks["castled"])
        self.assertIsNone(ks["castled_basis"])
        self.assertEqual(ks["castled_text"], "캐슬링 여부 불명")
        dev = F.development(board)
        self.assertEqual(dev["white"], 0)   # no +1 for castling on a guess

    def test_castled_from_move_stack(self):
        board = _push(chess.Board(), "e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "O-O")
        ks = F.king_safety(board)
        self.assertIs(ks["white"]["castled"], True)
        self.assertEqual(ks["white"]["castled_basis"], "move_stack")
        self.assertIs(ks["black"]["castled"], False)
        self.assertEqual(F.development(board)["white"], 2 + 1)

    def test_king_walked_to_g1_with_full_history_is_not_castled(self):
        board = _push(chess.Board(), "e4", "e5", "Nf3", "Nc6", "Be2", "Nf6", "Kf1", "Bc5", "Kg1")
        ks = F.king_safety(board)["white"]
        self.assertEqual(ks["king_square"], "g1")
        self.assertIs(ks["castled"], False)
        self.assertEqual(ks["castled_basis"], "move_stack")

    def test_king_home_without_history(self):
        ks = F.king_safety(chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1"))["white"]
        self.assertIs(ks["castled"], False)
        self.assertEqual(ks["castled_basis"], "king_home")

    def test_castled_then_moved_still_castled(self):
        board = _push(chess.Board(), "e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "O-O", "Nf6", "Kh1")
        self.assertIs(F.king_safety(board)["white"]["castled"], True)


class PawnWeaknessTest(unittest.TestCase):
    """An isolated pawn is not counted again as a backward pawn."""

    def test_isolated_is_not_backward(self):
        pawns = F.pawn_structure(chess.Board("4k3/8/8/2p5/8/3P4/8/4K3 w - - 0 1"))
        self.assertEqual(pawns["isolated"]["white"], ["d3"])
        self.assertEqual(pawns["backward"]["white"], [])

    def test_backward_still_detected(self):
        pawns = F.pawn_structure(chess.Board("4k3/8/8/2p5/4P3/3P4/8/4K3 w - - 0 1"))
        self.assertEqual(pawns["backward"]["white"], ["d3"])
        self.assertEqual(pawns["isolated"]["white"], [])


if __name__ == "__main__":
    unittest.main()

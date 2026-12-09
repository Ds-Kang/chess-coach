"""Regression tests for threat classification and same-threat judgement (no engine)."""
from __future__ import annotations

import unittest

import chess

from chess_tutor.analysis import motifs as MOT
from chess_tutor.analysis import threats as T


def _mv(*ucis: str) -> list[chess.Move]:
    return [chess.Move.from_uci(u) for u in ucis]


class ClassifyMateSideTest(unittest.TestCase):
    """Mate only when the threatened side gets mated."""

    def test_threatening_side_gets_mated_is_not_mate(self):
        # Just before Scholar's mate, black to move. After black's "threat" a6, white plays Qxf7#.
        board = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 3 3")
        kind, targets, _ = T.classify_threat(board, _mv("a7a6", "h5f7"))
        self.assertNotEqual(kind, "mate")

    def test_immediate_mate_of_threatened_side(self):
        board = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
        kind, targets, captured = T.classify_threat(board, _mv("h5f7"))
        self.assertEqual(kind, "mate")
        self.assertEqual(targets, ["f7"])
        self.assertEqual(captured, "pawn")

    def test_mate_later_in_line_of_threatened_side(self):
        # White to move: Bc4 (threat) ...a6 (ignored) Qxf7# — black is mated on the third ply.
        board = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p2Q/4P3/8/PPPP1PPP/RNB1KBNR w KQkq - 2 3")
        kind, targets, _ = T.classify_threat(board, _mv("f1c4", "a7a6", "h5f7"))
        self.assertEqual(kind, "mate")
        self.assertEqual(targets, ["c4"])


class SameThreatTest(unittest.TestCase):
    """Sharing one target square does not make two threats the same."""

    def _t(self, uci, kind, targets):
        return T.Threat(moves_san=[uci], moves_uci=[uci], gain=1.0, kind=kind,
                        targets=targets, from_square=uci[:2], to_square=uci[2:4])

    def test_single_overlapping_target_is_not_same(self):
        a = self._t("g3f5", "fork", ["d6", "h6"])
        b = self._t("d1d2", "other", ["d6"])
        self.assertFalse(T.same_threat(a, b))

    def test_same_first_move_is_same(self):
        self.assertTrue(T.same_threat(self._t("g3f5", "fork", ["d6", "h6"]),
                                      self._t("g3f5", "other", [])))

    def test_same_kind_same_destination_is_same(self):
        # Bxe4 instead of Nxe4 — the threat to capture the e4 piece is unchanged.
        self.assertTrue(T.same_threat(self._t("f6e4", "capture", ["e4"]),
                                      self._t("b7e4", "capture", ["e4", "c2"])))

    def test_different_kind_same_destination_is_not_same(self):
        self.assertFalse(T.same_threat(self._t("f6e4", "capture", ["e4"]),
                                       self._t("d5e4", "other", [])))

    def test_none(self):
        self.assertFalse(T.same_threat(None, self._t("g3f5", "fork", ["d6"])))


class ThreatFromPvTest(unittest.TestCase):
    def test_builds_threat_without_search(self):
        board = chess.Board()
        board.push_uci("e2e4")
        threat = T.threat_from_pv(board, ["e7e5", "g1f3"], 0.0)
        self.assertIsNotNone(threat)
        self.assertEqual(threat.first_san, "e5")
        self.assertEqual(threat.gain, 0.0)
        self.assertEqual(threat.probe, "opponent_best")

    def test_empty_or_bad_pv(self):
        board = chess.Board()
        self.assertIsNone(T.threat_from_pv(board, [], 0.0))
        self.assertIsNone(T.threat_from_pv(board, ["zz"], 0.0))
        self.assertIsNone(T.threat_from_pv(board, ["e7e5"], 0.0))   # a black move with white to move = illegal

    def test_min_gain_matches_inaccuracy_threshold(self):
        self.assertAlmostEqual(T.THREAT_MIN_GAIN, 0.5)


def _passed(moves: str = "", fen: str | None = None) -> chess.Board:
    board = chess.Board(fen) if fen else chess.Board()
    for san in moves.split():
        board.push_san(san)
    return T.null_move_board(board)


def _ucis(board: chess.Board, line: str) -> list[str]:
    probe = board.copy(stack=False)
    out = []
    for san in line.split():
        move = probe.parse_san(san)
        out.append(move.uci())
        probe.push(move)
    return out


class ConcreteThreatTest(unittest.TestCase):
    """A threat must mate or win material the evaluation confirms. Lines and gains are Stockfish's pass probes (threat
    budget) on public opening positions and games."""

    def _probe(self, line: str, gain: float, moves: str = "", fen: str | None = None) -> T.Threat:
        board = _passed(moves, fen)
        threat = T.threat_from_pv(board, _ucis(board, line), gain, probe="null_move")
        self.assertIsNotNone(threat)
        return threat

    def test_a_free_tempo_is_not_concrete(self):
        cases = [
            ("", "e5 e3", 0.68),                                              # 1.e4, White passes
            ("e4 e5 Nf3", "Nxe5 Qe7 d4 d6 Nf3 Qxe4+ Be2 Qe7 Bg5 Qd7 O-O h6", 1.6),   # the pawn comes back
            ("e4 c5 Nf3 d6 d4", "dxc5 dxc5", 2.2),                            # a pawn trade
            ("d4 d5 c4 e6 Nc3 Nf6 Bg5", "Bxf6 gxf6 cxd5 exd5", 0.91),         # exchanges
        ]
        for moves, line, gain in cases:
            with self.subTest(moves=moves):
                threat = self._probe(line, gain, moves)
                self.assertLessEqual(threat.material, 0)
                self.assertFalse(threat.concrete)
                self.assertFalse(threat.to_dict()["concrete"])

    def test_a_gambit_pawn_is_not_concrete(self):
        # After 1.e4 e5 2.f4 the reply exf4 wins a pawn, but the eval drops only 0.73.
        board = chess.Board()
        for san in "e4 e5 f4".split():
            board.push_san(san)
        threat = T.threat_from_pv(board, _ucis(board, "exf4 Nf3"), 0.73)
        self.assertEqual(threat.material, 1)
        self.assertFalse(threat.concrete)

    def test_won_material_is_concrete(self):
        # 1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5 4.c3 Nf6, White passes: Nxe4.
        pawn = self._probe("Nxe4 d4", 2.21, "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6")
        self.assertEqual((pawn.material, pawn.concrete), (1, True))
        # Tal–Larsen, Black to play move 18, Black passes: Rxe7 takes the bishop and hits the d7 knight.
        piece = self._probe("Rxe7 Rf7 Rxf7 Kxf7", 9.61,
                            fen="rqb2rk1/3nb1pp/p2p4/3P1pP1/1p1B1P2/3B1Q2/PPP4P/2K1R2R b - - 1 18")
        self.assertEqual((piece.kind, piece.concrete), ("capture", True))
        self.assertGreaterEqual(piece.material, 3)

    def test_a_pv_cut_inside_an_exchange_counts_the_recapture(self):
        # 1.e4 e6 2.d4 d5 3.Nc3 Nf6, White passes: Nxe4 Nxe4 and dxe4 is left to Black.
        board = _passed("e4 e6 d4 d5 Nc3 Nf6")
        line = _ucis(board, "Nxe4 Nxe4")
        self.assertEqual(MOT.line_gain(board, line), -2)
        self.assertEqual(MOT.line_gain(board, line, pending=True), 1)
        self.assertTrue(T.threat_from_pv(board, line, 1.41).concrete)

    def test_mate_is_concrete(self):
        # 1.e4 e5 2.Qh5 Nc6 3.Bc4, Black passes: Qxf7#.
        mate = self._probe("Qxf7#", 10.23, "e4 e5 Qh5 Nc6 Bc4")
        self.assertEqual(mate.kind, "mate")
        self.assertTrue(mate.concrete)

    def test_castling_or_a_move_that_hits_nothing_is_not_active(self):
        # Tal–Larsen, Black to play move 8, Black passes: O-O-O O-O.
        castle = self._probe("O-O-O O-O", 0.73,
                             fen="r1bqk2r/pp2bppp/2nppn2/8/3NPP2/2N1BQ2/PPP3PP/R3KB1R b KQkq - 2 8")
        self.assertFalse(castle.active)
        self.assertFalse(castle.concrete)
        self.assertFalse(self._probe("e5 e3", 0.68).active)
        self.assertTrue(self._probe("Nxe4 d4", 2.21, "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6").active)
        # Even a line that wins material later does not make a quiet first move a threat.
        quiet = T.Threat(moves_san=["a3"], moves_uci=["a2a3"], gain=3.0, kind="other", material=3, active=False)
        self.assertFalse(quiet.concrete)

    def test_gain_stays_on_the_scale(self):
        # Evergreen Game, White to play move 23 (Bd7+): a pass allows ...Qxd1#, from +10 to -10.
        mate = self._probe("Qxd1#", 20.0, fen="1r2k1r1/pbp1np1p/1b3P2/5B2/8/B1P2q2/P4PPP/3R2K1 w - - 2 23")
        self.assertEqual((mate.kind, mate.gain), ("mate", 10.0))

    def test_engine_mate_beyond_the_shown_line(self):
        def threat(mate_in):
            return T.Threat(moves_san=["Qh5"], moves_uci=["d1h5"], gain=9.0, kind="other", material=-3,
                            mate_in=mate_in)
        self.assertTrue(threat(MOT.ENGINE_MATE_MOVES).concrete)
        self.assertFalse(threat(MOT.ENGINE_MATE_MOVES + 1).concrete)
        self.assertFalse(threat(None).concrete)
        self.assertEqual(T.threatener_mate(-2), 2)
        self.assertIsNone(T.threatener_mate(3))


if __name__ == "__main__":
    unittest.main()

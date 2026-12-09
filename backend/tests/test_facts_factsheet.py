"""Fact-sheet assembly regression tests. A fake returning prebuilt `Analysis` objects replaces the engine."""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

import chess

from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis import threats as T
from chess_tutor.analysis.cache import Analysis, pos_key
from chess_tutor.card import select as CS
from chess_tutor.llm import coach_prompt as P


def _row(board: chess.Board, rank: int, pv: list[str], *, cp_white=None, mate_white=None) -> dict:
    probe = board.copy(stack=False)
    sans = []
    for u in pv:
        move = chess.Move.from_uci(u)
        sans.append(probe.san(move))
        probe.push(move)
    return {"rank": rank, "san": sans[0], "uci": pv[0], "cp_white": cp_white,
            "mate_white": mate_white, "pv_san": sans, "pv_uci": list(pv)}


def _analysis(board: chess.Board, rows: list[dict], my_color: bool, budget: str = "chat") -> Analysis:
    return Analysis(pos_key=pos_key(board), engine_id="fake", budget=budget, budget_key=budget,
                    depth=10, nodes=1, time_ms=1, exact=True, lines_white=rows, my_color=my_color)


class _FakeEngine:
    """FEN → white-POV lines. An unknown position gets an empty analysis (as if the engine gave no PV)."""

    def __init__(self, table: dict[str, list[dict]]):
        self.table = table
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, pool, board, budget, my_color, **kwargs):
        self.calls.append((board.fen(), budget.name))
        return _analysis(board, self.table.get(board.fen(), []), my_color, budget.name)


def _run(fake: _FakeEngine, board: chess.Board, played: str | None) -> dict:
    move = chess.Move.from_uci(played) if played else None
    with mock.patch.object(FS, "analyse_cached", fake), mock.patch.object(T, "analyse_cached", fake):
        return asyncio.run(FS.build_factsheet_async(None, board, board.turn, played_move=move))


def _threat(uci: str, kind: str, gain: float, targets=None, material: int | None = 1, mate_in=None) -> T.Threat:
    """A threat whose line wins `material` (a pawn by default, so only the gain decides)."""
    return T.Threat(moves_san=[uci], moves_uci=[uci], gain=gain, kind=kind,
                    targets=list(targets or []), from_square=uci[:2], to_square=uci[2:4],
                    material=material, mate_in=mate_in)


class ThreatPublicationTest(unittest.TestCase):
    """Threats, "prevents" and "still there" are published only when the numbers back them."""

    def setUp(self):
        self.board = chess.Board()
        self.base = _analysis(self.board, [_row(self.board, 1, ["e2e4", "e7e5"], cp_white=30)], chess.WHITE)

    def _sheet(self, threats):
        return FS.build_factsheet(board_before=self.board, my_color=chess.WHITE, base=self.base,
                                  threats=threats)

    def test_tiny_null_move_gain_is_not_a_threat(self):
        sheet = self._sheet({"before_my_move": _threat("g8f6", "other", 0.1),
                             "after_best": _threat("e7e5", "other", 0.0),
                             "after_played": None})
        self.assertIsNone(sheet["threats"]["before_my_move"])
        self.assertIsNone(sheet["threats"]["what_best_prevents"])

    def test_prevents_when_reply_differs_and_eval_holds(self):
        sheet = self._sheet({"before_my_move": _threat("g8f6", "other", 1.0),
                             "after_best": _threat("e7e5", "other", 0.0),
                             "after_played": None})
        self.assertEqual(sheet["threats"]["what_best_prevents"], "g8f6")

    def test_no_prevents_when_after_best_unknown(self):
        sheet = self._sheet({"before_my_move": _threat("g8f6", "other", 1.0),
                             "after_best": None, "after_played": None})
        self.assertIsNone(sheet["threats"]["what_best_prevents"])

    def test_no_prevents_when_after_best_still_loses(self):
        sheet = self._sheet({"before_my_move": _threat("g8f6", "other", 1.0),
                             "after_best": _threat("e7e5", "other", 0.8),
                             "after_played": None})
        self.assertIsNone(sheet["threats"]["what_best_prevents"])

    def test_still_there_needs_real_loss(self):
        before = _threat("g8f6", "other", 1.0)
        small = self._sheet({"before_my_move": before, "after_best": None,
                             "after_played": _threat("g8f6", "other", 0.2)})
        self.assertFalse(small["threats"]["still_there_after_played"])
        big = self._sheet({"before_my_move": before, "after_best": None,
                           "after_played": _threat("g8f6", "other", 1.2)})
        self.assertTrue(big["threats"]["still_there_after_played"])

    def test_eval_gain_without_material_is_not_a_threat(self):
        """A pass that only hands over a tempo: the eval drops, the line wins nothing."""
        sheet = self._sheet({"before_my_move": _threat("g8f6", "other", 1.3, material=0),
                             "after_best": _threat("e7e5", "other", 0.0),
                             "after_played": _threat("g8f6", "other", 1.2)})
        self.assertIsNone(sheet["threats"]["before_my_move"])
        self.assertIsNone(sheet["threats"]["what_best_prevents"])
        self.assertFalse(sheet["threats"]["still_there_after_played"])

    def test_won_material_needs_a_mistake_sized_loss(self):
        """A pawn the eval does not miss (a gambit pawn, a pawn that comes back) is not a threat."""
        small = self._sheet({"before_my_move": _threat("d5e4", "capture", 0.9, ["e4"]),
                             "after_best": None, "after_played": None})
        self.assertIsNone(small["threats"]["before_my_move"])
        real = self._sheet({"before_my_move": _threat("d5e4", "capture", 1.0, ["e4"]),
                            "after_best": None, "after_played": None})
        self.assertEqual(real["threats"]["before_my_move"]["material"], 1)
        self.assertTrue(real["threats"]["before_my_move"]["concrete"])

    def test_mate_threat_needs_no_material(self):
        line = self._sheet({"before_my_move": _threat("h5f7", "mate", 9.5, ["f7"], material=0),
                            "after_best": None, "after_played": None})
        self.assertEqual(line["threats"]["before_my_move"]["kind"], "mate")
        engine = self._sheet({"before_my_move": _threat("d1h5", "other", 9.5, material=-3, mate_in=3),
                              "after_best": None, "after_played": None})
        self.assertIsNotNone(engine["threats"]["before_my_move"])
        far = self._sheet({"before_my_move": _threat("d1h5", "other", 9.5, material=-3, mate_in=4),
                           "after_best": None, "after_played": None})
        self.assertIsNone(far["threats"]["before_my_move"])

    def test_a_threat_the_best_move_shares_a_san_with_is_not_prevented(self):
        """The Immortal Game, 13.h5 against ...h5: "the best move stops h5" would read as stopping itself."""
        board = chess.Board("rnb1kb1r/p2p1ppp/5nq1/1p3N2/4PpPP/3P4/PPP5/RNBQ1KR1 w kq - 1 13")
        base = _analysis(board, [_row(board, 1, ["h4h5", "g6g5"], cp_white=195)], chess.WHITE)
        threat = T.Threat(moves_san=["h5"], moves_uci=["h7h5"], gain=5.2, kind="other", targets=["g4"],
                          from_square="h7", to_square="h5", material=2)
        sheet = FS.build_factsheet(board_before=board, my_color=chess.WHITE, base=base,
                                   threats={"before_my_move": threat, "after_best": _threat("g6g5", "other", 0.0),
                                            "after_played": None})
        self.assertEqual(sheet["threats"]["before_my_move"]["moves_san"], ["h5"])
        self.assertIsNone(sheet["threats"]["what_best_prevents"])

    def test_a_pass_that_skips_a_winning_capture_is_no_threat(self):
        """Tal–Larsen, Black to play move 25: Qxe7 takes the rook. A pass gives that up and then exd6 wins a pawn; the
        loss (4.6) is the rook's, not a threat's. A mate threat in such a position stays."""
        board = chess.Board("r4qk1/1b2R1pp/p2p4/3PP1P1/1p1B3P/5r2/PPP1Q3/2K4R b - - 4 25")
        base = _analysis(board, [_row(board, 1, ["f8e7", "d5d6"], cp_white=-120)], chess.BLACK)
        passed = T.null_move_board(board)
        threat = T.threat_from_pv(passed, ["e5d6", "f8f4", "c1b1", "f4d4"], 4.61, probe="null_move")
        self.assertTrue(threat.concrete)
        sheet = FS.build_factsheet(board_before=board, my_color=chess.BLACK, base=base,
                                   threats={"before_my_move": threat, "after_best": None, "after_played": None})
        self.assertIsNone(sheet["threats"]["before_my_move"])
        mate = _threat("e7e8", "mate", 10.0, material=0)
        sheet = FS.build_factsheet(board_before=board, my_color=chess.BLACK, base=base,
                                   threats={"before_my_move": mate, "after_best": None, "after_played": None})
        self.assertIsNotNone(sheet["threats"]["before_my_move"])

    def test_still_there_not_from_single_overlapping_target(self):
        sheet = self._sheet({"before_my_move": _threat("g3f5", "fork", 1.5, ["d6", "h6"]),
                             "after_best": None,
                             "after_played": _threat("d1d2", "other", 1.5, ["d6"])})
        self.assertFalse(sheet["threats"]["still_there_after_played"])


class SameBudgetGainTest(unittest.TestCase):
    """The gain of the threat after the played move equals the judgement's drop (same-budget analysis)."""

    def test_after_played_gain_equals_drop(self):
        board = chess.Board()
        after_g4 = board.copy()
        after_g4.push_uci("g2g4")
        after_e4 = board.copy()
        after_e4.push_uci("e2e4")
        fake = _FakeEngine({
            board.fen(): [_row(board, 1, ["e2e4", "e7e5", "g1f3"], cp_white=30),
                          _row(board, 2, ["d2d4", "d7d5"], cp_white=25)],
            after_g4.fen(): [_row(after_g4, 1, ["d7d5", "h2h3"], cp_white=-80)],
        })
        sheet = _run(fake, board, "g2g4")
        judgement = sheet["engine"]["judgement"]
        after_played = sheet["threats"]["after_played"]
        self.assertIsNotNone(after_played)
        self.assertEqual(after_played["gain"], judgement["drop"])
        self.assertEqual(judgement["drop"], 1.1)              # +0.3 → -0.8 (pawns)
        self.assertEqual(judgement["label"], "mistake")
        self.assertEqual(after_played["moves_san"][0], "d5")
        # The threat after the best move is the second move of the base analysis's best line. Same line, so gain 0.
        self.assertEqual(sheet["threats"]["after_best"]["moves_san"][0], "e5")
        self.assertEqual(sheet["threats"]["after_best"]["gain"], 0.0)
        # The threat probe only measures the null-move baseline and after the null move (not after played/best).
        threat_calls = [fen for fen, name in fake.calls if name == "threat"]
        self.assertNotIn(after_g4.fen(), threat_calls)
        self.assertNotIn(after_e4.fen(), threat_calls)
        self.assertIn(board.fen(), threat_calls)


def _san_pv(board: chess.Board, line: str) -> list[str]:
    probe = board.copy(stack=False)
    out = []
    for san in line.split():
        move = probe.parse_san(san)
        out.append(move.uci())
        probe.push(move)
    return out


def _after(moves: str) -> chess.Board:
    board = chess.Board()
    for san in moves.split():
        board.push_san(san)
    return board


class OpeningThreatTest(unittest.TestCase):
    """The pass probe on real positions, with the Stockfish lines (threat budget) replayed by the fake engine. A free
    tempo or an exchange is no threat on the sheet, the card or in the coach FACTS; won material and mate still are."""

    def _sheet(self, board: chess.Board, *, base: tuple[str, int], played: str, after: tuple[str, dict],
               null: tuple[str, dict]) -> dict:
        passed = T.null_move_board(board)
        board_after = board.copy(stack=False)
        board_after.push_san(played)
        fake = _FakeEngine({
            board.fen(): [_row(board, 1, _san_pv(board, base[0]), cp_white=base[1])],
            board_after.fen(): [_row(board_after, 1, _san_pv(board_after, after[0]), **after[1])],
            passed.fen(): [_row(passed, 1, _san_pv(passed, null[0]), **null[1])],
        })
        return _run(fake, board, board.parse_san(played).uci())

    @staticmethod
    def _kinds(sheet: dict) -> list[str]:
        return [line["kind"] for line in CS.fact_line_plans(sheet)]

    def _assert_no_threat(self, sheet: dict) -> None:
        self.assertIsNone(sheet["threats"]["before_my_move"])
        self.assertIsNone(sheet["threats"]["what_best_prevents"])
        self.assertFalse(sheet["threats"]["still_there_after_played"])
        self.assertFalse({"threat", "threat_prevented", "threat_defused", "threat_allowed", "threat_after"}
                         & set(self._kinds(sheet)))
        self.assertIsNone(P.trim_facts(sheet)["threats"]["before_move"])

    def test_first_move_has_no_threat(self):
        # 1.e4: if White passed, ...e5 only gains a tempo (0.68).
        self._assert_no_threat(self._sheet(chess.Board(), base=("e4 e5 Nf3", 30), played="e4",
                                           after=("e5 Nf3", {"cp_white": 17}),
                                           null=("e5 e3", {"cp_white": -38})))

    def test_won_back_pawn_and_pawn_trade_are_no_threat(self):
        # 1.e4 e5 2.Nf3, Black passes: Nxe5 Qe7 and Qxe4+ wins the pawn back (1.6 is the two tempi).
        self._assert_no_threat(self._sheet(
            _after("e4 e5 Nf3"), base=("Nc6 Bb5 a6", 30), played="Nc6", after=("Bb5 a6 Ba4", {"cp_white": 31}),
            null=("Nxe5 Qe7 d4 d6 Nf3 Qxe4+ Be2 Qe7 Bg5 Qd7 O-O h6", {"cp_white": 190})))
        # 1.e4 c5 2.Nf3 d6 3.d4, Black passes: dxc5 dxc5 is a pawn trade.
        self._assert_no_threat(self._sheet(
            _after("e4 c5 Nf3 d6 d4"), base=("cxd4 Nxd4 Nf6", 25), played="cxd4",
            after=("Nxd4 Nf6 Nc3", {"cp_white": 42}), null=("dxc5 dxc5", {"cp_white": 245})))

    def test_a_pawn_the_opening_leaves_hanging_is_a_threat(self):
        # 1.e4 e6 2.d4 d5 3.Nc3 Nf6, White passes: Nxe4 Nxe4 dxe4 wins the e4 pawn (the PV stops before dxe4).
        sheet = self._sheet(_after("e4 e6 d4 d5 Nc3 Nf6"), base=("Bg5 Be7 e5", 33), played="Bg5",
                            after=("dxe4 Nxe4 Be7", {"cp_white": 26}), null=("Nxe4 Nxe4", {"cp_white": -108}))
        before = sheet["threats"]["before_my_move"]
        self.assertEqual((before["moves_san"][0], before["material"], before["concrete"]), ("Nxe4", 1, True))
        self.assertIn("threat", self._kinds(sheet))
        self.assertEqual(P.trim_facts(sheet)["threats"]["before_move"]["moves_san"][0], "Nxe4")

    def test_mate_threat_is_a_threat(self):
        # 1.e4 e5 2.Qh5 Nc6 3.Bc4, Black passes: Qxf7#.
        sheet = self._sheet(_after("e4 e5 Qh5 Nc6 Bc4"), base=("g6 Qf3 Nf6", 30), played="Nf6",
                            after=("Qxf7#", {"mate_white": 1}), null=("Qxf7#", {"mate_white": 1}))
        self.assertEqual(sheet["threats"]["before_my_move"]["kind"], "mate")
        self.assertTrue(sheet["threats"]["still_there_after_played"])
        # The why line names it as the reply that was already there, so no threat line repeats it.
        self.assertNotIn("threat", self._kinds(sheet))


class TerminalPlayedMoveTest(unittest.TestCase):
    """When the played move ends the game (stalemate) the judgement is not empty and matches the runner."""

    def test_stalemate_blunder_from_winning_position(self):
        board = chess.Board("7k/8/6K1/8/8/8/8/5Q2 w - - 0 1")
        fake = _FakeEngine({board.fen(): [_row(board, 1, ["f1f8"], mate_white=1)]})
        sheet = _run(fake, board, "f1f7")
        judgement = sheet["engine"]["judgement"]
        self.assertIsNotNone(judgement)
        self.assertEqual(judgement["score_after"], 0.0)
        self.assertEqual(judgement["score_before"], 10.0)     # mate in 1 = +10
        self.assertEqual(judgement["mate_before"], 1)
        self.assertEqual(judgement["label"], "blunder")       # missed mate into a draw → judged as usual
        self.assertEqual(sheet["engine"]["played"]["score"], 0.0)
        self.assertIsNone(sheet["threats"]["after_played"])
        self.assertIsNone(sheet["threats"]["after_best"])     # the best move Qf8# ends the game
        self.assertNotIn("engine.judgement", sheet["coverage"]["not_computed"])

    def test_mating_move_matches_runner_rule(self):
        board = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
        fake = _FakeEngine({board.fen(): [_row(board, 1, ["h5f7"], mate_white=1)]})
        sheet = _run(fake, board, "h5f7")
        judgement = sheet["engine"]["judgement"]
        self.assertIsNotNone(judgement)
        self.assertEqual(judgement["score_after"], 10.0)
        self.assertEqual(judgement["mate_after"], 0)          # mate on the board
        self.assertEqual(judgement["label"], "ok")            # +5 or more before and after: not a mistake
        self.assertEqual(judgement["decided"], "winning")
        self.assertEqual(sheet["engine"]["played"]["mate"], 0)


class EnginePlanPromotionTest(unittest.TestCase):
    """After promotion the piece's route is not appended to the pawn ('P') route."""

    def test_promoted_piece_starts_new_route(self):
        board = chess.Board("7k/4P3/8/8/8/8/8/K7 w - - 0 1")
        moves = [chess.Move.from_uci(u) for u in ["e7e8q", "h8h7", "e8e4", "h7h6", "e4e5"]]
        plan = FS.engine_plan(board, moves, chess.WHITE)
        self.assertEqual(plan["maneuvers"], [{"piece": "Q", "route": ["e8", "e4", "e5"]}])


class WalkKeepsCastlingHistoryTest(unittest.TestCase):
    """The position at the end of a line still knows from the game record whether a side castled."""

    def test_line_end_board_keeps_history(self):
        board = chess.Board()
        for san in ("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "O-O", "Nf6"):
            board.push_san(san)
        base = _analysis(board, [_row(board, 1, ["d2d3", "d7d6"], cp_white=20)], chess.WHITE)
        sheet = FS.build_factsheet(board_before=board, my_color=chess.WHITE, base=base, threats={})
        self.assertIs(sheet["features"]["now"]["king_safety"]["white"]["castled"], True)
        self.assertIs(sheet["features"]["after_best_line"]["king_safety"]["white"]["castled"], True)


if __name__ == "__main__":
    unittest.main()

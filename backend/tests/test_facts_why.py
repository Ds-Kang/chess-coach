"""The summary card's "why" sentence (`card.select.why_plan` in Korean) and piece names in threat lines.

It says only what is in the fact sheet: the opponent's best reply after the played move, the piece standing on the
square that move targets, and the best move. Named pieces are checked against the board; "my/opponent's" is from the
viewer's POV. Positions and `Analysis` objects are hand-made.
"""
from __future__ import annotations

import copy
import json
import re
import unittest

import chess

from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis import severity as S
from chess_tutor.analysis import threats as T
from chess_tutor.card import select as SEL
from chess_tutor.llm import coach_prompt as P
from chess_tutor.locales.ko import render as R
from tests.fact_helpers import analysis as _analysis, mirror_uci as _mirror_uci, row as _row

# Black to move. After black's c6?? white plays d6 — the pawn attacks the black queen (e7). Best is Qe5.
FEN = "6k1/2p1qppp/8/3P4/8/8/5PPP/6K1 b - - 0 20"
BEST = ["e7e5", "g2g3"]
PLAYED = ["c7c6", "d5d6", "e7e6"]
# Black to move. After Qd5?? the knight forks the king and the queen (Nf6+) and the line wins the queen.
FORK = {"fen": "6k1/3q1p1p/8/8/4N3/7P/5PP1/6K1 b - - 0 20", "played": ["d7d5", "e4f6", "g8g7", "f6d5"],
        "best": ["d7e6", "f2f3"]}


def build(*, mirrored: bool, viewer: bool, score_before: float = 3.0, score_after: float = -3.0,
          before_threat: list[str] | None = None, played: list[str] | None = None,
          best: list[str] | None = None, fen: str = FEN) -> dict:
    board = chess.Board(fen)
    best_pv, played_pv = list(best or BEST), list(played or PLAYED)
    null_pv = list(before_threat or [])
    if mirrored:
        board = board.mirror()
        best_pv = [_mirror_uci(u) for u in best_pv]
        played_pv = [_mirror_uci(u) for u in played_pv]
        null_pv = [_mirror_uci(u) for u in null_pv]
    mover = board.turn
    sign = 1 if mover == chess.WHITE else -1
    rows = [_row(board, 1, best_pv, 300 * sign)]
    if played_pv[0] != best_pv[0]:
        rows.append(_row(board, 2, played_pv, -200 * sign))
    base = _analysis(board, rows, mover)
    move = chess.Move.from_uci(played_pv[0])
    after = board.copy(stack=False)
    after.push(move)
    after_played = _analysis(after, [_row(after, 1, played_pv[1:], -200 * sign)], mover)
    board_best = board.copy(stack=False)
    board_best.push(chess.Move.from_uci(best_pv[0]))
    threats = {
        "before_my_move": None,
        "after_best": T.threat_from_pv(board_best, best_pv[1:], 0.0),
        "after_played": T.threat_from_pv(after, played_pv[1:], score_before - score_after),
    }
    if null_pv:
        threats["before_my_move"] = T.threat_from_pv(T.null_move_board(board), null_pv, 1.0, probe="null_move")
    judgement = S.judge(score_before, score_after, ok_moves=[base.multipv[0].san],
                        best_san=base.multipv[0].san, played_san=board.san(move))
    context = {"game_id": "test", "ply": 40, "viewer_color": "white" if viewer == chess.WHITE else "black",
               "mover_is_viewer": viewer == mover}
    return FS.build_factsheet(board_before=board, my_color=mover, base=base, played_move=move,
                              after_played=after_played, judgement=judgement, threats=threats,
                              context=context)


def _lines(sheet: dict) -> list[dict]:
    return R.render_fact_lines(sheet)


def _why(sheet: dict) -> str:
    whys = [line for line in _lines(sheet) if line["kind"] == "why"]
    return whys[0]["text"] if whys else ""


NAMED_RE = re.compile(r"(내|상대) ([a-h][1-8]) (폰|나이트|비숍|룩|퀸|킹)")


class WhySentenceTest(unittest.TestCase):
    """Bad move: "after <played>, if the opponent plays X, <piece> attacks <my piece (square)>. <best> was best
    instead." """

    def test_own_ply_black(self):
        sheet = build(mirrored=False, viewer=chess.BLACK)
        self.assertEqual(sheet["engine"]["judgement"]["label"], "blunder")
        self.assertEqual(sheet["threats"]["after_played"]["kind"], "other")
        self.assertEqual(_why(sheet), "c6 뒤 상대가 d6을 두면 폰이 내 e7 퀸을 노려요. 대신 Qe5가 최선이었어요.")

    def test_own_ply_white(self):
        sheet = build(mirrored=True, viewer=chess.WHITE)
        self.assertEqual(_why(sheet), "c3 뒤 상대가 d3을 두면 폰이 내 e2 퀸을 노려요. 대신 Qe4가 최선이었어요.")

    def test_opponent_ply(self):
        """Viewing the opponent's move, I am the refuting side. The attacked queen is the opponent's."""
        sheet = build(mirrored=False, viewer=chess.WHITE)
        self.assertFalse(sheet["context"]["mover_is_viewer"])
        self.assertEqual(_why(sheet),
                         "상대의 c6 뒤 내가 d6을 두면 폰이 상대 e7 퀸을 노려요. 상대에게는 Qe5가 최선이었어요.")
        mirrored = build(mirrored=True, viewer=chess.BLACK)
        self.assertEqual(_why(mirrored),
                         "상대의 c3 뒤 내가 d3을 두면 폰이 상대 e2 퀸을 노려요. 상대에게는 Qe4가 최선이었어요.")

    def test_named_pieces_match_the_board(self):
        """Named pieces really stand on that square after the refuting move, and "my/opponent's" is right for the viewer."""
        for mirrored in (False, True):
            for viewer in (chess.WHITE, chess.BLACK):
                sheet = build(mirrored=mirrored, viewer=viewer, **FORK)
                board = chess.Board(sheet["context"]["fen"])
                board.push(chess.Move.from_uci(sheet["engine"]["played"]["uci"]))
                board.push(chess.Move.from_uci(sheet["threats"]["after_played"]["moves_uci"][0]))
                texts = [line["text"] for line in _lines(sheet) if line["kind"] in ("why", "threat_after")]
                self.assertEqual(len(texts), 1)          # the why names the reply; no threat line repeats it
                named = [m for t in texts for m in NAMED_RE.finditer(t)]
                self.assertIn("퀸", texts[0])
                for match in named:
                    with self.subTest(mirrored=mirrored, viewer=viewer, text=match.group(0)):
                        piece = board.piece_at(chess.parse_square(match.group(2)))
                        self.assertIsNotNone(piece)
                        self.assertEqual(chess.piece_name(piece.piece_type),
                                         {"폰": "pawn", "나이트": "knight", "비숍": "bishop", "룩": "rook",
                                          "퀸": "queen", "킹": "king"}[match.group(3)])
                        self.assertEqual(piece.color == viewer, match.group(1) == "내")

    def test_the_reply_the_why_names_is_not_repeated(self):
        """The why line names the reply and the pieces it hits; no "threat next" line says it again."""
        lines = _lines(build(mirrored=False, viewer=chess.BLACK, **FORK))
        why = [line["text"] for line in lines if line["kind"] == "why"]
        self.assertIn("Nf6+", why[0])
        self.assertEqual([line for line in lines if line["kind"] == "threat_after"], [])
        self.assertFalse(any("조용한 노림수" in line["text"] for line in lines))

    def test_a_reply_that_wins_nothing_is_not_a_threat(self):
        """d6 chases the queen, but the line wins no material: the reply is told in the why line only."""
        sheet = build(mirrored=False, viewer=chess.BLACK)
        self.assertEqual(sheet["threats"]["after_played"]["material"], 0)
        self.assertFalse(sheet["threats"]["after_played"]["concrete"])
        self.assertNotIn("threat_after", [line["kind"] for line in _lines(sheet)])
        self.assertIn("d6", _why(sheet))

    def test_why_line_carries_board_hints(self):
        line = [line for line in _lines(build(mirrored=False, viewer=chess.BLACK)) if line["kind"] == "why"][0]
        self.assertEqual(line["squares"], ["d5", "d6", "e7"])
        self.assertEqual([(m["san"], m["role"]) for m in line["moves"]], [("d6", "threat"), ("Qe5", "best")])

    def test_threat_present_before_the_move_is_said(self):
        """A threat that existed before the move (d6) was left in place; the sentence says so."""
        sheet = build(mirrored=False, viewer=chess.BLACK, before_threat=["d5d6", "e7e6", "d6c7"])
        self.assertTrue(sheet["threats"]["still_there_after_played"])
        self.assertEqual(_why(sheet), "c6 뒤 상대가 d6을 두면 폰이 내 e7 퀸을 노려요. 두기 전부터 있던 노림수예요. "
                                      "대신 Qe5가 최선이었어요.")
        # The why already says the threat was there before, so the null-move threat line does not repeat it.
        self.assertEqual([line for line in _lines(sheet) if line["kind"] in ("threat", "threat_allowed")], [])

    def test_capture_names_the_taken_piece(self):
        """Capture: says it takes the piece on the destination square (after the played move, before the capture)."""
        sheet = build(mirrored=False, viewer=chess.BLACK, played=["c7c6", "d5c6", "e7c5"])
        self.assertEqual(sheet["threats"]["after_played"]["kind"], "capture")
        self.assertEqual(_why(sheet), "c6 뒤 상대가 dxc6을 두면 폰이 내 c6 폰을 잡아요. 대신 Qe5가 최선이었어요.")

    def test_promotion_names_the_new_piece(self):
        """Promotion reply: the attacker is the new queen, not the pawn (the piece on the destination square)."""
        fen = "6k1/8/8/8/8/8/4p3/R5K1 w - - 0 50"
        sheet = build(mirrored=False, viewer=chess.WHITE, fen=fen,
                      played=["g1g2", "e2e1q", "a1e1"], best=["g1f2", "g8f7"])
        self.assertEqual(_why(sheet), "Kg2 뒤 상대가 e1=Q를 두면 퀸이 내 a1 룩을 노려요. 대신 Kf2가 최선이었어요.")

    def test_old_sheet_without_fen_does_not_invent_pieces(self):
        """Without a FEN we do not know which piece is on a square: say only the reply, without piece names."""
        sheet = build(mirrored=False, viewer=chess.BLACK, before_threat=["d5d6", "e7e6", "d6c7"])
        sheet["context"].pop("fen")
        sheet.pop("positional")         # old sheets have no weakness/outpost block either
        self.assertEqual(_why(sheet), "c6 뒤 상대의 최선 응수는 d6이에요. 두기 전부터 있던 노림수예요. "
                                      "대신 Qe5가 최선이었어요.")
        # Hanging-piece lines carry their piece in the sheet item itself, so they may name it.
        texts = [line["text"] for line in _lines(sheet) if line["kind"] != "hanging"]
        self.assertFalse(any(NAMED_RE.search(t) for t in texts))

    def test_ok_and_unjudged(self):
        # 0.25 drop: judged ok and outside the best-move set (< 0.2). Moves inside the set: test_facts_best_set.
        ok = build(mirrored=False, viewer=chess.BLACK, score_before=3.0, score_after=2.75)
        self.assertEqual(ok["engine"]["judgement"]["label"], "ok")
        self.assertFalse(ok["engine"]["judgement"]["in_best_set"])
        self.assertEqual(_why(ok), "c6은 괜찮은 수예요. 엔진의 최선은 Qe5예요.")
        decided = build(mirrored=False, viewer=chess.BLACK, score_before=-6.0, score_after=-7.0)
        self.assertEqual(decided["engine"]["judgement"]["label"], "unjudged")
        self.assertEqual(_why(decided), "")

    def test_still_winning_is_not_called_a_mistake(self):
        """A move from +5 or more that keeps +5 or more is a decent move, told like any other; the screen never explains
        the decided-position rule (the coach still gets it in `honesty_text`)."""
        sheet = build(mirrored=False, viewer=chess.BLACK, score_before=7.0, score_after=5.5)
        judgement = sheet["engine"]["judgement"]
        self.assertEqual((judgement["label"], judgement["decided"]), ("ok", "winning"))
        self.assertEqual(_why(sheet), "c6은 괜찮은 수예요. 엔진의 최선은 Qe5예요.")
        self.assertIn("실수라고 단정하지 말 것", judgement["honesty_text"])
        thrown = build(mirrored=False, viewer=chess.BLACK, score_before=7.0, score_after=4.0)
        self.assertEqual(thrown["engine"]["judgement"]["label"], "blunder")


def _best_sheet(*, reply_uci: str, reply_san: str, gain: float, viewer: bool = True,
                what_best_prevents: str | None = "a5") -> dict:
    """Played move = best move (Qd3). The threat before the move is a5 (opponent pawn); the opponent's best reply
    after the played move is `reply`."""
    return {
        "schema": "factsheet/v1.2",
        "context": {"my_color": "black", "mover_is_viewer": viewer},
        "engine": {
            "multipv": [{"rank": 1, "san": "Qd3", "uci": "d1d3", "score": 0.3,
                         "pv_san": ["Qd3", "Rhf1"], "pv_uci": ["d1d3", "h1f1"]}],
            "played": {"san": "Qd3", "uci": "d1d3", "refutation_san": [reply_san],
                       "refutation_uci": [reply_uci]},
            "judgement": {"label": "ok", "label_text": "괜찮은 수", "badge": "", "drop": 0.0,
                          "near_threshold": False, "label_band": ["ok", "ok"], "ok_moves": ["Qd3"],
                          "honesty_text": ""},
        },
        "threats": {
            "before_my_move": {"moves_san": ["a5"], "moves_uci": ["a4a5"], "gain": 1.5,
                               "kind": "other", "targets": []},
            "after_best": {"moves_san": ["Rhf1"], "moves_uci": ["h1f1"], "gain": 0.0,
                           "kind": "other", "targets": []},
            "after_played": {"moves_san": [reply_san], "moves_uci": [reply_uci], "gain": gain,
                             "kind": "other", "targets": []},
            "what_best_prevents": what_best_prevents,
            "still_there_after_played": False,
        },
        "features": {"now": {}, "delta": []},
    }


class PlayedIsBestThreatTest(unittest.TestCase):
    """With played = best, the "prevented threat" comes from the after-move analysis (the board's solid arrow)."""

    def test_reply_is_the_same_threat_move(self):
        """The opponent's best reply after the played move is a5 itself; saying "a5 no longer works" would contradict
        the board's solid arrow."""
        sheet = _best_sheet(reply_uci="a4a5", reply_san="a5", gain=0.1)
        texts = [line["text"] for line in _lines(sheet)]
        self.assertFalse(any("더 이상 통하지" in t for t in texts), texts)
        # The why line says it (with the threat's arrow), so there is no separate threat_defused line. The threat's
        # cut-off (0.5 points) is a judging rule, so the sentence does not say it.
        self.assertEqual([line for line in _lines(sheet) if line["kind"] == "threat_defused"], [])
        why = [line for line in _lines(sheet) if line["kind"] == "why"][0]
        self.assertIn("a4a5", [m["uci"] for m in why["moves"]])
        self.assertEqual(_why(sheet), "Qd3은 엔진이 꼽은 최선수예요. 상대의 최선 응수는 여전히 a5지만, "
                                      "이제는 위협이 되지 않아요.")
        self.assertNotIn("더 이상 통하지", R.render_answer(sheet))

    def test_reply_is_another_move(self):
        sheet = _best_sheet(reply_uci="h1f1", reply_san="Rhf1", gain=0.0, what_best_prevents=None)
        texts = [line["text"] for line in _lines(sheet)]
        self.assertEqual(_why(sheet), "Qd3은 엔진이 꼽은 최선수예요. 이 수 뒤에는 상대의 a5가 더 이상 통하지 않아요.")
        # Said once, by the why line.
        self.assertEqual([t for t in texts if "더 이상 통하지" in t], [_why(sheet)])

    def test_opponent_ply_wording(self):
        sheet = _best_sheet(reply_uci="h1f1", reply_san="Rhf1", gain=0.0, viewer=False)
        self.assertEqual(_why(sheet), "상대의 Qd3은 엔진이 꼽은 최선수예요. 이 수 뒤에는 내 a5가 더 이상 통하지 않아요.")
        same = _best_sheet(reply_uci="a4a5", reply_san="a5", gain=0.1, viewer=False)
        self.assertEqual([line for line in _lines(same) if line["kind"] == "threat_defused"], [])
        self.assertEqual(_why(same), "상대의 Qd3은 엔진이 꼽은 최선수예요. 내 최선 응수는 여전히 a5지만, "
                                     "이제는 위협이 되지 않아요.")

    def test_threat_with_the_played_san_is_not_called_prevented(self):
        """The played move Qd3 against a threat also written Qd3 would read as stopping itself."""
        sheet = _best_sheet(reply_uci="h1f1", reply_san="Rhf1", gain=0.0, what_best_prevents=None)
        sheet["threats"]["before_my_move"].update({"moves_san": ["Qd3"], "moves_uci": ["d8d3"]})
        texts = [line["text"] for line in _lines(sheet)] + [R.render_answer(sheet)]
        self.assertFalse(any("더 이상 통하지" in t for t in texts), texts)

    def test_reply_still_costs_a_lot_says_nothing_prevented(self):
        sheet = _best_sheet(reply_uci="h1f1", reply_san="Rhf1", gain=1.0)
        texts = [line["text"] for line in _lines(sheet)]
        self.assertFalse(any("더 이상 통하지" in t for t in texts))
        self.assertEqual(_why(sheet), "Qd3은 엔진이 꼽은 최선수예요.")

    def test_unknown_reply_says_nothing_prevented(self):
        sheet = _best_sheet(reply_uci="h1f1", reply_san="Rhf1", gain=0.0)
        sheet["threats"]["after_played"] = None
        self.assertFalse(any("더 이상 통하지" in line["text"] for line in _lines(sheet)))


class PlayedIsBestButJudgedBadTest(unittest.TestCase):
    """The judgement is a different search from MultiPV, so playing the best move can still be judged bad.
    Playing MultiPV rank 1 is always in the best-move set: even a big drop is noise and no number is shown. Old sheets
    without `in_best_set` are read by the same rule on screen."""

    def _bad(self, viewer: bool) -> dict:
        sheet = _best_sheet(reply_uci="h1f1", reply_san="Rhf1", gain=2.0, viewer=viewer)
        sheet["engine"]["judgement"].update({"label": "blunder", "label_text": "큰 실수", "badge": "??",
                                             "drop": 2.0, "label_band": ["blunder", "blunder"]})
        return sheet

    def _no_number(self, sheet: dict) -> None:
        texts = [line["text"] for line in _lines(sheet)] + [R.render_answer(sheet)]
        for text in texts:
            self.assertNotIn("2.0", text)
            self.assertNotIn("점 하락", text)      # the pre-move threat (1.5) is not a drop, so it stays

    def test_own_ply(self):
        sheet = self._bad(True)
        self.assertTrue(SEL.played_in_best_set(sheet))
        self.assertEqual(_why(sheet), "Qd3은 엔진이 꼽은 최선수예요.")
        self._no_number(sheet)

    def test_opponent_ply(self):
        sheet = self._bad(False)
        self.assertEqual(_why(sheet), "상대의 Qd3은 엔진이 꼽은 최선수예요.")
        self._no_number(sheet)


class MalformedThreatTest(unittest.TestCase):
    def test_empty_moves_uci_does_not_crash(self):
        """Old or partial sheets: a threat with SAN only and an empty UCI list still makes a line (no IndexError)."""
        sheet = _best_sheet(reply_uci="h1f1", reply_san="Rhf1", gain=0.0)
        sheet["threats"]["before_my_move"]["moves_uci"] = []
        texts = [line["text"] for line in _lines(sheet)]
        self.assertTrue(any(t.startswith("내가 한 번 쉬면 상대는 a5") for t in texts), texts)
        R.render_answer(sheet)


class PlanLineTest(unittest.TestCase):
    def test_plan_names_whose_plan_and_the_piece(self):
        sheet = _best_sheet(reply_uci="h1f1", reply_san="Rhf1", gain=0.0)
        sheet["engine_plan"] = {"maneuvers": [{"piece": "K", "route": ["c1", "b1", "a1"]}], "trades": []}
        plan = [line for line in _lines(sheet) if line["kind"] == "plan"]
        self.assertEqual(plan[0]["text"], "엔진 최선 수순 속 내 계획: 킹 c1 → b1 → a1.")
        self.assertEqual(plan[0]["squares"], ["c1", "b1", "a1"])
        sheet["context"]["mover_is_viewer"] = False
        plan = [line for line in _lines(sheet) if line["kind"] == "plan"]
        self.assertEqual(plan[0]["text"], "엔진 최선 수순 속 상대 계획: 킹 c1 → b1 → a1.")


class LlmFactsStillWorkTest(unittest.TestCase):
    """Even when the API puts `fact_lines` (including the "why" line) on the sheet, the LLM FACTS come out the same."""

    def test_trim_facts_with_fact_lines(self):
        sheet = build(mirrored=False, viewer=chess.WHITE)
        plain = P.trim_facts(copy.deepcopy(sheet))
        sheet["fact_lines"] = R.render_fact_lines(sheet)
        facts = P.trim_facts(sheet)
        self.assertEqual(facts, plain)
        dumped = json.dumps(facts, ensure_ascii=False)
        self.assertNotIn("fact_lines", dumped)
        self.assertIn('"after_played"', dumped)


if __name__ == "__main__":
    unittest.main()

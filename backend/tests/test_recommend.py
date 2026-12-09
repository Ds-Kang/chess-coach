"""The recommended move: `analysis/recommend.py` and its consumers. No engine, DB or LLM; positions are hand-made."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import chess

from chess_tutor.analysis import cache
from chess_tutor.analysis import recommend as RC
from chess_tutor.api.analysis import annotated_payload
from chess_tutor.card import select as S
from chess_tutor.dev.invariants import cards as INV_CARDS
from tests import card_corpus as CC

KP = CC.KP                                          # 8/5k2/8/8/8/2K5/1P6/8 w — white to move
KP_BLACK = "8/1p6/2k5/8/8/8/5K2/8 b - - 0 1"        # the same shape composed with black to move
MATED = "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1"            # black is mated (no legal move)


def L(uci: str, score: float | None, mate: int | None = None, san: str | None = None, depth: int | None = None) -> dict:
    """One MultiPV line shaped like the fact sheet's (mover's-view score)."""
    out = {"uci": uci, "san": san or uci, "score": score, "mate": mate, "pv_san": [san or uci], "pv_uci": [uci]}
    if depth is not None:
        out["depth"] = depth
    return out


class StaleTest(unittest.TestCase):
    def test_depth_decides_when_present(self):
        lines = [L("a", 0.17, depth=16), L("b", 0.26, depth=15), L("c", 0.10, depth=16)]
        self.assertEqual(RC.stale_flags(lines), [False, True, False])      # higher but shallower: stale

    def test_a_shallow_line_clearly_below_multipv_1_is_not_stale(self):
        """Only shallow lines that look as good as line 1 are the pitfall; a shallow line clearly below it can be an
        alternative (measured: 20% of lower lines are one depth shallower, all below line 1)."""
        lines = [L("a", 0.50, depth=16), L("b", 0.20, depth=15), L("c", 0.47, depth=15)]
        self.assertEqual(RC.stale_flags(lines), [False, False, True])      # c: within eps of line 1, shallow
        judgement = {"ok_moves": ["a", "b", "c"]}
        rec, alts = RC.judged_recommendation(lines, judgement, played_uci="z")
        self.assertEqual([x["uci"] for x in alts], ["b"])

    def test_decided_positions_compare_unclamped_cp(self):
        """−15.11 and −13.60 are both −10.0 after clamping; the cp tells them apart."""
        first = {**L("a", -10.0), "cp": -1511}
        other = {**L("b", -10.0), "cp": -1360}
        self.assertEqual(RC.stale_flags([first, other]), [False, True])           # 1.51 above line 1, no depth
        self.assertEqual(RC.recommend([first, other], played_uci="b").line["uci"], "a")   # stale: not evidence
        close = {**L("c", -10.0), "cp": -1509}
        self.assertEqual(RC.recommend([first, close], played_uci="c").reason, "played_equal")
        far = {**L("d", -10.0), "cp": -1650}
        self.assertEqual(RC.recommend([first, far], played_uci="d").line["uci"], "a")      # clamped, it looked equal
        mate = {**L("m", -10.0, -4), "cp": None}
        self.assertEqual(RC.stale_flags([first, mate]), [False, False])                   # being mated is below any cp

    def test_without_depth_a_line_above_multipv_1_is_stale(self):
        lines = [L("a", 0.17), L("b", 0.26), L("c", 0.20)]
        self.assertEqual(RC.stale_flags(lines), [False, True, False])      # 0.09 > eps, 0.03 ≤ eps
        self.assertEqual(RC.stale_flags([L("a", 0.3), L("b", -0.2)], flip=True), [False, True])   # black, white view

    def test_mate_aware(self):
        self.assertEqual(RC.stale_flags([L("cp", 9.5), L("m3", 10.0, 3)]), [False, True])
        self.assertEqual(RC.stale_flags([L("m3", 10.0, 3), L("m5", 10.0, 5)]), [False, False])

    def test_eps_matches_the_r1_invariant(self):
        self.assertEqual(RC.SAME_SEARCH_EPS, INV_CARDS.SAME_SEARCH_EPS)

    def test_cache_keeps_per_line_depth(self):
        board = chess.Board(KP)
        rows = cache._lines_white([
            {"multipv": 1, "depth": 16, "score": chess.engine.PovScore(chess.engine.Cp(17), chess.WHITE),
             "pv": [chess.Move.from_uci("c3d4")]},
            {"multipv": 2, "depth": 15, "score": chess.engine.PovScore(chess.engine.Cp(26), chess.WHITE),
             "pv": [chess.Move.from_uci("c3b4")]}], board)
        self.assertEqual([r["depth"] for r in rows], [16, 15])
        lines = [cache._line_from_white(r, chess.WHITE) for r in rows]
        self.assertEqual([line.to_dict()["depth"] for line in lines], [16, 15])
        self.assertNotIn("depth", cache._line_from_white({"rank": 1, "san": "Kd4", "uci": "c3d4", "cp_white": 1},
                                                         chess.WHITE).to_dict())          # old rows have none


class RecommendTest(unittest.TestCase):
    def test_stale_played_line_on_top_is_not_evidence(self):
        """In a node-budget MultiPV, a played-move line above line 1 is stale. The played move is not called best;
        line 1 is recommended (the judgement uses the after-move search)."""
        rec = RC.recommend([L("a", 0.17), L("b", 0.26), L("c", 0.10)], played_uci="b")
        self.assertEqual((rec.line["uci"], rec.reason), ("a", "top"))
        rec = RC.recommend([L("a", 0.17, depth=16), L("b", 0.26, depth=15)], played_uci="b")
        self.assertEqual(rec.line["uci"], "a")

    def test_never_promotes_a_line_above_multipv_1(self):
        rec = RC.recommend([L("a", 0.20), L("b", 0.70), L("p", 0.10)], played_uci="p")
        self.assertEqual((rec.line["uci"], rec.reason), ("a", "top"))

    def test_played_best_and_outside(self):
        self.assertEqual(RC.recommend([L("p", 0.3), L("a", 0.2)], played_uci="p").reason, "played_best")
        rec = RC.recommend([L("a", 0.17), L("b", 0.10)], played_uci="z")
        self.assertEqual((rec.line["uci"], rec.reason), ("a", "top"))

    def test_mate_line_against_cp_line(self):
        rec = RC.recommend([L("m3", 10.0, 3), L("cp", 10.0)], played_uci="cp")
        self.assertEqual(rec.line["uci"], "m3")             # mate wins even when both clamp to ±10
        rec = RC.recommend([L("m3", 10.0, 3), L("m5", 10.0, 5)], played_uci="m5")
        self.assertEqual(rec.line["uci"], "m3")             # the shorter mate
        rec = RC.recommend([L("cp", -9.0), L("lose2", -10.0, -2)], played_uci="lose2")
        self.assertEqual(rec.line["uci"], "cp")             # holding on beats getting mated

    def test_tie_within_eps_is_none_only_for_a_completed_line(self):
        rec = RC.recommend([L("a", 0.30), L("p", 0.27)], played_uci="p")
        self.assertEqual((rec.line, rec.reason), (None, "played_equal"))
        rec = RC.recommend([L("a", 0.30), L("p", 0.24)], played_uci="p")
        self.assertEqual(rec.line["uci"], "a")              # 0.06 > 0.05
        rec = RC.recommend([L("a", 0.30, depth=16), L("p", 0.30, depth=15)], played_uci="p")
        self.assertEqual(rec.line["uci"], "a")              # same value, but a shallow line is not evidence

    def test_saved_draw_and_terminal_and_no_lines(self):
        self.assertEqual(RC.recommend([L("a", 1.0)], saved_draw=True).reason, "saved_draw")
        self.assertEqual(RC.recommend([L("a", 1.0)], terminal=True).reason, "terminal")
        self.assertEqual(RC.recommend([]).reason, "no_lines")

    def test_allowed_draw_skips_blocked_and_needs_to_beat_the_draw(self):
        lines = [L("p", 6.0), L("rep", 5.9), L("good", 3.0)]
        rec = RC.recommend(lines, played_uci="p", played_value=(0.0, None), blocked={"rep"})
        self.assertEqual((rec.line["uci"], rec.reason), ("good", "avoids_draw"))
        rec = RC.recommend([L("p", 6.0), L("bad", -0.5)], played_uci="p", played_value=(0.0, None))
        self.assertEqual(rec.reason, "no_better")
        rec = RC.recommend([L("p", 0.1), L("eq", 0.04)], played_uci="p", played_value=(0.0, None))
        self.assertEqual(rec.reason, "no_better")                    # 0.04 is not more than eps better than the draw
        rec = RC.recommend([L("p", 0.1, depth=16), L("old", 2.0, depth=15)], played_uci="p", played_value=(0.0, None))
        self.assertEqual(rec.reason, "no_better")                    # a stale line is no evidence of beating the draw

    def test_judged_recommendation_reads_the_judgement(self):
        saved = {"draw": "repetition", "draw_outcome": "saved", "score_after": 0.0, "ok_moves": []}
        rec, alts = RC.judged_recommendation([L("a", -8.9)], saved, played_uci="p")
        self.assertEqual((rec.reason, alts), ("saved_draw", []))
        gave_up = {"draw": "repetition", "draw_outcome": "gave_up", "score_after": 0.0, "ok_moves": ["c"]}
        rec, alts = RC.judged_recommendation([L("p", 5.2), L("c", 4.9)], gave_up, played_uci="p")
        self.assertEqual((rec.line["uci"], rec.reason), ("c", "avoids_draw"))
        self.assertEqual(alts, [])                                   # recommended ≠ alternative
        allowed = {"allowed_draw": "repetition", "score_after": 0.0, "ok_moves": ["rep", "x"]}
        rec, alts = RC.judged_recommendation([L("rep", 6.0), L("x", 5.8), L("p", 5.7)], allowed, played_uci="p",
                                             blocked=["rep"])
        self.assertEqual(rec.line["uci"], "x")
        self.assertEqual(alts, [])                                   # a draw-allowing move is not an alternative

    def test_alternatives_drop_played_far_and_stale_lines(self):
        judgement = {"ok_moves": ["a", "b", "c", "p", "s"]}
        rec, alts = RC.judged_recommendation([L("a", 1.0), L("b", 0.6), L("c", 0.45), L("p", 0.5), L("s", 1.2)],
                                             judgement, played_uci="p")
        self.assertEqual(rec.line["uci"], "a")
        self.assertEqual([x["uci"] for x in alts], ["b"])            # c is 0.55 lower, p is played, s is stale


class SheetTest(unittest.TestCase):
    """Real fact sheets (`card_corpus.scripted`: runs `build_factsheet_async` on hand-written engine lines)."""

    def test_stale_played_line_in_a_white_game(self):
        sheet = CC.scripted(KP, "Kd4", base=[("Kb4 Ke6 Kc5", 0.9), ("Kd4 Ke6 Kc5 Kd7", 1.2)], after=("Ke6 Kc5", 1.15))
        engine = sheet["engine"]
        self.assertEqual(engine["multipv"][0]["san"], "Kb4")          # engine order; the eval is line 1's
        self.assertTrue(engine["multipv"][1].get("stale"))            # a line above line 1 = stale
        self.assertNotIn("stale", engine["multipv"][0])
        self.assertEqual((engine["judgement"]["best_san"], engine["judgement"]["score_before"]), ("Kb4", 0.9))
        self.assertEqual(engine["recommended"]["san"], "Kb4")
        self.assertFalse(S.played_is_best(sheet))

    def test_black_game(self):
        sheet = CC.scripted(KP_BLACK, "Kb5", base=[("Kb5 Ke3 Kc4", 0.8), ("Kd5 Ke3 Kc4", 0.4)],
                            after=("Ke3 Kc4", 0.75))
        self.assertEqual(sheet["context"]["side_to_move"], "black")
        self.assertEqual(sheet["engine"]["no_recommendation"], "played_best")
        sheet = CC.scripted(KP_BLACK, "Kd5", base=[("Kb5 Ke3 Kc4", 0.8), ("Kd5 Ke3 Kc4", 0.78)],
                            after=("Ke3 Kc4", 0.75))
        self.assertEqual(sheet["engine"]["no_recommendation"], "played_equal")
        sheet = CC.scripted(KP_BLACK, "Kd6", base=[("Kb5 Ke3 Kc4", 0.8), ("Kd5 Ke3 Kc4", 0.4)],
                            after=("Ke3 Kc5", -0.2))
        self.assertEqual((sheet["engine"]["recommended"]["san"], sheet["engine"]["recommended"]["reason"]),
                         ("Kb5", "top"))

    def test_coach_facts_carry_the_recommendation_and_stale_lines(self):
        from chess_tutor.llm.coach_prompt import trim_facts
        sheet = CC.scripted(KP, "Kd4", base=[("Kb4 Ke6 Kc5", 0.9), ("Kd4 Ke6 Kc5 Kd7", 1.2)], after=("Ke6 Kc5", 1.15))
        facts = trim_facts(sheet)["engine"]
        self.assertEqual(facts["recommended"]["san"], "Kb4")
        self.assertEqual([line.get("stale", False) for line in facts["multipv"]], [False, True])

    def test_coach_checker_accepts_the_played_equal_move_as_best(self):
        from chess_tutor.llm.verify import _role_moves
        sheet = CC.scripted(KP, "Kd4", base=[("Kb4 Ke6 Kc5", 0.9), ("Kd4 Ke6 Kc5 Kd7", 0.88)], after=("Ke6 Kc5", 0.85))
        self.assertEqual(sheet["engine"]["no_recommendation"], "played_equal")
        best, _played, _opp, _top = _role_moves(sheet)
        self.assertIn("Kd4", best)                  # the move the card calls "no different from the best move"

    def test_saved_draw_sheet(self):
        fixture = CC.load_fixture("claimed_draw_saved_me")["sheet"]
        self.assertIsNone(fixture["engine"]["recommended"])
        self.assertEqual(fixture["engine"]["no_recommendation"], "saved_draw")


class StreamTest(unittest.TestCase):
    def test_done_payload_keeps_engine_order_and_flags_stale_lines(self):
        board = chess.Board(KP_BLACK)
        payload = {"depth": 20, "multipv": [L("c6b5", 0.3), L("c6d5", -0.2)]}     # white view, black moves
        out = annotated_payload(payload, board, chess.WHITE)
        self.assertEqual([x["uci"] for x in out["multipv"]], ["c6b5", "c6d5"])   # not re-sorted
        self.assertTrue(out["multipv"][1].get("stale"))                        # 0.5 above line 1 for black = stale
        self.assertEqual(out["recommended"]["uci"], "c6b5")
        out = annotated_payload({"depth": 20, "multipv": [L("c6b5", 0.3, depth=20), L("c6d5", -0.2, depth=20)]},
                                board, chess.WHITE)
        self.assertNotIn("stale", out["multipv"][1])                           # same depth: not stale

    def test_terminal_board_has_no_recommendation(self):
        out = annotated_payload({"depth": 0, "multipv": []}, chess.Board(MATED), chess.WHITE)
        self.assertIsNone(out["recommended"])
        self.assertEqual(out["no_recommendation"], "terminal")


class OneSourceTest(unittest.TestCase):
    """The screen reads the recommended move only from `engine.recommended` (`recommended` in the stream). Reading engine
    line 1 separately or re-adding a draw exception is caught here; only documented exceptions pass."""

    ROOT = Path(__file__).resolve().parents[2]
    CONSUMERS = {
        "backend/chess_tutor/card/select.py": {
            # Old sheets without the recommended field use the fact sheet's function (`_recommendation`); this is its input
            r"engine\.draw_allowing`\)", r"engine\.get\(\"draw_allowing\"\)",
        },
        "backend/chess_tutor/locales/ko/render.py": set(),
        "frontend/src/panels/FactPanel.tsx": set(),
        "frontend/src/panels/facts/SummaryCard.tsx": set(),
        "frontend/src/panels/facts/cardHeader.ts": set(),
        "frontend/src/panels/facts/factLines.ts": set(),
        "frontend/src/board/viz.ts": {
            # The live line of the position after the move (the opponent's best reply, as in the stream's `recommended`):
            # it draws the refutation, not a recommendation.
            r"const liveLine = live\[0\]", r"uciList\(live\[0\]\.pv_uci\)", r"decentAlternatives\(live, live\[0\]\)",
        },
        "frontend/src/pages/review/useEngineView.ts": set(),
        "frontend/src/pages/ReviewPage.tsx": set(),
        "frontend/src/pages/review/shownEval.ts": set(),
        "frontend/src/pages/review/useBoardScene.ts": set(),
    }
    RAW = re.compile(r"\b(?:multipv|lines|live|rows|ordered)\??\.?\[0\]|multipvOf\([^)]*\)\??\.?\[0\]|\bbest_san\b|"
                     r"draw_allowing|offeredBest|isSavedDraw|allowed_draw_offer|draw_outcome\s*===?\s*['\"]saved")

    def test_the_pattern_catches_indexing_styles(self):
        for text in ("const top = live[0]", "multipvOf(engine)[0]", "engine.multipv?.[0]", "lines[0].score"):
            self.assertRegex(text, self.RAW)

    def test_no_raw_top_line_reads(self):
        for rel, allowed in self.CONSUMERS.items():
            text = (self.ROOT / rel).read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines(), 1):
                if self.RAW.search(line) and not any(re.search(a, line) for a in allowed):
                    self.fail(f"{rel}:{number}: {line.strip()}")


if __name__ == "__main__":
    unittest.main()

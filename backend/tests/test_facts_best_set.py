"""The best move is a set: every move dropping less than 0.2 pawns from the best eval.

When the played move is in the set its drop is noise: never shown as a number or sent to the LLM (the raw `drop` stays
in the sheet). Hand-made `Analysis`: e4 (+0.30), d4 (+0.25), Nf3 (+0.20) form the set; c4 (+0.00) is outside.
"""
from __future__ import annotations

import json
import re
import unittest
from types import SimpleNamespace

import chess

from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis import severity as S
from chess_tutor.analysis import threats as T
from chess_tutor.card import select as SEL
from chess_tutor.locales.ko import core as KO
from chess_tutor.llm import coach_prompt as P
from chess_tutor.locales.ko import render as R
from tests.fact_helpers import analysis as _analysis, mirror_uci as _mirror_uci, row as _row, texts as _texts
from tests.fact_helpers import why_line as _why_line

# (uci, mover-POV cp). Ranks 1-3 are the best-move set (under 0.2 from rank 1); rank 4 is 0.3 behind.
MULTIPV = [("e2e4", 30), ("d2d4", 25), ("g1f3", 20), ("c2c4", 0)]
REPLY = {"e2e4": "e7e5", "d2d4": "d7d5", "g1f3": "g8f6", "c2c4": "e7e5", "h2h3": "e7e5", "a2a4": "e7e5"}

DECIMAL = re.compile(r"\d\.\d")


def build(*, played: str, score_after: float, mirrored: bool = False, viewer_moves: bool = True,
          keep_flags: bool = True, offset: int = 0, with_threats: bool = False) -> dict:
    """One fact sheet. `mirrored`: black moves. `viewer_moves=False`: the viewer is on the other side.

    `keep_flags=False` drops `in_best_set`/`best_set` (old-sheet cover). `offset` (cp) shifts every MultiPV score.
    `with_threats` publishes the after-move threat (`gain` = drop).
    """
    board = chess.Board()
    fix = (lambda u: u)
    if mirrored:
        board = board.mirror()
        fix = _mirror_uci
    mover = board.turn
    sign = 1 if mover == chess.WHITE else -1
    rows = [_row(board, rank, [fix(uci), fix(REPLY[uci])], (cp + offset) * sign)
            for rank, (uci, cp) in enumerate(MULTIPV, 1)]
    base = _analysis(board, rows, mover)
    move = chess.Move.from_uci(fix(played))
    after = board.copy(stack=False)
    after.push(move)
    reply = fix(REPLY[played])
    after_played = _analysis(after, [_row(after, 1, [reply], int(round(score_after * 100)) * sign)], mover)
    score_before = base.multipv[0].score
    judgement = S.judge(
        score_before, after_played.score,
        ok_moves=[line.san for line in base.multipv if line.score >= S.ok_move_threshold(score_before)],
        best_san=base.multipv[0].san, played_san=board.san(move),
        played_rank=next((line.rank for line in base.multipv if line.uci == move.uci()), None),
        best_set=S.best_set_sans(base.multipv))
    viewer = mover if viewer_moves else (not mover)
    context = {"game_id": "test", "ply": 1 if not mirrored else 2,
               "viewer_color": "white" if viewer == chess.WHITE else "black",
               "mover_is_viewer": viewer_moves}
    threats = {}
    if with_threats:
        threats = {"before_my_move": None, "after_best": None,
                   "after_played": T.threat_from_pv(after, [reply], judgement.drop)}
    sheet = FS.build_factsheet(board_before=board, my_color=mover, base=base, played_move=move,
                               after_played=after_played, judgement=judgement, threats=threats,
                               context=context)
    if not keep_flags:
        sheet["engine"]["judgement"].pop("in_best_set")
        sheet["engine"]["judgement"].pop("best_set")
    return sheet


def _line(sheet: dict, kind: str) -> str:
    found = [line["text"] for line in R.render_fact_lines(sheet) if line["kind"] == kind]
    return found[0] if found else ""


# Four views: white/black × my move/opponent move
VIEWS = [(m, v) for m in (False, True) for v in (True, False)]


class BestSetRuleTest(unittest.TestCase):
    def test_width_is_strictly_below_two_sigma(self):
        self.assertEqual(S.BEST_SET_PAWNS, 0.2)
        self.assertTrue(S.within_best_set(0.0))
        self.assertTrue(S.within_best_set(0.19))
        self.assertTrue(S.within_best_set(-0.4))            # the played move came out with a higher eval
        self.assertFalse(S.within_best_set(0.2))
        self.assertFalse(S.within_best_set(0.3 - 0.1))      # read as 0.2, not 0.19999…
        self.assertFalse(S.within_best_set(None))

    def test_best_set_sans_from_multipv(self):
        sheet = build(played="e2e4", score_after=0.3)
        self.assertEqual(sheet["engine"]["judgement"]["best_set"], ["e4", "d4", "Nf3"])
        black = build(played="e2e4", score_after=0.3, mirrored=True)
        self.assertEqual(black["engine"]["judgement"]["best_set"], ["e5", "d5", "Nf6"])

    def test_best_set_sans_needs_a_scored_top_line(self):
        def line(san, score):
            return SimpleNamespace(san=san, score=score)
        self.assertEqual(S.best_set_sans([]), [])
        self.assertEqual(S.best_set_sans([line("e4", None), line("d4", 0.3), line("Nf3", 0.25)]), [])
        self.assertEqual(S.best_set_sans([line("e4", 0.3), line("d4", None), line("Nf3", 0.2)]), ["e4", "Nf3"])

    def test_played_top_move_with_noise_is_in_set_and_keeps_raw_drop(self):
        """Played the engine's best move but another search showed a small drop; even near the threshold (0.35) it is
        in the set."""
        j = S.judge(0.3, -0.05, played_rank=1, played_san="e4", best_set=["e4", "d4"])
        self.assertTrue(j.in_best_set)
        self.assertEqual(j.label, "ok")
        self.assertFalse(j.near_threshold)
        self.assertEqual(j.label_band, ["ok", "ok"])
        self.assertEqual(j.to_dict()["drop"], 0.35)          # the raw value stays
        self.assertEqual(j.honesty_text, KO.BEST_SET_HONESTY_KO)
        self.assertIsNone(DECIMAL.search(j.honesty_text))

    def test_member_by_multipv_or_by_small_drop(self):
        self.assertTrue(S.judge(0.3, 0.0, played_rank=3, played_san="Nf3", best_set=["e4", "d4", "Nf3"]).in_best_set)
        self.assertTrue(S.judge(0.3, 0.15, played_san="h3").in_best_set)            # drop 0.15
        self.assertFalse(S.judge(0.3, 0.1, played_san="h3").in_best_set)            # drop 0.2 — outside the bound
        self.assertFalse(S.judge(0.3, 0.0, played_rank=4, played_san="c4", best_set=["e4", "d4", "Nf3"]).in_best_set)

    def test_top_move_is_always_in_set_even_with_a_big_drop(self):
        """For the rank-1 move even a judgement-search drop of 0.5 or more is noise: label ok, no badge, raw value kept."""
        for before, after in ((0.3, -0.5), (0.5, -1.0), (6.3, 4.3), (1.0, -1.5)):
            with self.subTest(before=before, after=after):
                j = S.judge(before, after, played_rank=1, played_san="e4", best_set=["e4"])
                self.assertTrue(j.in_best_set)
                self.assertEqual((j.label, j.badge, j.near_threshold), ("ok", "", False))
                self.assertEqual(j.drop, round(before - after, 2))

    def test_bad_label_outside_rank_one_is_not_in_set(self):
        bad = S.judge(0.3, -0.5, played_rank=2, played_san="d4", best_set=["e4", "d4"])
        self.assertEqual(bad.label, "inaccuracy")
        self.assertFalse(bad.in_best_set)                    # the badge (?!) and the card must not disagree

    def test_decided_positions(self):
        """A winning side's move that keeps +5 can be in the set (numbers dropped, relief sentence kept); the losing
        side's (unjudged) move cannot."""
        winning = S.judge(7.4, 7.1, played_rank=1, played_san="Qxc6", best_set=["Qxc6"])
        self.assertEqual(winning.decided, "winning")
        self.assertTrue(winning.in_best_set)
        self.assertEqual(winning.honesty_text, KO.decided_honesty_ko("winning", 7.4))
        small = S.judge(7.4, 7.3, played_rank=2, played_san="Qd5", best_set=["Qxc6"])
        self.assertTrue(small.in_best_set)                   # drop 0.1
        far = S.judge(7.4, 6.9, played_rank=3, played_san="h3", best_set=["Qxc6"])
        self.assertFalse(far.in_best_set)                    # 0.5 — ok because the position is won, but not in set
        losing = S.judge(-6.0, -6.05, played_rank=1, played_san="e4", best_set=["e4"])
        self.assertEqual(losing.label, "unjudged")
        self.assertFalse(losing.in_best_set)


class PlayedInSetRenderTest(unittest.TestCase):
    def _no_drop_number(self, sheet: dict) -> None:
        texts = _texts(sheet) + [R.render_answer(sheet)]
        for text in texts:
            self.assertIsNone(DECIMAL.search(text), text)
            self.assertNotIn("점 하락", text)
            self.assertNotIn("차이)", text)

    def test_top_move_with_noise_all_views(self):
        """Played move = rank 1 (e4); another search showed a 0.12 drop. White/black × my move/opponent move."""
        for mirrored, viewer_moves in VIEWS:
            with self.subTest(mirrored=mirrored, viewer_moves=viewer_moves):
                sheet = build(played="e2e4", score_after=0.18, mirrored=mirrored, viewer_moves=viewer_moves)
                j = sheet["engine"]["judgement"]
                self.assertTrue(j["in_best_set"])
                self.assertEqual(j["drop"], 0.12)
                self._no_drop_number(sheet)
                san = "e5" if mirrored else "e4"
                who = "내가" if viewer_moves else "상대가"
                self.assertEqual(_line(sheet, "judgement"),
                                 f"{who} 둔 수 {san} — 엔진 최선수, 하락 없음. 아주 작은 점수 차이는 엔진 계산 오차예요.")
                head = san if viewer_moves else f"상대의 {san}"
                others = "d5, Nf6" if mirrored else "d4, Nf3"
                self.assertEqual(_why_line(sheet)["text"],
                                 f"{R.josa(head, '은', '는')} 엔진이 꼽은 최선수예요. {others}도 차이 없는 좋은 수예요.")
                self.assertTrue(R.render_answer(sheet).startswith(f"{R.josa(head, '은', '는')} 엔진 최선수예요(하락 없음)."))
                self.assertFalse(any(line["kind"] == "honesty" for line in R.render_fact_lines(sheet)))

    def test_exact_top_move_has_no_noise_note(self):
        sheet = build(played="e2e4", score_after=0.3)
        self.assertEqual(_line(sheet, "judgement"), "내가 둔 수 e4 — 엔진 최선수, 하락 없음.")

    def test_other_member_all_views(self):
        """Played move = rank 3 Nf3 (0.1 behind). The judgement search shows a 0.3 drop (normally near the threshold),
        but it is in the set: no number, no threshold talk."""
        for mirrored, viewer_moves in VIEWS:
            with self.subTest(mirrored=mirrored, viewer_moves=viewer_moves):
                sheet = build(played="g1f3", score_after=0.0, mirrored=mirrored, viewer_moves=viewer_moves)
                j = sheet["engine"]["judgement"]
                self.assertTrue(j["in_best_set"])
                self.assertFalse(j["near_threshold"])
                self.assertEqual(j["drop"], 0.3)
                self._no_drop_number(sheet)
                san, top, other = ("Nf6", "e5", "d5") if mirrored else ("Nf3", "e4", "d4")
                head = san if viewer_moves else f"상대의 {san}"
                self.assertEqual(_why_line(sheet)["text"],
                                 f"{R.josa(head, '은', '는')} 엔진 최선수와 차이 없는 좋은 수예요. "
                                 f"{top}, {other}도 차이 없는 좋은 수예요.")
                best = _line(sheet, "best")
                self.assertNotIn("최선수는", best)
                self.assertIn(f"1순위는 {top}", best)
                self.assertTrue(R.render_answer(sheet).startswith(
                    f"{R.josa(head, '은', '는')} 최선수와 차이 없는 좋은 수예요(하락 없음)."))
                self.assertNotIn("최선수는", R.render_answer(sheet))

    def test_member_by_small_drop_outside_multipv(self):
        sheet = build(played="h2h3", score_after=0.2)
        self.assertTrue(sheet["engine"]["judgement"]["in_best_set"])
        self._no_drop_number(sheet)
        self.assertIn("하락 없음", _line(sheet, "judgement"))

    def test_old_sheet_without_flags_uses_same_rule(self):
        sheet = build(played="e2e4", score_after=0.18, keep_flags=False)
        self.assertTrue(SEL.played_in_best_set(sheet))
        self.assertEqual(SEL.best_set_names(sheet), ["e4", "d4", "Nf3"])
        self._no_drop_number(sheet)

    def test_old_sheet_with_unscored_top_line_has_no_best_set(self):
        """Line 2 is not promoted to the top: the set is measured from MultiPV 1, as in the frontend copy."""
        sheet = build(played="e2e4", score_after=0.18, keep_flags=False)
        sheet["engine"]["multipv"][0].pop("score")
        self.assertEqual(SEL.best_set_names(sheet), [])
        sheet["engine"]["multipv"][0] = "garbage"
        self.assertEqual(SEL.best_set_names(sheet), [])


class SeveralGoodMovesTest(unittest.TestCase):
    def test_ok_move_outside_set_names_the_set(self):
        for mirrored, viewer_moves in VIEWS:
            with self.subTest(mirrored=mirrored, viewer_moves=viewer_moves):
                sheet = build(played="c2c4", score_after=0.0, mirrored=mirrored, viewer_moves=viewer_moves)
                j = sheet["engine"]["judgement"]
                self.assertFalse(j["in_best_set"])
                san, names = ("c5", "e5, d5, Nf6") if mirrored else ("c4", "e4, d4, Nf3")
                head = san if viewer_moves else f"상대의 {san}"
                self.assertEqual(_why_line(sheet)["text"],
                                 f"{R.josa(head, '은', '는')} 괜찮은 수예요. 엔진이 보기엔 {names}처럼 더 좋은 수가 여럿 있어요.")

    def test_bad_move_names_up_to_three(self):
        for mirrored, viewer_moves in VIEWS:
            with self.subTest(mirrored=mirrored, viewer_moves=viewer_moves):
                sheet = build(played="a2a4", score_after=-1.0, mirrored=mirrored, viewer_moves=viewer_moves)
                self.assertEqual(sheet["engine"]["judgement"]["label"], "mistake")
                lead = "대신" if viewer_moves else "상대에게는"
                names = "e5, d5, Nf6" if mirrored else "e4, d4, Nf3"
                why = _why_line(sheet)["text"]
                self.assertTrue(why.endswith(f"{lead} {names}처럼 좋은 수가 여럿 있었어요."), why)
                self.assertIn("1.3점 하락", _line(sheet, "judgement"))     # outside the set the drop is stated as is

    def test_single_best_keeps_old_wording(self):
        sheet = build(played="a2a4", score_after=-1.0)
        sheet["engine"]["judgement"]["best_set"] = ["e4"]
        self.assertTrue(_why_line(sheet)["text"].endswith("대신 e4가 최선이었어요."))


class PromptTest(unittest.TestCase):
    def test_in_set_judgement_has_no_drop_number(self):
        for mirrored, viewer_moves in VIEWS:
            for keep in (True, False):
                with self.subTest(mirrored=mirrored, viewer_moves=viewer_moves, keep=keep):
                    sheet = build(played="e2e4", score_after=0.18, mirrored=mirrored,
                                  viewer_moves=viewer_moves, keep_flags=keep)
                    j = P.trim_facts(sheet)["engine"]["judgement"]
                    self.assertNotIn("drop", j)
                    self.assertNotIn("score_after_text", j)
                    self.assertEqual(j["drop_text"], "하락 없음")
                    self.assertIn("최선수 묶음", j["best_set_note"])
                    self.assertEqual(j["honesty_text"], KO.BEST_SET_HONESTY_KO)
                    self.assertNotIn("0.12", json.dumps(j, ensure_ascii=False))
                    # the raw value stays in the fact sheet
                    self.assertEqual(sheet["engine"]["judgement"]["drop"], 0.12)

    def test_outside_set_keeps_the_number(self):
        j = P.trim_facts(build(played="a2a4", score_after=-1.0))["engine"]["judgement"]
        self.assertEqual(j["drop"], 1.3)
        self.assertEqual(j["drop_text"], "1.3점 하락")
        self.assertNotIn("best_set_note", j)


def _payload(sheet: dict) -> str:
    """The whole user message actually sent to the LLM (FACTS + QUESTION)."""
    return P.build_messages([], sheet, "왜요?")[-1].content


def _has_number(text: str, value: float) -> bool:
    """Whether `value` (pawns, two decimals) or its centipawn integer appears anywhere in the text."""
    cp = int(round(value * 100))
    pawns = f"{abs(value):.2f}".rstrip("0").rstrip(".")
    return bool(re.search(rf"(?<![\d.]){re.escape(pawns)}(?!\d)", text)
                or re.search(rf'"cp":\s*{cp}(?!\d)', text))


class TopMoveBigDropTest(unittest.TestCase):
    """The rank-1 move is in the set even if the judgement search shows a 1.37 drop: label ok, no number."""

    def test_all_views(self):
        for mirrored, viewer_moves in VIEWS:
            with self.subTest(mirrored=mirrored, viewer_moves=viewer_moves):
                sheet = build(played="e2e4", score_after=-1.07, mirrored=mirrored, viewer_moves=viewer_moves,
                              with_threats=True)
                j = sheet["engine"]["judgement"]
                self.assertEqual((j["label"], j["badge"], j["in_best_set"]), ("ok", "", True))
                self.assertEqual(j["drop"], 1.37)
                for text in _texts(sheet) + [R.render_answer(sheet)]:
                    self.assertIsNone(DECIMAL.search(text), text)
                    self.assertNotIn("점을 잃어요", text)
                san = "e5" if mirrored else "e4"
                who = "내가" if viewer_moves else "상대가"
                self.assertTrue(_line(sheet, "judgement").startswith(f"{who} 둔 수 {san} — 엔진 최선수, 하락 없음."))
                self.assertFalse(any(line["kind"] in ("threat_after", "threat_allowed")
                                     for line in R.render_fact_lines(sheet)))


class DecidedWinningTest(unittest.TestCase):
    """Rank-1 move in a won position (+7.3) with a 0.12 judgement-search drop: relief sentence kept, no drop number."""

    def test_all_views(self):
        for mirrored, viewer_moves in VIEWS:
            with self.subTest(mirrored=mirrored, viewer_moves=viewer_moves):
                sheet = build(played="e2e4", score_after=7.18, offset=700, mirrored=mirrored,
                              viewer_moves=viewer_moves, with_threats=True)
                j = sheet["engine"]["judgement"]
                self.assertEqual((j["decided"], j["in_best_set"]), ("winning", True))
                texts = _texts(sheet) + [R.render_answer(sheet)]
                self.assertTrue(any(line["kind"] == "honesty" for line in R.render_fact_lines(sheet)))
                for text in texts:
                    self.assertNotIn("점 하락", text)
                    self.assertFalse(_has_number(text, 0.12), text)


    def test_in_set_but_not_top_matches_the_card(self):
        """A non-top set move (Nf3) in a won position: the why sentence calls it a good move no different from the best,
        like the card, instead of saying the engine's best is e4."""
        for mirrored, viewer_moves in VIEWS:
            with self.subTest(mirrored=mirrored, viewer_moves=viewer_moves):
                sheet = build(played="g1f3", score_after=7.0, offset=700, mirrored=mirrored, viewer_moves=viewer_moves)
                j = sheet["engine"]["judgement"]
                self.assertEqual((j["decided"], j["in_best_set"]), ("winning", True))
                san, top, other = ("Nf6", "e5", "d5") if mirrored else ("Nf3", "e4", "d4")
                head = san if viewer_moves else f"상대의 {san}"
                why = _why_line(sheet)["text"]
                self.assertEqual(why, f"{R.josa(head, '은', '는')} 엔진 최선수와 차이 없는 좋은 수예요. "
                                      f"{top}, {other}도 차이 없는 좋은 수예요.")
                self.assertNotIn("엔진의 최선은", why)


class WholePromptTest(unittest.TestCase):
    """The raw drop and the after-move eval are nowhere in the prompt (including threat gain and the played move's
    score/cp)."""

    def test_noise_drop_is_nowhere_in_the_payload(self):
        cases = [("e2e4", 0.18, 0.12), ("e2e4", -1.07, 1.37), ("g1f3", 0.03, 0.27)]
        for played, after, drop in cases:
            for mirrored, viewer_moves in VIEWS:
                for keep in (True, False):
                    with self.subTest(played=played, mirrored=mirrored, viewer_moves=viewer_moves, keep=keep):
                        sheet = build(played=played, score_after=after, mirrored=mirrored, viewer_moves=viewer_moves,
                                      keep_flags=keep, with_threats=True)
                        self.assertTrue(SEL.played_in_best_set(sheet))
                        self.assertEqual(sheet["threats"]["after_played"]["gain"], drop)   # present in the sheet
                        payload = _payload(sheet)
                        self.assertFalse(_has_number(payload, drop), payload)
                        self.assertFalse(_has_number(payload, after), payload)
                        facts = P.trim_facts(sheet)
                        self.assertEqual(facts["engine"]["judgement"]["label"], "ok")
                        self.assertFalse(facts["engine"]["judgement"]["near_threshold"])
                        self.assertFalse(facts["threats"]["still_there_after_played"])

    def test_outside_the_set_the_numbers_stay(self):
        sheet = build(played="a2a4", score_after=-1.0, with_threats=True)
        payload = _payload(sheet)
        self.assertTrue(_has_number(payload, 1.3))
        self.assertEqual(P.trim_facts(sheet)["threats"]["after_played"]["gain"], 1.3)


if __name__ == "__main__":
    unittest.main()

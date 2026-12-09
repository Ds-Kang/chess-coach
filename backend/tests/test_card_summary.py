"""What the review card and the chat summary leave out or say once: the owner's colour unknown, the grade the card
shows, principles only for the reason of a drop, no default lines or filler, each threat once, the question's focus,
and the book run. Corpus sheets come from `tests/card_corpus.py`."""
from __future__ import annotations

import copy
import pathlib
import re
import unittest

import chess

from chess_tutor.analysis import factsheet as FS
from chess_tutor.card import select as S
from chess_tutor.locales import get_pack
from tests import card_corpus as CC

EN, KO = get_pack("en"), get_pack("ko")


def _sheet(name: str, locale: str = "ko") -> dict:
    return copy.deepcopy(CC.load_fixture(name, locale)["sheet"])


def _texts(pack, sheet: dict) -> list[str]:
    return [line["text"] for line in pack.render_fact_lines(sheet)]


def _keys(plans) -> set[str]:
    return {s["key"] for s in S.walk_sentences(plans)}


def _all_sheets() -> dict[str, dict]:
    return {name: CC.load_fixture(name)["sheet"] for name in CC.fixture_names()}


class UnknownOwnerTest(unittest.TestCase):
    """A game whose owner is unknown names the sides White and Black, never "you" and "your opponent"."""

    CASES = ("hanging_ignored_threat", "hanging_moved_into_attack_seen_by_opponent", "refuted_fork", "missed_fork",
             "best_played_prevents_threat", "positional_weak_backward", "quiet_loss_frees_the_stuck_piece")

    def _unknown(self, name: str, locale: str) -> dict:
        sheet = _sheet(name, locale)
        sheet["context"]["viewer_known"] = False
        # Unknown owner = White, so whether the viewer moved follows the mover's colour.
        sheet["context"]["mover_is_viewer"] = sheet["context"]["my_color"] == "white"
        return sheet

    def test_english_says_white_and_black(self):
        person = re.compile(r"\b(you|your|they|them|their|opponent)\b", re.I)
        for name in self.CASES:
            sheet = self._unknown(name, "en")
            texts = _texts(EN, sheet) + [EN.render_answer(sheet)]
            with self.subTest(case=name):
                said = " ".join(texts)
                self.assertRegex(said, r"\b(White|Black)\b")
                # A principle is general advice to the reader, so it may say "you".
                for text in texts:
                    without = re.sub(r"Principle:.*", "", text)
                    self.assertIsNone(person.search(without), text)

    def test_korean_says_baek_and_heuk(self):
        for name in self.CASES:
            sheet = self._unknown(name, "ko")
            texts = _texts(KO, sheet) + [KO.render_answer(sheet)]
            with self.subTest(case=name):
                self.assertRegex(" ".join(texts), r"(백|흑)")
                for text in texts:
                    without = re.sub(r"원칙:.*", "", text)
                    self.assertNotRegex(without, r"(^|[\s(])(내|내가|나는|나에게|상대|상대의|상대가|상대는)(\s|$)", text)

    def test_positional_tags_name_the_colour(self):
        sheet = self._unknown("positional_weak_backward", "en")
        tags = {line["positional"]["tag"] for line in EN.render_fact_lines(sheet) if line.get("positional")}
        self.assertTrue(tags)
        self.assertTrue(all(tag.startswith(("White's", "Black's")) for tag in tags), tags)

    def test_the_known_owner_keeps_the_person(self):
        sheet = _sheet("hanging_ignored_threat", "en")
        self.assertIn("You missed your opponent's threat.", " ".join(_texts(EN, sheet)))
        # The coach FACTS are outside the screen and keep the viewer's "you".
        unknown = self._unknown("hanging_ignored_threat", "en")
        self.assertIn("You missed", EN.coach.motif_sentence(unknown, "refutation"))


class ConclusionGradeTest(unittest.TestCase):
    def test_near_a_threshold_the_summary_names_the_card_grade(self):
        for locale, pack in (("en", EN), ("ko", KO)):
            sheet = _sheet("near_threshold_inaccuracy", locale)
            answer = pack.render_answer(sheet)
            with self.subTest(locale=locale):
                self.assertNotIn("‘", answer)
                self.assertNotIn("between", answer)
                self.assertNotIn("사이", answer)
                self.assertIn("is an inaccuracy" if locale == "en" else "부정확이에요", answer)

    def test_no_conclusion_names_a_nearby_grade(self):
        self.assertFalse({k for k in S.SENTENCES if k.startswith("conclusion.") and "near" in k})


class PrincipleTest(unittest.TestCase):
    def test_only_an_inaccuracy_or_worse_gets_a_principle(self):
        for name, sheet in _all_sheets().items():
            label = (S.get(sheet, "engine", "judgement", default={}) or {}).get("label")
            if label not in S.BAD_LABELS or S.played_in_best_set(sheet):
                with self.subTest(case=name):
                    self.assertIsNone(S.principle_plan(sheet))

    def _mate_allowed(self) -> dict:
        """A blunder that allows mate while a piece of the mover's hangs, with no named refutation motif."""
        sheet = _sheet("hanging_moved_into_attack")
        sheet["tactics"]["refutation"] = {"motif": "none", "why": "not_the_difference"}
        sheet["engine"]["judgement"]["mate_after"] = -2
        mover = sheet["context"]["my_color"]
        sheet["tactics"]["hanging"] = [{"color": mover, "piece_en": "pawn", "label": "h2", "square": "h2",
                                        "attackers": ["g3"]}]
        return sheet

    def test_a_move_that_allows_mate_leads_with_the_mate(self):
        sheet = self._mate_allowed()
        self.assertTrue(S.allows_mate(sheet))
        self.assertIsNone(S.principle_plan(sheet))
        evidence = S.evidence_plans(sheet)
        self.assertEqual(evidence[0]["key"], "evidence.threat_after")
        self.assertNotIn("evidence.hanging", [e["key"] for e in evidence])

    def test_a_motif_without_a_principle_falls_through_to_none(self):
        sheet = _sheet("hanging_moved_into_attack")
        sheet["tactics"]["refutation"]["motif"] = "promotion"
        sheet["tactics"]["refutation"].pop("reason_key", None)
        sheet["tactics"]["refutation"].pop("sub", None)
        sheet["tactics"]["hanging"] = [{"color": sheet["context"]["my_color"], "piece_en": "pawn", "label": "h2",
                                        "square": "h2", "attackers": ["g3"]}]
        self.assertIsNone(S.principle_plan(sheet))

    def test_the_stuck_piece_principle_needs_the_better_move_to_free_it(self):
        sheet = _sheet("quiet_loss_frees_the_stuck_piece")
        self.assertEqual(S.principle_plan(sheet), {"key": "principle.quiet_worst_piece", "params": {}})
        moved = copy.deepcopy(sheet)
        moved["engine"]["recommended"]["uci"] = "e1d2"
        self.assertIsNone(S.principle_plan(moved))

    def test_korean_single_move_principle_does_not_repeat_the_evidence(self):
        text = KO.render_sentence({"key": "principle.single_move", "params": {}})
        self.assertNotIn(KO.render_sentence({"key": "evidence.width", "params": {"count": 1}}), text)


class StuckPieceTest(unittest.TestCase):
    def _with_worst(self, piece: str, square: str, kind: str, mobility: int, phase: str) -> dict:
        sheet = _sheet("quiet_loss_frees_the_stuck_piece")
        mover = sheet["context"]["my_color"]
        sheet["context"]["phase"] = phase
        sheet["features"]["now"]["worst_piece"][mover] = {"piece": piece, "square": square, "type": kind,
                                                          "mobility": mobility, "blocked_by_own": []}
        return sheet

    def test_only_a_really_stuck_piece_is_named(self):
        self.assertIsNotNone(S.stuck_piece(self._with_worst("Nh1", "h1", "knight", 1, "endgame")))
        self.assertIsNone(S.stuck_piece(self._with_worst("Qd4", "d4", "queen", 24, "middlegame")))
        self.assertIsNone(S.stuck_piece(self._with_worst("Ne4", "e4", "knight", S.STUCK_MAX_SQUARES + 1, "endgame")))
        # Not developed yet is not stuck; a minor piece still at home after the opening is.
        self.assertIsNone(S.stuck_piece(self._with_worst("Bc1", "c1", "bishop", 0, "opening")))
        self.assertIsNotNone(S.stuck_piece(self._with_worst("Bc1", "c1", "bishop", 0, "middlegame")))
        self.assertIsNone(S.stuck_piece(self._with_worst("Ra1", "a1", "rook", 0, "middlegame")))

    def test_a_mobile_piece_is_left_out_of_the_card_and_the_summary(self):
        sheet = self._with_worst("Qd4", "d4", "queen", 24, "middlegame")
        keys = _keys([S.fact_line_plans(sheet), S.answer_plan(sheet)])
        self.assertFalse(keys & {"feature.worst_piece", "evidence.worst_piece", "principle.quiet_worst_piece"})


class FillerTest(unittest.TestCase):
    """Default facts, counts that only echo the engine's line cap, and generic "next" lines are not said."""

    def test_default_lines_are_not_said(self):
        for name, sheet in _all_sheets().items():
            for plan in S.fact_line_plans(sheet):
                with self.subTest(case=name, key=plan["key"]):
                    if plan["key"] == "feature.king":
                        self.assertGreater(plan["params"]["attackers"], 0)
                    if plan["key"] == "feature.material":
                        self.assertNotEqual(plan["params"]["diff"], 0)
                    self.assertNotEqual(plan["key"], "plan.trades")
                    if plan["key"] == "plan.maneuver":
                        self.assertEqual(len(set(plan["params"]["route"])), len(plan["params"]["route"]))

    def test_a_count_of_decent_moves_is_said_only_for_the_only_move(self):
        for name, sheet in _all_sheets().items():
            for s in S.walk_sentences([S.fact_line_plans(sheet), S.answer_plan(sheet)]):
                if s["key"] in ("width", "evidence.width"):
                    with self.subTest(case=name):
                        self.assertIn(s["params"]["count"], (1, None))
        for name in CC.fixture_names("en"):
            out = CC.load_fixture(name, "en")["out"]
            said = " ".join(line["text"] for line in out["fact_lines"]) + out["answer"]
            with self.subTest(case=name):
                self.assertNotRegex(said, r"There are \d+ decent moves")
                self.assertNotIn("The difference is positional", said)

    def test_a_shuffle_is_not_a_plan(self):
        sheet = _sheet("quiet_loss_frees_the_stuck_piece")
        sheet["engine_plan"] = {"maneuvers": [{"piece": "R", "route": ["h2", "h1", "h2"]},
                                              {"piece": "N", "route": ["h1", "g3", "f5"]}], "trades": ["cxd4"]}
        plans = [p for p in S.fact_line_plans(sheet) if p["kind"] == "plan"]
        self.assertEqual([p["params"]["route"] for p in plans], [["h1", "g3", "f5"]])

    def test_only_an_allowed_draw_has_a_next_line(self):
        for name, sheet in _all_sheets().items():
            nxt = S.answer_plan(sheet)["next"]
            with self.subTest(case=name):
                if S.allowed_draw(sheet) and not S.game_over(sheet):
                    self.assertIsNotNone(nxt)
                else:
                    self.assertIsNone(nxt)


class SayItOnceTest(unittest.TestCase):
    def test_a_threat_the_why_names_is_not_repeated_in_the_lines(self):
        for name in ("hanging_ignored_threat", "refuted_fork", "motif_with_old_threat", "old_sheet_without_tactics"):
            sheet = _sheet(name)
            reply = S.why_reply_san(sheet)
            with self.subTest(case=name):
                self.assertTrue(reply)
                for plan in S.fact_line_plans(sheet):
                    if plan["kind"] in ("threat", "threat_allowed", "threat_after"):
                        self.assertNotIn(reply, [m["san"] for m in plan["moves"]][:1], plan)

    def test_a_threat_the_why_does_not_name_is_still_said(self):
        kinds = [p["kind"] for p in S.fact_line_plans(_sheet("losing_threat_still_there"))]
        self.assertIn("threat", kinds)
        self.assertIn("threat_allowed", kinds)

    def test_no_summary_repeats_a_sentence(self):
        for locale, pack in (("en", EN), ("ko", KO)):
            for name in CC.fixture_names(locale):
                answer = pack.render_answer(CC.load_fixture(name, locale)["sheet"])
                sentences = [s for s in re.split(r"(?<=[.!?])\s+", answer) if s]
                with self.subTest(locale=locale, case=name):
                    self.assertEqual(len(sentences), len(set(sentences)), answer)

    def test_a_piece_the_refutation_takes_is_not_told_again_as_hanging(self):
        sheet = _sheet("hanging_ignored_threat", "en")
        self.assertIn("e4", sheet["tactics"]["refutation"]["target_squares"])
        self.assertNotIn("evidence.hanging", [e["key"] for e in S.evidence_plans(sheet)])
        self.assertEqual(EN.render_answer(sheet).count("knight on e4"), 1)

    def test_a_missed_tactic_names_the_better_move_once(self):
        answer = EN.render_answer(_sheet("missed_back_rank_mate", "en"))
        best = S.recommended(_sheet("missed_back_rank_mate", "en"))["san"]
        self.assertEqual(answer.count(best), 1, answer)

    def test_the_summary_says_what_a_threat_takes(self):
        answer = EN.render_answer(_sheet("best_played_prevents_threat", "en"))
        self.assertIn("which takes your knight on e4", answer)
        self.assertNotIn("takes a piece", answer)


class QuestionFocusTest(unittest.TestCase):
    def test_the_question_picks_the_evidence_first(self):
        sheet = _sheet("hanging_moved_into_attack", "en")
        default = S.evidence_plans(sheet)
        self.assertEqual(S.evidence_plans(sheet, None), default)
        self.assertEqual(S.evidence_plans(sheet, "why"), default)
        best_first = S.evidence_plans(sheet, "best")
        self.assertNotEqual(best_first, default)
        self.assertTrue(best_first[0]["key"].startswith(("missed.", "evidence.best")))
        threat_first = S.evidence_plans(sheet, "threat")
        self.assertTrue(threat_first[0]["key"].startswith(("refutation.", "evidence.threat")))
        self.assertEqual(sorted(map(repr, best_first)), sorted(map(repr, default)))

    def test_the_chips_reach_the_focus(self):
        sheet = _sheet("hanging_moved_into_attack", "en")
        why = EN.render_template_event(sheet, "Why was it bad?")["text"]
        best = EN.render_template_event(sheet, "What should I have played?")["text"]
        threat = EN.render_template_event(sheet, "What is my opponent's idea?")["text"]
        self.assertEqual(why, EN.render_answer(sheet))
        self.assertNotEqual(best, threat)
        ko = _sheet("hanging_moved_into_attack")
        self.assertNotEqual(KO.render_template_event(ko, "뭘 뒀어야 했어요?")["text"],
                            KO.render_template_event(ko, "상대 노림수는?")["text"])


class KoreanWordingTest(unittest.TestCase):
    def test_a_prevented_threat_has_no_stray_demonstrative(self):
        text = KO.render_sentence({"key": "threat_prevented.played", "params": {"mover": "me", "played": "Nc3", "threat": "g6"}})
        self.assertEqual(text, "내 수 Nc3 뒤에는 상대의 노림수 g6이 더 이상 통하지 않아요.")
        self.assertNotIn("그 ", KO.render_sentence({"key": "threat_prevented.best", "params": {"prevents": "g6"}}))

    def test_an_opening_name_is_not_wrapped_after_the_sentence(self):
        text = KO.render_sentence({"key": "conclusion.book", "params": {"san": "c5", "mover": "me",
                                                            "opening": "Sicilian Defense"}})
        self.assertEqual(text, "c5는 Sicilian Defense에 나오는 알려진 오프닝 수예요.")
        self.assertEqual(KO.render_sentence({"key": "why.book", "params": {"san": "c5", "mover": "me", "opening": ""}}),
                         "c5는 알려진 오프닝 수예요.")

    def test_the_least_active_piece_has_one_name(self):
        from chess_tutor.locales.ko import core, render
        source = pathlib.Path(render.__file__).read_text(encoding="utf-8") + pathlib.Path(core.__file__).read_text(
            encoding="utf-8")
        self.assertNotIn("가장 나쁜 기물", source)
        self.assertIn("가장 답답한", source)


class BookRunTest(unittest.TestCase):
    """A move back in the book by another move order is graded as theory but not called theory on the card."""

    @staticmethod
    def _board(sans: str) -> chess.Board:
        board = chess.Board()
        for san in sans.split():
            board.push_san(san)
        return board

    def test_the_run_stops_at_the_first_move_out_of_book(self):
        line = "e4 c5 Nf3 Nc6 d4 cxd4 Nxd4 e6 Nc3 d6"
        self.assertTrue(FS.in_book_run(self._board(line)))
        back = self._board(line + " Be3 Nf6 f4")            # 6.Be3, 6...Nf6, 7.f4 are not in the data
        after = back.copy()
        after.push_san("Be7")
        self.assertIsNotNone(FS.book_move(back, after, standard_start=True))
        self.assertFalse(FS.in_book_run(back))

    def test_the_card_does_not_call_a_move_out_of_the_run_theory(self):
        sheet = _sheet("book_not_best", "en")
        self.assertIn("known opening move", EN.render_answer(sheet))
        sheet["engine"]["judgement"]["book_run"] = False
        keys = _keys([S.fact_line_plans(sheet), S.answer_plan(sheet)])
        self.assertFalse({k for k in keys if "book" in k}, keys)
        self.assertNotIn("opening", EN.render_answer(sheet))


if __name__ == "__main__":
    unittest.main()

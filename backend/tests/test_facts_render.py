"""Korean render regression tests: None, missing sections, thresholds, negative drops, unknown castling."""
from __future__ import annotations

import unittest

from chess_tutor.locales.ko import render as R
from tests.fact_helpers import texts as _texts


def _sheet(**threats) -> dict:
    return {
        "schema": "factsheet/v1.2",
        "context": {"my_color": "white", "mover_is_viewer": True},
        "engine": {
            "multipv": [{"rank": 1, "san": "e4", "uci": "e2e4", "score": 0.3,
                         "pv_san": ["e4", "e5"], "pv_uci": ["e2e4", "e7e5"]}],
            "played": {"san": "e4", "uci": "e2e4"},
            "judgement": None,
        },
        "threats": {"before_my_move": None, "after_best": None, "after_played": None,
                    "what_best_prevents": None, "still_there_after_played": False, **threats},
        "features": {"now": {"king_safety": {"white": {"king_square": "g1", "castled": None,
                                                      "attackers_in_zone": 1,
                                                      "attacker_squares": ["h3"]}}},
                     "delta": []},
    }


def _threat(san: str, uci: str, gain: float, kind: str = "other") -> dict:
    return {"moves_san": [san], "moves_uci": [uci], "gain": gain, "kind": kind, "targets": []}


class RenderNoneTest(unittest.TestCase):
    def test_empty_and_none_sections_do_not_crash(self):
        for sheet in ({}, {"threats": None, "engine": None}, _sheet()):
            R.render_fact_lines(sheet)
            text = R.render_answer(sheet)
            self.assertTrue(text)

    def test_unknown_castling_is_not_said(self):
        king = [t for t in _texts(_sheet()) if t.startswith("내 킹은")]
        self.assertEqual(len(king), 1)
        self.assertNotIn("캐슬링", king[0])
        self.assertNotIn("이동", king[0])


class RenderThreatTest(unittest.TestCase):
    def test_tiny_threat_and_prevents_from_old_sheet_are_dropped(self):
        sheet = _sheet(before_my_move=_threat("Nf5", "g3f5", 0.1), what_best_prevents="Nf5")
        joined = " ".join(_texts(sheet)) + R.render_answer(sheet)
        self.assertNotIn("Nf5", joined)

    def test_real_threat_and_prevents_wording(self):
        sheet = _sheet(before_my_move=_threat("Nf5", "g3f5", 1.0), what_best_prevents="Nf5")
        # Only when played != best is `what_best_prevents` (from the best line) used; if equal, the after-move facts are used.
        sheet["engine"]["played"] = {"san": "d4", "uci": "d2d4"}
        texts = _texts(sheet)
        self.assertTrue(any("Nf5" in t and "1.0점을 잃어요" in t for t in texts))   # pawn-unit score
        self.assertFalse(any("%" in t for t in texts))
        self.assertIn("최선수를 두면 노림수 Nf5는 더 이상 통하지 않아요.", texts)
        self.assertFalse(any("막는다" in t for t in texts))


class RenderNegativeDropTest(unittest.TestCase):
    def test_negative_drop_is_not_called_a_drop(self):
        sheet = _sheet()
        sheet["engine"]["judgement"] = {"label": "ok", "label_text": "괜찮은 수", "badge": "",
                                        "drop": -0.5, "near_threshold": False,
                                        "label_band": ["ok", "ok"], "ok_moves": [],
                                        "honesty_text": ""}
        line = [t for t in _texts(sheet) if t.startswith("내가 둔 수")][0]
        self.assertIn("하락 없음", line)
        self.assertNotIn("0.5", line)
        self.assertNotIn("0.5 하락", R.render_answer(sheet))


class RenderDecidedTest(unittest.TestCase):
    """Decided positions: a winning side's move that keeps +5 or more is not a mistake; the losing side's move is
    unjudged."""

    def _judged(self, label: str, decided: str, before: float, after: float, viewer: bool = True) -> dict:
        sheet = _sheet()
        sheet["context"]["mover_is_viewer"] = viewer
        sheet["engine"]["judgement"] = {"label": label, "label_text": R.LABEL_KO[label], "badge": "",
                                        "drop": round(before - after, 2), "near_threshold": False,
                                        "label_band": [label, label], "ok_moves": [], "honesty_text": "x",
                                        "score_before": before, "score_after": after,
                                        "mate_before": None, "mate_after": None, "decided": decided}
        return sheet

    def test_winning_side_keeps_no_label_and_says_why(self):
        sheet = self._judged("ok", "winning", 7.2, 5.4)
        texts = _texts(sheet)
        self.assertEqual(texts[0], "내가 이미 크게 앞선 포지션이에요(내 평가 +7.2). "
                                   "이 수 뒤에도 내 평가가 +5.0 이상이라 실수로 치지 않아요.")
        self.assertIn("내가 둔 수는 e4예요. 이미 크게 앞선 포지션이라 실수로 치지 않아요.", texts)
        # The chat answer states who is ahead and nothing about how decided positions are judged.
        answer = R.render_answer(sheet)
        self.assertTrue(answer.startswith("지금 +7.2로 크게 앞서 있어요."), answer)
        self.assertNotIn("실수로 치지", answer)
        self.assertNotIn("5.0", answer)
        self.assertFalse(any("%" in t for t in texts))

    def test_winning_side_seen_by_the_opponent(self):
        sheet = self._judged("ok", "winning", 7.2, 5.4, viewer=False)
        self.assertEqual(_texts(sheet)[0], "상대가 이미 크게 앞선 포지션이에요(내 평가 \u22127.2). "
                                           "이 수 뒤에도 내 평가가 \u22125.0 이하라 상대의 실수로 치지 않아요.")
        self.assertNotIn("+", _texts(sheet)[0])          # one viewer POV: no + numbers mixed in

    def test_drops_are_written_as_changes(self):
        """A drop is written as "a 1.5 drop", never under the same name as an evaluation like "eval 1.5"."""
        import re
        sheet = self._judged("mistake", None, 0.5, -1.0)
        # A rank-1 played move (e4) is in the best-move set and has no number, so use a non-top move.
        sheet["engine"]["played"] = {"san": "d4", "uci": "d2d4"}
        joined = " ".join(_texts(sheet) + [R.render_answer(sheet)])
        self.assertIn("1.5점 하락", joined)
        self.assertIsNone(re.search(r"평가 [\u2212+\-]?\d", joined), joined)

    def test_unknown_colour_says_white_not_me(self):
        """When my colour is unknown (viewer = white): "eval for white" instead of "my eval", "white/black" instead of
        "I/the opponent"."""
        held = self._judged("unjudged", "losing", -6.3, -8.0)
        held["context"]["viewer_known"] = False
        self.assertEqual(_texts(held)[0], "이미 승부가 기운 포지션이에요(백 기준 평가 −6.3). "
                                          "그래서 이 수를 좋다 나쁘다로 가르지 않아요.")
        own = self._judged("ok", "winning", 7.2, 5.4)
        own["context"]["viewer_known"] = False
        self.assertEqual(_texts(own)[0], "백이 이미 크게 앞선 포지션이에요(백 기준 평가 +7.2). "
                                         "이 수 뒤에도 백 기준 평가가 +5.0 이상이라 실수로 치지 않아요.")
        other = self._judged("ok", "winning", 7.2, 5.4, viewer=False)
        other["context"]["viewer_known"] = False
        text = _texts(other)[0]
        self.assertEqual(text, "흑이 이미 크게 앞선 포지션이에요(백 기준 평가 −7.2). "
                               "이 수 뒤에도 백 기준 평가가 −5.0 이하라 흑의 실수로 치지 않아요.")
        for sheet in (held, own, other):
            self.assertNotIn("내 평가", " ".join(_texts(sheet)) + R.render_answer(sheet))

    def test_losing_side_is_held(self):
        sheet = self._judged("unjudged", "losing", -6.3, -8.0)
        texts = _texts(sheet)
        self.assertEqual(texts[0], "이미 승부가 기운 포지션이에요(내 평가 \u22126.3). "
                                   "그래서 이 수를 좋다 나쁘다로 가르지 않아요.")
        viewer = self._judged("unjudged", "losing", -6.3, -8.0, viewer=False)
        self.assertIn("(내 평가 +6.3)", _texts(viewer)[0])
        self.assertIn("이미 이긴 포지션이다(평가 +6.3)", R.honesty_for_viewer(viewer))


class RenderViewerIsNotMoverTest(unittest.TestCase):
    """Viewing the opponent's move (`mover_is_viewer=False`), flipping the person must not produce broken phrases like
    "me piece" or "me move"."""

    def test_opponent_side_reads_as_mine(self):
        sheet = _sheet(before_my_move=_threat("Nf5", "g3f5", 1.0), still_there_after_played=True)
        sheet["context"]["mover_is_viewer"] = False
        sheet["threats"]["after_played"] = _threat("Nf5", "g3f5", 1.0)
        sheet["tactics"] = {"hanging": [{"color": "black", "piece": "룩", "piece_en": "rook", "square": "e4",
                                         "attackers": ["d2"]}]}
        texts = _texts(sheet)
        self.assertTrue(any(t.startswith("내 e4 룩") for t in texts))
        answer = R.render_answer(sheet)
        self.assertIn("상대가 수를 둔 뒤에도 Nf5가 그대로 남아요.", answer)
        self.assertNotIn("나 수", answer)
        self.assertNotIn("상대 수를 둔 뒤", answer)      # it is "after the opponent moved" (reviewer finding)
        self.assertFalse(any("나 룩" in t or "나 기물" in t for t in texts))

    def test_principle_is_not_advice_to_the_opponent(self):
        """Principles are said without a person: on the opponent's move it must not become "before choosing the
        opponent's move, first my move's threat"."""
        sheet = _sheet(before_my_move=_threat("Nf5", "g3f5", 1.0), still_there_after_played=True)
        sheet["context"]["mover_is_viewer"] = False
        sheet["threats"]["after_played"] = _threat("Nf5", "g3f5", 1.0)
        sheet["engine"]["judgement"] = {"label": "mistake", "drop": 1.0, "near_threshold": False}
        sheet["engine"]["played"] = {"san": "d4", "uci": "d2d4"}
        answer = R.render_answer(sheet)
        self.assertIn("원칙: 수를 고르기 전에 상대가 노리는 수부터 세어 봐요.", answer)
        self.assertNotIn("내 수의 위협", answer)


class ParticleTest(unittest.TestCase):
    """Particles are chosen by `_j()`, not hardcoded (hardcoded ones paired wrongly, e.g. with "Rf8" or "g8")."""

    def test_san_endings(self):
        cases = [
            ("Bxf3", "은", "Bxf3은"),      # ends in a digit: read "sam"
            ("Nc6", "은", "Nc6은"),        # "yuk"
            ("Qe5", "은", "Qe5는"),        # "o"
            ("Rf8", "이", "Rf8이"),        # "pal"
            ("Bc1", "이", "Bc1이"),        # "il"
            ("Kg2", "이", "Kg2가"),        # "i"
            ("Rxd8+", "이", "Rxd8+이"),    # the check sign is not read
            ("Qh4#", "을", "Qh4#를"),      # nor the mate sign
            ("O-O", "이", "O-O가"),        # castling: "o"
            ("O-O-O+", "을", "O-O-O+를"),
            ("e8=Q", "을", "e8=Q를"),      # promotion: "kyu"
            ("e8=R", "을", "e8=R을"),      # "al"
            ("e8=N+", "이", "e8=N+이"),    # "en"
            ("부정확", "과", "부정확과"),  # Hangul final consonant
            ("실수", "과", "실수와"),
            ("나이트(g8)", "이", "나이트(g8)가"),   # a particle after parentheses follows the word before them
            ("비숍(d3)", "이", "비숍(d3)이"),
            ("‘부정확’", "과", "‘부정확’과"),
        ]
        jong = {"은": "는", "이": "가", "을": "를", "과": "와"}
        for word, with_jong, expected in cases:
            with self.subTest(word=word):
                self.assertEqual(R._j(word, with_jong, jong[with_jong]), expected)

    def test_none_word_gives_bare_particle(self):
        self.assertEqual(R._j(None, "은", "는"), "는")       # not "None" plus a particle
        self.assertEqual(R.josa(None, "이", "가"), "가")

    def test_ro_after_rieul(self):
        self.assertEqual(R._j("Rf1", "으로", "로"), "Rf1로")      # "il": a final rieul takes the short form
        self.assertEqual(R._j("Rf3", "으로", "로"), "Rf3으로")
        self.assertEqual(R._j("Nc5", "으로", "로"), "Nc5로")

    def test_rendered_lines_have_no_hardcoded_particles(self):
        sheet = _sheet(before_my_move=_threat("Nf5", "g3f5", 1.0), still_there_after_played=True)
        sheet["engine"]["played"] = {"san": "d4", "uci": "d2d4"}
        sheet["engine"]["judgement"] = {"label": "inaccuracy", "label_text": "부정확", "badge": "?!",
                                        "drop": 1.1, "near_threshold": True,
                                        "label_band": ["inaccuracy", "mistake"], "ok_moves": [],
                                        "honesty_text": "LLM 지시문 — 단정하지 말 것."}
        sheet["tactics"] = {"hanging": [{"color": "white", "piece": "나이트", "piece_en": "knight", "square": "g8",
                                         "attackers": ["f6"]},
                                        {"color": "white", "piece": "룩", "piece_en": "rook", "square": "f8",
                                         "attackers": ["e7"]}]}
        texts = _texts(sheet) + [R.render_answer(sheet)]
        joined = " ".join(texts)
        for wrong in ("Rf8다", "부정확와", "g8가", "g8)가", "Bc1다", "할 것", "SEE", "휴리스틱", "플라이"):
            self.assertNotIn(wrong, joined)
        self.assertIn("내 g8 나이트는 지켜 주는 기물 없이 공격받고 있어요(공격하는 기물: f6).", texts)
        self.assertIn("내 f8 룩은 지켜 주는 기물 없이 공격받고 있어요(공격하는 기물: e7).", texts)
        self.assertTrue(texts[0].startswith("1.1점 하락은 ‘부정확’과 ‘실수’의 경계예요."), texts[0])


class PoliteRegisterTest(unittest.TestCase):
    """On-screen sentences use the polite register: no plain-register endings remain."""

    def test_no_plain_style_endings(self):
        import re
        sheet = _sheet(before_my_move=_threat("Nf5", "g3f5", 1.0), what_best_prevents="Nf5")
        sheet["engine"]["played"] = {"san": "d4", "uci": "d2d4"}
        sheet["engine"]["judgement"] = {"label": "mistake", "label_text": "실수", "badge": "?",
                                        "drop": 1.5, "near_threshold": False,
                                        "label_band": ["mistake", "mistake"], "ok_moves": [],
                                        "honesty_text": ""}
        sheet["depth_width"] = {"width_ok_moves": 2, "revealed_depth_plies": 5}
        texts = _texts(sheet) + [R.render_answer(sheet)]
        for text in texts:
            with self.subTest(text=text):
                self.assertIsNone(re.search(r"(?:한다|된다|이다|있다|없다|않는다|드러난다|센다|낸다|잃는다|남는다)[.)]", text))
        self.assertIn("손해는 약 3수 뒤에 물량 차이로 드러나요.", " ".join(texts))   # 5 plies → 3 moves


if __name__ == "__main__":
    unittest.main()

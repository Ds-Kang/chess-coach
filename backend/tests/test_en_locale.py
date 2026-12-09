"""The English pack: `CHESS_TUTOR_LOCALE=en` selects a complete pack, also the default; every card-corpus case and
message-golden path rebuilt under `en` is free of Hangul (the tests' own input excepted); grammar helpers, `LLMError`
keys, counterfactual question words, style-page motif names and verification without `partial`.
"""
from __future__ import annotations

import copy
import json
import os
import re
import types
import unittest
from unittest import mock

import chess

import chess_tutor.locales as L
from chess_tutor.llm import coach_prompt as P
from chess_tutor.llm import verify as V
from chess_tutor.llm.base import LLMError, Message
from chess_tutor.locales.en import grammar as G
from tests import card_corpus as CC
from tests.source_scan import HANGUL

TEST_INPUTS = {"제공자 없음", "템플릿 답"}
"""Korean the message-golden corpus itself feeds in (a provider's raw text, a patched template). Input, not output."""


def hangul_strings(value, path: str = "") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for k, v in value.items():
            out += hangul_strings(k, f"{path}/<key>")
            out += hangul_strings(v, f"{path}/{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            out += hangul_strings(v, f"{path}/{i}")
    elif isinstance(value, str) and HANGUL.search(value) and value not in TEST_INPUTS:
        out.append((path, value))
    return out


class _EnEnv(unittest.TestCase):
    def setUp(self) -> None:
        L._reset_for_tests()
        self.addCleanup(L._reset_for_tests)
        self.enterContext(mock.patch.dict(os.environ))
        os.environ[L.ENV_VAR] = "en"


class RegistryTest(_EnEnv):
    def test_the_env_selects_english_and_the_default_is_english(self):
        self.assertEqual(L.active_locale(), "en")
        self.assertEqual(L.get_pack(None).TAG, "en")
        for tag in ("en", "EN", "en-US", "en_GB"):
            self.assertEqual(L.get_pack(tag).TAG, "en")
        os.environ.pop(L.ENV_VAR)
        self.assertEqual(L.DEFAULT_LOCALE, "en")
        self.assertEqual(L.active_locale(), "en")

    def test_the_pack_is_complete_without_fallbacks(self):
        pack = L.get_pack("en")
        self.assertEqual((pack.TAG, pack.BCP47, pack.NAME), ("en", "en-US", "English"))
        self.assertEqual((L.card_gaps(pack), L.lexicon_gaps(pack)), ([], []))
        self.assertIs(L.coach_text("en"), pack.coach)
        self.assertIs(L.lexicon("en"), pack.lexicon)
        self.assertTrue(L.has_lexicon("en"))
        with self.assertNoLogs(L.__name__, "WARNING"):
            L.message("error.bad_fen", "en")
            L.coach_text("en").system_prompt()
            L.lexicon("en").SQUARE_PIECE_RE

    def test_the_lexicon_compiles_once_and_mirrors_every_name(self):
        lex = L.lexicon("en")
        for name in L.LEXICON:
            with self.subTest(name=name):
                self.assertTrue(hasattr(lex, name), name)
                if name.endswith("_RE"):
                    self.assertIsInstance(getattr(lex, name), re.Pattern)
        for _label, pattern, _keys in (*lex.TACTIC_TERMS, *lex.POSITIONAL_TERMS):
            self.assertIsInstance(pattern, re.Pattern)


class NoKoreanUnderEnglishTest(_EnEnv):
    def test_corpus_sheets_cards_templates_and_prompts_have_no_hangul(self):
        en = L.get_pack("en")
        history = [Message("user", "Was this move okay?"), Message("assistant", "Mostly, yes.")]
        for item in CC.CASES:
            with self.subTest(case=item.name):
                full = json.loads(json.dumps(item.build(), ensure_ascii=False))
                self.assertEqual(hangul_strings(full), [])
                out = CC.outputs(full, en)
                self.assertEqual(hangul_strings(out), [])
                self.assertEqual(out["template"]["source"], "render_en")
                prompt = [P.system_prompt(), *[m.content for m in P.build_messages(history, full, "Why?")]]
                self.assertEqual(hangul_strings(prompt), [])

    def test_every_message_golden_path_has_no_hangul(self):
        from tests import message_golden as MG
        data = MG.build()
        self.assertEqual(hangul_strings(data), [])
        phases = [event[2] for run in data["imports"].values() if isinstance(run, dict)
                  for event in run.get("events", []) if len(event) > 2 and event[2]]
        self.assertGreater(len(phases), 10)
        self.assertIn("Downloading games: 1,234", json.dumps(data["formats"], ensure_ascii=False))

    def test_old_korean_sheets_still_render_english_cards(self):
        """A sheet built under `ko` (cached before a switch) still gets English cards: cards come from plans."""
        en = L.get_pack("en")
        for name in CC.fixture_names():
            sheet = CC.load_fixture(name)["sheet"]
            with self.subTest(case=name):
                self.assertEqual(hangul_strings([en.render_fact_lines(copy.deepcopy(sheet)),
                                                 en.render_answer(copy.deepcopy(sheet))]), [])


class GrammarTest(unittest.TestCase):
    def test_articles(self):
        cases = {"pawn": "a", "inaccuracy": "an", "‘inaccuracy’": "an", "'mistake'": "a", "8.5-point drop": "an",
                 "1.5-point drop": "a", "11-point lead": "an", "18": "an", "180": "a", "one-move win": "a",
                 "e4": "an", "unique": "a"}
        for word, want in cases.items():
            with self.subTest(word=word):
                self.assertEqual(G.article(word), want)

    def test_threat_loss_takes_the_article_of_the_number(self):
        from chess_tutor.locales.en import render as R
        p = {"mover": R.ME, "threat": "Nxe5", "what": None, "kind": None, "gain": 8.0}
        self.assertIn("an 8.0-point loss", R._evidence_threat(p))
        self.assertIn("a 2.0-point loss", R._evidence_threat({**p, "gain": 2.0}))

    def test_plurals_lists_and_capitals(self):
        self.assertEqual(G.count(1, "pawn"), "1 pawn")
        self.assertEqual(G.count(0, "pawn"), "0 pawns")
        self.assertEqual(G.count(2, "square"), "2 squares")
        self.assertEqual(G.join(["e4"]), "e4")
        self.assertEqual(G.join(["e4", "d4"]), "e4 and d4")
        self.assertEqual(G.join(["e4", "d4", "c4"]), "e4, d4 and c4")
        self.assertEqual(G.cap("your knight"), "Your knight")
        self.assertEqual(G.cap("exd5 is good"), "exd5 is good")       # SAN keeps its case
        self.assertEqual(G.cap("e4 square"), "e4 square")

    def test_drop_and_material_texts(self):
        core = L.get_pack("en").core
        self.assertEqual(core.format_drop(1.53), "1.5-point drop")
        self.assertEqual(core.format_drop(0.0), "no drop")
        self.assertEqual(core.format_drop(-0.4), "no drop")
        self.assertEqual(core.material(0), "material is equal")
        self.assertEqual(core.material(1), "you are 1 point ahead in material")
        self.assertEqual(core.material(-3), "you are 3 points behind in material")


class PersonTest(unittest.TestCase):
    """The opponent is named once per text, then "they"/"their"; grades shown as names are capitalised."""

    def test_the_opponent_is_named_once_then_they(self):
        from chess_tutor.locales.en import render as R
        bishop, knight = ({"side": R.OPPONENT, "piece": "bishop", "square": "e7"},
                          {"side": R.OPPONENT, "piece": "knight", "square": "d7"})
        what = {"key": "threat_what.capture", "params": {"taken": [bishop], "others": [knight]}}
        threat = {"key": "threat", "params": {"mover": R.OPPONENT, "threat": "Nxe7", "what": what, "kind": "capture",
                                              "targets": [], "gain": 9.6}}
        self.assertEqual(R.say(threat), "If your opponent skipped their move, you could play Nxe7, which takes their "
                                        "bishop on e7 and hits the knight on d7. They would lose 9.6 points.")
        mine = {**threat["params"], "mover": R.ME,
                "what": {**what, "params": {"taken": [{**bishop, "side": R.ME}], "others": [{**knight, "side": R.ME}]}}}
        self.assertEqual(R.say({"key": "threat", "params": mine}),
                         "If you skipped your move, your opponent could play Nxe7, which takes your bishop on e7 and "
                         "hits your knight on d7. You would lose 9.6 points.")
        # Each sentence of its own starts over.
        self.assertTrue(R.say(threat).startswith("If your opponent"))

    def test_every_card_text_names_the_opponent_before_they(self):
        word = re.compile(r"\b(your opponent|they|their|them)\b", re.IGNORECASE)
        plural_they = ("so they don't change the material", "on their home squares")
        for name in CC.fixture_names("en"):
            out = CC.load_fixture(name, "en")["out"]
            for text in [line["text"] for line in out["fact_lines"]] + [out["answer"]]:
                for phrase in plural_they:
                    text = text.replace(phrase, "")
                first = word.search(text)
                with self.subTest(case=name, text=text[:80]):
                    self.assertTrue(first is None or first.group(1).lower() == "your opponent")

    def test_the_answer_goes_on_from_its_head(self):
        out = CC.load_fixture("hanging_moved_into_attack_seen_by_opponent", "en")["out"]
        self.assertTrue(out["answer"].startswith("Your opponent's Bc4 is a blunder (3.5-point drop). Bc4 moves onto a "
                                                 "square that is already attacked. You take their bishop on c4"))
        self.assertNotIn("your opponent's", out["answer"])

    def test_grades_shown_as_names_are_capitalised(self):
        from chess_tutor.locales.en import render as R
        plain = R.say({"key": "judgement.plain", "params": {"san": "Rf7", "mover": R.OPPONENT, "label": "blunder",
                                                             "badge": "??", "drop": 9.6}})
        self.assertEqual(plain, "Your opponent's move Rf7 — Blunder ??, a 9.6-point drop.")
        near = R.say({"key": "honesty.near", "params": {"low": "mistake", "high": "blunder", "drop": 1.9}})
        self.assertTrue(near.startswith("A 1.9-point drop is on the border between ‘Mistake’ and ‘Blunder’."))
        # Inside a sentence the grade stays a common noun.
        bad = R.say({"key": "conclusion.bad", "params": {"san": "Rf7", "mover": R.ME, "label": "blunder", "drop": 9.6}})
        self.assertEqual(bad, "Rf7 is a blunder (9.6-point drop).")


class LlmErrorTest(unittest.TestCase):
    """`LLMError` carries a key (`llm.*`) and its outside text as parameters."""

    OLD_KOREAN = {
        # key, params -> the frozen text
        ("llm.needs_model", (("provider", "groq"),)): "groq는 LLM_MODEL을 지정해야 해요(제공자 문서의 모델 이름).",
        ("llm.needs_key", (("provider", "groq"), ("var", "GROQ_API_KEY"))): "groq는 GROQ_API_KEY가 필요해요.",
        ("llm.ollama.status", (("status", 404), ("detail", "{\"error\":\"x\"}"), ("model", "m"))):
            "Ollama 404: {\"error\":\"x\"} (모델을 받았나요? `ollama pull m`)",
        ("llm.compat.timeout", (("provider", "groq"), ("error", "ReadTimeout"))):
            "groq 응답이 너무 늦어 중단했어요(ReadTimeout).",
        ("llm.failed", (("error", "KeyError"),)): "LLM 호출에 실패했어요: KeyError",
    }

    def test_korean_bytes_are_unchanged(self):
        with mock.patch.dict(os.environ, {L.ENV_VAR: "ko"}):
            for (key, params), want in self.OLD_KOREAN.items():
                with self.subTest(key=key):
                    self.assertEqual(str(LLMError(key, **dict(params))), want)

    def test_english_and_the_key(self):
        error = LLMError("llm.ollama.connect", url="http://127.0.0.1:9")
        self.assertEqual((error.key, error.params), ("llm.ollama.connect", {"url": "http://127.0.0.1:9"}))
        self.assertEqual(L.message(error.key, "en", **error.params),
                         "Couldn't connect to the Ollama server (http://127.0.0.1:9). Is Ollama running?")
        with mock.patch.dict(os.environ, {L.ENV_VAR: "en"}):
            self.assertEqual(str(LLMError("llm.compat.timeout", provider="groq", error="ReadTimeout")),
                             L.message("llm.compat.timeout", "en", provider="groq", error="ReadTimeout"))

    def test_counts_of_one_are_singular(self):
        # Every English message with a count says "1 second", never "1 seconds" (also for 1.0 and the wait's round).
        from chess_tutor.locales.message_keys import MESSAGE_KEYS
        plural_after_one = re.compile(r"(?<![\d.])1(?:\.0)? (?:seconds|minutes|games|moves|points|pawns|squares|pieces)\b")
        for key, names in MESSAGE_KEYS.items():
            if "seconds" not in names and "count" not in names:
                continue
            for one in (1, 1.0, 0.6):
                params = {name: one if name in ("seconds", "count") else f"<{name}>" for name in names}
                with self.subTest(key=key, one=one):
                    self.assertIsNone(plural_after_one.search(L.message(key, "en", **params)))
        self.assertEqual(L.message("import.phase.wait", "en", seconds=1),
                         "Too many requests, so waiting 1 second before trying again")

    def test_a_raw_sentence_is_passed_through(self):
        error = LLMError("the dev simulator broke the stream")
        self.assertEqual((error.key, error.params), ("error.text", {"text": "the dev simulator broke the stream"}))
        self.assertEqual(str(error), "the dev simulator broke the stream")

    def test_the_chat_error_body_uses_the_key(self):
        from chess_tutor.api.errors import error_body
        error = LLMError("llm.anthropic.rate_limited")
        self.assertEqual(error_body("llm_failed", error.key, params=error.params, locale="en"),
                         {"code": "llm_failed",
                          "message": "Claude API rate limit reached. Please try again in a moment."})


class InputWordsTest(unittest.TestCase):
    def test_counterfactual_question_words(self):
        from chess_tutor.api import chat
        board = chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        node = types.SimpleNamespace(board_before=board, played_move=None)
        for question in ("What if e4?", "e4 instead?", "How about e4?", "If I play e4, what happens?"):
            with self.subTest(question=question):
                self.assertEqual(chat.counterfactual_from_question(node, question, "en")[0], chess.Move.from_uci("e2e4"))
        self.assertIsNone(chat.counterfactual_from_question(node, "Is the e4 square weak?", "en")[0])
        _move, note = chat.counterfactual_from_question(node, "What if Kf3?", "en")
        self.assertEqual(note, " Kf3 can't be played in this position, so that idea wasn't calculated.")

    def test_verification_is_full_not_partial(self):
        sheet = {"context": {"fen": "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"}, "engine": {"multipv": []}, "threats": {}}
        out = V.verify("Play e4. The knight on f3 is strong.", sheet, locale="en")
        self.assertNotIn("partial", out)
        self.assertEqual([(i["kind"], i["token"]) for i in out["issues"]],
                         [("unsupported_move", "e4"), ("piece_mismatch", "f3")])

    def test_the_korean_lexicon_ignores_the_english_only_cues(self):
        """The cues English needs in front of a word never match in the Korean lexicon, and the lower-casing of number
        words (`verify._count`) leaves the Korean ones alone, so Korean results are unchanged."""
        ko = L.lexicon("ko")
        self.assertIsNone(ko.NEGATED_BEFORE_RE.search("블런더는 아니다. 아니 "))
        self.assertIsNone(ko.MOVE_BEFORE_RE.search("두면 "))
        self.assertEqual({word.lower() for word in ko.COUNT_NUMBERS}, set(ko.COUNT_NUMBERS))


class StyleDeepNamesTest(unittest.TestCase):
    def test_motif_names_follow_the_locale(self):
        from chess_tutor.api.style_deep import _with_names

        def block():
            return {"suffered": {"motifs": [{"motif": "fork"}, {"motif": "no_such_motif"}]}, "missed": {"motifs": []}}

        with mock.patch.dict(os.environ, {L.ENV_VAR: "en"}):
            names = [m["name"] for m in _with_names(block())["suffered"]["motifs"]]
        self.assertEqual(names, ["fork", "no_such_motif"])
        with mock.patch.dict(os.environ, {L.ENV_VAR: "ko"}):
            names = [m["name"] for m in _with_names(block())["suffered"]["motifs"]]
        self.assertEqual(names, ["포크", "no_such_motif"])


if __name__ == "__main__":
    unittest.main()

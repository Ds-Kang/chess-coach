"""The locale registry and the Korean pack. No engine, DB or LLM.

Covers `chess_tutor.locales` (`available`, `active_locale`, `get_pack`, the fallback order requested → `en` → error with
one log line each, tag validation so no module is imported from an environment value), what English fills in for a
partial pack (messages per key, the card and the lexicon as units) and that packs never import the LLM layer.
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
import types
import unittest
from unittest import mock

import chess

import chess_tutor.locales as L
from chess_tutor.locales.ko import josa as J
from chess_tutor.locales.ko import render as KO_RENDER
from tests.source_scan import PACKAGE, imports_of



class _EnvMixin(unittest.TestCase):
    def setUp(self) -> None:
        L._reset_for_tests()
        self.addCleanup(L._reset_for_tests)
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop(L.ENV_VAR, None)


class RegistryTest(_EnvMixin):
    def test_korean_pack_is_available(self):
        self.assertIn("ko", L.available())

    def test_default_and_fallback_are_english(self):
        self.assertEqual(L.DEFAULT_LOCALE, "en")
        self.assertEqual(L.FALLBACK_LOCALE, "en")
        self.assertEqual(L.active_locale(), "en")
        os.environ[L.ENV_VAR] = ""
        self.assertEqual(L.active_locale(), "en")

    def test_env_value_is_normalized(self):
        for value in ("ko", "KO", " ko-KR ", "ko_KR"):
            with self.subTest(value=value):
                os.environ[L.ENV_VAR] = value
                self.assertEqual(L.active_locale(), "ko")
                self.assertIs(L.get_pack(), L.get_pack("ko"))

    def test_pack_shape(self):
        pack = L.get_pack("ko")
        for name in L.REQUIRED:
            self.assertTrue(hasattr(pack, name), name)
        self.assertEqual((pack.TAG, pack.BCP47), ("ko", "ko-KR"))
        self.assertIs(pack.render_fact_lines, KO_RENDER.render_fact_lines)
        self.assertIs(pack.render_answer, KO_RENDER.render_answer)
        self.assertIs(pack.render_template_event, KO_RENDER.render_template_event)
        os.environ[L.ENV_VAR] = "ko"
        self.assertIs(L.get_pack(L.active_locale()), pack)

    def test_unknown_pack_falls_back_with_one_log_line(self):
        os.environ[L.ENV_VAR] = "xx"
        with self.assertLogs(L.__name__, "WARNING") as logs:
            self.assertEqual(L.active_locale(), "en")
            self.assertIs(L.get_pack(L.active_locale()), L.get_pack("en"))
            self.assertIs(L.get_pack(), L.get_pack("en"))
            self.assertIs(L.get_pack("xx"), L.get_pack("en"))
        self.assertEqual(len(logs.records), 1, logs.output)
        self.assertIn("'xx'", logs.output[0])
        with self.assertNoLogs(L.__name__, "WARNING"):
            L.get_pack()

    def test_bad_tags_never_reach_import(self):
        for value in ("../evil", "ko.render", "a", "toolongtagname", "", None, 3):
            with self.subTest(value=value):
                self.assertIsNone(L.normalize(value))
        for value in ("os", "sys", "../evil"):
            with self.subTest(value=value), self.assertLogs(L.__name__, "WARNING"):
                self.assertIs(L.get_pack(value), L.get_pack("en"))
        self.assertNotIn("chess_tutor.locales.os", sys.modules)
        self.assertNotIn("chess_tutor.locales.sys", sys.modules)

    def test_missing_fallback_is_an_error_logged_once(self):
        with mock.patch.object(L, "FALLBACK_LOCALE", "zz"):
            with self.assertLogs(L.__name__, "ERROR") as logs:
                for _ in range(3):
                    with self.assertRaises(L.LocaleUnavailable):
                        L.get_pack("yy")
            self.assertEqual(len(logs.records), 1, logs.output)
            self.assertEqual(L.get_pack("ko").TAG, "ko")     # an existing pack is used as is

    def test_pack_without_its_identity_is_not_used(self):
        broken = types.ModuleType("chess_tutor.locales.qq")
        broken.TAG = "qq"
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": broken}):
            with self.assertLogs(L.__name__, "WARNING") as logs:
                self.assertIs(L.get_pack("qq"), L.get_pack("en"))
        self.assertTrue(any("BCP47" in line for line in logs.output), logs.output)

    def test_incomplete_pack_is_logged_once(self):
        """A pack missing `REQUIRED` logs one error and is not looked at again on later calls."""
        broken = types.ModuleType("chess_tutor.locales.qq")
        broken.TAG = "qq"
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": broken}):
            with self.assertLogs(L.__name__, "WARNING") as logs:
                for _ in range(3):
                    L.get_pack("qq")
        errors = [r for r in logs.records if "BCP47" in r.getMessage()]
        self.assertEqual(len(errors), 1, logs.output)
        self.assertEqual(len(logs.records), 2, logs.output)     # one pack error + one fallback warning

    def test_empty_tag_means_the_active_pack(self):
        """`get_pack("")` equals `get_pack()`: the active pack, with no fallback warning."""
        with self.assertNoLogs(L.__name__, "WARNING"):
            self.assertIs(L.get_pack(""), L.get_pack())
            self.assertIs(L.get_pack("  "), L.get_pack())
        os.environ[L.ENV_VAR] = "ko-KR"
        self.assertIs(L.get_pack(""), L.get_pack("ko"))

    def test_unknown_tags_are_cached(self):
        """A missing pack is imported only once, and the pack list for the log (`available()`) is scanned only when a
        warning is written."""
        real_import = L.importlib.import_module
        with mock.patch.object(L.importlib, "import_module", side_effect=real_import) as imp, \
                mock.patch.object(L, "available", wraps=L.available) as listing, \
                self.assertLogs(L.__name__, "WARNING"):
            for _ in range(5):
                self.assertIs(L.get_pack("xx"), L.get_pack("en"))
        self.assertEqual([c.args[0] for c in imp.call_args_list].count("chess_tutor.locales.xx"), 1)
        self.assertEqual(listing.call_count, 1)

    def test_lookup_is_a_dictionary_hit(self):
        """Called for every card (inside the 0.2 s template promise). After the first import it is a dict lookup."""
        L.get_pack(L.active_locale())
        started = time.perf_counter()
        for _ in range(10_000):
            L.get_pack(L.active_locale())
        self.assertLess(time.perf_counter() - started, 1.0)


_DROP = object()


class PartialPackTest(_EnvMixin):
    """A pack other than English may leave out any part; English fills it in: messages per key, the card (renderers,
    core, coach) and the lexicon as units."""

    def _qq(self, **parts) -> types.ModuleType:
        """Pack `qq`: Korean's identity and parts, with `parts` replaced (`_DROP` removes one)."""
        ko = L.get_pack("ko")
        pack = types.ModuleType("chess_tutor.locales.qq")
        for name in (*L.REQUIRED, *L.OPTIONAL):
            setattr(pack, name, getattr(ko, name))
        pack.TAG = "qq"
        for name, value in parts.items():
            if value is _DROP:
                delattr(pack, name)
            else:
                setattr(pack, name, value)
        return pack

    def _use(self, pack: types.ModuleType):
        return mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": pack})

    def test_a_complete_pack_is_used_as_is(self):
        pack = self._qq()
        with self._use(pack), self.assertNoLogs(L.__name__, "WARNING"):
            self.assertIs(L.get_pack("qq"), pack)

    def test_a_pack_with_only_its_identity_is_english_under_its_own_tag(self):
        pack = types.ModuleType("chess_tutor.locales.qq")
        pack.TAG, pack.BCP47, pack.NAME = "qq", "qq-QQ", "QQ"
        en = L.get_pack("en")
        with self._use(pack), self.assertNoLogs(L.__name__, "WARNING"):
            got = L.get_pack("qq")
            self.assertEqual((got.TAG, got.BCP47, got.NAME), ("qq", "qq-QQ", "QQ"))
            for name in L.CARD:
                self.assertIs(getattr(got, name), getattr(en, name), name)
            self.assertIs(got.messages, en.messages)
            self.assertEqual(L.message("error.bad_fen", "qq"), "The position (FEN) couldn't be read.")
            self.assertIs(L.coach_text("qq"), en.coach)
            self.assertIs(L.lexicon("qq"), en.lexicon)
            self.assertTrue(L.has_lexicon("qq"))             # the coach answers in English: read it in English

    def test_a_message_the_pack_lacks_is_english_and_the_rest_stays_korean(self):
        ko = L.get_pack("ko").messages
        trimmed = {k: v for k, v in ko.MESSAGES.items() if k != "error.bad_fen"}
        messages = types.SimpleNamespace(MESSAGES=trimmed, render=lambda key, params: (
            None if key not in trimmed else ko.render(key, params)))
        with self._use(self._qq(messages=messages)), self.assertNoLogs(L.__name__, "WARNING"):
            self.assertEqual(L.message("error.bad_fen", "qq"), "The position (FEN) couldn't be read.")
            self.assertEqual(L.message("error.bad_ply", "qq", total=7), "수 번호가 범위를 벗어났어요(0~7).")
            self.assertIs(L.get_pack("qq").render_fact_lines, KO_RENDER.render_fact_lines)

    def test_a_pack_without_messages_renders_them_in_english(self):
        with self._use(self._qq(messages=_DROP)), self.assertNoLogs(L.__name__, "WARNING"):
            self.assertEqual(L.message("error.bad_ply", "qq", total=7), "The move number is out of range (0 to 7).")
            self.assertIs(L.get_pack("qq").render_fact_lines, KO_RENDER.render_fact_lines)

    def test_a_card_with_a_gap_is_english_as_a_whole(self):
        """A Korean sentence with an English piece in it reads worse than an English card: one missing coach name
        makes the renderers, the core text and the coach English together, and the lexicon follows the coach."""
        ko = L.get_pack("ko")
        coach = types.SimpleNamespace(**{n: getattr(ko.coach, n) for n in L.COACH_TEXT if n != "principle"})
        en = L.get_pack("en")
        with self._use(self._qq(coach=coach)), self.assertLogs(L.__name__, "WARNING") as logs:
            for _ in range(3):
                got = L.get_pack("qq")
            self.assertEqual(got.TAG, "qq")
            for name in L.CARD:
                self.assertIs(getattr(got, name), getattr(en, name), name)
            self.assertIs(L.core_text("qq"), en.core)
            self.assertIs(L.lexicon("qq"), en.lexicon)
            self.assertTrue(L.has_lexicon("qq"))
            self.assertEqual(L.message("error.bad_fen", "qq"), "포지션(FEN)을 읽지 못했어요.")   # messages stay per key
        self.assertEqual(len(logs.records), 1, logs.output)
        self.assertIn("coach.principle", logs.output[0])

    def test_own_card_without_a_lexicon_verifies_partially(self):
        with self._use(self._qq(lexicon=_DROP)), self.assertNoLogs(L.__name__, "WARNING"):
            self.assertIs(L.get_pack("qq").render_answer, KO_RENDER.render_answer)
            self.assertFalse(L.has_lexicon("qq"))
            self.assertIs(L.lexicon("qq"), L.get_pack("en").lexicon)     # question words only

    def test_an_incomplete_lexicon_is_not_used(self):
        ko = L.get_pack("ko").lexicon
        lexicon = types.SimpleNamespace(**{n: getattr(ko, n) for n in L.LEXICON if n != "OPPONENT"})
        with self._use(self._qq(lexicon=lexicon)), self.assertLogs(L.__name__, "WARNING") as logs:
            self.assertFalse(L.has_lexicon("qq"))
            self.assertIs(L.lexicon("qq"), L.get_pack("en").lexicon)
            self.assertIs(L.get_pack("qq").render_answer, KO_RENDER.render_answer)
        self.assertEqual(len(logs.records), 1, logs.output)
        self.assertIn("OPPONENT", logs.output[0])

    def test_the_untranslated_report_lists_what_english_fills_in(self):
        from chess_tutor.dev import untranslated as U
        self.assertEqual(U.untranslated("ko"), {"messages": [], "card": [], "lexicon": []})
        self.assertEqual(set(U.report()), set(L.available()) - {L.FALLBACK_LOCALE})
        ko = L.get_pack("ko").messages
        messages = types.SimpleNamespace(MESSAGES={k: v for k, v in ko.MESSAGES.items() if k != "error.bad_fen"},
                                         render=ko.render)
        with self._use(self._qq(messages=messages, coach=_DROP, lexicon=_DROP)):
            self.assertEqual(U.untranslated("qq"), {"messages": ["error.bad_fen"], "card": ["coach"],
                                                    "lexicon": list(L.LEXICON)})

    def test_the_fallback_pack_must_be_complete(self):
        en = L.get_pack("en")
        broken = types.ModuleType("chess_tutor.locales.en")
        for name in (*L.REQUIRED, *L.OPTIONAL):
            setattr(broken, name, getattr(en, name))
        del broken.lexicon
        L._reset_for_tests()
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.en": broken}), self.assertLogs(L.__name__, "ERROR"):
            with self.assertRaises(L.LocaleUnavailable):
                L.get_pack("en")
            self.assertEqual(L.get_pack("ko").TAG, "ko")          # a complete pack needs no fallback
            with self._use(self._qq(messages=_DROP)), self.assertRaises(L.LocaleUnavailable):
                L.get_pack("qq")


class JosaTest(unittest.TestCase):
    """The particle helper lives in the pack's `josa.py`. The renderer uses the same function."""

    def test_same_function_everywhere(self):
        self.assertIs(KO_RENDER._j, J._j)
        self.assertIs(KO_RENDER.josa, J.josa)

    def test_reading_rules(self):
        cases = [("Bxf3", "은", "는", "Bxf3은"), ("O-O", "이", "가", "O-O가"), ("e8=Q", "을", "를", "e8=Q를"),
                 ("Rf1", "으로", "로", "Rf1로"), ("Rf3", "으로", "로", "Rf3으로"), ("Nf3+", "이", "가", "Nf3+이"),
                 ("나이트(g8)", "이", "가", "나이트(g8)가"), (None, "은", "는", "는")]
        for word, with_jong, without_jong, want in cases:
            with self.subTest(word=word):
                self.assertEqual(J.josa(word, with_jong, without_jong), want)


class CardCallSitesTest(_EnvMixin):
    """Card call sites get the pack from the registry — swap a pack function and its output shows up there as is."""

    def test_fact_panel_lines_come_from_the_active_pack(self):
        from chess_tutor.api import analysis as A
        sheet = {"schema": "test"}

        async def fake_build(*_a, **_k):
            return dict(sheet)

        node = types.SimpleNamespace(board_before=chess.Board(), mover=chess.WHITE, played_move=None, context={})
        engines = types.SimpleNamespace(chat=None)
        with mock.patch.object(A, "build_factsheet_async", fake_build), \
                mock.patch.object(L.get_pack(), "render_fact_lines", return_value=[{"kind": "x"}]) as render:
            out = asyncio.run(A.build_node_factsheet(engines, node, None))
        self.assertEqual(out["fact_lines"], [{"kind": "x"}])
        render.assert_called_once()

    def test_template_event_comes_from_the_active_pack(self):
        from chess_tutor.api import chat as C
        with mock.patch.object(L.get_pack(), "render_template_event", return_value={"text": "t"}) as render:
            self.assertEqual(C.render_template_event({"schema": "test"}, "q"), {"text": "t"})
        render.assert_called_once_with({"schema": "test"}, "q")

    def test_unknown_env_locale_renders_the_fallback_pack(self):
        from chess_tutor.api import chat as C
        os.environ[L.ENV_VAR] = "xx"
        sheet = {"engine": {"multipv": [{"san": "e4", "uci": "e2e4", "pv_san": ["e4"]}]}}
        with self.assertLogs(L.__name__, "WARNING"):
            event = C.render_template_event(sheet, None)
        self.assertEqual(event, L.get_pack("en").render_template_event(sheet, None))


class ImportBoundaryTest(unittest.TestCase):
    def test_pack_does_not_import_the_llm_layer(self):
        for path in sorted((PACKAGE / "locales").rglob("*.py")):
            for name, _names in imports_of(path):
                with self.subTest(file=path.name, module=name):
                    self.assertFalse(name == "chess_tutor.llm" or name.startswith("chess_tutor.llm."), name)

    def test_selection_helpers_never_come_through_the_korean_pack(self):
        """No module takes the language-neutral selection helpers (`card.select.__all__`) from the Korean pack."""
        from chess_tutor.card import select
        neutral = set(select.__all__)
        for path in sorted(PACKAGE.rglob("*.py")):
            rel = path.relative_to(PACKAGE.parent).as_posix()
            if rel.startswith("chess_tutor/locales/"):
                continue
            for name, names in imports_of(path):
                if name.startswith("chess_tutor.locales.ko"):
                    with self.subTest(file=rel):
                        self.assertFalse(set(names) & neutral, names)


if __name__ == "__main__":
    unittest.main()

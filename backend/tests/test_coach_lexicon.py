"""Coach prompt and verifier lexicon in the locale packs: every `coach.<name>`/`lex.<name>` the code uses is in
`locales.COACH_TEXT`/`LEXICON` and exported by the Korean pack; a coach or lexicon with a gap is replaced by English's
whole, never mixed with it; the coach follows the locale; no Hangul strings in `llm/` and `api/chat.py` other than
docstrings, comments and logs (`EXEMPT` is empty). No engine, DB or LLM.
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
import time
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import chess_tutor.locales as L
from chess_tutor.llm import coach_prompt as P
from chess_tutor.llm import verify as V
from chess_tutor.locales.en import coach as EN_COACH
from chess_tutor.locales.en import lexicon as EN_LEX
from chess_tutor.locales.ko import coach as KO_COACH
from chess_tutor.locales.ko import lexicon as KO_LEX
from tests.source_scan import PACKAGE, hangul_literals


PAWN_FEN = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
"""Hand-built position (two kings + one white pawn). `e4` is a legal move."""

GROUP_USERS = {
    # group → (local name bound to the group, files that use the group through that name)
    "coach": ("coach", ("llm/coach_prompt.py",)),
    "lexicon": ("lex", ("llm/verify.py",)),
}


def _attrs(path: Path, local: str) -> set[str]:
    """Names a file reads as `<local>.<name>`, plus `lexicon(…).<name>` and `coach_text(…).<name>`."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Attribute):
            continue
        value = node.value
        if isinstance(value, ast.Name) and value.id == local:
            names.add(node.attr)
        elif isinstance(value, ast.Call) and isinstance(value.func, ast.Name) \
                and value.func.id in ("lexicon", "coach_text"):
            names.add(node.attr)
    return names


class _EnvMixin(unittest.TestCase):
    def setUp(self) -> None:
        L._reset_for_tests()
        self.addCleanup(L._reset_for_tests)
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop(L.ENV_VAR, None)

    def _pack(self, **groups) -> types.ModuleType:
        """Pack `qq`: a copy of `ko` with only the coach text and verifier lexicon replaced (None removes one)."""
        ko = L.get_pack("ko")
        pack = types.ModuleType("chess_tutor.locales.qq")
        for name in (*L.REQUIRED, *L.OPTIONAL):
            setattr(pack, name, getattr(ko, name))
        pack.TAG = "qq"
        for name, value in groups.items():
            if value is None:
                delattr(pack, name)
            else:
                setattr(pack, name, value)
        return pack


def _korean(module, names: tuple[str, ...], **replaced) -> types.SimpleNamespace:
    """A complete group: the Korean module's `names`, with `replaced` swapped in."""
    return types.SimpleNamespace(**{**{name: getattr(module, name) for name in names}, **replaced})


class PackTest(unittest.TestCase):
    def test_viewer_delta_without_texts_is_none(self):
        from chess_tutor.locales import pack_common
        never = mock.Mock(side_effect=AssertionError("the viewer's own texts are used as is"))
        self.assertIsNone(pack_common.delta_for_viewer({}, {"best": "more space"}, never))
        self.assertEqual(pack_common.delta_for_viewer({}, {"best": "b", "played": "p"}, never), ("b", "p"))

    def test_korean_pack_has_every_name(self):
        for name in L.COACH_TEXT:
            with self.subTest(coach=name):
                self.assertTrue(callable(getattr(KO_COACH, name, None)), name)
        for name in L.LEXICON:
            with self.subTest(lexicon=name):
                self.assertTrue(hasattr(KO_LEX, name), name)

    def test_code_uses_only_names_in_the_tables_and_every_name_is_used(self):
        tables = {"coach": set(L.COACH_TEXT), "lexicon": set(L.LEXICON)}
        used: dict[str, set[str]] = {"coach": set(), "lexicon": set()}
        for group, (local, files) in GROUP_USERS.items():
            for rel in files:
                used[group] |= _attrs(PACKAGE / rel, local)
        used["lexicon"] |= _attrs(PACKAGE / "api" / "chat.py", "lex")          # counterfactual question words
        for group in tables:
            with self.subTest(group=group):
                self.assertEqual(sorted(used[group] - tables[group]), [], "표에 없는 이름을 쓴다")
                self.assertEqual(sorted(tables[group] - used[group]), [], "표에 있는데 아무도 안 쓴다")

    def test_korean_hooks_are_the_pack_modules(self):
        self.assertIs(L.coach_text("ko"), KO_COACH)
        self.assertIs(L.lexicon("ko"), KO_LEX)
        self.assertIs(L.get_pack("ko").coach, KO_COACH)
        self.assertIs(L.get_pack("ko").lexicon, KO_LEX)

    def test_coach_sentences_are_the_card_renderer_functions(self):
        """FACTS sentences are the card's sentences — the pack's coach text exposes the renderer functions as is."""
        from chess_tutor.locales.ko import render as R
        for name in ("motif_sentence", "positional_sentence", "positional_note", "honesty_for_viewer",
                     "material_for_viewer", "delta_for_viewer"):
            with self.subTest(name=name):
                self.assertIs(getattr(KO_COACH, name), getattr(R, name))

    def test_patterns_are_compiled_once(self):
        """Regexes compile once when the pack is imported. The hook called per answer is a dict lookup."""
        compiled = [n for n in L.LEXICON if n.endswith("_RE")]
        self.assertGreater(len(compiled), 30)
        for name in compiled:
            self.assertIsInstance(getattr(KO_LEX, name), re.Pattern, name)
        for name in ("TACTIC_TERMS", "POSITIONAL_TERMS"):
            self.assertTrue(all(isinstance(p, re.Pattern) for _label, p, _keys in getattr(KO_LEX, name)))
        started = time.perf_counter()
        for _ in range(10_000):
            L.lexicon(None)
        self.assertLess(time.perf_counter() - started, 1.0)

    def test_korean_system_prompt_is_the_pack_text(self):
        self.assertEqual(P.system_prompt("ko"), KO_COACH.SYSTEM_PROMPT)


class HookTest(_EnvMixin):
    def test_a_coach_or_lexicon_with_a_gap_is_never_mixed_with_english(self):
        """A coach with a gap makes the whole card English (the prompt and FACTS stay in one language) and the lexicon
        that reads the answer English too; a lexicon with a gap is not used (partial verification)."""
        coach = _korean(KO_COACH, tuple(n for n in L.COACH_TEXT if n != "system_prompt"))
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": self._pack(coach=coach)}):
            with self.assertLogs(L.__name__, "WARNING") as logs:
                for _ in range(3):
                    self.assertIs(L.coach_text("qq"), EN_COACH)
                    self.assertIs(L.lexicon("qq"), EN_LEX)
                    self.assertTrue(L.has_lexicon("qq"))
            self.assertEqual(len(logs.records), 1, logs.output)
        L._reset_for_tests()
        lexicon = _korean(KO_LEX, tuple(n for n in L.LEXICON if n != "OPPONENT"))
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": self._pack(lexicon=lexicon)}):
            with self.assertLogs(L.__name__, "WARNING") as logs:
                self.assertIs(L.coach_text("qq"), KO_COACH)
                self.assertIs(L.lexicon("qq"), EN_LEX)               # question words only
                self.assertFalse(L.has_lexicon("qq"))
            self.assertEqual(len(logs.records), 1, logs.output)

    def test_a_pack_without_coach_or_lexicon_uses_english(self):
        pack = self._pack(coach=None, lexicon=None)
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": pack}):
            with self.assertLogs(L.__name__, "WARNING"):
                self.assertEqual(L.coach_text("qq").system_prompt(), EN_COACH.SYSTEM_PROMPT)
                self.assertIs(L.lexicon("qq").SQUARE_PIECE_RE, EN_LEX.SQUARE_PIECE_RE)

    def test_lexicon_has_no_key_form(self):
        with mock.patch.object(L, "LEXICON", (*L.LEXICON, "NO_SUCH_RE")):
            with self.assertLogs(L.__name__, "ERROR"), self.assertRaises(L.LocaleUnavailable):
                L.lexicon("ko")

    def test_unknown_locale_uses_the_english_pack(self):
        with self.assertLogs(L.__name__, "WARNING"):
            self.assertIs(L.lexicon("xx"), EN_LEX)
            self.assertIs(L.coach_text("xx"), EN_COACH)


class FollowsTheLocaleTest(_EnvMixin):
    """Coach, verifier and counterfactual questions use the locale's pack: a swapped pack's text shows up as is."""

    def _qq(self):
        coach = _korean(KO_COACH, L.COACH_TEXT, system_prompt=lambda: "SYS-qq", score_note=lambda: "NOTE-qq",
                        motif_name=lambda motif: f"NAME-{motif}")
        lexicon = _korean(KO_LEX, L.LEXICON, unsupported_move=lambda token: f"UNSUPPORTED-{token}",
                          COUNTERFACTUAL_HINTS=("instead",))
        return self._pack(coach=coach, lexicon=lexicon)

    def test_prompt_and_facts_follow_the_locale(self):
        from tests import card_corpus as CC
        sheet = CC.load_fixture("refuted_fork")["sheet"]
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": self._qq()}):
            self.assertEqual(P.system_prompt("qq"), "SYS-qq")
            facts = P.trim_facts(sheet, "qq")
            self.assertEqual(facts["engine"]["judgement"]["_score_note"], "NOTE-qq")
            self.assertEqual(facts["tactics"]["refutation"]["name"], "NAME-fork")
            os.environ[L.ENV_VAR] = "qq"
            self.assertEqual(P.system_prompt(), "SYS-qq")
            content = P.build_messages([], sheet, "q")[-1].content
            self.assertIn('"name":"NAME-fork"', content)
        os.environ.pop(L.ENV_VAR)
        self.assertEqual(P.trim_facts(sheet), P.trim_facts(sheet, "en"))

    def test_verify_reads_the_answer_in_its_locale(self):
        sheet = {"context": {"fen": PAWN_FEN}, "engine": {"multipv": []}, "threats": {}}
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": self._qq()}):
            issues = V.verify("e4", sheet, locale="qq")["issues"]
        self.assertEqual(issues, [{"kind": "unsupported_move", "detail": "UNSUPPORTED-e4", "token": "e4"}])
        self.assertEqual(V.verify("e4", sheet, locale="ko")["issues"][0]["detail"], "e4는 엔진 분석에 없는 수예요.")

    def test_counterfactual_question_words_follow_the_locale(self):
        import chess

        from chess_tutor.api import chat
        node = types.SimpleNamespace(board_before=chess.Board(PAWN_FEN), played_move=None)
        self.assertEqual(chat.counterfactual_from_question(node, "e4 대신?", "ko")[0], chess.Move.from_uci("e2e4"))
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": self._qq()}):
            self.assertEqual(chat.counterfactual_from_question(node, "e4 대신?", "qq")[0], None)
            self.assertEqual(chat.counterfactual_from_question(node, "e4 instead?", "qq")[0],
                             chess.Move.from_uci("e2e4"))

    def test_the_chat_stream_uses_one_locale_for_prompt_facts_and_verification(self):
        """`_chat_stream` resolves the active locale once and passes it to the system prompt, FACTS and verification
        (fake LLM, zero calls)."""
        import asyncio

        import chess

        from chess_tutor.api import chat
        from chess_tutor.llm.base import Chunk

        seen: dict = {}

        async def fake_events(_llm, system, messages, **_kw):
            seen["system"], seen["messages"] = system, messages
            yield Chunk("text", "e4")

        async def fake_sheet(*_a, **_k):
            return {"context": {"fen": PAWN_FEN}, "engine": {"multipv": []}, "threats": {}}

        async def fake_db(fn, *args):
            return None

        node = types.SimpleNamespace(board_before=chess.Board(PAWN_FEN), played_move=None)
        llm = types.SimpleNamespace(provider="test", model="fake")
        os.environ[L.ENV_VAR] = "qq"
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": self._qq()}), \
                mock.patch.object(chat, "astream_events", fake_events), \
                mock.patch.object(chat, "build_node_factsheet", fake_sheet), \
                mock.patch.object(chat, "render_template_event", lambda *_a: {"text": ""}), \
                mock.patch.object(chat, "db_run", fake_db), \
                mock.patch.object(chat, "get_llm", lambda: llm):

            async def run():
                return [item async for item in chat._chat_stream(None, {"id": "s"}, node, "q", [])]

            events = asyncio.run(run())
        self.assertEqual(seen["system"], "SYS-qq")
        facts = json.loads(seen["messages"][-1].content.split("\n", 1)[1].split("\n\nQUESTION\n")[0])
        self.assertIsNone(facts["engine"]["judgement"])
        verification = dict(events)["verification"]
        self.assertEqual(verification["issues"][0]["detail"], "UNSUPPORTED-e4")


EXEMPT: dict[str, list[tuple[str, str, int, str]]] = {}
"""file → [(place, string, count, reason)]. Currently empty: all prompt text, lexicon and question words live in the
pack, and `LLMError(...)` diagnostics are message keys (`llm.*`)."""

CHECKED = (*sorted(p.relative_to(PACKAGE).as_posix() for p in (PACKAGE / "llm").glob("*.py")), "api/chat.py")
"""All of `llm/` and `api/chat.py`."""


def _llm_error_calls(path: Path) -> list[ast.Call]:
    """The `LLMError(...)` calls."""
    return [node for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "LLMError"]


class NoHangulLiteralTest(unittest.TestCase):
    def test_no_hangul_string_literals(self):
        for rel in CHECKED:
            allowed = Counter({(where, text): count for where, text, count, _why in EXEMPT.get(rel, [])})
            found = hangul_literals(PACKAGE / rel)
            with self.subTest(file=rel):
                seen = Counter((where, text) for _line, where, text in found)
                self.assertEqual([f for f in found if seen[(f[1], f[2])] > allowed[(f[1], f[2])]], [])

    def test_every_llm_module_is_checked_and_llm_errors_take_keys(self):
        """New files in `llm/` are checked too; provider diagnostics (`LLMError`) start with a message key, the sentences
        live in the pack."""
        self.assertIn("llm/anthropic_api.py", CHECKED)
        from chess_tutor.locales.message_keys import MESSAGE_KEYS
        calls = [call for rel in CHECKED for call in _llm_error_calls(PACKAGE / rel)]
        self.assertGreater(len(calls), 25)
        for call in calls:
            first = call.args[0] if call.args else None
            with self.subTest(line=call.lineno):
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    self.assertIn(first.value, MESSAGE_KEYS)
                    self.assertTrue(first.value.startswith("llm."), first.value)
                    names = {kw.arg for kw in call.keywords}
                    self.assertEqual(names, set(MESSAGE_KEYS[first.value]), first.value)
                else:
                    # Only one place carries a sentence another layer already wrote (the dev simulator's
                    # disconnect, `error.text`).
                    self.assertEqual(ast.unparse(call), "LLMError(str(exc))")

    def test_the_checker_still_sees_the_moved_files(self):
        """The destination (the pack) has Hangul strings — the check is not blind."""
        self.assertGreater(len(hangul_literals(PACKAGE / "locales" / "ko" / "lexicon.py")), 100)
        self.assertGreater(len(hangul_literals(PACKAGE / "locales" / "ko" / "coach.py")), 3)


if __name__ == "__main__":
    unittest.main()

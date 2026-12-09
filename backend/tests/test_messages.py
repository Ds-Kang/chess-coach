"""Short-message tables: API errors, import phases and chat notices go out as keys and the pack draws them. No engine, DB or LLM.

Checks that the Korean pack draws every key of `MESSAGE_KEYS`, that every key in the source is in the table and vice
versa, the fallback order of `locales.message()` (active pack → `en` → the key), and that the modules in `CHECKED` hold
no Hangul strings except those in `EXEMPT`.
"""
from __future__ import annotations

import ast
import os
import re
import string
import sys
import tempfile
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import chess_tutor.locales as L
from chess_tutor.locales.ko import messages as KO
from chess_tutor.locales.message_keys import MESSAGE_KEYS
from tests.message_samples import SAMPLE
from tests.source_scan import HANGUL, PACKAGE, hangul_literals

KEY_RE = re.compile(r"(error|detail|import|chat|job|llm|engine\.test)(\.[a-z0-9_]+)+")

class KoreanPackTest(unittest.TestCase):
    def test_every_key_has_a_korean_rendering(self):
        self.assertEqual(set(KO.MESSAGES), set(MESSAGE_KEYS))
        for key, params in MESSAGE_KEYS.items():
            with self.subTest(key=key):
                text = KO.render(key, {p: SAMPLE[p] for p in params})
                self.assertIsInstance(text, str)
                self.assertTrue(text.strip())

    def test_template_fields_match_the_key_table(self):
        for key, entry in KO.MESSAGES.items():
            if callable(entry):
                continue
            with self.subTest(key=key):
                fields = {name for _lit, name, _spec, _conv in string.Formatter().parse(entry) if name}
                self.assertEqual(fields, set(MESSAGE_KEYS[key]))

    def test_unknown_key_is_none(self):
        self.assertIsNone(KO.render("error.no_such_key", {}))

    def test_grammar_and_numbers_come_from_the_pack(self):
        self.assertEqual(KO.render("chat.note.illegal_move", {"move": "Kf3"}),
                         " Kf3은 지금 자리에서 둘 수 없는 수라 그 가정은 재지 않았어요.")
        self.assertEqual(KO.render("chat.note.illegal_move", {"move": "Nd2"}),
                         " Nd2는 지금 자리에서 둘 수 없는 수라 그 가정은 재지 않았어요.")
        self.assertEqual(KO.render("import.phase.stream", {"count": 1234567}), "게임 받는 중 1,234,567판")
        self.assertEqual(KO.render("import.phase.wait", {"seconds": 59.6}),
                         "요청이 많다고 해서 60초 기다렸다가 다시 요청하는 중")
        self.assertIn("기보의 12... Ke6에서", KO.render("error.pgn_invalid.bad_move",
                                                     {"move_number": 12, "color": "black", "san": "Ke6"}))
        self.assertIn("기보의 2. Qh6에서", KO.render("error.pgn_invalid.bad_move",
                                                  {"move_number": 2, "color": "white", "san": "Qh6"}))


def _code_files() -> list[Path]:
    return [p for p in sorted(PACKAGE.rglob("*.py")) if "locales" not in p.relative_to(PACKAGE).parts]


class KeysInCodeTest(unittest.TestCase):
    def test_every_key_in_the_code_is_known_and_every_known_key_is_used(self):
        used: dict[str, list[str]] = {}
        for path in _code_files():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and KEY_RE.fullmatch(node.value):
                    used.setdefault(node.value, []).append(path.relative_to(PACKAGE).as_posix())
        unknown = {key: files for key, files in used.items() if key not in MESSAGE_KEYS}
        self.assertEqual(unknown, {})
        self.assertEqual(sorted(set(MESSAGE_KEYS) - set(used)), [])

    def test_key_table_is_language_neutral(self):
        source = (PACKAGE / "locales" / "message_keys.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                      if isinstance(n, ast.Module) and n.body and isinstance(n.body[0], ast.Expr)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                docstrings.add(id(node.value))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                self.assertFalse(HANGUL.search(node.value), node.value)


class MessageHookTest(unittest.TestCase):
    def setUp(self) -> None:
        L._reset_for_tests()
        self.addCleanup(L._reset_for_tests)
        self.enterContext(mock.patch.dict(os.environ))
        os.environ[L.ENV_VAR] = "ko"

    def _pack(self, render) -> types.ModuleType:
        """Pack `qq`: a copy of `ko` with only the message list replaced."""
        ko = L.get_pack("ko")
        pack = types.ModuleType("chess_tutor.locales.qq")
        for name in (*L.REQUIRED, *L.OPTIONAL):
            setattr(pack, name, getattr(ko, name))
        pack.TAG = "qq"
        pack.messages = types.SimpleNamespace(MESSAGES={}, render=render)
        return pack

    def test_message_uses_the_active_pack(self):
        self.assertIs(L.messages(), KO)
        self.assertEqual(L.message("error.bad_ply", total=7), "수 번호가 범위를 벗어났어요(0~7).")

    def test_missing_key_falls_back_to_english_then_to_the_key(self):
        pack = self._pack(lambda key, params: None)
        os.environ[L.ENV_VAR] = "qq"
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": pack}):
            with self.assertLogs(L.__name__, "WARNING") as logs:
                for _ in range(3):
                    self.assertEqual(L.message("error.bad_fen"), "The position (FEN) couldn't be read.")
                    self.assertEqual(L.message("error.no_such_key", n=1), "error.no_such_key")
        self.assertEqual(len(logs.records), 1, logs.output)          # the bare key; English is no warning

    def test_a_pack_that_prints_keys_is_enough(self):
        """The `keys` pseudo-locale needs only a message list that returns the key."""
        pack = self._pack(lambda key, params: key)
        os.environ[L.ENV_VAR] = "qq"
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": pack}), self.assertNoLogs(L.__name__, "WARNING"):
            self.assertEqual(L.message("import.phase.stream", count=3), "import.phase.stream")

    def test_a_broken_template_never_raises(self):
        """A pack template that breaks on its parameters never turns an error response into a 500: it renders with the
        fallback pack (`en`), then the bare key. One log line per pack and key."""
        def broken(key, params):
            raise {"error.bad_fen": KeyError, "error.bad_ply": IndexError,
                   "error.bad_color": ValueError}.get(key, TypeError)("boom")

        pack = self._pack(broken)
        os.environ[L.ENV_VAR] = "qq"
        with mock.patch.dict(sys.modules, {"chess_tutor.locales.qq": pack}):
            with self.assertLogs(L.__name__, "WARNING") as logs:
                for _ in range(2):
                    self.assertEqual(L.message("error.bad_fen"), "The position (FEN) couldn't be read.")
                    self.assertEqual(L.message("error.bad_ply", total=7), "The move number is out of range (0 to 7).")
                    self.assertEqual(L.message("error.bad_color"), "The color must be white or black.")
                    # a missing parameter breaks the en template too (KeyError) → bare key
                    self.assertEqual(L.message("error.bad_budget"), "error.bad_budget")
            self.assertEqual(len(logs.records), 3 + 3, logs.output)   # 3 broken keys, bad_budget 3 (qq, en, bare key)

    def test_a_broken_template_of_the_fallback_pack_falls_back_to_the_key(self):
        os.environ.pop(L.ENV_VAR, None)             # the default pack is the fallback pack
        with self.assertLogs(L.__name__, "ERROR") as logs:
            self.assertEqual(L.message("import.phase.stream", count="many"), "import.phase.stream")   # ValueError
            self.assertEqual(L.message("import.phase.stream"), "import.phase.stream")                 # KeyError
        self.assertEqual(len(logs.records), 2, logs.output)          # one broken line (per pack/key) + one bare key

    def test_a_broken_template_does_not_turn_an_error_body_into_a_500(self):
        from chess_tutor.api.errors import ApiError

        exc = ApiError("bad_ply", "error.bad_ply", params={"wrong": 1})
        with self.assertLogs(L.__name__, "ERROR"):
            self.assertEqual(exc.body(), {"code": "bad_ply", "message": "error.bad_ply"})

    def test_import_phase_is_a_key_until_it_is_shown(self):
        from chess_tutor.jobs.imports import ImportHandle

        handle = ImportHandle(id="imp_x", platform="lichess", username="a", username_lc="a")
        self.assertEqual(handle.snapshot()["phase_text"], "")
        handle.set_phase_text("import.phase.stream", count=1234)
        self.assertEqual((handle.phase_key, handle.phase_params), ("import.phase.stream", {"count": 1234}))
        self.assertEqual(handle.snapshot()["phase_text"], "게임 받는 중 1,234판")

    def test_api_error_keeps_the_key_and_renders_at_the_edge(self):
        from chess_tutor.api.errors import bad_request

        exc = bad_request("bad_ply", "error.bad_ply", params={"total": 7}, detail=9)
        self.assertEqual((exc.key, exc.params), ("error.bad_ply", {"total": 7}))
        self.assertEqual(exc.body(), {"code": "bad_ply", "message": "수 번호가 범위를 벗어났어요(0~7).", "detail": 9})
        self.assertEqual(str(exc), "bad_ply: 수 번호가 범위를 벗어났어요(0~7).")


# Hangul string check

CHECKED = sorted(
    [p for p in (PACKAGE / "api").glob("*.py") if p.name != "dev.py"]            # dev.py is Korean-only
    + [PACKAGE / "jobs" / name for name in ("imports.py", "runner.py")]
    + [PACKAGE / "importers" / name for name in ("accounts.py", "remote.py", "pgn_paste.py")]
)
# `hangul_literals` skips server log texts (`log.warning(...)` etc.): they never reach the user.

_COLOR = "an input spelling `color_from_str` accepts, not output text"

EXEMPT: dict[str, list[tuple[str, str, int, str]]] = {
    # file → [(place, string, count, reason)]. The place is the enclosing function/class (`Class.func`) or the
    # module-level name. The check catches the same string in another place or a higher count.
    "api/deps.py": [
        ("color_from_str", "백", 1, _COLOR),
        ("color_from_str", "흑", 1, _COLOR),
    ],
}


class NoHangulLiteralTest(unittest.TestCase):
    def test_no_hangul_string_literals_outside_the_exemptions(self):
        for path in CHECKED:
            rel = path.relative_to(PACKAGE).as_posix()
            allowed = Counter({(where, text): count for where, text, count, _why in EXEMPT.get(rel, [])})
            found = hangul_literals(path)
            seen = Counter((where, text) for _line, where, text in found)
            with self.subTest(file=rel):
                extra = [(line, where, text) for line, where, text in found
                         if seen[(where, text)] > allowed[(where, text)]]
                self.assertEqual(extra, [])
                self.assertEqual(sorted(k for k in allowed if seen[k] < allowed[k]), [],
                                 "더는 없는 예외는 표에서 지운다")

    def test_every_exemption_file_is_checked(self):
        checked = {p.relative_to(PACKAGE).as_posix() for p in CHECKED}
        self.assertLessEqual(set(EXEMPT), checked)

    def test_the_checker_sees_fstrings_and_skips_docstrings_and_logs(self):
        source = ('"""독스트링"""\nimport logging\nlog = logging.getLogger()\nWORDS = ("낱말",)\n'
                  'class C:\n    def f(self, x):\n        """함수 독스트링"""\n        log.warning("로그 %s", x)\n'
                  '        return f"{x}개 남았어요"\n')
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sample.py"
        tmp.write_text(source, encoding="utf-8")
        self.assertEqual(hangul_literals(tmp), [(4, "WORDS", "낱말"), (9, "C.f", "개 남았어요")])

    def test_an_exempt_string_in_another_place_is_caught(self):
        """Exemptions are tied to a place: the same string in another function is not exempt."""
        source = 'def color_from_str(v):\n    return v in ("백",)\n\n\ndef other():\n    return "백"\n'
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sample.py"
        tmp.write_text(source, encoding="utf-8")
        allowed = Counter({(w, t): c for w, t, c, _ in EXEMPT["api/deps.py"]})
        seen = Counter((w, t) for _l, w, t in hangul_literals(tmp))
        self.assertEqual([k for k in seen if seen[k] > allowed[k]], [("other", "백")])


if __name__ == "__main__":
    unittest.main()

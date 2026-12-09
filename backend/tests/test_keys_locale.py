"""The `keys` pseudo-locale: the core does not depend on Korean. No engine or LLM (the DB is a temporary file).

Covers the `[key{name=value}]` text shape (`form.parse`), no Hangul under `CHESS_TUTOR_LOCALE=keys` except
`ALLOWED_HANGUL`, partial verification without a lexicon, one locale decision per chat stream, and the dev prompt record.
"""
from __future__ import annotations

import tests.api_harness as H  # noqa: I001  (sets the environment before chess_tutor is imported)

import asyncio
import copy
import json
import os
import types
import unittest
from unittest import mock

import chess
from fastapi.testclient import TestClient

import chess_tutor.locales as L
from chess_tutor.api import chat as chat_routes
from chess_tutor.card import select as S
from chess_tutor.dev import sim
from chess_tutor.llm import LLMError
from chess_tutor.llm import coach_prompt as P
from chess_tutor.llm import verify as V
from chess_tutor.locales.keys import form
from chess_tutor.locales.message_keys import MESSAGE_KEYS
from tests import card_corpus as CC
from tests.message_samples import SAMPLE
from tests.source_scan import HANGUL

PAWN_FEN = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"

ALLOWED_HANGUL = {
    "error.text": ("carries a sentence another layer already wrote (`text`) as is: the dev simulator's cut-off, a raw "
                   "sentence a test passes as `LLMError(\"…\")`. Provider diagnostics use `llm.*` keys"),
}
"""Text key → reason why Hangul may remain under the `keys` locale. User input is not output and is excluded separately."""


def hangul_strings(value, path: str = "") -> list[tuple[str, str]]:
    """Hangul strings inside a value → (path, string), skipping texts of an allowed key."""
    out: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for k, v in value.items():
            out += hangul_strings(k, f"{path}/<key>")
            out += hangul_strings(v, f"{path}/{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            out += hangul_strings(v, f"{path}/{i}")
    elif isinstance(value, str) and HANGUL.search(value):
        try:
            keys = {item["key"] for item in form.parse(value)}
        except ValueError:
            keys = set()
        if not keys or not keys <= set(ALLOWED_HANGUL):
            out.append((path, value))
    return out


class _KeysEnv(unittest.TestCase):
    """Runs with `CHESS_TUTOR_LOCALE=keys`; the registry cache is cleared before and after."""

    def setUp(self) -> None:
        L._reset_for_tests()
        self.addCleanup(L._reset_for_tests)
        self.enterContext(mock.patch.dict(os.environ))
        os.environ[L.ENV_VAR] = "keys"


# Text form

def _corpus_sentences() -> list[dict]:
    out = []
    for name in CC.fixture_names():
        out += S.walk_sentences(CC.all_plans(CC.load_fixture(name)["sheet"]))
    return out


class FormTest(unittest.TestCase):
    def test_examples(self):
        keys = L.get_pack("keys")
        self.assertEqual(keys.messages.render("error.bad_fen", {}), "[error.bad_fen]")
        self.assertEqual(keys.messages.render("error.bad_ply", {"total": 7}), "[error.bad_ply{total=7}]")
        self.assertEqual(keys.core.honesty({"key": "drop", "params": {"label": "mistake", "drop": 1.53}}),
                         '[core.honesty.drop{label="mistake",drop=1.53}]')
        self.assertEqual(keys.render_sentence(S.sentence("why", parts=[S.sentence("why.ok", san="Nf3", mover="me",
                                                                                  best="e4")])),
                         '[why{parts=[why.ok{san="Nf3",mover="me",best="e4"}]}]')
        self.assertEqual(keys.core.piece(chess.KNIGHT), '[core.piece{piece="knight"}]')

    def test_every_corpus_sentence_reads_back(self):
        keys = L.get_pack("keys")
        sentences = _corpus_sentences()
        self.assertGreater(len(sentences), 500)
        for sentence in sentences:
            with self.subTest(key=sentence["key"]):
                text = keys.render_sentence(sentence)
                self.assertEqual(form.parse(text), [json.loads(json.dumps(sentence))])
                self.assertEqual(list(form.parse(text)[0]["params"]), list(S.SENTENCES[sentence["key"]]))

    def test_every_message_reads_back(self):
        keys = L.get_pack("keys")
        for key, names in MESSAGE_KEYS.items():
            params = {name: SAMPLE[name] for name in names}
            with self.subTest(key=key):
                self.assertEqual(form.parse(keys.messages.render(key, params)), [{"key": key, "params": params}])

    def test_joined_texts_read_back_and_bad_input_is_refused(self):
        self.assertEqual([p["key"] for p in form.parse("[a.b] [c{x=null}][d.e{y=[1,true]}]")], ["a.b", "c", "d.e"])
        self.assertEqual(form.parse('[k{s="quote \\" and ]"}]'), [{"key": "k", "params": {"s": 'quote " and ]'}}])
        for bad in ("error.bad_fen", "[Error]", "[a{b}]", "[a"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                form.parse(bad)
        for key in ("Bad", "a..b", "null"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                form.text(key)

    def test_hangul_is_never_escaped(self):
        """Hangul from another layer stays visible; escaping it as `\\uXXXX` would fool the Hangul check."""
        text = L.get_pack("keys").messages.render("error.text", {"text": "원문"})
        self.assertEqual(text, '[error.text{text="원문"}]')


# Registry

class RegistryTest(_KeysEnv):
    def test_the_env_switches_to_the_keys_pack_and_the_default_is_english(self):
        self.assertEqual(L.active_locale(), "keys")
        self.assertEqual(L.message("error.bad_fen"), "[error.bad_fen]")
        self.assertEqual(L.message("error.bad_fen", "ko"), "포지션(FEN)을 읽지 못했어요.")
        os.environ.pop(L.ENV_VAR)
        self.assertEqual(L.active_locale(), "en")
        self.assertEqual(L.message("error.bad_fen", "keys"), "[error.bad_fen]")

    def test_the_keys_pack_has_its_own_coach_and_no_lexicon(self):
        self.assertIs(L.coach_text("keys"), L.get_pack("keys").coach)
        self.assertFalse(L.has_lexicon("keys"))
        self.assertTrue(L.has_lexicon("ko"))
        with self.assertLogs(L.__name__, "WARNING"):
            self.assertTrue(L.has_lexicon("xx"))          # a missing pack falls back to `en`, which has a lexicon

    def test_the_question_words_come_from_english_without_warnings(self):
        """A pack without a lexicon reads the question words with the fallback pack's (`en`) whole, and says nothing."""
        en = L.lexicon("en")
        with self.assertNoLogs(L.__name__, "WARNING"):
            lex = L.lexicon("keys")
        self.assertIs(lex.COUNTERFACTUAL_HINTS, en.COUNTERFACTUAL_HINTS)
        node = types.SimpleNamespace(board_before=chess.Board(PAWN_FEN), played_move=None)
        with self.assertNoLogs(L.__name__, "WARNING"):
            self.assertEqual(chat_routes.counterfactual_from_question(node, "e4 instead?", "keys")[0],
                             chess.Move.from_uci("e2e4"))

    def test_a_pack_of_its_own_card_without_a_lexicon_is_used_as_is(self):
        keys = L.get_pack("keys")
        pack = types.ModuleType("chess_tutor.locales.qq")
        for name in (*L.REQUIRED, *L.OPTIONAL):
            if hasattr(keys, name):
                setattr(pack, name, getattr(keys, name))
        pack.TAG = "qq"
        with mock.patch.dict("sys.modules", {"chess_tutor.locales.qq": pack}), \
                self.assertNoLogs(L.__name__, "WARNING"):
            self.assertIs(L.get_pack("qq"), pack)
            self.assertFalse(L.has_lexicon("qq"))


# Detachability: keys-locale output has no Hangul

class DetachabilityTest(_KeysEnv):
    def test_corpus_sheets_cards_templates_and_prompts_have_no_hangul(self):
        """Rebuilds each corpus sheet under the keys locale (real analysis code, scripted engine) and checks every output."""
        keys = L.get_pack("keys")
        for item in CC.CASES:
            with self.subTest(case=item.name):
                full = json.loads(json.dumps(item.build(), ensure_ascii=False))
                self.assertEqual(hangul_strings(full), [])        # old-sheet judgement names are core text
                out = CC.outputs(full, keys)
                self.assertEqual(hangul_strings(out), [])
                for line in out["fact_lines"]:
                    form.parse(line["text"])
                form.parse(out["answer"])
                self.assertEqual(out["template"]["source"], "render_keys")
                history = [P.Message("user", "q1"), P.Message("assistant", "a1")]
                prompt = [P.system_prompt(), *[m.content for m in P.build_messages(history, full, "why?")]]
                self.assertEqual(hangul_strings(prompt), [])

    def test_frozen_korean_sheets_still_render_as_keys(self):
        """Old sheets built in Korean still render cards as keys (cards render from the plan)."""
        keys = L.get_pack("keys")
        for name in CC.fixture_names():
            sheet = CC.load_fixture(name)["sheet"]
            with self.subTest(case=name):
                self.assertEqual(hangul_strings([keys.render_fact_lines(copy.deepcopy(sheet)),
                                                 keys.render_answer(copy.deepcopy(sheet))]), [])

    def test_every_message_golden_path_has_no_hangul(self):
        """Every place the message golden collects (API errors, SSE errors, chat notes, import phases, job errors)."""
        from tests import message_golden as MG
        data = MG.build()
        self.assertEqual(hangul_strings(data), [])
        phases = [event[2] for run in data["imports"].values() if isinstance(run, dict)
                  for event in run.get("events", []) if len(event) > 2 and event[2]]
        self.assertGreater(len(phases), 10)
        for phase in phases:
            self.assertTrue(form.parse(phase)[0]["key"].startswith("import."), phase)
        llm_text = data["events"]["llm_failed.provider"][0]["message"]
        self.assertEqual(form.parse(llm_text)[0]["key"], "error.text")          # the declared exemption really occurs

    def test_the_only_exemption_is_the_llm_error_text(self):
        self.assertEqual(hangul_strings({"x": '[error.text{text="원문"}]'}), [])
        self.assertEqual(len(hangul_strings({"x": '[error.bad_fen{text="원문"}]'})), 1)
        self.assertEqual(len(hangul_strings({"x": "원문"})), 1)


CORE_TESTS = ("tests.test_facts_chessutil", "tests.test_facts_factsheet", "tests.test_facts_factsheet_overlap",
              "tests.test_facts_motifs", "tests.test_facts_threats", "tests.test_facts_why", "tests.test_facts_render",
              "tests.test_recommend", "tests.test_claimed_draw", "tests.test_engine_rejudge",
              "tests.test_card_select")
"""Analysis-core tests that assert no Korean text; they pass unchanged under the keys locale."""


class CoreTestsUnderKeysTest(unittest.TestCase):
    def test_language_neutral_core_tests_pass_under_keys(self):
        """Runs in a new process with `CHESS_TUTOR_LOCALE=keys` (the pack is picked once per process)."""
        import subprocess
        import sys
        from pathlib import Path

        env = {**os.environ, L.ENV_VAR: "keys", "PYTHONIOENCODING": "utf-8"}
        done = subprocess.run([sys.executable, "-m", "unittest", *CORE_TESTS], cwd=Path(__file__).resolve().parents[1],
                              env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])
        self.assertRegex(done.stderr, r"Ran [1-9][0-9]+ tests")


# Partial verification

def _sheet() -> dict:
    return {"context": {"fen": PAWN_FEN}, "engine": {"multipv": [{"san": "Kf2", "pv_san": ["Kf2", "Ke7"]}]},
            "threats": {}}


ANSWER = "Kf2가 좋아요. e4 칸도 보세요. Kd2도 둘 수 있어요. Qh5는 퀸 이름이에요. Nxf7은 둘 수 없어요. d4 나이트가 있어요."


class PartialVerifyTest(_KeysEnv):
    def test_only_word_free_move_checks_run(self):
        result = V.verify(ANSWER, _sheet(), locale="keys")
        self.assertIs(result["partial"], True)
        self.assertFalse(result["ok"])
        self.assertEqual([(i["kind"], i["token"]) for i in result["issues"]],
                         [("unsupported_move", "Kd2"), ("illegal_move", "Nxf7")])
        self.assertEqual(result["issues"][0]["detail"], '[chat.verify.unsupported_move{token="Kd2"}]')
        self.assertEqual(hangul_strings(result), [])

    def test_a_clean_answer_is_ok_but_still_partial(self):
        result = V.verify("Kf2 다음 Ke7.", _sheet())          # defaults to the active locale (keys)
        self.assertEqual(result, {"ok": True, "issues": [], "partial": True})

    def test_the_korean_lexicon_is_not_used_silently(self):
        """The keys locale does not read claims the Korean lexicon would catch (piece on a square, material); the result is
        `partial` instead."""
        korean = V.verify("d4 나이트가 있어요. 물량은 내가 9점 앞서요.", _sheet(), locale="ko")
        self.assertFalse(korean["ok"])
        self.assertNotIn("partial", korean)
        self.assertEqual(V.verify("d4 나이트가 있어요. 물량은 내가 9점 앞서요.", _sheet(), locale="keys"),
                         {"ok": True, "issues": [], "partial": True})

    def test_korean_results_keep_their_shape(self):
        result = V.verify(ANSWER, _sheet(), locale="ko")
        self.assertEqual(list(result), ["ok", "issues"])


# Chat: locale resolved once, dev prompt capture

class ChatStreamTest(_KeysEnv):
    def test_the_stream_resolves_the_locale_once(self):
        """The environment variable is switched to `ko` once the locale is resolved; any second read would leak Korean."""
        async def fake_sheet(*_a, **_k):
            return _sheet()

        async def fake_db(fn, *args):
            return None

        def resolve_once():
            os.environ[L.ENV_VAR] = "ko"
            return "keys"

        sim.update(fake_llm={"enabled": True, "ttft_ms": 0, "gap_ms": 0, "fail_after": 0, "chunk_chars": 0})
        self.addCleanup(sim.clear)
        node = types.SimpleNamespace(board_before=chess.Board(PAWN_FEN), played_move=None)
        with mock.patch.object(chat_routes, "build_node_factsheet", fake_sheet), \
                mock.patch.object(chat_routes, "db_run", fake_db), \
                mock.patch.object(chat_routes, "active_locale", side_effect=resolve_once) as resolve, \
                mock.patch.object(chat_routes, "get_llm", side_effect=AssertionError("LLM을 불렀다")):

            async def run():
                return [item async for item in chat_routes._chat_stream(None, {"id": "s"}, node, "Nf6 instead?", [],
                                                                         fake_llm=True)]

            events = asyncio.run(run())
        resolve.assert_called_once()
        named = dict(events)
        self.assertEqual(named["template"]["source"], "render_keys")
        self.assertEqual([p["key"] for p in form.parse(named["status"]["note"])],
                         ["chat.status.writing", "chat.note.illegal_move"])
        self.assertIs(named["verification"]["partial"], True)
        self.assertNotIn("error", named)
        captured = sim.last_prompt()
        self.assertEqual(captured["locale"], "keys")
        self.assertEqual(captured["system"], "[coach.system_prompt]")
        self.assertEqual(hangul_strings([named["template"], named["status"], named["verification"],
                                         captured["system"]]), [])


def _fake_factsheet_for_api(_engines, _node, _budget, *, counterfactual_move=None):
    async def build():
        return _sheet()
    return build()


class DevPromptCaptureTest(unittest.TestCase):
    QUESTION = "왜 나빠?"

    def open(self, *, dev: bool) -> TestClient:
        client, self.session_id = H.open_chat(self, dev=dev, factsheet=_fake_factsheet_for_api)
        return client

    def setUp(self) -> None:
        L._reset_for_tests()
        self.addCleanup(L._reset_for_tests)
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop(L.ENV_VAR, None)                  # look at the default locale's (en) prompt
        sim.clear()
        sim.update(fake_llm={"enabled": True, "ttft_ms": 0, "gap_ms": 0, "fail_after": 0, "chunk_chars": 0})
        self.addCleanup(sim.clear)

    def test_the_fake_llm_path_keeps_the_exact_prompt(self):
        client = self.open(dev=True)
        self.assertIsNone(client.post("/api/dev/sim", json={}).json()["last_prompt"])
        with mock.patch.object(chat_routes, "get_llm", side_effect=AssertionError("LLM을 불렀다")):
            r = client.post(f"/api/chat/sessions/{self.session_id}/messages", json={"text": self.QUESTION})
        self.assertEqual(r.status_code, 200)
        captured = client.post("/api/dev/sim", json={}).json()["last_prompt"]
        want = P.build_messages([], _sheet(), self.QUESTION, "en")
        self.assertEqual(captured["locale"], "en")
        self.assertEqual(captured["system"], P.system_prompt("en"))
        self.assertEqual(captured["messages"], [{"role": m.role, "content": m.content} for m in want])
        self.assertEqual(sim.last_prompt(), captured)
        sim.clear()
        self.assertIsNone(client.post("/api/dev/sim", json={}).json()["last_prompt"])

    def test_there_is_no_capture_without_dev_tools(self):
        client = self.open(dev=False)
        with mock.patch.object(chat_routes, "get_llm", side_effect=LLMError("no provider")):
            client.post(f"/api/chat/sessions/{self.session_id}/messages", json={"text": self.QUESTION})
        self.assertEqual(client.get("/api/dev/perf").status_code, 404)
        self.assertIsNone(sim.last_prompt())


if __name__ == "__main__":
    unittest.main()

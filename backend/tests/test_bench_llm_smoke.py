"""`scripts/bench/llm_smoke.py`: the default output stays out of the tracked tree, and a provider that cannot be built
is recorded instead of crashing. No network, no LLM."""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from chess_tutor.config import REPO_ROOT, private_root
from chess_tutor.llm.base import LLM, Chunk, LLMError

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "bench"))
smoke = importlib.import_module("llm_smoke")


class OneAnswer(LLM):
    provider = "fake"

    def stream(self, system, messages, **kwargs):
        yield "unused"

    def stream_events(self, system, messages, **kwargs):
        yield Chunk("thinking", "hm")
        yield Chunk("text", "Two ")
        yield Chunk("text", "pawns.")
        self.usage = {"input_tokens": 30, "output_tokens": 5, "cut": False}


class LlmSmokeTests(unittest.TestCase):
    def run_smoke(self, get_llm, *argv) -> tuple[dict, Path]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name) / "smoke.json"
        with mock.patch("chess_tutor.llm.get_llm", get_llm), mock.patch.object(smoke, "utf8_stdout"), \
                contextlib.redirect_stdout(io.StringIO()):
            record = smoke.main([*argv, "--out", str(out)])
        return record, out

    def test_default_output_is_private_not_the_published_file(self):
        out = smoke.parse_args([]).out
        self.assertEqual(out, private_root() / "bench" / "llm_smoke.json")
        self.assertNotEqual(out.resolve(), (REPO_ROOT / "docs" / "bench" / "llm_smoke.json").resolve())

    def test_setup_error_is_recorded(self):
        def broken(provider, model):
            raise LLMError("llm.needs_key", provider="anthropic", var="ANTHROPIC_API_KEY")

        record, out = self.run_smoke(broken, "--provider", "anthropic", "--model", "claude-haiku-5-5")
        self.assertEqual(record["status"], "error")
        self.assertIn("LLMError", record["error"])
        self.assertEqual(record["provider"], "anthropic:claude-haiku-5-5")
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["status"], "error")

    def test_answer_usage_and_thinking_are_recorded(self):
        record, _ = self.run_smoke(lambda provider, model: OneAnswer("m"))
        self.assertEqual((record["status"], record["answer"], record["chunks"]), ("ok", "Two pawns.", 2))
        self.assertEqual(record["thinking_chars"], 2)
        self.assertEqual(record["usage"]["output_tokens"], 5)


if __name__ == "__main__":
    unittest.main()

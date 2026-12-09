"""`scripts/bench/llm_compare.py` scoring and summary with a fake LLM: no network, no engine."""
from __future__ import annotations

import importlib
import json
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from chess_tutor.llm.base import LLM, Chunk

from tests import llm_sheets

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "bench"))
compare = importlib.import_module("llm_compare")

GOOD = "Qxf3 lost material: White answers Rxe7+. Bd4 was the best move."
BAD = "Qxf3 lost material. Qa1 was better."          # Qa1 is not playable here


class FakeLLM(LLM):
    """Answers in order; `usages[i]` becomes `usage` after answer i. `log_cut` logs the providers' length warning."""
    provider = "fake"

    def __init__(self, answers, usages=None, *, think: str = "", log_cut: bool = False):
        super().__init__("fake-model")
        self.answers, self.usages, self.think_text, self.log_cut = list(answers), list(usages or []), think, log_cut
        self.calls = 0

    def stream(self, system, messages, *, temperature=None, max_tokens=None):
        yield from (c.text for c in self.stream_events(system, messages) if c.kind == "text")

    def stream_events(self, system, messages, **kwargs):
        i = self.calls
        self.calls += 1
        self.usage = None
        if self.think_text:
            yield Chunk("thinking", self.think_text)
        for word in self.answers[i % len(self.answers)].split(" "):
            yield Chunk("text", word + " ")
        if self.log_cut:
            logging.getLogger("chess_tutor.llm.fake").warning("fake answer was cut at the length cap")
        if i < len(self.usages):
            self.usage = self.usages[i]


def run(llm, rounds=1, n=2, cap_s=1e9):
    sheet = llm_sheets.evergreen_qxf3()
    positions = [{"id": f"p{i}", "label": "blunder", "kind": "tactical"} for i in range(n)]
    sheets = {p["id"]: sheet for p in positions}
    result = compare.run_config(llm, {"model": "fake-model", "think": "off", "num_ctx": None}, positions, sheets,
                                rounds=rounds, locale="en", question="Why was it bad?", temperature=0.3,
                                max_tokens=700, cap_s=cap_s)
    return result, positions


class LlmCompareTests(unittest.TestCase):
    def test_sample_is_fixed_and_skips_unreadable_entries(self):
        good = {"fen": llm_sheets.evergreen_qxf3()["context"]["fen"], "played": "Qxf3"}
        entries = [{"fen": "not a fen", "played": "e4"}, {**good, "played": "Ke1"}, good]
        first = compare.sample_positions(entries, 5, seed=1)
        self.assertEqual([p["played"] for p in first], ["Qxf3"])
        self.assertEqual(first, compare.sample_positions(entries, 5, seed=1))

    def test_rows_carry_timing_tokens_and_violations(self):
        usage = {"input_tokens": 2000, "output_tokens": 50, "cut": False, "decode_s": 2.0}
        result, _ = run(FakeLLM([GOOD, BAD], [usage, {**usage, "cut": True}], think="hmm"))
        good, bad = result["rows"]
        self.assertEqual((good["cold"], bad["cold"]), (True, False))
        self.assertEqual(good["violations"], 0)
        self.assertGreaterEqual(bad["violations"], 1)
        self.assertEqual((good["cut"], bad["cut"]), (False, True))
        self.assertEqual(good["tokens_per_s"], 25.0)
        self.assertEqual(good["thinking_chars"], 3)
        self.assertLessEqual(good["first_event_s"], good["ttft_s"])

    def test_length_warning_counts_as_cut_without_usage(self):
        result, _ = run(FakeLLM([GOOD], log_cut=True), n=1)
        self.assertTrue(result["rows"][0]["cut"])
        self.assertIsNone(result["rows"][0]["output_tokens"])

    def test_summary_aggregates_without_positions_or_answers(self):
        result, positions = run(FakeLLM([GOOD, BAD]), rounds=2)
        summary = compare.summarize({"provider": "fake"}, [result], positions)
        config = summary["configs"][0]
        self.assertEqual(config["calls"], 4)
        self.assertEqual(config["verify_pass_rate"], 0.5)
        self.assertEqual(config["cut_rate"], 0.0)
        self.assertEqual(summary["position_mix"], {"blunder/tactical": 2})
        text = json.dumps(summary)
        for leaked in ("Qxf3 lost", "p0", llm_sheets.evergreen_qxf3()["context"]["fen"]):
            self.assertNotIn(leaked, text)

    def test_priced_models_get_a_cost_per_answer(self):
        self.assertEqual(compare.usd("claude-haiku-5-5", 2000, 400), 0.0004)
        self.assertEqual(compare.usd("claude-haiku-4-5", 2000, 400), 0.004)
        self.assertIsNone(compare.usd("gemma4:e4b-it-qat", 2000, 400))
        self.assertIsNone(compare.usd("claude-haiku-5-5", None, 400))
        result, positions = run(FakeLLM([GOOD]), rounds=1)
        for row, usd in zip(result["rows"], (0.0004, 0.0006)):
            row["usd"] = usd
        config = compare.summarize({"provider": "anthropic"}, [result], positions)["configs"][0]
        self.assertEqual((config["usd_per_answer_median"], config["usd_total"]), (0.0005, 0.001))

    def test_stored_key_is_read_without_writing(self):
        from chess_tutor.settings import reset_settings

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        (folder / "secrets.json").write_text(json.dumps({"v": 1, "keys": {"anthropic": "plain:sk-ant-test-0000"}}),
                                             encoding="utf-8")
        with mock.patch.dict(os.environ, {"CHESS_TUTOR_DB": str(folder / "tutor.db"), "ANTHROPIC_API_KEY": ""}), \
                mock.patch("chess_tutor.app_settings.load_env"):
            reset_settings()
            try:
                self.assertEqual(compare.stored_key("anthropic"), "sk-ant-test-0000")
                self.assertIsNone(compare.stored_key("ollama"))
                self.assertIsNone(compare.stored_key("groq"))
            finally:
                reset_settings()
        self.assertEqual([p.name for p in folder.iterdir()], ["secrets.json"])

    def test_projected_overrun_stops_the_configuration(self):
        result, _ = run(FakeLLM([GOOD]), rounds=2, cap_s=0.0)
        self.assertEqual(len(result["rows"]), 1)
        self.assertIn("cap", result["stopped_early"])
        self.assertIn("cap", compare.summarize_config(result)["stopped_early"])


if __name__ == "__main__":
    unittest.main()

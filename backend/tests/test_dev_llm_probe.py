"""When `llm_probe` exceeds its budget, does that call's stream stop too? No real LLM is called (fake provider)."""
from __future__ import annotations

import asyncio
import threading
import time
import unittest
from unittest import mock

from chess_tutor.dev import experiments


class _SlowLLM:
    """Provider that sends a chunk every 2.5 s and never ends on its own."""
    provider = "fake"
    model = "slow"

    def __init__(self) -> None:
        self.returned = threading.Event()

    def stream(self, system, messages, *, temperature=None, max_tokens=None):
        try:
            while True:
                yield "첫"
                time.sleep(2.5)
        finally:
            self.returned.set()


class LlmProbeBudgetTest(unittest.TestCase):
    def test_budget_hit_aborts_the_stream(self):
        llm = _SlowLLM()
        with mock.patch("chess_tutor.llm.get_llm", return_value=llm):
            result = asyncio.run(experiments.llm_probe(confirm=True, budget_s=1.0))
        self.assertTrue(result["budget_hit"])
        self.assertEqual(result["chunks"], 1)
        self.assertTrue(llm.returned.wait(4.0), "예산을 넘긴 뒤에도 스트림이 계속 돌았다")


if __name__ == "__main__":
    unittest.main()

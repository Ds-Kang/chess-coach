"""Coach prompt golden snapshots. No engine, DB or LLM.

The system prompt and every `build_messages` result for each frozen sheet must equal the fixtures of `tests/prompt_golden.py`
to the byte; rewrite with `python -m tests.prompt_golden --write` (`--locale en --write` for the English snapshot) only on purpose.
"""
from __future__ import annotations

import json
import re
import unittest

from tests import prompt_golden as PG
from tests.source_scan import HANGUL


class PromptGoldenTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = PG.load_fixture()

    def test_system_prompt_is_byte_identical(self):
        self.assertEqual(PG.system_prompt(), self.fixture["system"])

    def test_messages_are_byte_identical(self):
        built = PG.build(self.fixture["composed_sheets"])
        self.assertEqual(sorted(built["cases"]), sorted(self.fixture["cases"]))
        for name, want in self.fixture["cases"].items():
            with self.subTest(case=name):
                self.assertEqual(PG.dump(built["cases"][name]), PG.dump(want))

    def test_the_corpus_covers_what_the_issue_asks(self):
        """Covers my and the opponent's moves, a game as Black, a saved draw, a finished game, weakness and motif facts
        and a counterfactual."""
        facts = {name: PG.facts(case) for name, case in self.fixture["cases"].items()}
        context = [f["context"] for f in facts.values()]
        self.assertTrue(any(c.get("mover_is_viewer") is True for c in context))
        self.assertTrue(any(c.get("mover_is_viewer") is False for c in context))
        self.assertTrue(any(c.get("mover_color") == "black" for c in context))
        reasons = {f["engine"].get("no_recommendation") for f in facts.values()}
        self.assertLessEqual({"saved_draw", "terminal", "played_best", "played_equal"}, reasons)
        self.assertTrue(any(f.get("counterfactual") for f in facts.values()))
        tactics = [f["tactics"][which] for f in facts.values() for which in ("refutation", "missed")
                   if isinstance(f["tactics"].get(which), dict)]
        for key in ("sentence", "habit", "note", "name"):
            with self.subTest(tactics=key):
                self.assertTrue(any(key in t for t in tactics))
        self.assertTrue(any(f["positional"]["items"] for f in facts.values()))
        judgements = [f["engine"]["judgement"] for f in facts.values() if f["engine"].get("judgement")]
        for key in ("best_set_note", "_score_note", "drop_text", "honesty_text"):
            with self.subTest(judgement=key):
                self.assertTrue(any(key in j for j in judgements))
        self.assertTrue(any(len(case["messages"]) > 1 for case in self.fixture["cases"].values()))


class EnglishPromptGoldenTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = PG.load_fixture("en")

    def test_system_prompt_is_byte_identical(self):
        self.assertEqual(PG.system_prompt("en"), self.fixture["system"])

    def test_messages_are_byte_identical(self):
        built = PG.build(self.fixture["composed_sheets"], "en")
        self.assertEqual(sorted(built["cases"]), sorted(self.fixture["cases"]))
        for name, want in self.fixture["cases"].items():
            with self.subTest(case=name):
                self.assertEqual(PG.dump(built["cases"][name]), PG.dump(want))

    def test_the_same_cases_as_the_korean_snapshot(self):
        self.assertEqual(sorted(self.fixture["cases"]), sorted(PG.load_fixture("ko")["cases"]))

    def test_no_hangul_in_the_english_prompt(self):
        """System prompt, FACTS and the composed sheets are English: no Korean byte goes to the coach."""
        self.assertIsNone(HANGUL.search(self.fixture["system"]))
        for name, case in self.fixture["cases"].items():
            with self.subTest(case=name):
                self.assertIsNone(HANGUL.search(json.dumps(case["messages"], ensure_ascii=False)))
        self.assertIsNone(HANGUL.search(json.dumps(self.fixture["composed_sheets"], ensure_ascii=False)))

    def test_the_prompt_keeps_the_korean_structure(self):
        """Same eleven rules in the same order, and the FACTS keep the same keys."""
        rules = re.findall(r"^(\d+)\. ", self.fixture["system"], re.MULTILINE)
        ko_rules = re.findall(r"^(\d+)\. ", PG.load_fixture("ko")["system"], re.MULTILINE)
        self.assertEqual(rules, ko_rules)
        self.assertEqual(rules, [str(n) for n in range(1, 12)])
        ko = PG.load_fixture("ko")["cases"]
        for name, case in self.fixture["cases"].items():
            with self.subTest(case=name):
                self.assertEqual(_keys(PG.facts(case)), _keys(PG.facts(ko[name])))


def _keys(node):
    """The key structure of a FACTS object (dict keys at every depth, list shapes), without the values. The keys of
    `material.counts` are piece names, so they are the one localised key set and are left out."""
    if isinstance(node, dict):
        return {k: (None if k == "counts" else _keys(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [_keys(v) for v in node]
    return None


if __name__ == "__main__":
    unittest.main()

"""Analysis-core text golden snapshots: for every input table in `tests/core_strings.py`, labels, honesty instructions,
feature texts and piece names must equal `tests/fixtures/core_strings.json` to the byte.
Rewrite with `python -m tests.core_strings --write` only for intended changes.
"""
from __future__ import annotations

import json
import unittest

from tests import core_strings as CS


class CoreStringsGoldenTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.frozen = json.loads(CS.FIXTURE.read_text(encoding="utf-8"))
        cls.actual = CS.build()

    def test_every_case_is_frozen(self):
        self.assertEqual({s: sorted(c) for s, c in self.actual.items()},
                         {s: sorted(c) for s, c in self.frozen.items()})

    def test_output_is_byte_identical(self):
        for section, cases in self.frozen.items():
            for name, want in cases.items():
                with self.subTest(section=section, case=name):
                    self.assertEqual(json.dumps(self.actual[section][name], ensure_ascii=False),
                                     json.dumps(want, ensure_ascii=False))

    def test_fixture_is_canonical(self):
        self.assertEqual(CS.FIXTURE.read_text(encoding="utf-8"), CS.dump(self.frozen))

    def test_every_label_and_honesty_branch_is_covered(self):
        judgements = self.frozen["judgements"].values()
        self.assertEqual({j["label"] for j in judgements}, {"ok", "inaccuracy", "mistake", "blunder", "unjudged"})
        self.assertEqual({j["label_text"] for j in judgements}, set(self.frozen["texts"]["LABEL_KO"].values()))
        # The negative-drop branch is always in the best set when judged (drop < 0.2), so only a direct `honesty`
        # call reaches it.
        honesty = " ".join(j["honesty_text"] for j in judgements) + json.dumps(self.frozen["texts"], ensure_ascii=False)
        for phrase in ("단정하지 말 것", "최선수 묶음", "못하지 않다", "차이가 작다", "떨어져", "이미 이긴", "이미 진",
                       "M3", "−M3", "오프닝 이론", "그래도 평가가", "오프닝 이론에 있는 수이기도 하다", "알려진 오프닝",
                       "이미 승부가 기운"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, honesty)


if __name__ == "__main__":
    unittest.main()

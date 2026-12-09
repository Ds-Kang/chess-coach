"""Golden snapshots of API error and import-phase texts. No engine, network or LLM.

`tests/message_golden.py` collects error bodies, SSE `error` events, chat `status` `note`, import phases and errors,
job errors and phase number formats; the result must equal `tests/fixtures/message_golden.json` byte for byte. Rewrite
with `python -m tests.message_golden --write` only for intended changes.
"""
from __future__ import annotations

import json
import unittest

from tests import message_golden as MG


class MessageGoldenTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.frozen = json.loads(MG.FIXTURE.read_text(encoding="utf-8"))
        cls.actual = MG.build()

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
        self.assertEqual(MG.FIXTURE.read_text(encoding="utf-8"), MG.dump(self.frozen))

    def test_every_import_outcome_and_phase_is_covered(self):
        imports = self.frozen["imports"]
        self.assertEqual({run["state"] for name, run in imports.items() if isinstance(run, dict) and "state" in run},
                         {"done", "failed", "cancelled"})
        phases = {event[1] for run in imports.values() if isinstance(run, dict)
                  for event in run.get("events", []) if event[0] != "error"}
        self.assertEqual(phases, {"stream", "archives", "months", "finish"})
        codes = {run["error"]["code"] for run in imports.values() if isinstance(run, dict) and run.get("error")}
        self.assertEqual(codes, {"user_not_found", "rate_limited", "upstream", "network", "internal"})


if __name__ == "__main__":
    unittest.main()

"""English card golden snapshots: `tests/fixtures/card_golden_en/<case>.json` freezes, per card-corpus case, a sheet built
under `en` and the English pack's output (byte-identical). Regenerate only on purpose, from `backend/`:
`python -m tests.card_corpus --locale en [--write [--keep-sheets]]`.
"""
from __future__ import annotations

import json
import unittest

from tests import card_corpus as CC
from tests.source_scan import HANGUL


class EnglishCardGoldenTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixtures = {name: CC.load_fixture(name, "en") for name in CC.fixture_names("en")}
        cls.pack = CC.pack_for("en")

    def test_every_case_has_an_english_fixture(self):
        self.assertEqual(sorted(c.name for c in CC.CASES), sorted(self.fixtures))
        self.assertEqual(sorted(self.fixtures), CC.fixture_names("ko"))

    def test_output_is_byte_identical(self):
        for name, fixture in self.fixtures.items():
            actual = CC.outputs(fixture["sheet"], self.pack)
            for part, want in fixture["out"].items():
                with self.subTest(case=name, part=part):
                    self.assertEqual(CC.dump(actual[part]), CC.dump(want))

    def test_fixture_files_are_canonical(self):
        for name, fixture in self.fixtures.items():
            with self.subTest(case=name):
                self.assertEqual(CC.fixture_path(name, "en").read_text(encoding="utf-8"), CC.dump_fixture(fixture))

    def test_no_hangul_in_the_english_sheets_and_outputs(self):
        """The sheets were built under `en` and the output is the English pack's: no Korean anywhere."""
        for name, fixture in self.fixtures.items():
            with self.subTest(case=name):
                for part in ("sheet", "out"):
                    text = json.dumps(fixture[part], ensure_ascii=False)
                    self.assertIsNone(HANGUL.search(text), part)

    def test_the_english_sheets_differ_from_the_korean_only_in_text(self):
        """Same plans: the English and the Korean fact lines have the same kinds, squares, moves and board blocks."""
        for name, fixture in self.fixtures.items():
            ko = CC.load_fixture(name, "ko")
            with self.subTest(case=name):
                self.assertEqual([CC.neutral_line(line) for line in fixture["out"]["fact_lines"]],
                                 [CC.neutral_line(line) for line in ko["out"]["fact_lines"]])
                self.assertEqual(fixture["out"]["template"]["source"], "render_en")

    def test_answers_fit_the_english_window(self):
        """The template answer never passes `ANSWER_MAX` (a cut answer ends in "…"). An answer below `ANSWER_MIN` is short
        because its sheet has little to say: it carries every piece of evidence that fits (no filler pads it)."""
        render = CC.renderer_module(self.pack)
        answers = [f["out"]["answer"] for f in self.fixtures.values()]
        self.assertTrue(all(len(a) <= render.ANSWER_MAX for a in answers))
        self.assertTrue(all(a.endswith("…") for a in answers if len(a) == render.ANSWER_MAX))
        self.assertTrue(any(len(a) == render.ANSWER_MAX and a.endswith("…") for a in answers))   # the cut path runs
        # Short answers keep all their evidence (`fit_answer`, `test_card_select`).
        self.assertTrue(any(render.ANSWER_MIN <= len(a) for a in answers))

    def test_every_motif_principle_and_threat_kind_is_said(self):
        render = CC.renderer_module(self.pack)
        said = " ".join(line["text"] for f in self.fixtures.values() for line in f["out"]["fact_lines"])
        said += " ".join(f["out"]["answer"] for f in self.fixtures.values())
        habits = {f["out"]["coach_facts"]["tactics"]["refutation"].get("habit") for f in self.fixtures.values()
                  if isinstance(f["out"]["coach_facts"]["tactics"]["refutation"], dict)}
        for key, text in render.PRINCIPLE_BY_MOTIF.items():
            with self.subTest(principle=key):
                self.assertIn(text, habits)
        for kind, text in render.KIND_EN.items():
            with self.subTest(kind=kind):
                self.assertIn(text, said)
        names = {line["motif"]["name"] for f in self.fixtures.values() for line in f["out"]["fact_lines"]
                 if line.get("motif")}
        self.assertEqual(names, {m["name"] for m in render.MOTIF_EN.values()} | {"double check"})
        tags = {line["positional"]["tag"] for f in self.fixtures.values() for line in f["out"]["fact_lines"]
                if line.get("positional")}
        self.assertEqual(tags, {"Your weakness", "Opponent's weakness", "Your strength", "Opponent's strength"})


if __name__ == "__main__":
    unittest.main()

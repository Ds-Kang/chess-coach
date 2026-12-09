"""Verifier golden snapshots. No engine, DB or LLM.

Every frozen answer's `llm/verify.verify` result (issue kinds, tokens, `detail` texts) must equal the frozen one to the
byte; corpus in `tests/verify_golden.py`, rewrite with `python -m tests.verify_golden --write` only on purpose. The English
snapshot (`tests/verify_golden_en.py`, `--write` likewise) also needs every issue kind reachable and no Korean in results."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import verify_golden as VG
from tests import verify_golden_en as VE
from tests.source_scan import HANGUL


class VerifyGoldenTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = VG.load_fixture()

    def test_results_are_byte_identical(self):
        sheets = self.fixture["sheets"]
        for index, case in enumerate(self.fixture["cases"]):
            with self.subTest(case=index, text=VG.case_text(case)[:60]):
                self.assertEqual(VG.dump(VG.run_case(case, sheets)), VG.dump(case["out"]))

    def test_every_issue_kind_is_frozen(self):
        kinds = {issue["kind"] for case in self.fixture["cases"] for issue in case["out"]["issues"]}
        self.assertEqual(kinds, set(VG.KINDS))

    def test_the_corpus_has_all_three_sources(self):
        sources = {case["source"] for case in self.fixture["cases"]}
        self.assertEqual(sources, {"harvest", "card", "composed"})
        self.assertTrue(any(case["out"]["ok"] for case in self.fixture["cases"]))      # correct answers are frozen too

    def test_write_keeps_the_content_and_uses_lf(self):
        """`--write` on an unchanged corpus rewrites the same JSON with LF line ends (no CRLF on Windows)."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "verify_golden.json"
            path.write_bytes(VG.FIXTURE.read_bytes())
            with mock.patch.object(VG, "FIXTURE", path), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(VG.main(["--write"]), 0)
            data = path.read_bytes()
        self.assertNotIn(b"\r\n", data)
        self.assertEqual(json.loads(data), self.fixture)


class EnglishVerifyGoldenTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = VE.load_fixture()

    def test_results_are_byte_identical(self):
        sheets = self.fixture["sheets"]
        for index, case in enumerate(self.fixture["cases"]):
            with self.subTest(case=index, text=VE.case_text(case)[:60]):
                self.assertEqual(VE.dump(VE.run_case(case, sheets)), VE.dump(case["out"]))

    def test_the_inputs_are_the_corpus(self):
        """The frozen inputs are what `rows()` builds now (no stale or hand-edited case)."""
        sheets, cases = VE.rows()
        self.assertEqual(VE.dump(dict(sorted(sheets.items()))), VE.dump(self.fixture["sheets"]))
        self.assertEqual([VE.dump({k: v for k, v in c.items() if k != "out"}) for c in self.fixture["cases"]],
                         [VE.dump(c) for c in cases])

    def test_every_issue_kind_is_reachable_and_has_a_passing_answer(self):
        composed = [c for c in self.fixture["cases"] if c["source"] == "composed"]
        for kind in VE.KINDS:
            mine = [c for c in composed if c["check"] == kind]
            flagged = [c for c in mine if kind in {i["kind"] for i in c["out"]["issues"]}]
            with self.subTest(kind=kind):
                self.assertTrue(flagged, "no English answer flags it")
                self.assertTrue(len(flagged) < len(mine), "no English answer passes it")

    def test_the_corpus_has_a_black_game_an_opponent_ply_and_an_unknown_owner(self):
        contexts = []
        for case in self.fixture["cases"]:
            contexts.append(VE.resolve(case["sheet"], self.fixture["sheets"]).get("context") or {})
        self.assertTrue(any(c.get("viewer_color") == "black" for c in contexts))
        self.assertTrue(any(c.get("mover_is_viewer") is False for c in contexts))
        self.assertTrue(any(c.get("viewer_known") is False for c in contexts))
        self.assertEqual({c["source"] for c in self.fixture["cases"]}, {"card", "composed"})

    def test_no_hangul_in_the_english_results(self):
        for case in self.fixture["cases"]:
            if case["sheet"].startswith("llm:"):
                continue       # the shared `llm_sheets` sheets were built in Korean; their own words are not used
            with self.subTest(text=VE.case_text(case)[:60]):
                self.assertIsNone(HANGUL.search(json.dumps(case["out"], ensure_ascii=False)))
        for case in self.fixture["cases"]:
            for issue in case["out"]["issues"]:
                self.assertIsNone(HANGUL.search(issue["detail"]), issue)

    def test_english_cards_are_not_flagged_more_than_korean_cards(self):
        """The English card texts read with the English lexicon get no more warnings than the Korean ones do."""
        en = sum(bool(c["out"]["issues"]) for c in self.fixture["cases"] if c.get("card_text") == "as_is")
        ko = sum(bool(c["out"]["issues"]) for c in VG.load_fixture()["cases"] if c.get("card_text") == "as_is")
        self.assertLessEqual(en, ko)


if __name__ == "__main__":
    unittest.main()

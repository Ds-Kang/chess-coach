"""Card golden snapshots: for every frozen sheet in `tests/fixtures/card_golden/*.json`, the Korean renderer's output
(fact-panel lines, `render_answer`, the `template` event, coach FACTS) must equal the frozen one to the byte. Cases are in
`tests/card_corpus.py`; regenerate only for intended changes (from `backend/`): `python -m tests.card_corpus [--write
[--keep-sheets]] [--coverage]`, then explain every changed line of `git diff tests/fixtures/card_golden` in the PR.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests import card_corpus as CC

LINE_KINDS = {
    "honesty", "judgement", "why", "motif", "motif_missed", "positional", "best", "alternatives",
    "threat", "threat_prevented", "threat_defused", "threat_allowed", "threat_after",
    "hanging", "mate_threat", "pin", "feature", "delta", "plan", "width",
}
"""Every line kind the renderer emits, checked against `"kind": "…"` in the renderer source."""


class CardGoldenTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixtures = {name: CC.load_fixture(name) for name in CC.fixture_names()}

    def test_every_case_has_a_fixture_and_every_fixture_a_case(self):
        self.assertEqual(sorted(c.name for c in CC.CASES), sorted(self.fixtures))
        self.assertGreaterEqual(len(self.fixtures), 50)

    def test_output_is_byte_identical(self):
        pack = CC.ko_pack()
        for name, fixture in self.fixtures.items():
            actual = CC.outputs(fixture["sheet"], pack)
            for part, want in fixture["out"].items():
                with self.subTest(case=name, part=part):
                    self.assertEqual(CC.dump(actual[part]), CC.dump(want))

    def test_fixture_files_are_canonical(self):
        """Files are exactly `dump` output (no hand edits). A rebuild gives the same bytes."""
        for name, fixture in self.fixtures.items():
            with self.subTest(case=name):
                self.assertEqual(CC.fixture_path(name).read_text(encoding="utf-8"), CC.dump_fixture(fixture))

    # Corpus coverage
    def _lines(self):
        for fixture in self.fixtures.values():
            yield from fixture["out"]["fact_lines"]

    def test_every_line_kind_is_covered(self):
        self.assertEqual({line["kind"] for line in self._lines()}, LINE_KINDS)
        # The selection layer (`card/select.py`) sets the line kinds. The four set outside `line("kind", …)`
        # are added separately.
        from chess_tutor.card import select
        self.assertEqual(set(select.LINE_KINDS), LINE_KINDS)
        source = Path(select.__file__).read_text(encoding="utf-8")
        in_source = set(re.findall(r'\bline\(\s*"(\w+)"', source)) | {"motif", "motif_missed", "threat_allowed",
                                                                     "threat_after"}
        self.assertLessEqual(in_source, LINE_KINDS, "렌더러에 새 줄 종류가 생겼다 — 말뭉치에 사례를 더한다")

    def test_every_motif_is_said_both_ways(self):
        pack = CC.renderer_module()
        refuted = {line["motif"]["key"] for line in self._lines() if line["kind"] == "motif"}
        missed = {line["motif"]["key"] for line in self._lines() if line["kind"] == "motif_missed"}
        self.assertEqual(refuted | missed, set(pack.MOTIF_KO))
        # Refuted and missed sentences differ. Every motif is checked as refuted except mate, recapture_allows_mate and
        # hanging, and as missed except mate.
        self.assertLessEqual(set(pack.MOTIF_KO) - {"mate", "recapture_allows_mate", "hanging"}, refuted)
        self.assertLessEqual(set(pack.MOTIF_KO) - {"mate"}, missed)

    def test_hanging_subtypes_and_abstentions_are_covered(self):
        refutations = [f["sheet"]["tactics"]["refutation"] for f in self.fixtures.values()
                       if isinstance((f["sheet"].get("tactics") or {}).get("refutation"), dict)]
        missed = [f["sheet"]["tactics"]["missed"] for f in self.fixtures.values()
                  if isinstance((f["sheet"].get("tactics") or {}).get("missed"), dict)]
        self.assertEqual({r.get("sub") for r in refutations if r.get("motif") == "hanging"},
                         {"moved_into_attack", "ignored_threat", "defender_moved_away", "line_opened", None})
        whys = {r.get("why") for r in refutations + missed if r.get("motif") == "none"}
        self.assertLessEqual({"no_material", "not_the_difference", "same_capture_played"}, whys)

    def test_every_positional_kind_tag_and_glyph_is_covered(self):
        from chess_tutor.card.select import POSITIONAL_KINDS
        items = [line["positional"] for line in self._lines() if line["kind"] == "positional"]
        self.assertEqual({it["key"] for it in items}, set(POSITIONAL_KINDS))
        self.assertEqual({it["tag"] for it in items}, {"내 약점", "상대 약점", "내 강점", "상대 강점"})
        self.assertEqual({it["semantic"] for it in items}, {"best", "threat"})
        self.assertEqual({it["basis"] for it in items}, {"before", "after_played"})
        marks = {m["mark"] for it in items for m in it["marks"]}
        self.assertEqual(marks, {"weak_point", "key_square", "passed_path", "open_file"})

    def test_every_principle_is_said(self):
        """The one-line principle goes to the template answer and coach FACTS (`habit`). A hanging piece from an ignored
        threat leads the answer with the "look at what the opponent threatens first" principle, so it is checked on the
        coach side only."""
        pack = CC.renderer_module()
        answers = " ".join(f["out"]["answer"] for f in self.fixtures.values())
        habits = {f["out"]["coach_facts"]["tactics"]["refutation"].get("habit") for f in self.fixtures.values()
                  if isinstance(f["out"]["coach_facts"]["tactics"]["refutation"], dict)}
        for key, text in pack.PRINCIPLE_BY_MOTIF.items():
            with self.subTest(principle=key):
                self.assertIn(text, habits)
                if key != "hanging_ignored_threat":
                    self.assertIn(text, answers)
        for text in ("원칙: 수를 고르기 전에 상대가 노리는 수부터", "원칙: 기물을 공짜로 내주지 않아요",
                     "원칙: 체크·잡기·위협 같은 강제수를", "원칙: 괜찮은 수가 하나뿐일 때는", "원칙: 조용한 포지션에서는"):
            with self.subTest(principle=text):
                self.assertIn(text, answers)

    def test_every_threat_kind_name_is_said(self):
        """A threat without a piece name is said by its kind name (`KIND_KO`); every name in the table appears somewhere."""
        pack = CC.renderer_module()
        said = " ".join(line["text"] for line in self._lines())
        said += " ".join(f["out"]["answer"] for f in self.fixtures.values())
        for kind, text in pack.KIND_KO.items():
            with self.subTest(kind=kind):
                self.assertIn(text, said)
        self.assertIn("두 개를 동시에 노리는 수", said)        # KIND_KO["fork"] verbatim

    def test_answer_length_paths_are_covered(self):
        """The template answer is fitted to 200–350 characters; one case takes the defensive path that cuts at 350."""
        pack = CC.renderer_module()
        answers = [f["out"]["answer"] for f in self.fixtures.values()]
        self.assertTrue(any(len(a) == pack.ANSWER_MAX and a.endswith("…") for a in answers))
        self.assertTrue(all(len(a) <= pack.ANSWER_MAX for a in answers))

    def test_both_perspectives_and_unknown_viewer_are_covered(self):
        contexts = [f["sheet"].get("context") or {} for f in self.fixtures.values()]
        self.assertEqual({c.get("mover_is_viewer") for c in contexts if c}, {True, False})
        self.assertIn(False, {c.get("viewer_known") for c in contexts})
        self.assertEqual({c.get("my_color") for c in contexts if c.get("my_color")}, {"white", "black"})
        self.assertTrue(any((c.get("clock") or {}).get("my_remaining_s") for c in contexts))

    def test_renderer_does_not_change_the_sheet(self):
        pack = CC.ko_pack()
        for name, fixture in self.fixtures.items():
            with self.subTest(case=name):
                sheet = fixture["sheet"]
                before = CC.dump(sheet)
                pack.render_fact_lines(sheet)
                pack.render_answer(sheet)
                self.assertEqual(CC.dump(sheet), before)


if __name__ == "__main__":
    unittest.main()

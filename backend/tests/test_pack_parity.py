"""Pack parity: is the English pack complete, and does every other pack (`locales.available()`) fit its shape where it
translates? No engine, DB or LLM.

A new pack joins these checks without editing this file; keys are extracted from the code, not written by hand. English
(`FALLBACK_LOCALE`) has every `OPTIONAL` part and every key of `MESSAGE_KEYS`. Another pack may leave out messages (each
is English then), its card or its lexicon, but what it has must fit: only known message keys with exactly the declared
parameters, a card and a lexicon either whole or absent. Through the registry every pack then renders core texts for
every key the core emits, coach texts, and every card sentence key with the same line shapes whatever the pack."""
from __future__ import annotations

import importlib
import re
import string
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import chess

import chess_tutor.locales as L
from chess_tutor.analysis import features as F
from chess_tutor.analysis import severity as SV
from chess_tutor.card import select as S
from chess_tutor.llm.coach_prompt import trim_facts
from chess_tutor.locales.message_keys import MESSAGE_KEYS
from tests import card_corpus as CC
from tests import core_strings as CS
from tests.message_samples import SAMPLE

PACKS = L.available()
"""Packs to check; new packs are picked up automatically."""


def _packs():
    """Each pack as the registry serves it (what a pack leaves out filled from English)."""
    for tag in PACKS:
        pack = L.get_pack(tag)
        yield tag, pack


def _modules():
    """Each pack module as written."""
    for tag in PACKS:
        yield tag, importlib.import_module(f"{L.__name__}.{tag}")


class _Recorder:
    """Records the arguments the core passes to the hooks (the text is the arguments written out — piece names must
    differ so `material.counts` does not collide)."""

    def __init__(self) -> None:
        self.calls: dict[str, list[tuple]] = {}

    def __getattr__(self, name: str):
        def record(*args, **kwargs):
            self.calls.setdefault(name, []).append((args, kwargs))
            return f"{name}:{args!r}:{kwargs!r}"
        return record


def core_calls() -> dict[str, list[tuple]]:
    """Runs the real core (judgements, features, comparison table: the cases of `tests/core_strings.py` plus allowing
    the opponent's claimed draw) and collects the hook calls."""
    recorder = _Recorder()
    with mock.patch.object(L, "core_text", lambda locale=None: recorder):
        for section in ("judgements", "features"):
            for make in CS.SECTIONS[section].values():
                make()
        for rule in ("repetition", "fifty"):
            SV.judge(5.2, 1.0, allowed_draw=rule).to_dict()
    # Reasons `judge` never emits itself (a drop where the played move scores higher) come from the reason builder.
    for drop, before in ((-0.4, 0.2), (0.1, 0.3), (1.5, 1.5)):
        recorder.calls.setdefault("honesty", []).append(((SV.honesty_reason(drop, SV.near_threshold(drop), before),), {}))
    return recorder.calls


def emitted_sentence_keys() -> set[str]:
    """Sentence keys `card/select.py` can emit: literal keys in the source, f-string families (`motif_body`,
    `refutation`) expanded from the `SENTENCES` table, and the keys of every corpus plan. That the expanded keys really
    appear is checked by `test_the_selector_emits_only_table_keys_and_the_corpus_reaches_them_all`."""
    source = Path(S.__file__).read_text(encoding="utf-8")
    literal = set(re.findall(r'\bsentence\(\s*"([a-z_.]+)"', source))
    expanded = {key for key in S.SENTENCES if "." in key and key.split(".", 1)[0] in fstring_families(source)}
    walked = {s["key"] for sheet in _sheets().values() for s in S.walk_sentences(CC.all_plans(sheet))}
    return literal | expanded | walked


def fstring_families(source: str) -> set[str]:
    """Family names in `sentence(f"<family>.{…}", …)`."""
    return set(re.findall(r'\bsentence\(\s*f"([a-z_]+)\.\{', source))


_SHEETS: dict[str, dict] | None = None


def _sheets() -> dict[str, dict]:
    global _SHEETS
    if _SHEETS is None:
        _SHEETS = {name: CC.load_fixture(name)["sheet"] for name in CC.fixture_names()}
    return _SHEETS


class NamesTest(unittest.TestCase):
    def test_there_are_at_least_the_default_and_the_keys_pack(self):
        self.assertIn(L.FALLBACK_LOCALE, PACKS)
        self.assertIn("keys", PACKS)

    def test_every_pack_loads_as_itself(self):
        for tag, pack in _packs():
            with self.subTest(pack=tag):
                self.assertEqual(pack.TAG, tag)          # did not fall back (all of REQUIRED is there)
                for name in L.REQUIRED:
                    self.assertTrue(hasattr(pack, name), name)

    def test_the_fallback_pack_has_every_part(self):
        pack = importlib.import_module(f"{L.__name__}.{L.FALLBACK_LOCALE}")
        for name in L.OPTIONAL:
            self.assertTrue(hasattr(pack, name), name)
        self.assertEqual(L.card_gaps(pack), [])
        self.assertEqual(L.lexicon_gaps(pack), [])
        self.assertIs(L.get_pack(L.FALLBACK_LOCALE), pack)

    def test_a_card_and_a_lexicon_are_whole_or_absent(self):
        """Any gap makes the registry drop the whole unit, so a part-translated card or lexicon in a pack is a mistake."""
        for tag, pack in _modules():
            with self.subTest(pack=tag):
                card = L.card_gaps(pack)
                self.assertIn(card, ([], list(L.CARD)), f"{tag}: the card lacks {card}")
                self.assertIn(L.lexicon_gaps(pack), (None, []), f"{tag}: the lexicon lacks names")


class MessagesTest(unittest.TestCase):
    def test_english_has_every_key(self):
        english = L.get_pack(L.FALLBACK_LOCALE).messages
        self.assertEqual(sorted(set(MESSAGE_KEYS) - set(english.MESSAGES)), [], "빠진 키")

    def test_only_the_known_keys(self):
        """Another pack may leave a key out (it is English then), but never adds one the code does not emit."""
        for tag, pack in _packs():
            with self.subTest(pack=tag):
                self.assertEqual(sorted(set(pack.messages.MESSAGES) - set(MESSAGE_KEYS)), [], "키 표에 없는 키")

    def test_each_message_uses_exactly_the_declared_parameters(self):
        for tag, pack in _packs():
            for key, names in MESSAGE_KEYS.items():
                entry = pack.messages.MESSAGES.get(key)
                if entry is None:
                    continue                              # English renders it (`test_english_has_every_key`)
                params = {name: SAMPLE[name] for name in names}
                with self.subTest(pack=tag, key=key):
                    text = pack.messages.render(key, dict(params))
                    self.assertIsInstance(text, str)
                    self.assertTrue(text.strip())
                    if isinstance(entry, str):
                        fields = {f for _lit, f, _spec, _conv in string.Formatter().parse(entry) if f}
                        self.assertEqual(fields, set(names))
                    for name in names:                    # every declared parameter is used
                        rest = {k: v for k, v in params.items() if k != name}
                        with self.assertRaises(L.RENDER_ERRORS, msg=f"{name}를 안 쓴다"):
                            pack.messages.render(key, rest)

    def test_unknown_keys_are_none(self):
        for tag, pack in _packs():
            with self.subTest(pack=tag):
                self.assertIsNone(pack.messages.render("error.no_such_key", {}))


class CoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.calls = core_calls()

    def test_the_core_reaches_every_key(self):
        """The recorded calls cover all of the core's key tables — the checks below do not loop over an empty table."""
        self.assertEqual({args[0]["key"] for args, _kw in self.calls["honesty"]}, set(SV.HONESTY_KEYS))
        self.assertEqual({args[0] for args, _kw in self.calls["delta_value"]}, set(F.DELTA_FEATURES))
        for name in ("label", "piece", "castled", "material", "worst_reason", "feature"):
            self.assertIn(name, self.calls)

    def test_every_core_key_has_a_text(self):
        for tag, pack in _packs():
            core = pack.core
            with self.subTest(pack=tag):
                for name in L.CORE_TEXT:
                    self.assertTrue(callable(getattr(core, name, None)), name)
                texts = [core.label(label) for label in SV.JUDGEMENT_LABELS]
                texts += [core.honesty(args[0]) for args, _kw in self.calls["honesty"]]
                texts += [core.castled(state) for state in F.CASTLED_STATES]
                texts += [core.feature(key) for key in F.DELTA_FEATURES]
                for (feature, data), _kw in self.calls["delta_value"]:
                    texts += [core.delta_value(feature, data, mover_is_viewer=viewer) for viewer in (True, False)]
                texts += [core.material(d) for d in (0, 2, -3)]
                texts += [core.worst_reason(*args) for args, _kw in self.calls.get("worst_reason", [])]
                texts.append(core.delta_basis())
                for text in texts:
                    self.assertIsInstance(text, str)
                    self.assertTrue(text.strip())
                names = [core.piece(piece_type) for piece_type in chess.PIECE_TYPES]
                self.assertEqual(len(set(names)), len(names), "기물 이름이 겹치면 material.counts가 겹친다")


class CoachTest(unittest.TestCase):
    def test_the_table_is_what_the_korean_coach_exports(self):
        ko = L.get_pack(L.FALLBACK_LOCALE).coach
        exported = {name for name in ko.__all__ if name.islower() and callable(getattr(ko, name))}
        self.assertEqual(exported, set(L.COACH_TEXT))

    def test_every_pack_writes_every_coach_text(self):
        for tag, pack in _packs():
            coach = L.coach_text(tag)
            with self.subTest(pack=tag):
                for name in L.COACH_TEXT:
                    self.assertTrue(callable(getattr(coach, name, None)), name)
                for name in ("system_prompt", "score_note", "best_set_note", "best_set_label", "no_drop"):
                    self.assertTrue(getattr(coach, name)().strip(), name)
                for motif in S.MOTIFS:
                    self.assertTrue(coach.motif_name(motif).strip(), motif)
                for key in S.PRINCIPLE_MOTIFS:
                    self.assertTrue(coach.principle(key).strip(), key)
                for drop in (None, 0.0, 1.26):
                    self.assertIsInstance(coach.format_drop(drop), str)

    def test_facts_build_for_every_corpus_sheet(self):
        for tag, _pack in _packs():
            for name, sheet in _sheets().items():
                with self.subTest(pack=tag, case=name):
                    self.assertIsInstance(trim_facts(sheet, tag), dict)


class CardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.samples: dict[str, list[dict]] = {}
        for sheet in _sheets().values():
            for sentence in S.walk_sentences(CC.all_plans(sheet)):
                cls.samples.setdefault(sentence["key"], []).append(sentence)

    def test_the_selector_emits_only_table_keys_and_the_corpus_reaches_them_all(self):
        emitted = emitted_sentence_keys()
        self.assertLessEqual(emitted, set(S.SENTENCES))
        # the regex does not miss an assembled key family (a source change trips this first)
        source = Path(S.__file__).read_text(encoding="utf-8")
        self.assertEqual(fstring_families(source), {"motif_body", "refutation"})
        self.assertEqual(set(self.samples), set(S.SENTENCES))

    def test_every_pack_renders_every_sentence_key(self):
        for tag, pack in _packs():
            for key in sorted(emitted_sentence_keys() | set(S.SENTENCES)):
                with self.subTest(pack=tag, key=key):
                    for sentence in self.samples[key][:3]:
                        text = pack.render_sentence(sentence)
                        self.assertIsInstance(text, str)
                        if not key.startswith(("tail.", "gain.")):
                            self.assertTrue(text.strip())

    def test_lines_are_language_neutral_apart_from_the_text(self):
        """Line kinds, squares, arrows, key order and board blocks match in every pack — packs only write text."""
        base = L.get_pack(L.FALLBACK_LOCALE)
        for tag, pack in _packs():
            for name, sheet in _sheets().items():
                with self.subTest(pack=tag, case=name):
                    want = [CC.neutral_line(line) for line in base.render_fact_lines(sheet)]
                    self.assertEqual([CC.neutral_line(line) for line in pack.render_fact_lines(sheet)], want)
                    event = pack.render_template_event(sheet, CC.QUESTION)
                    self.assertEqual(list(event), ["text", "source", "schema"])
                    self.assertEqual(event["text"], pack.render_answer(sheet))


class MutationGuardTest(unittest.TestCase):
    """Dropping a key from English, adding an unknown key or renaming a parameter in any pack, and a part-translated
    card must fail the parity checks above; dropping a key from another pack must not."""

    def _fails(self, cls: type, test_name: str) -> bool:
        """Runs that one test as a suite (including `setUpClass`). True on any failure or error."""
        result = unittest.TestResult()
        unittest.TestSuite([cls(test_name)]).run(result)
        return bool(result.failures or result.errors)

    def _guards(self, cls: type, test_name: str, patcher) -> None:
        self.assertFalse(self._fails(cls, test_name), "변이 전에는 통과해야 한다")
        with patcher:
            self.assertTrue(self._fails(cls, test_name), "변이를 잡지 못했다")

    def test_a_message_key_removed_from_english_fails(self):
        english = L.get_pack(L.FALLBACK_LOCALE).messages
        trimmed = {k: v for k, v in english.MESSAGES.items() if k != "error.bad_fen"}
        self._guards(MessagesTest, "test_english_has_every_key", mock.patch.object(english, "MESSAGES", trimmed))

    def test_a_message_key_removed_from_another_pack_passes(self):
        korean = L.get_pack("ko").messages
        trimmed = {k: v for k, v in korean.MESSAGES.items() if k != "error.bad_fen"}
        with mock.patch.object(korean, "MESSAGES", trimmed):
            for name in ("test_english_has_every_key", "test_only_the_known_keys",
                         "test_each_message_uses_exactly_the_declared_parameters"):
                self.assertFalse(self._fails(MessagesTest, name), name)

    def test_an_unknown_message_key_fails(self):
        korean = L.get_pack("ko").messages
        extra = {**korean.MESSAGES, "error.no_such_key": "?"}
        self._guards(MessagesTest, "test_only_the_known_keys", mock.patch.object(korean, "MESSAGES", extra))

    def test_a_renamed_parameter_fails(self):
        for tag in (L.FALLBACK_LOCALE, "ko"):
            with self.subTest(pack=tag):
                table = L.get_pack(tag).messages
                renamed = {**table.MESSAGES,
                           "error.pgn_too_large": table.MESSAGES["error.pgn_too_large"].replace("max_kb", "maxkb")}
                self._guards(MessagesTest, "test_each_message_uses_exactly_the_declared_parameters",
                             mock.patch.object(table, "MESSAGES", renamed))

    def test_a_missing_sentence_renderer_fails(self):
        from chess_tutor.locales.ko import render as KO
        trimmed = {k: v for k, v in KO._SENTENCES.items() if k != "width"}
        self._guards(CardTest, "test_every_pack_renders_every_sentence_key",
                     mock.patch.object(KO, "_SENTENCES", trimmed))

    def test_a_missing_coach_text_fails(self):
        pack = L.get_pack("keys")
        coach = SimpleNamespace(**{n: getattr(pack.coach, n) for n in L.COACH_TEXT if n != "principle"})
        self._guards(NamesTest, "test_a_card_and_a_lexicon_are_whole_or_absent",
                     mock.patch.object(pack, "coach", coach))

    def test_a_missing_core_text_fails(self):
        pack = L.get_pack("keys")
        core = SimpleNamespace(**{n: getattr(pack.core, n) for n in L.CORE_TEXT if n != "delta_basis"})
        self._guards(CoreTest, "test_every_core_key_has_a_text", mock.patch.object(pack, "core", core))
        self._guards(NamesTest, "test_a_card_and_a_lexicon_are_whole_or_absent", mock.patch.object(pack, "core", core))

    def test_a_part_translated_lexicon_fails(self):
        pack = L.get_pack("ko")
        lexicon = SimpleNamespace(**{n: getattr(pack.lexicon, n) for n in L.LEXICON if n != "OPPONENT"})
        self._guards(NamesTest, "test_a_card_and_a_lexicon_are_whole_or_absent",
                     mock.patch.object(pack, "lexicon", lexicon))


if __name__ == "__main__":
    unittest.main()

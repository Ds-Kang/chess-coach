"""The analysis core's Korean lives in the pack: string values in `analysis/severity`, `features`, `threats` and
`chessutil` have no Hangul; every key the core uses has a text in the Korean pack; human-readable fields come from the
active pack's hook (`locales.core_text()`). Byte-exact text is checked by `test_core_strings_golden` and `test_card_golden`.
"""
from __future__ import annotations

import ast
import json
import types
import unittest
from pathlib import Path
from unittest import mock

import chess

import chess_tutor.locales as L
from chess_tutor.analysis import chessutil as U
from chess_tutor.analysis import features as F
from chess_tutor.analysis import severity as S
from chess_tutor.analysis import threats as T
from chess_tutor.locales.ko import core as KO
from tests.source_scan import HANGUL

CORE = [S, F, T, U]
HOME = "4k3/8/8/8/8/8/8/1N2KB2 w - - 0 1"
"""Both kings and two white minors on their home squares (the start position overlaps every game, so it is not used)."""


def _string_literals(path: Path) -> list[tuple[int, str]]:
    """String values except docstrings (string statements that do nothing). f-string parts are included."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(node.value) for node in ast.walk(tree)
                  if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    return [(node.lineno, node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings]


class CoreHasNoKoreanTest(unittest.TestCase):
    def test_no_hangul_string_literals(self):
        for module in CORE:
            path = Path(module.__file__)
            for line, text in _string_literals(path):
                with self.subTest(file=path.name, line=line):
                    self.assertIsNone(HANGUL.search(text), text[:60])

    def test_judgement_keeps_a_structured_reason(self):
        verdicts = [S.judge(1.0, 0.4), S.judge(-6.0, -7.0), S.judge(0.5, 0.42, book={"eco": "B01", "name": "X"}),
                    S.judge(1.5, 0.0, book={"eco": "B01", "name": "X"}), S.judge(3.0, 0.0)]
        for verdict in verdicts:
            with self.subTest(label=verdict.label):
                self.assertIn(verdict.honesty["key"], S.HONESTY_KEYS)
                self.assertEqual(json.loads(json.dumps(verdict.honesty)), verdict.honesty)
                self.assertIsNone(HANGUL.search(json.dumps(verdict.honesty, ensure_ascii=False)))


class EveryCoreKeyHasKoreanTest(unittest.TestCase):
    """Every key the core uses has a text in the Korean pack."""

    def test_pack_implements_the_hook(self):
        self.assertIs(L.get_pack("ko").core, KO)
        self.assertIs(L.core_text("ko"), KO)
        for name in L.CORE_TEXT:
            with self.subTest(name=name):
                self.assertTrue(callable(getattr(KO, name)))

    def test_judgement_labels(self):
        for label in S.JUDGEMENT_LABELS:
            with self.subTest(label=label):
                self.assertTrue(HANGUL.search(KO.label(label)))
        self.assertEqual(KO.label("weird"), "weird")      # unknown keys pass through

    def _reasons(self) -> list[dict]:
        out = [S.decided_reason(kind, score, mate) for kind in ("winning", "losing")
               for score, mate in ((None, None), (6.0, None), (10.0, 3))]
        out += [S.honesty_reason(drop, S.near_threshold(drop), 1.0) for drop in (-0.3, 0.1, 0.6, 0.75, 1.5, 3.0)]
        out += [S.book_honesty_reason(book, drop, S.label_for(drop, book=True), S.near_threshold(drop, book=True))
                for book in ({"eco": "B01", "name": "X"}, None) for drop in (0.3, 0.9, 1.5)]
        out += [S.judge(0.5, 0.42).honesty, S.judge(0.5, 0.42, book={"eco": "B01"}).honesty]
        out += [S.judge(score, 0.0, draw_rule=rule).honesty for rule in ("repetition", "fifty")
                for score in (5.2, -5.2, 0.2, 0.9)]  # claimed draw: drawn, saved, level, near threshold
        out += [S.judge(score, 0.0, allowed_draw=rule).honesty for rule in ("repetition", "fifty")
                for score in (6.0, 0.6)]  # move that allowed a claimed draw
        return out

    def test_every_honesty_reason(self):
        reasons = self._reasons()
        self.assertEqual({r["key"] for r in reasons}, set(S.HONESTY_KEYS))
        for reason in reasons:
            with self.subTest(reason=reason):
                self.assertTrue(HANGUL.search(KO.honesty(reason)))

    def test_pieces_castling_and_features(self):
        for piece_type in chess.PIECE_TYPES:
            self.assertTrue(HANGUL.search(KO.piece(piece_type)))
        for state in F.CASTLED_STATES:
            self.assertTrue(HANGUL.search(KO.castled(state)))
        self.assertEqual(list(KO.DELTA_LABELS), list(F.DELTA_FEATURES))
        for key in F.DELTA_FEATURES:
            with self.subTest(feature=key):
                self.assertTrue(HANGUL.search(KO.feature(key)))
                self.assertTrue(KO.delta_value(key, {}))
        self.assertTrue(HANGUL.search(KO.material(0)) and HANGUL.search(KO.material(-2)))
        self.assertTrue(HANGUL.search(KO.worst_reason(0, 8, ["b3"])))


class FillPointTest(unittest.TestCase):
    """The active pack's hook fills the human-readable fields: swap the hook and the core carries its text without
    adding a single character."""

    def _fake(self) -> types.SimpleNamespace:
        return types.SimpleNamespace(
            label=lambda label: f"<label:{label}>",
            honesty=lambda reason: f"<honesty:{reason['key']}>",
            piece=lambda piece_type: f"<piece:{chess.piece_name(piece_type)}>",
            castled=lambda state: f"<castled:{state}>",
            material=lambda diff: f"<material:{diff}>",
            worst_reason=lambda mobility, max_mobility, blockers: f"<worst:{mobility}/{max_mobility}>",
            feature=lambda key: f"<feature:{key}>",
            delta_value=lambda feature, data, mover_is_viewer=True: f"<delta:{feature}>")

    def test_core_fields_come_from_the_active_pack(self):
        board = chess.Board("4k3/8/2n5/3p4/4N3/8/1q6/R3K3 w - - 0 1")
        with mock.patch.object(L, "core_text", self._fake):
            verdict = S.judge(3.0, 0.0).to_dict()
            now = F.features_now(board, chess.WHITE)
            rows = F.delta(F.features_now(chess.Board(HOME), chess.WHITE), now, limit=8)
        self.assertEqual((verdict["label_text"], verdict["honesty_text"]), ("<label:blunder>", "<honesty:drop>"))
        self.assertEqual(now["material"]["text"], f"<material:{now['material']['diff']}>")
        self.assertEqual(set(now["material"]["counts"]["white"]),
                         {f"<piece:{name}>" for name in ("pawn", "knight", "bishop", "rook", "queen")})
        self.assertTrue(all(ks["castled_text"].startswith("<castled:") for ks in now["king_safety"].values()))
        self.assertTrue(all(h["piece"].startswith("<piece:") for h in now["hanging"]))
        self.assertTrue(all(w["type_text"].startswith("<piece:") and w["reason"].startswith("<worst:")
                            for w in now["worst_piece"].values() if w))
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(row["feature_text"], f"<feature:{row['feature']}>")
            self.assertEqual((row["best"], row["played"]), (f"<delta:{row['feature']}>",) * 2)
        text = json.dumps([verdict, now, rows], ensure_ascii=False)
        self.assertIsNone(HANGUL.search(text), text[:200])     # the core added no Korean of its own

    def test_changed_does_not_depend_on_the_wording(self):
        """The comparison table's `changed` comes from structured values — a pack that makes every text the same still
        marks the same rows changed."""
        before, after = F.features_now(chess.Board(HOME), chess.WHITE), \
            F.features_now(chess.Board("4k3/8/2n5/3p4/4N3/8/1q6/R3K3 w - - 0 1"), chess.WHITE)
        flat = self._fake()
        flat.delta_value = lambda feature, data, mover_is_viewer=True: "same"
        with mock.patch.object(L, "core_text", lambda: flat):
            flat_rows = F.delta(before, after, limit=8)
        rows = F.delta(before, after, limit=8)
        self.assertEqual([(r["feature"], r["changed"]) for r in flat_rows], [(r["feature"], r["changed"]) for r in rows])


class UnknownNameTest(unittest.TestCase):
    def test_unknown_names_still_raise(self):
        for module in CORE:
            with self.assertRaises(AttributeError):
                getattr(module, "NO_SUCH_NAME")


if __name__ == "__main__":
    unittest.main()

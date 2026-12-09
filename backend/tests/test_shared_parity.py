"""Does shared/*.json match the Python constants, and do the shared functions match the ported frontend formulas?

The reference values are the Python constants (the exe does not ship shared/); the JSON is the copy the frontend reads.
Covered: `judgement_rules.json` vs `severity`, `ux_budget.json` `llm_ttft_ms` vs `sim`/`chat`, palette and label tables,
`pawns_from_cp_mate` vs `cache._pov_cp`, `format_score` vs the TS `formatScore`, and `style_rules.json` vs `style.rules`.
"""
from __future__ import annotations

import tests.api_harness  # noqa: F401,I001 - sets up the temp DB environment before chat is imported

import json
import math
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.colour import contrast, over

import chess
import chess.engine

from chess_tutor import config, shared_data
from chess_tutor.analysis import cache
from chess_tutor.analysis import severity as S
from chess_tutor.analysis.chessutil import color_sign
from chess_tutor.locales.en import core as EN
from chess_tutor.locales.ko import core as KO
from chess_tutor.api import chat
from chess_tutor.card import select as SEL
from chess_tutor.dev import sim
from chess_tutor.llm import coach_prompt, verify
from chess_tutor.locales.ko import render as render_ko
from chess_tutor.style import rules as style_rules

REPO = config.REPO_ROOT
SHARED = REPO / "shared"


def _read(name: str) -> dict:
    return json.loads((SHARED / f"{name}.json").read_text(encoding="utf-8"))


# judgement_rules.json

class JudgementRulesParityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = _read("judgement_rules")

    def test_json_equals_severity_constants(self):
        self.assertEqual(self.rules["thresholds"], [[t, label] for t, label in S.THRESHOLDS])
        self.assertEqual(self.rules["thresholds"], [[2.0, "blunder"], [1.0, "mistake"], [0.5, "inaccuracy"]])
        self.assertEqual(self.rules["sigma"], S.SIGMA)
        self.assertEqual(self.rules["near_sigmas"], S.NEAR_SIGMAS)
        self.assertEqual(self.rules["decided_pawns"], S.DECIDED_PAWNS)
        self.assertEqual(self.rules["best_set_pawns"], S.BEST_SET_PAWNS)
        self.assertEqual(self.rules["cp_clamp"], S.CP_CLAMP)
        self.assertEqual(self.rules["pawn_clamp"], S.PAWN_CLAMP)
        self.assertNotIn("wc_scale", self.rules)          # the win-rate scale is gone from the app

    def test_loader_reads_the_same_table(self):
        self.assertEqual(shared_data.load_shared_json("judgement_rules"), self.rules)

    def test_json_driven_rules_match_severity(self):
        """frontend/src/lib/judgement.ts, ported as is, gives the same answers as severity from the JSON values alone."""
        thresholds = [(t, label) for t, label in self.rules["thresholds"]]
        near_band = round(self.rules["near_sigmas"] * self.rules["sigma"], 6)

        def label_for_drop(d):
            for t, label in thresholds:
                if d >= t:
                    return label
            return "ok"

        def distance(d):
            return min(abs(d - t) for t, _ in thresholds)

        drops = [i / 100 for i in range(-300, 1201)]
        drops += [0.3, 0.7, 0.8, 1.2, 1.8, 2.2, 0.5 - 1e-12, 2.0 + 1e-12, 0.29, 0.71, 2.21]
        for d in drops:
            with self.subTest(d=d):
                self.assertEqual(label_for_drop(d), S.label_for(d))
                self.assertEqual(distance(d), S.threshold_distance(d))
                self.assertEqual(round(distance(d), 6) <= near_band, S.near_threshold(d))

    def test_decided_rule_matches_severity(self):
        decided = self.rules["decided_pawns"]

        def state(before, after):
            if before <= -decided:
                return "losing"
            if before >= decided and after >= decided:
                return "winning"
            return None

        values = [-10.0, -6.0, -5.0, -4.99, 0.0, 4.99, 5.0, 6.0, 10.0]
        for before in values:
            for after in values:
                with self.subTest(before=before, after=after):
                    self.assertEqual(state(before, after), S.decided_state(before, after))

    def test_best_set_rule_matches_severity(self):
        """`judgement.ts`'s `withinBestSet` (Math.round(gap*100)/100 < best_set_pawns) gives the same answers as
        severity."""
        width = self.rules["best_set_pawns"]

        def within(gap):
            return math.floor(gap * 100 + 0.5) / 100 < width

        scores = [i / 100 for i in range(-120, 121, 3)]
        for top in scores:
            for other in scores:
                with self.subTest(top=top, other=other):
                    self.assertEqual(within(top - other), S.within_best_set(top - other))

    def test_frontend_reads_this_json(self):
        ts = (REPO / "frontend" / "src" / "lib" / "judgement.ts").read_text(encoding="utf-8")
        self.assertIn("@shared/judgement_rules.json", ts)


# ux_budget.json

class UxBudgetParityTest(unittest.TestCase):
    def test_llm_ttft_is_the_same_everywhere(self):
        self.assertEqual(_read("ux_budget")["llm_ttft_ms"], 7500)
        self.assertEqual(sim.DEFAULT_TTFT_MS, 7500)
        self.assertEqual(chat._expect_ms(), 7500)
        self.assertEqual(shared_data.ux_budget_ms("llm_ttft_ms", 0), 7500)

    def test_missing_table_is_none_and_default(self):
        self.assertIsNone(shared_data.load_shared_json("no_such_table_here"))
        self.assertEqual(shared_data.ux_budget_ms("no_such_key_here", 123), 123)

    def test_ux_budget_ms_matches_chat_on_broken_files(self):
        """Replacing `chat._expect_ms()` with `ux_budget_ms("llm_ttft_ms", 7500)` gives the same value (even with a
        broken file)."""
        cases = {
            "no_file": None,
            "bad_json": "{not json",
            "list": "[1, 2, 3]",
            "no_key": json.dumps({"other_ms": 1}),
            "string": json.dumps({"llm_ttft_ms": "abc"}),
            "numeric_string": json.dumps({"llm_ttft_ms": "1234"}),
            "null": json.dumps({"llm_ttft_ms": None}),
            "float": json.dumps({"llm_ttft_ms": 1234.9}),
            "ok": json.dumps({"llm_ttft_ms": 8000}),
        }
        for name, body in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                if body is not None:
                    (root / "shared").mkdir()
                    (root / "shared" / "ux_budget.json").write_text(body, encoding="utf-8")
                # create=True: chat does not need to hold REPO_ROOT (`_expect_ms` reads it via ux_budget_ms).
                with mock.patch.object(chat, "REPO_ROOT", root, create=True), \
                        mock.patch.object(config, "REPO_ROOT", root):
                    self.assertEqual(shared_data.ux_budget_ms("llm_ttft_ms", 7500), chat._expect_ms())


# viz_palette.json · label table

def _pack_judgement(lang: str) -> tuple[dict[str, str], str]:
    """`judgement.name` and `judgement.bookBadge` of the frontend pack `lang` (`frontend/src/i18n/<lang>/palette.ts`)."""
    ts = (REPO / "frontend" / "src" / "i18n" / lang / "palette.ts").read_text(encoding="utf-8")
    block = ts[ts.index("export const judgement = {"):]
    block = block[:block.index("\n} satisfies ")]       # `Messages['judgement']` in English, a partial type elsewhere
    names = block[block.index("name: {"):]
    names = dict(re.findall(r"""^\s*(\w+): ['"]([^'"]*)['"],""", names[:names.index("}")], re.M))
    badge = re.search(r"""^\s*bookBadge: ['"]([^'"]*)['"]""", block, re.M)
    assert badge, lang
    return names, badge.group(1)


class PaletteAndLabelParityTest(unittest.TestCase):
    def test_palette_has_no_near_threshold_marker(self):
        """Near a threshold the screen shows the plain badge; only the fact sheet and the coach know about it."""
        self.assertNotIn("near_threshold", _read("viz_palette")["judgement"])

    def test_palette_holds_no_words(self):
        """Names of palette entries come from the frontend packs by key; the JSON has no label fields and no Hangul."""
        text = (SHARED / "viz_palette.json").read_text(encoding="utf-8")
        self.assertNotIn('"label_ko"', text)
        self.assertNotIn('"legend_ko"', text)
        self.assertIsNone(re.search(r"[가-힣]", text))
        self.assertNotIn("glyph", _read("viz_palette")["judgement"]["book"])     # a word: `bookBadge` in the pack

    def test_badge_labels_match_the_fact_sheet_labels(self):
        """The frontend packs' judgement names use the same words as the backend packs' fact sheet labels."""
        for lang, core, book in (("ko", KO.LABEL_KO, KO.BOOK_LABEL_KO), ("en", EN.LABEL_EN, EN.BOOK_LABEL_EN)):
            names, badge = _pack_judgement(lang)
            # English names stand alone on screen, so they are capitalised; the backend's are used inside sentences.
            same = (lambda word: word) if lang == "ko" else (lambda word: word[:1].upper() + word[1:])
            for label in ("ok", "inaccuracy", "mistake", "blunder", "unjudged"):
                with self.subTest(lang=lang, label=label):
                    self.assertEqual(names[label], same(core[label]))
            # Book move: a name of its own (the fact card's "theory" word), not a label, so not in the label table.
            self.assertEqual(names["book"], same(book))
            self.assertNotIn("book", core)
            # The card shows the badge next to the name, so the two must differ ("Bk" next to "Book move").
            with self.subTest(lang=lang, label="book badge"):
                self.assertNotEqual(badge, names["book"])

    def test_board_roles_are_three_colours_from_semantic(self):
        """Review board arrows have three roles (mine, opponent, played) and colours come only from the semantic
        entries."""
        palette = _read("viz_palette")
        roles = {k: v for k, v in palette["roles"].items() if isinstance(v, dict)}
        self.assertEqual(set(roles), {"mine", "opponent", "played"})
        colours = set()
        for name, role in roles.items():
            with self.subTest(role=name):
                self.assertIn(role["semantic"], palette["semantic"])
                self.assertTrue(role["ghost_dash"])
                colours.add(palette["semantic"][role["semantic"]]["color"].upper())
        self.assertEqual(len(colours), 3)
        # Blue and vermillion are Okabe-Ito as is, so the numbers in contrast_note_ko hold.
        self.assertEqual(palette["semantic"][roles["mine"]["semantic"]]["color"].upper(), "#0072B2")
        self.assertEqual(palette["semantic"][roles["opponent"]["semantic"]]["color"].upper(), "#D55E00")
        # Ghost dash patterns differ per role so roles stay distinct without a pill (not by colour alone).
        self.assertEqual(len({r["ghost_dash"] for r in roles.values()}), 3)
        # Neighbours of the explained line (alternatives, counterfactual, plan) share my blue: three colours at most.
        for kind in ("alt", "counterfactual", "plan", "break"):
            with self.subTest(kind=kind):
                self.assertEqual(palette["semantic"][kind]["color"].upper(), "#0072B2")

    def test_emphasis_caps(self):
        emphasis = _read("viz_palette")["emphasis"]
        self.assertEqual((emphasis["max_solid"], emphasis["max_ghost"], emphasis["max_pills"]), (1, 2, 1))
        self.assertTrue(emphasis["solid"]["pill"])
        self.assertFalse(emphasis["ghost"]["pill"])
        self.assertLess(emphasis["ghost"]["opacity"], emphasis["solid"]["opacity"])
        self.assertLess(emphasis["ghost"]["width"], emphasis["solid"]["width"])

    def test_render_ko_label_table_is_severity(self):
        self.assertEqual(list(render_ko.LABEL_KO.items()), list(KO.LABEL_KO.items()))

    def test_motif_keys_exist_in_the_palette(self):
        """Palette keys used by tactic lines exist in the JSON, and the frontend `palette.ts` square-kind table equals the
        JSON `squares`."""
        palette = _read("viz_palette")
        for semantic in {*SEL.MOTIF_SEMANTIC.values(), "threat", "best"}:
            with self.subTest(semantic=semantic):
                self.assertIn(semantic, palette["semantic"])
                self.assertTrue(palette["semantic"][semantic]["glyph"])       # source of the card glyph
        for kind in ("motif_piece", "motif_target"):
            with self.subTest(square=kind):
                item = palette["squares"][kind]
                self.assertTrue(item["outline"])
                if item["pattern"]:
                    self.assertIn(item["pattern"], palette["patterns"])
        # Told apart by shape: the target piece has a pattern, the attacking piece none (not by colour alone).
        self.assertIsNone(palette["squares"]["motif_piece"]["pattern"])
        self.assertEqual(palette["squares"]["motif_target"]["pattern"], "hatch135")
        # Square outlines of target and hanging pieces must exceed 3:1 on dark squares too (black alpha ≥ 0xAA → 4.18:1).
        for kind in ("motif_target", "hanging", "motif_piece"):
            with self.subTest(outline=kind):
                outline = palette["squares"][kind]["outline"]
                self.assertTrue(outline.upper().startswith("#000000"))
                self.assertGreaterEqual(int(outline[7:9], 16), 0xAA)
        ts =(REPO / "frontend" / "src" / "lib" / "palette.ts").read_text(encoding="utf-8")
        block = ts[ts.index("export const SquareKind = {"):]
        block = block[:block.index("} as const")]
        self.assertEqual(set(re.findall(r"^\s*(\w+):", block, re.M)), set(palette["squares"]))


class PositionalPaletteTest(unittest.TestCase):
    """Palette keys of weakness / strong-square marks: the shape tells the kind, and role colour + black border exceed
    3:1 on both square colours."""

    KEYS = {"weak_point": "corner_ticks", "key_square": "inset_ring", "passed_path": "chevron"}

    def setUp(self) -> None:
        self.palette = _read("viz_palette")

    def test_keys_shapes_and_roles(self):
        squares, patterns = self.palette["squares"], self.palette["patterns"]
        for key, shape in self.KEYS.items():
            with self.subTest(key=key):
                item = squares[key]
                self.assertEqual(item["pattern"], shape)
                self.assertEqual(patterns[shape]["kind"], "shape")
                self.assertTrue(item["role_color"] and item["contrast_note_ko"])
                self.assertEqual(item["alpha"], 0)              # no fill — does not hide pieces or other marks
                self.assertIsNone(item["outline"])
                for dim in ("inset", "stroke_width", "border_width"):
                    self.assertGreater(patterns[shape][dim], 0)
        # The three kinds have different shapes (not by colour alone).
        self.assertEqual(len(set(self.KEYS.values())), 3)
        # Every mark the card lines use is in the palette.
        marks = set()
        for item in ({"kind": "weak_pawn", "square": "d5"}, {"kind": "outpost_piece", "square": "d5"},
                     {"kind": "passed_pawn", "square": "c6", "color": "black", "to_go": 2},
                     {"kind": "rook_seventh", "square": "c7", "pawn_squares": ["b7"]},
                     {"kind": "king_shelter", "square": "g1", "heavy": [{"square": "g8", "file": "g"}]}):
            marks |= {m["mark"] for m in SEL.positional_marks(item)}
        self.assertEqual(marks, {"weak_point", "key_square", "passed_path", "open_file"})
        self.assertTrue(marks <= set(squares))

    def test_border_contrast_on_both_square_colours(self):
        """Role colours are only 1.2–1.7:1 on dark squares, so the black border must be 3:1 or more on both square
        colours. Board square colours are the theme-independent `board.light/dark`, so both themes share the values."""
        board = self.palette["board"]
        roles = {self.palette["semantic"][r["semantic"]]["color"].upper()
                 for k, r in self.palette["roles"].items() if k in ("mine", "opponent")}
        self.assertEqual(roles, {"#0072B2", "#D55E00"})
        for key in self.KEYS:
            border = self.palette["squares"][key]["border"]
            self.assertTrue(border.upper().startswith("#000000"))
            alpha = int(border[7:9], 16) / 255
            for name in ("light", "dark"):
                with self.subTest(key=key, square=name):
                    self.assertGreaterEqual(contrast(over("#000000", alpha, board[name]), board[name]), 3.0)
        board_ts = (REPO / "frontend" / "src" / "board" / "Board.tsx").read_text(encoding="utf-8")
        self.assertIn("BOARD_COLORS.dark", board_ts)
        self.assertIn("BOARD_COLORS.light", board_ts)

    def test_hanging_wins_and_marks_only_on_pointing(self):
        viz_ts = (REPO / "frontend" / "src" / "board" / "viz.ts").read_text(encoding="utf-8")
        block = viz_ts[viz_ts.index("const SQUARE_PRIORITY"):]
        prio = dict(re.findall(r"^\s*(\w+): (\d+),", block[:block.index("}")], re.M))
        for key in self.KEYS:
            with self.subTest(key=key):
                self.assertLess(int(prio[key]), int(prio["hanging"]))
        self.assertIn("export function shapeMarks", viz_ts)
        # Marks are built only in the hover scene: `positionalScene` has one definition and one call in `hoverScene`.
        self.assertEqual(viz_ts.count("positionalScene("), 2)
        self.assertIn("if (hover.positional) return positionalScene(", viz_ts)


# One score conversion: pawns_from_cp_mate == cache._pov_cp

class PawnsFromCpMateParityTest(unittest.TestCase):
    CPS = [None, 12.7, -12.7, 999.9, -1000.4, *range(-1500, 1501, 7)]
    MATES = [None, -3, -1, 0, 1, 3]

    def test_scale_examples(self):
        self.assertEqual(S.pawns_from_cp_mate(150, None), 1.5)
        self.assertEqual(S.pawns_from_cp_mate(-35, None), -0.35)
        self.assertEqual(S.pawns_from_cp_mate(2500, None), 10.0)       # clamped at ±1000cp
        self.assertEqual(S.pawns_from_cp_mate(None, 3), 10.0)          # mate = ±10
        self.assertEqual(S.pawns_from_cp_mate(None, -2), -10.0)
        self.assertEqual(S.pawns_from_cp_mate(None, 0), -10.0)         # already mated
        self.assertEqual(S.pawns_from_cp_mate(None, None), 0.0)

    def test_matches_cache_pov_cp(self):
        for color in (chess.WHITE, chess.BLACK):
            sign = color_sign(color)
            for cp_white in self.CPS:
                for mate_white in self.MATES:
                    with self.subTest(color=color, cp=cp_white, mate=mate_white):
                        cp, mate, score = cache._pov_cp(cp_white, mate_white, color)
                        self.assertEqual(S.pawns_from_cp_mate(cp, mate), score)
                        pov_cp = None if cp_white is None else sign * cp_white
                        pov_mate = None if mate_white is None else sign * mate_white
                        self.assertEqual(S.pawns_from_cp_mate(pov_cp, pov_mate), score)


class FormatScoreTest(unittest.TestCase):
    """`severity.format_score` == the frontend `lib/format.ts` `formatScore` (the same rule, ported)."""

    def test_examples(self):
        self.assertEqual(S.format_score(1.5), "+1.5")
        self.assertEqual(S.format_score(-0.34), "\u22120.3")
        self.assertEqual(S.format_score(0.04), "0.0")
        self.assertEqual(S.format_score(-0.04), "0.0")
        self.assertEqual(S.format_score(10.0, 3), "M3")
        self.assertEqual(S.format_score(-10.0, -2), "\u2212M2")
        self.assertEqual(S.format_score(10.0, 0), "#")
        self.assertEqual(S.format_score(-10.0, 0), "\u2212#")
        self.assertEqual(S.format_pawns(-1.53), "1.5")

    def test_half_rounds_away_from_zero_on_both_sides(self):
        """x.x5 and negatives (0.25 once gave py "+0.2" / js "+0.3"): on centipawn integers, halves round away from
        zero."""
        cases = {0.25: "+0.3", -0.25: "\u22120.3", 0.05: "+0.1", -0.05: "\u22120.1", 0.15: "+0.2",
                 -0.15: "\u22120.2", 1.45: "+1.5", 2.35: "+2.4", -9.95: "\u221210.0", 0.04: "0.0", -0.04: "0.0"}
        for value, text in cases.items():
            with self.subTest(value=value):
                self.assertEqual(S.format_score(value), text)
        self.assertEqual(S.format_pawns(-0.25), "0.3")
        self.assertEqual(KO.format_drop_ko(3.25), "3.3점 하락")
        self.assertEqual(KO.format_drop_ko(-0.4), "하락 없음")
        self.assertEqual(KO.format_drop_ko(0.04), "하락 없음")

    def test_python_equals_the_frontend_formula(self):
        """Equal to `lib/format.ts`'s `tenthsOf`/`formatScore`/`formatPawns` ported as is, for every 0.01 step in
        −10..10."""

        def tenths_ts(value):
            cp = math.floor(abs(value) * 100 + 0.5)
            return math.floor((cp + 5) / 10)

        def format_score_ts(score):
            t = tenths_ts(score)
            if t == 0:
                return "0.0"
            sign = "+" if score > 0 else "\u2212"
            return f"{sign}{t // 10}.{t % 10}"

        for i in range(-1000, 1001):
            value = i / 100
            with self.subTest(value=value):
                self.assertEqual(S.format_score(value), format_score_ts(value))
                t = tenths_ts(value)
                self.assertEqual(S.format_pawns(value), f"{t // 10}.{t % 10}")
        ts = (REPO / "frontend" / "src" / "lib" / "format.ts").read_text(encoding="utf-8")
        self.assertIn("Math.floor(Math.abs(value) * 100 + 0.5)", ts)
        self.assertIn("Math.floor((cp + 5) / 10)", ts)

    def test_frontend_formatter_has_the_same_rules(self):
        ts = (REPO / "frontend" / "src" / "lib" / "format.ts").read_text(encoding="utf-8")
        self.assertIn("export function formatScore", ts)
        self.assertIn("`M${", ts)
        self.assertNotIn("formatWc", ts)


class NoWinRateLeftTest(unittest.TestCase):
    """No win rate (wc, %p) is left on user-facing paths (screen sentences, LLM prompt)."""

    def test_trimmed_judgement_has_no_percent_fields(self):
        trimmed = coach_prompt._trim_judgement({"score_before": 1.2, "score_after": -0.4, "drop": 1.6,
                                                "mate_before": None, "mate_after": None})
        self.assertEqual(trimmed["score_before_text"], "+1.2")
        self.assertEqual(trimmed["score_after_text"], "\u22120.4")
        for key in trimmed:
            self.assertNotIn("pct", key)
            self.assertNotIn("_pp", key)
            self.assertNotIn("wc", key)

    def test_system_prompt_speaks_pawns(self):
        self.assertIn("폰 단위 점수", coach_prompt.system_prompt("ko"))
        self.assertNotIn("win_pct", coach_prompt.system_prompt("ko"))

    def test_verify_flags_any_percent(self):
        issues = verify._number_issues("승률이 12%p 떨어졌다.", {"engine": {}, "threats": {}})
        self.assertEqual([i["kind"] for i in issues], ["number_mismatch"])


# style_rules.json

class StyleRulesParityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = _read("style_rules")

    def test_json_equals_python_constants(self):
        values = {k: v for k, v in self.rules.items() if k not in ("version", "note_ko")}
        self.assertEqual(values, style_rules.as_json())

    def test_issue_thresholds(self):
        """To change these values, update the docs (`docs/PLAYSTYLE.md`) first."""
        r = self.rules
        self.assertEqual((r["time_trouble_share"], r["hang_net"], r["capture_net"], r["material_loss"]),
                         (0.1, -2, 2, -2))
        self.assertEqual((r["sustained_lead"], r["sustained_plies"]), (3, 3))
        self.assertEqual(r["windows"], {"bullet": 300, "blitz": 150, "rapid": 150})
        self.assertEqual(r["change"], {"z_finding": 2.58, "z_watch": 1.96, "min_rel": 0.25, "min_events": 20,
                                       "min_games": 50})
        self.assertEqual(r["verdict"], {"z": 2.58, "min_rel": 0.25})
        self.assertEqual(r["openings"], {"show_n": 30, "claim_n": 100})
        self.assertEqual(r["min_games"], 150)

    def test_loader_reads_the_same_table(self):
        self.assertEqual(shared_data.load_shared_json("style_rules"), self.rules)


if __name__ == "__main__":
    unittest.main()

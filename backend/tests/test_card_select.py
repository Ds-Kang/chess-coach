"""Language-neutral line plans (`chess_tutor.card.select`): which lines appear in what order, parameters (side, piece,
square, SAN), the plan shape (`SENTENCES`), the import boundaries (`card/` imports neither the locale packs nor the LLM
layer), and that the Korean pack draws every sentence key. Byte-exact sentences are in `test_card_golden`.
"""
from __future__ import annotations

import ast
import copy
import io
import json
import tokenize
import unittest

from chess_tutor.card import select as S
from chess_tutor.locales.ko import render as KO
from tests import card_corpus as CC
from tests.source_scan import HANGUL, PACKAGE, imports_of

PIECES = {"pawn", "knight", "bishop", "rook", "queen", "king", None}
SIDE_PARAMS = {"mover", "side", "owner", "leader", "tag_side"}


def _sheets() -> dict[str, dict]:
    return {name: CC.load_fixture(name)["sheet"] for name in CC.fixture_names()}


class PlanSchemaTest(unittest.TestCase):
    """Plans are plain JSON-serialisable values whose sentence keys and parameters match the `SENTENCES` table."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.sheets = _sheets()
        cls.sentences = [s for sheet in cls.sheets.values() for s in S.walk_sentences(CC.all_plans(sheet))]

    def test_plans_are_plain_json(self):
        for name, sheet in self.sheets.items():
            with self.subTest(case=name):
                plans = [S.fact_line_plans(sheet), S.answer_plan(sheet)]
                self.assertEqual(json.loads(json.dumps(plans, ensure_ascii=False)), plans)

    def test_every_sentence_matches_the_table(self):
        for sentence in self.sentences:
            with self.subTest(key=sentence["key"]):
                self.assertIn(sentence["key"], S.SENTENCES)
                self.assertEqual(tuple(sentence["params"]), S.SENTENCES[sentence["key"]])

    def test_every_sentence_key_is_reached_by_the_corpus(self):
        """Every key in the table shows up somewhere in the golden corpus — no unused keys in the table."""
        self.assertEqual({s["key"] for s in self.sentences}, set(S.SENTENCES))

    def test_line_plans_have_the_wire_shape(self):
        for name, sheet in self.sheets.items():
            for plan in S.fact_line_plans(sheet):
                with self.subTest(case=name, kind=plan["kind"]):
                    self.assertIn(plan["kind"], S.LINE_KINDS)
                    self.assertEqual(list(plan)[:5], ["kind", "key", "params", "squares", "moves"])
                    self.assertLessEqual(set(plan) - {"kind", "key", "params", "squares", "moves"},
                                         {"motif", "positional"})
                    self.assertTrue(all(isinstance(sq, str) and sq for sq in plan["squares"]))
                    for mv in plan["moves"]:
                        self.assertEqual(list(mv), ["san", "uci", "role"])
                        self.assertTrue(mv["uci"])

    def test_params_are_neutral(self):
        """Sides are `me`/`opponent`, pieces use python-chess names, and no parameter holds Korean."""

        def strings(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, dict):
                for v in value.values():
                    yield from strings(v)
            elif isinstance(value, list):
                for v in value:
                    yield from strings(v)

        for sentence in self.sentences:
            params = sentence["params"]
            with self.subTest(key=sentence["key"]):
                for name, value in params.items():
                    if name in SIDE_PARAMS:
                        self.assertIn(value, S.SIDES, name)
                    if name == "actor" and sentence["key"].startswith("motif_body."):
                        self.assertIn(value, (*S.SIDES, None))
                    if name in ("piece", "heavy") and not isinstance(value, dict):
                        self.assertIn(value, PIECES, name)
                    self.assertFalse(name.endswith("_ko"), name)
                    for text in strings(value):
                        self.assertIsNone(HANGUL.search(text), f"{name}={text!r}")
                for target in [v for v in params.values() if isinstance(v, dict) and "side" in v] + \
                        [t for v in params.values() if isinstance(v, list) for t in v if isinstance(t, dict)
                         and "side" in t]:
                    self.assertEqual(list(target), ["side", "piece", "square"])
                    self.assertIn(target["side"], S.SIDES)
                    self.assertIn(target["piece"], PIECES)

    def test_plans_do_not_change_the_sheet(self):
        for name, sheet in self.sheets.items():
            with self.subTest(case=name):
                before = CC.dump(sheet)
                CC.all_plans(sheet)
                self.assertEqual(CC.dump(sheet), before)


class KoreanPackRendersEveryPlanTest(unittest.TestCase):
    """The Korean pack has one renderer per sentence key and renders every plan in the corpus with no gaps."""

    def test_every_key_has_a_korean_renderer(self):
        self.assertEqual(set(KO._SENTENCES), set(S.SENTENCES))

    def test_every_plan_renders(self):
        seen = set()
        for sheet in _sheets().values():
            for sentence in S.walk_sentences(CC.all_plans(sheet)):
                if sentence["key"] in seen and sentence["key"] not in ("why", "delta"):
                    continue
                seen.add(sentence["key"])
                with self.subTest(key=sentence["key"]):
                    text = KO.say(sentence)
                    self.assertIsInstance(text, str)
                    if not sentence["key"].startswith(("tail.", "gain.")):
                        self.assertTrue(text.strip())
        self.assertEqual(seen, set(S.SENTENCES))

    def test_every_motif_and_principle_has_a_korean_text(self):
        self.assertEqual(set(KO.MOTIF_KO), set(S.MOTIFS))
        self.assertEqual(set(KO.PRINCIPLE_BY_MOTIF), set(S.PRINCIPLE_MOTIFS))
        self.assertTrue(all(KO.PRINCIPLE_BY_MOTIF.values()))
        self.assertEqual(set(KO._TAG_KO), {(tag, side) for tag in ("weakness", "strength") for side in S.SIDES})

    def test_fact_lines_are_the_rendered_plans(self):
        """Fact panel lines follow the plan exactly: same order, kinds, squares and arrows, with only text added."""
        for name, sheet in _sheets().items():
            plans = S.fact_line_plans(sheet)
            lines = KO.render_fact_lines(sheet)
            with self.subTest(case=name):
                self.assertEqual([(p["kind"], p["squares"], p["moves"]) for p in plans],
                                 [(ln["kind"], ln["squares"], ln["moves"]) for ln in lines])


class SelectionTest(unittest.TestCase):
    """Checks selection decisions on the plan (not on sentences)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.sheets = _sheets()

    def plans(self, name: str) -> list[dict]:
        return S.fact_line_plans(self.sheets[name])

    def kinds(self, name: str) -> list[str]:
        return [p["kind"] for p in self.plans(name)]

    def find(self, name: str, kind: str) -> dict:
        return next(p for p in self.plans(name) if p["kind"] == kind)

    def test_perspective_flips_only_the_sides(self):
        """The same game seen by the opponent owner flips only the sides; kinds, order, squares, arrows and SAN stay."""
        mine, theirs = self.plans("hanging_moved_into_attack"), self.plans("hanging_moved_into_attack_seen_by_opponent")
        self.assertEqual([(p["kind"], p["key"], p["squares"], p["moves"]) for p in mine],
                         [(p["kind"], p["key"], p["squares"], p["moves"]) for p in theirs])
        why_mine, why_theirs = self.find("hanging_moved_into_attack", "why"), \
            self.find("hanging_moved_into_attack_seen_by_opponent", "why")
        ref_mine, ref_theirs = why_mine["params"]["parts"][0], why_theirs["params"]["parts"][0]
        self.assertEqual(ref_mine["key"], "refutation.moved_into_attack")
        self.assertEqual((ref_mine["params"]["mover"], ref_theirs["params"]["mover"]), ("me", "opponent"))
        self.assertEqual(ref_mine["params"]["target"], {"side": "me", "piece": "bishop", "square": "c4"})
        self.assertEqual(ref_theirs["params"]["target"], {"side": "opponent", "piece": "bishop", "square": "c4"})
        motif = self.find("hanging_moved_into_attack", "motif")
        self.assertEqual((motif["params"]["actor"], motif["motif"]["semantic"]), ("opponent", "threat"))
        motif = self.find("hanging_moved_into_attack_seen_by_opponent", "motif")
        self.assertEqual((motif["params"]["actor"], motif["motif"]["semantic"]), ("me", "best"))

    def test_honesty_comes_first_when_near_or_decided(self):
        self.assertEqual(self.kinds("near_threshold_inaccuracy")[:2], ["honesty", "judgement"])
        self.assertEqual(self.find("near_threshold_inaccuracy", "honesty")["key"], "honesty.near")
        self.assertEqual(self.find("losing_unjudged", "honesty")["params"],
                         {"score": -9.0, "mate": None, "viewer_known": True})
        unknown = self.find("winning_decided_viewer_unknown", "honesty")["params"]
        self.assertFalse(unknown["viewer_known"])
        self.assertNotIn("honesty", self.kinds("mistake_plain"))

    def test_the_answer_head_states_the_result_without_honesty(self):
        # A decided position opens with who is ahead; near a threshold the conclusion names the card's grade, with no
        # honesty sentence before it and no nearby grade. Only a draw's story goes before the conclusion.
        plan = S.answer_plan(self.sheets["losing_unjudged"])
        self.assertEqual(plan["head"], [{"key": "conclusion.decided", "params": {
            "leader": S.OPPONENT, "score": -9.0, "mate": None, "viewer_known": True}}])
        plan = S.answer_plan(self.sheets["winning_decided_seen_by_opponent"])
        self.assertEqual([(h["key"], h["params"]["leader"]) for h in plan["head"]],
                         [("conclusion.decided", S.OPPONENT)])
        plan = S.answer_plan(self.sheets["near_threshold_inaccuracy"])
        self.assertEqual([(h["key"], h["params"]["label"]) for h in plan["head"]], [("conclusion.bad", "inaccuracy")])
        plan = S.answer_plan(self.sheets["claimed_draw_gave_up"])
        self.assertEqual([h["key"] for h in plan["head"]], ["honesty.claimed_draw", "conclusion.claimed_draw"])

    def test_the_answer_leaves_out_the_quiet_line_note(self):
        # The note says what the search did not find (a judging rule); the coach still gets it in the prompt.
        sheet = self.sheets["quiet_line_positional_note"]
        self.assertIsNotNone(S.positional_note_plan(sheet))
        keys = {s["key"] for s in S.walk_sentences(S.answer_plan(sheet))}
        self.assertNotIn("note.quiet", keys)

    def test_best_set_never_carries_a_drop(self):
        judgement = self.find("best_set_not_first", "judgement")
        self.assertEqual(judgement["key"], "judgement.best_set")
        self.assertEqual({k: judgement["params"][k] for k in ("engine_best", "noise")},
                         {"engine_best": False, "noise": True})
        self.assertEqual(self.find("best_set_not_first", "best")["key"], "best.first_in_set")
        self.assertNotIn("threat_after", self.kinds("best_set_not_first"))
        self.assertEqual(self.find("best_played_prevents_threat", "best")["key"], "best.played")

    def test_threat_names_the_pieces_or_falls_back_to_the_kind(self):
        threat = self.find("best_played_prevents_threat", "threat")["params"]
        self.assertEqual(threat["what"], {"key": "threat_what.capture", "params": {
            "taken": [{"side": "me", "piece": "knight", "square": "e4"}], "others": []}})
        no_fen = self.sheets["old_sheet_without_fen"]
        self.assertIsNone(S.threat_what_plan(no_fen, "before_my_move", no_fen["threats"]["before_my_move"]))
        fork_no_fen = self.sheets["old_sheet_fork_threat_without_fen"]
        self.assertIsNone(S.threat_what_plan(fork_no_fen, "before_my_move", fork_no_fen["threats"]["before_my_move"]))
        self.assertEqual(self.find("old_sheet_fork_threat_without_fen", "threat")["params"]["kind"], "fork")
        named = self.find("best_played_prevents_fork_threat", "threat")["params"]["what"]
        self.assertEqual(named["key"], "threat_what.fork")
        self.assertEqual({t["piece"] for t in named["params"]["targets"]}, {"rook", "king"})
        attack = self.find("best_played_prevents_attack_threat", "threat")["params"]["what"]
        self.assertEqual(attack, {"key": "threat_what.attack", "params": {
            "targets": [{"side": "me", "piece": "knight", "square": "d4"}]}})

    def test_motif_tails_and_gains(self):
        why = self.find("refuted_fork", "why")["params"]["parts"][0]
        self.assertEqual(why["key"], "refutation.motif")
        self.assertEqual(why["params"]["body"]["key"], "motif_body.fork")
        self.assertEqual(why["params"]["tail"], {"key": "tail.lose_piece", "params": {"mover": "me", "piece": "rook"}})
        missed = S.motif_sentence_plan(self.sheets["missed_hanging"], "missed")
        self.assertEqual(missed["params"]["gain"], {"key": "gain.piece", "params": {"piece": "knight"}})
        partial = S.motif_sentence_plan(self.sheets["missed_partial_gain"], "missed")
        self.assertIsNone(partial["params"]["gain"])
        mate = S.motif_sentence_plan(self.sheets["missed_back_rank_mate"], "missed")
        self.assertIsNone(mate["params"]["gain"])

    def test_double_check_and_pin_variants(self):
        line = self.find("motif_double_check", "motif_missed")
        self.assertEqual((line["params"]["name"], line["motif"]["key"], line["motif"]["name"]),
                         ("double_check", "discovered_check", "double_check"))
        body = self.find("refuted_pin_absolute", "why")["params"]["parts"][0]["params"]["body"]
        self.assertEqual((body["key"], body["params"]["absolute"]), ("motif_body.pin", True))
        body = self.find("refuted_pin_existing", "why")["params"]["parts"][0]["params"]["body"]
        self.assertEqual(body["key"], "motif_body.pin_existing")

    def test_abstentions_say_nothing(self):
        """An abstention or unknown motif gives no tactic line; only a bad move with no material change gets the
        sentence that does not assert a cause."""
        self.assertFalse(any(p["kind"].startswith("motif") for p in self.plans("motif_unknown_name")))
        note = S.positional_note_plan(self.sheets["quiet_line_positional_note"])
        self.assertEqual(note, {"key": "note.quiet", "params": {"exchanged": False, "deeper": False}})
        note = S.positional_note_plan(self.sheets["even_trade_deeper_note"])
        self.assertEqual(note["params"], {"exchanged": True, "deeper": True})
        self.assertIsNone(S.positional_note_plan(self.sheets["missed_fork"]))   # not said when there is a missed tactic

    def test_positional_tags_follow_weakness_or_strength(self):
        tags = {}
        for name in ("positional_weak_isolated_heavy_two", "positional_weak_isolated_seen_by_owner",
                     "positional_passed_pawn_mine", "positional_passed_pawn_theirs"):
            info = self.find(name, "positional")["positional"]
            tags[name] = (info["tag"], info["tag_side"], info["favours"], info["semantic"])
        self.assertEqual(tags, {
            "positional_weak_isolated_heavy_two": ("weakness", "opponent", "me", "best"),
            "positional_weak_isolated_seen_by_owner": ("weakness", "me", "opponent", "threat"),
            "positional_passed_pawn_mine": ("strength", "me", "me", "best"),
            "positional_passed_pawn_theirs": ("strength", "opponent", "opponent", "threat"),
        })
        shelter = self.find("positional_king_queen_named", "positional")["params"]
        self.assertFalse(shelter["queen_note"])          # the first reason already named the queen
        self.assertEqual(shelter["reasons"][0]["params"]["piece"], "queen")
        self.assertTrue(self.find("positional_king_queen_file", "positional")["params"]["queen_note"])
        self.assertEqual(self.kinds("positional_three_items_cap").count("positional"), S.POSITIONAL_MAX)
        self.assertIsNone(S.positional_sentence_plan({"kind": "king_shelter", "owner": "me", "square": "g1"}))

    def test_principles_need_a_supporting_fact(self):
        keys = {name: (S.principle_plan(sheet) or {}).get("params", {}).get("motif")
                for name, sheet in self.sheets.items() if (S.principle_plan(sheet) or {}).get("key") == "principle.motif"}
        self.assertEqual(keys["hanging_moved_into_attack"], "hanging_moved_into_attack")
        self.assertEqual(keys["refuted_fork"], "fork")
        self.assertEqual(S.principle_plan(self.sheets["hanging_ignored_threat"])["key"], "principle.threat_first")
        self.assertIsNone(S.principle_plan(self.sheets["book_best"]))
        self.assertEqual(S.principle_key({"motif": "hanging", "reason_key": "hanging_line_opened"}),
                         "hanging_line_opened")
        self.assertEqual(S.principle_key({"motif": "pin", "reason_key": "pin_absolute"}), "pin")
        self.assertIsNone(S.principle_key({"motif": "mate", "reason_key": "mate"}))

    def test_hanging_piece_comes_from_the_neutral_fields(self):
        """The hanging piece is read from its English name (`piece_en`), else from the notation (`label`); the Korean
        name field is not read."""
        self.assertEqual(S.hanging_piece({"piece_en": "knight", "label": "Bc4"}), "knight")
        self.assertEqual(S.hanging_piece({"label": "Ne4"}), "knight")
        self.assertEqual(S.hanging_piece({"label": "Qd1"}), "queen")
        self.assertEqual(S.hanging_piece({"label": "e4"}), "pawn")
        self.assertIsNone(S.hanging_piece({"label": "Xe4"}))
        self.assertIsNone(S.hanging_piece({"piece": "룩", "square": "e4"}))       # only the Korean name (rook): unknown
        plan = self.find("old_sheet_hanging_without_piece_en", "hanging")["params"]
        self.assertEqual((plan["piece"], plan["square"]), ("knight", "e4"))

    def test_delta_rows_skip_equal_values(self):
        sheet = copy.deepcopy(self.sheets["bishop_pair_lost"])
        features = [row["params"]["feature"] for row in S.delta_rows(sheet)]
        self.assertIn("bishop_pair", features)
        for row in sheet["features"]["delta"]:
            row["played_data"] = copy.deepcopy(row.get("best_data"))
        self.assertEqual(S.delta_rows(sheet), [])
        self.assertEqual(S.delta_rows(self.sheets["best_played_prevents_threat"]), [])   # played move = best move

    def test_a_short_answer_keeps_all_its_evidence(self):
        """When no count reaches the window, the answer says all of its evidence that fits, not just three items."""
        evidence = ["e1", "e2", "e3", "e4", "e5"]
        self.assertEqual(S.fit_answer("h", evidence, "", "", 100, 200), "h e1 e2 e3 e4 e5")
        self.assertEqual(S.fit_answer("h", evidence, "", "", 100, 13), "h e1 e2 e3 e4")

    def test_fit_answer_prefers_three_items_and_cuts_with_an_ellipsis(self):
        evidence = ["a" * 10, "b" * 10, "c" * 10, "d" * 10]
        self.assertEqual(S.fit_answer("h" * 20, evidence, "", "t", 40, 80).count(" "), 4)
        self.assertEqual(S.fit_answer("h" * 20, evidence, "", "t", 10, 30), "h" * 20 + " t")   # no evidence
        cut = S.fit_answer("h" * 50, evidence, "", "t", 10, 30)
        self.assertEqual((len(cut), cut[-1]), (30, "…"))

    def test_style_and_coach_share_the_selection(self):
        from chess_tutor.llm import coach_prompt
        from chess_tutor.style import deep_aggregate
        self.assertIs(deep_aggregate.quiet_line, S.quiet_line)
        self.assertIs(coach_prompt.played_in_best_set, S.played_in_best_set)
        self.assertIs(coach_prompt.positional_items, S.positional_items)


class BoundaryTest(unittest.TestCase):
    CARD = PACKAGE / "card"

    def test_card_imports_neither_packs_nor_the_llm_layer(self):
        for path in sorted(self.CARD.rglob("*.py")):
            for name, _names in imports_of(path):
                with self.subTest(file=path.name, module=name):
                    self.assertFalse(name == "chess_tutor.locales" or name.startswith("chess_tutor.locales."), name)
                    self.assertFalse(name == "chess_tutor.llm" or name.startswith("chess_tutor.llm."), name)
                    self.assertFalse(name.startswith("chess_tutor.api"), name)

    def test_select_has_no_korean_string_literals(self):
        """The selection layer's string values contain no Hangul (comments and docstrings excluded)."""
        for path in sorted(self.CARD.rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            docstrings = {id(node.value) for node in ast.walk(tree)
                          if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                    with self.subTest(file=path.name, line=node.lineno):
                        self.assertIsNone(HANGUL.search(node.value), node.value[:60])
            # Check the non-docstring string tokens once more (f-string pieces included).
            for tok in tokenize.generate_tokens(io.StringIO(source).readline):
                if tok.type == tokenize.STRING and not tok.string.startswith(('"""', "'''")):
                    self.assertIsNone(HANGUL.search(tok.string), f"{path.name}:{tok.start[0]}")

    def test_only_the_registry_reaches_into_a_pack(self):
        """Outside `locales/`, nothing imports a pack module (`chess_tutor.locales.<tag>`) directly; packs come from the registry."""
        users = {}
        for path in sorted(PACKAGE.rglob("*.py")):
            rel = path.relative_to(PACKAGE.parent).as_posix()
            if rel.startswith("chess_tutor/locales/"):
                continue
            for name, names in imports_of(path):
                # The registry's public functions (pack choice, core text, message list, coach text and verifier lexicon
                # hooks) and language-neutral modules (`verify_tokens`) are open to all; a pack module is not.
                if name in ("chess_tutor.locales.verify_tokens", "chess_tutor.locales.message_keys"):
                    # Language-neutral: SAN shape, short-message key table (`LLMError` carries keys).
                    continue
                if name.startswith("chess_tutor.locales.") or (name == "chess_tutor.locales" and set(names)
                                                               - {"active_locale", "get_pack", "core_text",
                                                                  "message", "messages", "coach_text",
                                                                  "lexicon", "has_lexicon"}):
                    users.setdefault(rel, set()).update(names)
        self.assertEqual(users, {})


if __name__ == "__main__":
    unittest.main()

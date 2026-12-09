"""Weaknesses and key squares: `analysis/positional.py`, the fact sheet's `positional` block, card sentences, coach
prompt and verifier. Every position is hand-made; no engine calls.
"""
from __future__ import annotations

import random
import re
import unittest

import chess

from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis import positional as POS
from chess_tutor.analysis import severity as S
from chess_tutor.locales.ko import core as KO
from chess_tutor.analysis.cache import Analysis, pos_key
from chess_tutor.dev.factsheet_lint import lint_factsheet
from chess_tutor.card import select as SEL
from chess_tutor.llm import coach_prompt as P
from chess_tutor.locales.ko import render as R
from chess_tutor.llm import verify as V
from tests.fact_helpers import positional_lines as _positional_lines

W, B = chess.WHITE, chess.BLACK

# One per kind + a near miss of that kind.
FENS = {
    # Black b5: isolated, open in front. White Rb1 (directly on the b-file) and Na3 attack, black Kc6 defends.
    "weak_iso_heavy": "8/7n/2k5/1p5p/5P2/N1P4K/4r3/1R6 w - - 0 31",
    # Same position with white Nb3 blocking the b-file — the rook is no attacker (no file fact); only Na3 attacks.
    "weak_iso_blocked": "8/7n/2k5/1p5p/5P2/NNP4K/4r3/1R6 w - - 0 31",
    # White g3: backward pawn (f4, h4 advanced; g4 covered by black f5, h5); black Rg8 attacks down the g-file.
    "weak_backward": "6r1/8/3k4/5p1p/1p3P1P/6P1/R2K4/8 w - - 0 36",
    # White Kb1: a3 intact, b-file empty, c4 too far advanced → 2 damaged shield files. Black has a queen.
    "king_damaged": "8/8/4qpk1/4p3/2P5/P7/7Q/1K6 w - - 0 27",
    # White Kb1: black Rc6 on the pawnless c-file with no pawn in between.
    "king_heavy": "8/7k/2r3p1/4q3/8/P2R2Q1/1P6/1K6 w - - 0 29",
    # Same c-file but the black rook is behind its own c5 pawn → not an open line (only 1 damaged file, no item).
    "king_heavy_blocked": "8/7k/2r3p1/2p1q3/8/P2R2Q1/1P6/1K6 w - - 0 29",
    # The b7 pawn beside black Ka7 is level with the king but still a shield. Only the a-pawn advanced → no item.
    "king_level": "8/kp2q3/8/8/p6Q/4PP2/5K2/8 w - - 0 33",
    "king_level_gone": "8/k3q3/8/8/p6Q/4PP2/5K2/8 w - - 0 33",
    # White Kb1: the b2 pawn left for b3, and only black (Bh6) has a dark-squared bishop.
    "king_colour": "8/7k/6pb/3q4/8/PPP2N2/4Q3/1K6 w - - 0 24",
    # With the black bishop on a light square (g4), b2 is no colour hole.
    "king_colour_light": "8/7k/6p1/3q4/6b1/PPP2N2/4Q3/1K6 w - - 0 24",
    # White c6: passed pawn on the 6th rank (2 squares to promotion).
    "passed": "1r6/5k2/2P3p1/8/8/8/5K2/R7 b - - 0 40",
    "passed_5th": "1r6/5k2/6p1/2P5/8/8/5K2/R7 b - - 0 40",
    # White Nb5: a square black a5/c5 can never hit, supported by white a4/c4.
    "outpost_knight": "7r/3b4/5k2/pNp5/P1P5/6K1/4R3/8 w - - 0 32",
    "outpost_bishop": "7r/3b4/5k2/pBp5/P1P5/6K1/4R3/8 w - - 0 32",
    "outpost_rook": "7r/3b4/5k2/pRp5/P1P5/6K1/4R3/8 w - - 0 32",
    # Black's c7 pawn can advance to c6 and hit b5 → not a hole.
    "outpost_attackable": "7r/2pb4/5k2/pB6/P1P5/6K1/4R3/8 w - - 0 32",
    # Black Rf2 on white's 2nd rank, white king on the back rank. White Ra7 is no item (black king not on its back rank, no black pawns on the 7th).
    "rook7": "8/R7/4k2p/1p6/6P1/1P6/5r2/2K5 w - - 0 38",
    # A queen on the 2nd rank is not an item (excluded from measurement); this position has a white king-shield weakness instead.
    "queen7": "8/R7/4k2p/1p6/6P1/1P6/5q2/2K5 w - - 0 38",
    # Three at once (white king shield, black passed g3 pawn, white Nd5 outpost): only the first 2 in order.
    "cap3": "8/8/4qpk1/3Np3/2P2p2/P5p1/7Q/1K6 w - - 0 27",
    # White Kb1: black rook on the king file (b) and queen on the next file (a); sentence and marks show only the stronger line.
    "king_two_files": "7k/8/1r6/q7/8/8/2P5/1K1Q4 w - - 0 31",
    # A centre king (e1, e8) has no shield check (even with no pawns at all).
    "centre_king": "4k3/8/8/3q4/8/8/8/4K2Q w - - 0 30",
    # A colour hole, but white also has a dark-squared bishop (Be3) → no item.
    "colour_own_bishop": "8/7k/6pb/3q4/8/PPP1B3/4Q3/1K6 w - - 0 24",
    # Supported holes in the wrong zone: 3rd rank (Nd3), a-file (Na5).
    "outpost_rank3": "6k1/8/8/8/8/3N4/4P3/6K1 w - - 0 40",
    "outpost_a_file": "6k1/8/8/N7/1P6/8/8/6K1 w - - 0 40",
    # Two black weak pawns (d6, f5) with equal attackers: d6 wins as its square comes first seen from black (raw square numbers pick f5).
    "tiebreak_black": "1k5r/8/3p4/5p2/8/4P2B/8/3R2K1 w - - 0 33",
    # Black Rf2 is on white's 2nd rank but Rf1xf2 just wins it with white to move: no praise. With black to move it is an item.
    "rook7_hangs": "8/8/4k2p/1p6/6P1/1P6/5r2/2K2R2 w - - 0 38",
    "rook7_hangs_black_to_move": "8/8/4k2p/1p6/6P1/1P6/5r2/2K2R2 b - - 0 38",
    # Black to move wins white's passed c6 pawn with Rxc6 → no item. With white to move it is an item.
    "passed_hangs": "2r5/5k2/2P3p1/8/8/8/5K2/R7 b - - 0 40",
    "passed_hangs_white_to_move": "2r5/5k2/2P3p1/8/8/8/5K2/R7 w - - 0 40",
    # Finished games: stalemate (despite the passed a7 pawn), mate (despite the b7 rook), insufficient material.
    "stalemate": "k7/P7/1K6/8/8/8/8/8 b - - 0 60",
    "stalemate_white_to_move": "k7/P7/1K6/8/8/8/8/8 w - - 0 60",
    "mate": "k6R/1R6/1K6/8/8/8/8/8 b - - 0 60",
    "bare_kings": "8/8/4k3/8/8/2K5/8/8 w - - 0 70",
    # weak_iso_heavy + one more white rook (5 points of material) → decided position.
    "decided": "8/7n/2k5/1p5p/5P2/N1P4K/4r3/1R1R4 w - - 0 31",
}


def section(name: str, viewer: bool = W, score: float | None = None) -> dict:
    return POS.positional_section(chess.Board(FENS[name]), viewer, score=score, basis="before")


def kinds(name: str, viewer: bool = W) -> list[tuple[str, str, str]]:
    return [(it["kind"], it["owner"], it["square"]) for it in section(name, viewer)["items"]]


def raw_kinds(name: str) -> set[str]:
    return {it["kind"] for it in POS.detect(chess.Board(FENS[name]))}


class ComposedPositionsAreLegalTest(unittest.TestCase):
    def test_every_position_is_valid(self):
        for name, fen in FENS.items():
            with self.subTest(name=name):
                self.assertTrue(chess.Board(fen).is_valid())


class DetectorTest(unittest.TestCase):
    """One position per kind + one near miss."""

    def test_weak_pawn_isolated_with_heavy_file(self):
        item, = section("weak_iso_heavy")["items"]
        self.assertEqual((item["kind"], item["owner"], item["color"], item["square"]),
                         ("weak_pawn", "opponent", "black", "b5"))
        self.assertEqual((item["type"], item["attackers"], item["defenders"]), ("isolated", 2, 1))
        self.assertEqual((item["heavy_file"], item["heavy_piece"], item["heavy_square"]), ("b", "rook", "b1"))

    def test_rook_blocked_on_the_file_is_no_file_fact(self):
        item, = section("weak_iso_blocked")["items"]
        self.assertEqual((item["kind"], item["square"], item["attackers"]), ("weak_pawn", "b5", 1))
        self.assertIsNone(item["heavy_file"])
        self.assertIsNone(item["heavy_piece"])

    def test_backward_pawn(self):
        item, = section("weak_backward")["items"]
        self.assertEqual((item["kind"], item["owner"], item["square"], item["type"]),
                         ("weak_pawn", "me", "g3", "backward"))
        self.assertEqual((item["attackers"], item["defenders"], item["heavy_file"]), (1, 0, "g"))

    def test_king_shelter_damaged_files(self):
        item, = section("king_damaged")["items"]
        self.assertEqual((item["kind"], item["owner"], item["square"], item["damaged"]),
                         ("king_shelter", "me", "b1", 2))
        self.assertEqual((item["files"], item["colour"]), ([], None))

    def test_king_shelter_clear_heavy_file(self):
        item, = section("king_heavy")["items"]
        self.assertEqual((item["kind"], item["damaged"], item["files"]), ("king_shelter", 1, ["c"]))
        self.assertEqual(item["heavy"], [{"file": "c", "piece": "rook", "square": "c6"}])

    def test_rook_behind_its_own_pawn_is_not_a_heavy_file(self):
        self.assertEqual(kinds("king_heavy_blocked"), [])
        self.assertNotIn("king_shelter", raw_kinds("king_heavy_blocked"))

    def test_level_pawn_beside_the_king_is_a_shield(self):
        self.assertEqual(kinds("king_level"), [])
        # Without that pawn the same position is an item — the near miss really is due to that pawn.
        self.assertEqual(kinds("king_level_gone"), [("king_shelter", "opponent", "a7")])
        self.assertEqual(section("king_level_gone")["items"][0]["damaged"], 2)

    def test_colour_hole_needs_the_enemy_bishop(self):
        item, = section("king_colour")["items"]
        self.assertEqual((item["kind"], item["square"], item["damaged"], item["colour"]),
                         ("king_shelter", "b1", 0, "dark"))
        self.assertEqual(kinds("king_colour_light"), [])

    def test_passed_pawn_on_the_sixth(self):
        item, = section("passed", viewer=B)["items"]
        self.assertEqual((item["kind"], item["owner"], item["color"], item["square"], item["to_go"]),
                         ("passed_pawn", "me", "black", "c6", 2))
        self.assertEqual(kinds("passed_5th", viewer=B), [])

    def test_outpost_knight_and_bishop(self):
        for name, piece in (("outpost_knight", "knight"), ("outpost_bishop", "bishop")):
            with self.subTest(piece=piece):
                item, = section(name)["items"]
                self.assertEqual((item["kind"], item["owner"], item["square"], item["piece"], item["rank"]),
                                 ("outpost_piece", "opponent", "b5", piece, 5))

    def test_rook_or_queen_on_a_hole_is_nothing(self):
        self.assertEqual(kinds("outpost_rook"), [])
        self.assertNotIn("outpost_piece", raw_kinds("outpost_rook"))

    def test_bishop_on_a_pawn_attackable_square_is_nothing(self):
        self.assertEqual(kinds("outpost_attackable"), [])

    def test_rook_on_the_seventh(self):
        item, = section("rook7")["items"]
        self.assertEqual((item["kind"], item["owner"], item["square"]), ("rook_seventh", "me", "f2"))
        self.assertEqual((item["pawns_on_rank"], item["pawn_squares"], item["king_back"]), (0, [], True))
        # White Ra7: the black king is not on its back rank and no black pawns are on the 7th → not an item.
        self.assertEqual([it["square"] for it in POS.detect(chess.Board(FENS["rook7"]))
                          if it["kind"] == "rook_seventh"], [chess.F2])

    def test_queen_on_the_seventh_is_nothing(self):
        self.assertNotIn("rook_seventh", raw_kinds("queen7"))


class MutantGuardTest(unittest.TestCase):
    """Positions that break if one rule is widened."""

    def test_centre_king_has_no_shelter(self):
        self.assertEqual(raw_kinds("centre_king"), set())

    def test_own_bishop_of_that_colour_closes_the_hole(self):
        self.assertEqual(kinds("colour_own_bishop"), [])
        self.assertEqual(kinds("king_colour")[0][0], "king_shelter")

    def test_outpost_zone_is_ranks_4_to_6_and_files_b_to_g(self):
        self.assertEqual(raw_kinds("outpost_rank3"), set())
        self.assertEqual(raw_kinds("outpost_a_file"), set())

    def test_black_tie_break_uses_the_square_seen_from_black(self):
        self.assertEqual(sorted(it["square"] for it in POS.detect(chess.Board(FENS["tiebreak_black"]))),
                         [chess.F5, chess.D6])
        self.assertEqual(kinds("tiebreak_black"), [("weak_pawn", "opponent", "d6")])
        self.assertEqual(kinds("tiebreak_black", B), [("weak_pawn", "me", "d6")])


class HangingAssetAndGameOverTest(unittest.TestCase):
    """An asset that can be won right now is not praised (SEE >= 2 for the side to move, >= 1 for pawns). Finished games
    have no items. Both colours."""

    def _both(self, name: str) -> list[tuple[list, list]]:
        board = chess.Board(FENS[name])
        mirror = board.mirror()
        return [(kinds(name), [it["kind"] for it in POS.detect(board)]),
                ([(i["kind"], i["owner"], i["square"]) for i in POS.positional_section(mirror, B)["items"]],
                 [it["kind"] for it in POS.detect(mirror)])]

    def test_rook_on_the_seventh_that_can_be_taken(self):
        for shown, raw in self._both("rook7_hangs"):
            self.assertEqual((shown, raw), ([], []))
        self.assertEqual(kinds("rook7_hangs_black_to_move"), [("rook_seventh", "me", "f2")])

    def test_passed_pawn_that_can_be_taken(self):
        for shown, raw in self._both("passed_hangs"):
            self.assertEqual((shown, raw), ([], []))
        self.assertEqual(kinds("passed_hangs_white_to_move"), [("passed_pawn", "opponent", "c6")])

    def test_supported_outpost_is_not_winnable(self):
        """A piece on a hole is pawn-supported, so taking it with a piece gets recaptured (gain ≤ 1) — it stays."""
        board = chess.Board(FENS["outpost_knight"])
        board.turn = B                                     # black Bd7 eyes b5 but a4/c4 support it
        self.assertEqual([it["kind"] for it in POS.detect(board)], ["outpost_piece"])

    def test_game_over_shows_nothing(self):
        for name in ("stalemate", "mate", "bare_kings"):
            with self.subTest(name=name):
                sec = section(name)
                self.assertEqual((sec["game_over"], sec["items"], sec["none"]), (True, [], True))
        self.assertFalse(section("stalemate_white_to_move")["game_over"])
        self.assertEqual(kinds("stalemate_white_to_move"), [("passed_pawn", "opponent", "a7")])
        # The b7 rook in the mate position would be an item if the game weren't over.
        self.assertEqual(len(POS._rooks_on_seventh(chess.Board(FENS["mate"]), B)), 1)


class SelectTest(unittest.TestCase):
    def test_decided_by_material_shows_nothing(self):
        sec = section("decided")
        self.assertEqual((sec["decided"], sec["items"], sec["none"]), (True, [], True))
        self.assertEqual(raw_kinds("decided"), {"weak_pawn"})          # detected but not shown

    def test_decided_by_eval_shows_nothing(self):
        for score in (5.0, -5.0, 10.0):
            with self.subTest(score=score):
                self.assertTrue(section("weak_iso_heavy", score=score)["decided"])
                self.assertEqual(section("weak_iso_heavy", score=score)["items"], [])
        self.assertEqual(len(section("weak_iso_heavy", score=4.9)["items"]), 1)
        # An eval beats material: even 5 points up in material, an eval of +1 is not decided.
        self.assertFalse(section("decided", score=1.0)["decided"])

    def test_order_and_cap_of_two(self):
        self.assertEqual(len(POS.detect(chess.Board(FENS["cap3"]))), 3)
        self.assertEqual(kinds("cap3"), [("king_shelter", "me", "b1"), ("passed_pawn", "me", "g3")])
        self.assertEqual(kinds("cap3", viewer=B), [("king_shelter", "opponent", "b1"),
                                                   ("passed_pawn", "opponent", "g3")])

    @staticmethod
    def _weak(color: bool, square: int, attackers: int) -> dict:
        return {"kind": "weak_pawn", "color": color, "square": square, "attackers": attackers}

    def test_within_a_kind_viewer_first_then_attackers_and_one_weak_pawn_per_side(self):
        items = [self._weak(B, chess.D5, 3), self._weak(W, chess.C3, 1), self._weak(W, chess.E3, 2),
                 {"kind": "rook_seventh", "color": B, "square": chess.C7}]
        picked = POS.select(items, decided=False, viewer=W)
        self.assertEqual([(it["color"], it["square"]) for it in picked], [(W, chess.E3), (B, chess.D5)])
        picked = POS.select(items, decided=False, viewer=B)
        self.assertEqual([(it["color"], it["square"]) for it in picked], [(B, chess.D5), (W, chess.E3)])
        # Several weak pawns of one side: only one, and the next kind fills the free slot.
        only_white = [self._weak(W, chess.C3, 1), self._weak(W, chess.E3, 1),
                      {"kind": "rook_seventh", "color": B, "square": chess.C7}]
        picked = POS.select(only_white, decided=False, viewer=W)
        self.assertEqual([it["kind"] for it in picked], ["weak_pawn", "rook_seventh"])
        self.assertEqual(picked[0]["square"], chess.C3)          # ties go by square (seen from that side)

    def test_viewer_swap_flips_owner_only(self):
        for name in ("weak_iso_heavy", "king_heavy", "outpost_knight", "rook7", "passed"):
            with self.subTest(name=name):
                white, black = section(name, W)["items"], section(name, B)["items"]
                self.assertEqual([(i["kind"], i["square"], i["color"]) for i in white],
                                 [(i["kind"], i["square"], i["color"]) for i in black])
                self.assertEqual([i["owner"] for i in white],
                                 [{"me": "opponent", "opponent": "me"}[i["owner"]] for i in black])


def _mirror_text(text: str) -> str:
    text = re.sub(r"\b([a-h])([1-8])\b", lambda m: m.group(1) + str(9 - int(m.group(2))), text)
    return text.replace("흰 칸", "@").replace("검은 칸", "흰 칸").replace("@", "검은 칸")


def _mirrored(items: list[dict]) -> list[tuple]:
    return [(it["kind"], not it["color"], chess.square_mirror(it["square"])) for it in items]


class MirrorPropertyTest(unittest.TestCase):
    """Mirrored position + flipped viewer = mirrored items (same order): the same rules apply to both sides."""

    def _check(self, board: chess.Board, viewer: bool) -> None:
        mirror = board.mirror()
        a = POS.select(POS.detect(board), decided=POS.is_decided(board, None), viewer=viewer)
        b = POS.select(POS.detect(mirror), decided=POS.is_decided(mirror, None), viewer=not viewer)
        self.assertEqual(_mirrored(a), [(it["kind"], it["color"], it["square"]) for it in b], board.fen())
        # Sentences match too: ranks flip, and flipping vertically swaps square colour (g2 light ↔ g7 dark).
        texts = [R.positional_sentence(it) for it in POS.positional_section(board, viewer)["items"]]
        mirrored = [R.positional_sentence(it) for it in POS.positional_section(mirror, not viewer)["items"]]
        self.assertEqual([_mirror_text(t) for t in texts], mirrored, board.fen())
        self.assertEqual(sorted(_mirrored(POS.detect(board))),
                         sorted((it["kind"], it["color"], it["square"]) for it in POS.detect(mirror)))

    def test_composed_positions(self):
        for name, fen in FENS.items():
            for viewer in (W, B):
                with self.subTest(name=name, viewer=viewer):
                    self._check(chess.Board(fen), viewer)

    def test_random_play_from_the_composed_positions(self):
        """Every position reached by 40 seeded random legal moves from each composed position."""
        rng = random.Random(63)
        checked = 0
        for fen in FENS.values():
            board = chess.Board(fen)
            for _ in range(40):
                moves = list(board.legal_moves)
                if not moves:
                    break
                board.push(rng.choice(moves))
                self._check(board, rng.choice((W, B)))
                checked += 1
        self.assertGreater(checked, 500)


class FactsheetBlockTest(unittest.TestCase):
    """Fact sheet `positional`: the board after the played move, owner from the viewer, the decided gate uses that
    board's eval."""

    BEFORE = "7r/3b4/5k2/p1p5/P1P5/2N3K1/4R3/8 w - - 0 32"       # Nc3-b5 enters the outpost

    def _sheet(self, *, viewer: str | None, score_cp: int = 60, played: str = "c3b5") -> dict:
        board = chess.Board(self.BEFORE)
        move = chess.Move.from_uci(played)
        after = board.copy(stack=False)
        after.push(move)
        base = Analysis(pos_key=pos_key(board), engine_id="fake", budget="chat", budget_key="chat", depth=10,
                        nodes=1, time_ms=1, exact=True, my_color=W,
                        lines_white=[{"rank": 1, "san": board.san(move), "uci": played, "cp_white": score_cp,
                                      "mate_white": None, "pv_san": [board.san(move)], "pv_uci": [played]}])
        reply = next(iter(after.legal_moves))
        after_played = Analysis(pos_key=pos_key(after), engine_id="fake", budget="chat", budget_key="chat",
                                depth=10, nodes=1, time_ms=1, exact=True, my_color=W,
                                lines_white=[{"rank": 1, "san": after.san(reply), "uci": reply.uci(),
                                              "cp_white": score_cp, "mate_white": None,
                                              "pv_san": [after.san(reply)], "pv_uci": [reply.uci()]}])
        judgement = S.judge(score_cp / 100, score_cp / 100, ok_moves=[board.san(move)],
                            best_san=board.san(move), played_san=board.san(move))
        context = {"game_id": "t", "ply": 1}
        if viewer:
            context.update({"viewer_color": viewer, "mover_is_viewer": viewer == "white"})
        return FS.build_factsheet(board_before=board, my_color=W, base=base, played_move=move,
                                  after_played=after_played, judgement=judgement, threats={}, context=context)

    def test_block_is_about_the_board_after_the_move(self):
        sheet = self._sheet(viewer="white")
        self.assertEqual(sheet["schema"], "factsheet/v1.5")
        block = sheet["positional"]
        self.assertEqual((block["basis"], block["viewer"], block["decided"], block["none"]),
                         ("after_played", "white", False, False))
        self.assertEqual([(i["kind"], i["owner"], i["square"]) for i in block["items"]],
                         [("outpost_piece", "opponent", "b5")])
        # The pre-move board (knight on c3) has no outpost — the block was measured after the move.
        self.assertEqual(POS.detect(chess.Board(self.BEFORE)), [])

    def test_owner_follows_the_game_owner(self):
        block = self._sheet(viewer="black")["positional"]
        self.assertEqual(block["viewer"], "black")
        self.assertEqual(block["items"][0]["owner"], "me")
        # Outside a game (no viewer) it is from the mover's side.
        self.assertEqual(self._sheet(viewer=None)["positional"]["viewer"], "white")

    def test_decided_after_the_move_hides_items(self):
        block = self._sheet(viewer="white", score_cp=650)["positional"]
        self.assertEqual((block["decided"], block["items"], block["none"]), (True, [], True))

    def test_lint_knows_the_block(self):
        report = lint_factsheet(self._sheet(viewer="white"))
        self.assertEqual(report["errors"], 0, report["issues"])
        broken = self._sheet(viewer="white")
        broken["positional"]["items"] = None
        self.assertTrue(any(i["path"] == "positional.items" for i in lint_factsheet(broken)["issues"]))

    def test_no_pawn_weakness_delta_row(self):
        """No broad "pawn weakness" comparison row: it would conflict with the weak-pawn definition and read as causal."""
        sheet = self._sheet(viewer="white")
        self.assertNotIn("pawn_weakness", {row["feature"] for row in sheet["features"]["delta"]})
        self.assertNotIn("pawn_weakness", KO.DELTA_LABELS)


def _item(name: str, viewer: bool = W) -> dict:
    return section(name, viewer)["items"][0]


SENTENCE_END_RE = re.compile(r"(?:요|다)\.(?:\s|$)")


class SentenceTest(unittest.TestCase):
    EXPECTED = {
        ("weak_iso_heavy", W): "상대 b5 폰은 옆 파일에 같은 편 폰이 없는 고립된 약한 폰이에요. "
                               "b파일의 내 룩을 포함해 내 기물 2개가 노리고, 상대 기물 1개가 지켜요.",
        ("weak_iso_heavy", B): "내 b5 폰은 옆 파일에 같은 편 폰이 없는 고립된 약한 폰이에요. "
                               "b파일의 상대 룩을 포함해 상대 기물 2개가 노리고, 내 기물 1개가 지켜요.",
        ("weak_iso_blocked", W): "상대 b5 폰은 옆 파일에 같은 편 폰이 없는 고립된 약한 폰이에요. "
                                 "내 기물 1개가 노리고, 상대 기물 1개가 지켜요.",
        ("weak_backward", W): "내 g3 폰은 옆 폰들보다 뒤처져 폰으로 지킬 수 없는 약한 폰이에요. "
                              "g파일의 상대 룩이 노리고, 지키는 내 기물은 없어요.",
        ("weak_backward", B): "상대 g3 폰은 옆 폰들보다 뒤처져 폰으로 지킬 수 없는 약한 폰이에요. "
                              "g파일의 내 룩이 노리고, 지키는 상대 기물은 없어요.",
        ("king_damaged", W): "내 킹 주변이 약해요 — 킹 앞 폰 2개가 없거나 앞으로 나갔어요. 상대 퀸이 판에 있어요.",
        ("king_damaged", B): "상대 킹 주변이 약해요 — 킹 앞 폰 2개가 없거나 앞으로 나갔어요. 내 퀸이 판에 있어요.",
        ("king_heavy", W): "내 킹 주변이 약해요 — 내 폰이 없는 c파일에 상대 룩이 있어요. 상대 퀸이 판에 있어요.",
        ("king_heavy", B): "상대 킹 주변이 약해요 — 상대 폰이 없는 c파일에 내 룩이 있어요. 내 퀸이 판에 있어요.",
        ("king_two_files", W): "내 킹 주변이 약해요 — 내 폰이 없는 b파일에 상대 룩이 있고, 킹 앞 폰 2개가 없거나 앞으로 "
                               "나갔어요. 상대 퀸이 판에 있어요.",
        ("king_colour", W): "내 킹 주변이 약해요 — 킹 앞 b파일 폰이 떠났고 검은 칸 비숍은 상대에게만 있어요. "
                            "상대 퀸이 판에 있어요.",
        ("king_colour", B): "상대 킹 주변이 약해요 — 킹 앞 b파일 폰이 떠났고 검은 칸 비숍은 나에게만 있어요. "
                            "내 퀸이 판에 있어요.",
        ("passed", W): "내 c6 폰은 통과한 폰이에요. 승격까지 2칸 남았고, 막거나 잡을 상대 폰이 없어요.",
        ("passed", B): "상대 c6 폰은 통과한 폰이에요. 승격까지 2칸 남았고, 막거나 잡을 내 폰이 없어요.",
        ("outpost_knight", W): "내 나이트가 b5 요충지에 있어요. 상대 폰으로는 쫓아낼 수 없고, 내 폰이 받쳐 줘요.",
        ("outpost_knight", B): "상대 나이트가 b5 요충지에 있어요. 내 폰으로는 쫓아낼 수 없고, 상대 폰이 받쳐 줘요.",
        ("outpost_bishop", W): "내 비숍이 b5 요충지에 있어요. 상대 폰으로는 쫓아낼 수 없고, 내 폰이 받쳐 줘요.",
        ("rook7", W): "상대 f2 룩이 내 진영 둘째 줄까지 들어왔어요. 내 킹은 맨 뒷줄에 있어요.",
        ("rook7", B): "내 f2 룩이 상대 진영 둘째 줄까지 들어왔어요. 상대 킹은 맨 뒷줄에 있어요.",
    }

    def test_each_kind_for_both_owners(self):
        for (name, viewer), text in self.EXPECTED.items():
            with self.subTest(name=name, viewer=viewer):
                self.assertEqual(R.positional_sentence(_item(name, viewer)), text)

    def test_rook_with_pawns_on_the_rank(self):
        item = {"kind": "rook_seventh", "owner": "opponent", "color": "black", "square": "c7", "pawns_on_rank": 2}
        self.assertEqual(R.positional_sentence(item),
                         "내 c7 룩이 상대 진영 둘째 줄까지 들어왔어요. 그 줄에 상대 폰이 2개 있어요.")

    def test_king_with_every_reason(self):
        """At most two reasons (open line, damaged shield, colour hole) and only the first open line; no "the queen is on the
        board" if the queen was already named. "Pawnless" means the king side's pawns: the attacker's pawn may still be on
        that file (Qh3 + its h2 pawn)."""
        item = {"kind": "king_shelter", "owner": "me", "color": "black", "square": "g8", "damaged": 2,
                "heavy": [{"file": "h", "piece": "queen", "square": "h3"}, {"file": "g", "piece": "rook", "square": "g1"}],
                "colour": "light"}
        self.assertEqual(R.positional_sentence(item),
                         "내 킹 주변이 약해요 — 내 폰이 없는 h파일에 상대 퀸이 있고, 킹 앞 폰 2개가 없거나 앞으로 나갔어요.")
        self.assertEqual([m["square"] for m in SEL.positional_marks(item) if m["mark"] == "open_file"],
                         ["h3", "h4", "h5", "h6", "h7", "h8"])

    def test_king_line_has_one_file_clause_and_is_short(self):
        text = R.positional_sentence(_item("king_two_files"))
        self.assertEqual(text.count("파일에"), 1)
        self.assertEqual(_item("king_two_files")["heavy"][0], {"file": "b", "piece": "rook", "square": "b6"})
        for (name, viewer) in self.EXPECTED:
            if name.startswith("king"):
                with self.subTest(name=name):
                    self.assertLessEqual(len(R.positional_sentence(_item(name, viewer))), 80)

    def test_copy_rules(self):
        """At most two short sentences, polite register, no advice, no causality ("with this move/because"), no "newly"."""
        for (name, viewer) in self.EXPECTED:
            text = R.positional_sentence(_item(name, viewer))
            with self.subTest(text=text):
                self.assertLessEqual(len(SENTENCE_END_RE.findall(text)), 2)
                self.assertTrue(text.endswith("요."))
                for banned in ("이 수", "때문", "두세요", "하세요", "새로", "겨눠", "다.", "아웃포스트"):
                    self.assertNotIn(banned, text)


class FactLineTest(unittest.TestCase):
    def _lines(self, name: str, viewer: bool = W) -> list[dict]:
        sheet = {"positional": section(name, viewer), "context": {}, "engine": {}}
        return [line for line in R.render_fact_lines(sheet) if line["kind"] == "positional"]

    def test_line_shape_glyph_tag_and_marks(self):
        line, = self._lines("weak_iso_heavy")
        self.assertEqual(line["positional"]["tag"], "상대 약점")
        self.assertEqual((line["positional"]["favours"], line["positional"]["semantic"]), ("me", "best"))
        self.assertEqual(line["positional"]["marks"], [{"square": "b5", "mark": "weak_point"}])
        self.assertEqual((line["squares"], line["moves"]), (["b5"], []))
        line, = self._lines("weak_iso_heavy", B)
        self.assertEqual((line["positional"]["tag"], line["positional"]["semantic"]), ("내 약점", "threat"))

    def test_outpost_tag_and_ring(self):
        line, = self._lines("outpost_knight")
        self.assertEqual((line["positional"]["tag"], line["positional"]["semantic"]), ("내 강점", "best"))
        self.assertEqual(line["positional"]["marks"], [{"square": "b5", "mark": "key_square"}])
        line, = self._lines("outpost_knight", B)
        self.assertEqual((line["positional"]["tag"], line["positional"]["semantic"]), ("상대 강점", "threat"))

    def test_asset_tags(self):
        """Asset kinds (passed pawn, outpost, invading rook) are tagged "my/opponent's strength"; weakness kinds (king shield,
        weak pawn) "my/opponent's weakness"."""
        cases = {("passed", W): "내 강점", ("passed", B): "상대 강점", ("rook7", W): "상대 강점",
                 ("rook7", B): "내 강점", ("king_heavy", W): "내 약점", ("king_heavy", B): "상대 약점",
                 ("weak_backward", W): "내 약점", ("weak_backward", B): "상대 약점"}
        for (name, viewer), tag in cases.items():
            with self.subTest(name=name, viewer=viewer):
                line, = self._lines(name, viewer)
                self.assertEqual(line["positional"]["tag"], tag)

    def test_passed_pawn_path_to_promotion(self):
        line, = self._lines("passed", B)
        self.assertEqual(line["positional"]["marks"], [
            {"square": "c6", "mark": "passed_path", "part": "pawn"},
            {"square": "c7", "mark": "passed_path", "part": "path"},
            {"square": "c8", "mark": "passed_path", "part": "path"},
        ])
        mirrored = SEL.positional_marks({"kind": "passed_pawn", "color": "white", "square": "g3", "to_go": 2})
        self.assertEqual([m["square"] for m in mirrored], ["g3", "g2", "g1"])

    def test_king_heavy_file_stripe_and_rook_marks(self):
        line, = self._lines("king_heavy")
        marks = line["positional"]["marks"]
        self.assertEqual(marks[0], {"square": "b1", "mark": "weak_point"})
        self.assertEqual([m["square"] for m in marks[1:]], ["c1", "c2", "c3", "c4", "c5", "c6"])
        self.assertTrue(all(m["mark"] == "open_file" for m in marks[1:]))
        self.assertEqual(line["squares"], ["b1"])
        rook = SEL.positional_marks({"kind": "rook_seventh", "square": "c7", "pawn_squares": ["a7", "b7"]})
        self.assertEqual(rook, [{"square": "c7", "mark": "key_square"}, {"square": "a7", "mark": "weak_point"},
                                {"square": "b7", "mark": "weak_point"}])

    def test_at_most_two_lines_in_order(self):
        lines = self._lines("cap3")
        self.assertEqual([line["positional"]["key"] for line in lines], ["king_shelter", "passed_pawn"])
        sheet = {"positional": {"items": section("cap3")["items"] * 3}}
        self.assertEqual(len(_positional_lines(sheet)), 2)

    def test_nothing_when_none_or_old_sheet(self):
        self.assertEqual(self._lines("king_level"), [])
        self.assertEqual(_positional_lines({}), [])
        self.assertEqual(_positional_lines({"positional": {"items": [{"kind": "unknown", "owner": "me",
                                                                       "square": "a1"}]}}), [])

    def test_no_old_weak_pawn_feature_line(self):
        sheet = {"positional": section("weak_iso_heavy"), "context": {"my_color": "white"},
                 "features": {"now": {"pawns": {"isolated": {"white": ["c3", "f4"]}, "doubled": {"white": []},
                                                "backward": {"white": []}}}}}
        texts = [line["text"] for line in R.render_fact_lines(sheet)]
        self.assertFalse(any("약한 폰:" in t for t in texts), texts)


def _coach_sheet(name: str | None, viewer: bool = W) -> dict:
    sheet = {"context": {"my_color": "white", "mover_is_viewer": viewer == W},
             "engine": {"multipv": [], "judgement": None},
             "features": {"now": {"pawns": {"isolated": {"white": ["c3"]}, "doubled": {"white": []},
                                            "backward": {"white": []}, "holes": {"white": ["d4"]},
                                            "passed": {"white": [], "black": []}, "open_files": ["e"]}},
                          "delta": []},
             "tactics": {}, "threats": {}, "coverage": {"not_computed": []}}
    if name:
        sheet["positional"] = section(name, viewer)
    return sheet


class CoachPromptTest(unittest.TestCase):
    def test_system_rule(self):
        self.assertIn("positional.items", P.system_prompt("ko"))
        self.assertIn("이유가", P.system_prompt("ko"))
        self.assertIn("이 수로", P.system_prompt("ko"))

    def test_facts_carry_the_items_with_the_card_sentence(self):
        facts = P.trim_facts(_coach_sheet("weak_iso_heavy"))
        block = facts["positional"]
        self.assertEqual((block["basis"], block["decided"], block["none"]), ("before", False, False))
        item, = block["items"]
        self.assertEqual((item["kind"], item["owner"], item["square"], item["attackers"], item["heavy_file"]),
                         ("weak_pawn", "opponent", "b5", 2, "b"))
        self.assertEqual(item["sentence"], SentenceTest.EXPECTED[("weak_iso_heavy", W)])
        self.assertNotIn("marks", item)

    def test_empty_and_old_sheets_say_none(self):
        self.assertEqual(P.trim_facts(_coach_sheet("king_level"))["positional"]["none"], True)
        self.assertEqual(P.trim_facts(_coach_sheet(None))["positional"],
                         {"basis": None, "decided": False, "items": [], "none": True})

    def test_old_broad_pawn_lists_are_not_given(self):
        pawns = P.trim_facts(_coach_sheet("weak_iso_heavy"))["features"]["now"]["pawns"]
        self.assertEqual(set(pawns), {"passed", "open_files"})


class VerifierTest(unittest.TestCase):
    def _kinds(self, text: str, sheet: dict) -> list[str]:
        return [i["kind"] for i in V.verify(text, sheet)["issues"] if i["kind"] == "unsupported_positional"]

    def test_invented_terms_are_flagged(self):
        sheet = _coach_sheet("king_level")
        for text in ("e4는 좋은 요충지예요.", "상대 d6 폰은 고립된 약한 폰이에요.", "룩이 7랭크에 들어갔어요.",
                     "내 킹 주변이 약해요.", "아웃포스트를 노려요.", "통과한 폰이 무서워요.", "킹 방패가 무너졌어요."):
            with self.subTest(text=text):
                self.assertEqual(self._kinds(text, sheet), ["unsupported_positional"])

    def test_negated_terms_pass(self):
        sheet = _coach_sheet("king_level")
        for text in ("뚜렷한 요충지는 없어요.", "약한 폰은 없어요.", "킹 주변이 약하지 않아요.", "통과한 폰은 아니에요."):
            with self.subTest(text=text):
                self.assertEqual(self._kinds(text, sheet), [])

    def test_backed_terms_pass(self):
        cases = {"weak_iso_heavy": "상대 b5 폰은 고립된 약한 폰이에요.",
                 "outpost_knight": "내 나이트가 b5 요충지에 있어요.",
                 "king_heavy": "내 킹 주변이 약해요.",
                 "passed": "c6 통과한 폰이 있어요."}
        for name, text in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self._kinds(text, _coach_sheet(name)), [])
        # An outpost item doesn't back weak-pawn wording.
        self.assertEqual(self._kinds("고립된 폰이 약점이에요.", _coach_sheet("outpost_knight")),
                         ["unsupported_positional"])

    def test_king_hole_and_quantified_negations(self):
        king = _coach_sheet("king_heavy")
        self.assertEqual(self._kinds("킹 주변에 구멍이 생겼어요.", king), [])
        self.assertEqual(self._kinds("킹 앞에 구멍이 났어요.", king), [])
        self.assertEqual(self._kinds("킹 주변에 구멍이 생겼어요.", _coach_sheet("king_level")),
                         ["unsupported_positional"])
        none = _coach_sheet("king_level")
        for text in ("약한 폰이 하나도 없어요.", "요충지는 전혀 없어요.", "통과한 폰은 딱히 없어요."):
            with self.subTest(text=text):
                self.assertEqual(self._kinds(text, none), [])
        self.assertEqual(self._kinds("약한 폰을 지킬 수 없어요.", none), ["unsupported_positional"])

    def test_passed_pawn_backed_by_the_sheet_facts(self):
        sheet = _coach_sheet("king_level")
        sheet["features"]["now"]["pawns"]["passed"] = {"white": ["a4"], "black": []}
        self.assertEqual(self._kinds("a4 통과한 폰이 있어요.", sheet), [])


if __name__ == "__main__":
    unittest.main()

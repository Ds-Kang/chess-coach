"""The hallucination checker (`llm/verify.py`): what must be caught sits next to what must not be caught.

Flagging correct answers destroys trust in the green badge, so coach-style and template answers are pinned as "must pass"
(hand-written for the public positions in `tests/llm_sheets.py`; local `private/bench` answers too when present).
"""
from __future__ import annotations

import importlib.util
import json
import os
import random
import unittest
from pathlib import Path

import chess

from chess_tutor.analysis.recommend import SAME_SEARCH_EPS
from chess_tutor.locales.ko.render import render_template_event
from chess_tutor.llm.verify import _number_issues, verify
from tests import llm_sheets
from tests.llm_sheets import (
    BISHOP_TAKES,
    BISHOP_UP,
    EVEN,
    KNIGHT_PAWNS,
    PAWN_RACE,
    PAWNS_ONLY,
    QUEEN_A4,
    QUEEN_B5,
    ROOK_D1,
    ROOK_PAWNS,
    composed_sheet,
    issue_pairs,
    ok_sheet,
    with_eval,
)

REPO = Path(__file__).resolve().parents[2]


def kinds(text: str, sheet: dict) -> list[tuple[str, str | None]]:
    return [(i["kind"], i["token"]) for i in verify(text, sheet)["issues"]]


class TableMixin:
    def check_table(self, sheet: dict, rows: list[tuple[str, list[tuple[str, str | None]]]]):
        for text, expected in rows:
            with self.subTest(text=text):
                self.assertEqual(kinds(text, sheet), expected)


class SheetShapeTests(unittest.TestCase):
    def test_multipv_is_best_first(self):
        """Real sheets list MultiPV lines best first; a later line may beat an earlier one only within
        `SAME_SEARCH_EPS` (search noise)."""
        for name in ("evergreen_qxf3", "blitz_qe5", "tal_rf7", "tal_qc7_other_side", "italian"):
            scores = [line["score"] for line in getattr(llm_sheets, name)()["engine"]["multipv"]]
            with self.subTest(sheet=name):
                self.assertTrue(all(later <= earlier + SAME_SEARCH_EPS for earlier, later in zip(scores, scores[1:])),
                                scores)


class RoleTests(TableMixin, unittest.TestCase):
    """A move must have the right role, not just appear anywhere in the sheet."""

    def test_wrong_roles_are_flagged(self):
        self.check_table(llm_sheets.italian(), [
            ("최선은 Bc4다. Bb5는 나쁜 수다.", [("role_mismatch", "Bc4")]),     # calls the played move (rank 3) best
            ("최선은 Nxe4다.", [("role_mismatch", "Nxe4")]),                   # calls the opponent's threat my best move
            ("Bc4가 최선이다.", [("role_mismatch", "Bc4")]),
            ("최선수는 d4다.", [("role_mismatch", "d4")]),                      # rank 2
            ("♘g5가 최선이다.", [("role_mismatch", "Ng5")]),                    # figurine, not the bare square g5
            ("내가 둔 수는 Bb5다.", [("role_mismatch", "Bb5")]),
            ("상대의 위협은 Bb5다.", [("role_mismatch", "Bb5")]),
            ("상대의 최선은 Bb5다.", [("role_mismatch", "Bb5")]),
            ("상대의 f3 나이트가 e5를 노린다.", [("piece_mismatch", "f3")]),     # the f3 knight is mine
            ("내 c6 나이트가 e5를 지킨다.", [("piece_mismatch", "c6")]),
        ])

    def test_correct_role_answers_pass(self):
        self.check_table(llm_sheets.italian(), [
            ("최선은 Bb5다.", []),
            ("최선수 Bb5는 e5를 지키는 c6 나이트를 노린다.", []),
            ("♗b5가 최선이다.", []),
            ("Bc4는 최선이 아니다. 최선은 Bb5다.", []),
            ("최선은 Bc4가 아니라 Bb5다.", []),
            ("Bc4는 최선에 가깝지만 조금 못하다.", []),
            ("Bc4가 최선이었을까? 엔진은 Bb5를 골랐다.", []),
            ("최선수는 Nxe4를 막는다.", []),                                   # Nxe4 is the object
            ("내가 둔 수 Bc4는 실수다.", []),
            ("실제로 둔 Bc4는 Nf6에 걸린다.", []),
            ("상대의 위협은 Nxe4다.", []),
            ("상대의 최선은 Nf6이다.", []),                                     # refutation after the played move
            ("Bb5 a6 뒤 최선은 Ba4다.", []),                                   # best move in another position
            ("내 f3 나이트가 e5를 노린다. 상대의 c6 나이트가 지킨다.", []),
        ])

    def test_game_position_phrasings(self):
        self.check_table(llm_sheets.evergreen_qxf3(), [
            ("최선의 수순은 Bd4 cxd4 Qxf3다.", []),
            ("Bd4가 최선인 이유는 c3을 노리기 때문이다.", []),
            ("최선은 Bd4, 차선은 Qh3다.", []),
            ("최선은 c3을 노리는 Bd4다.", []),
            ("최선은 g2 칸을 노리는 수가 아니라 e7을 지키는 수다.", []),
            ("위협은 Rxe7+다.", []),
            ("상대는 Rxe7+가 최선이다.", []),
            ("비숍을 d4로 옮겨 c3을 노린다.", []),
            ("최선은 Qh3다.", [("role_mismatch", "Qh3")]),
            ("Qxf3가 최선이다.", [("role_mismatch", "Qxf3")]),
            ("상대의 위협은 Kd8이다.", [("role_mismatch", "Kd8")]),       # it is **my** reply inside the threat line
            ("상대의 e8 킹이 약하다.", [("piece_mismatch", "e8")]),
        ])

    def test_viewer_is_not_the_mover(self):
        # White views Black's move: "the move the opponent played" is the played move, the opponent's c6 knight is Black's.
        self.check_table(llm_sheets.tal_qc7_other_side(), [
            ("상대가 둔 수 Qc7은 괜찮은 수다.", []),
            ("상대의 c6 나이트가 d4를 노린다.", []),
            ("내 e3 비숍이 d4를 지킨다.", []),
            ("상대가 둔 수 Nxd4는 괜찮은 수다.", [("role_mismatch", "Nxd4")]),
            ("내 c6 나이트가 d4를 노린다.", [("piece_mismatch", "c6")]),
        ])


class SquareTests(TableMixin, unittest.TestCase):
    """A square name with a particle is not a pawn move; a move said in words (knight to c3) is a move."""

    def test_square_mentions_are_not_moves(self):
        self.check_table(llm_sheets.italian(), [
            ("d3를 지키는 폰이 필요하다.", []),
            ("나중에 c3에 폰을 세운다.", []),
            ("e5 폰이 d4까지 막는다.", []),
        ])

    def test_pawn_move_with_particle_is_still_a_move(self):
        self.check_table(llm_sheets.italian(), [
            ("대신 d3를 두면 어땠을까.", [("unsupported_move", "d3")]),
            ("d4를 두면 중앙이 열린다.", []),                                   # d4 is the rank-2 candidate
        ])

    def test_spoken_piece_move(self):
        self.check_table(llm_sheets.italian(), [
            ("나이트를 c3으로 보내 d5를 노린다.", [("unsupported_move", "Nc3")]),
            ("비숍을 b5로 보내 c6 나이트를 묶는다.", []),                        # Bb5
            ("나이트를 d4로 보내 되잡는다.", []),                               # Nxd4 from the line
            ("퀸을 e2로 옮겨 e4를 지킨다.", [("unsupported_move", "Qe2")]),
            ("퀸을 h5로 보내는 계획도 있다.", []),                              # not playable now (the f3 knight blocks it)
        ])


# Variants of `llm_sheets.ROOK_D1` (not real games).
ROOK_E3 = "2k5/1p6/8/3n4/8/P3R3/8/1K6 w - - 0 1"        # rook on e3 — Rd1 is not playable and there is no rook on d1
ROOK_D4 = "2k5/1p6/8/3n4/3R4/P7/8/1K6 w - - 0 1"        # Rd1 is playable
ROOK_A8 = "R7/1pk5/8/3n4/8/P7/8/1K1R4 w - - 0 1"         # rooks on a8 and d1 — Ra8 is not playable
ROOK_D8 = "3R4/1pk5/8/3p4/8/P7/8/1K6 w - - 0 1"          # rook on d8, black pawn on d5 — Rd8 is not playable
ROOKS_A_FILE = "R7/2k5/8/8/8/r7/8/1K6 w - - 0 1"         # white rook a8, black rook a3 — Rxa3 is playable
ROOK_TWO_CAPTURES = "R6b/2k5/8/8/8/r7/8/1K6 w - - 0 1"   # the a8 rook can take both the a3 rook and the h8 bishop


class PieceNameTests(TableMixin, unittest.TestCase):
    """In "the most cramped piece is Rd1", `Rd1` is not a move but the rook on d1."""

    def test_name_of_a_piece_that_is_there(self):
        self.check_table(composed_sheet(ROOK_D1, best=("Rxd5", "d1d5")), [
            ("가장 답답한 건 Rd1이에요.", []),
            ("Rd1이 갇혀 있어요.", []),
            ("Rd1 룩은 d5 나이트를 노려요.", []),
            ("Nd5가 d1 룩을 막고 있어요.", []),                      # names Black's knight (White to move, so not a move)
        ])

    def test_name_of_a_piece_that_is_not_there(self):
        self.check_table(composed_sheet(ROOK_E3, best=("Re8+", "e3e8")), [
            ("가장 답답한 기물은 Rd1이에요.", [("piece_mismatch", "Rd1")]),
            ("Rd1이 갇혀 있어요.", [("piece_mismatch", "Rd1")]),
            ("최선은 Rd1이에요.", [("illegal_move", "Rd1")]),          # without a naming wording it stays a move
        ])

    def test_legal_move_stays_a_move(self):
        self.check_table(composed_sheet(ROOK_D4, best=("Rxd5", "d4d5")), [
            ("Rd1로 물러나면 어때요?", [("unsupported_move", "Rd1")]),
            ("최선은 Rxd5예요.", []),
        ])

    def test_capture_or_check_is_a_move(self):
        self.check_table(composed_sheet(ROOK_D1, best=("Rxd5", "d1d5")), [
            ("Rxd7을 두면 돼요.", [("illegal_move", "Rxd7")]),       # the d5 knight blocks it
            ("Rd1+로 체크해요.", [("illegal_move", "Rd1+")]),         # a check sign means it is not a name
            ("Rd2를 두면 돼요.", [("unsupported_move", "Rd2")]),
        ])

    def test_name_of_a_piece_down_the_engine_line(self):
        # The best line Rxd5 b5 Rxb5 ends with the rook on b5: on none of the three reference boards, only along the line.
        sheet = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"])
        self.check_table(sheet, [
            ("수순 끝에서 가장 답답한 건 Rb5예요.", []),
            ("수순 끝에서 가장 답답한 건 Rb6예요.", [("piece_mismatch", "Rb6")]),
        ])

    def test_move_words_keep_a_move(self):
        # With move words ("go to", "play") it is a move even if the rook already stands there (an unplayable move).
        self.check_table(composed_sheet(ROOK_D1, best=("Rxd5", "d1d5")), [
            ("Rd1을 두세요.", [("illegal_move", "Rd1")]),
            ("Rd1으로 가면 좋아요.", [("illegal_move", "Rd1")]),
            ("Rd1로 침투하면 돼요.", [("illegal_move", "Rd1")]),
            ("Rd1로 두면 좋아요.", [("illegal_move", "Rd1")]),
            # The instrumental particle ("with Rd1") and the numeral "two" (spelled like "play") are not move words.
            ("Rd1로 d파일을 지켜요.", []),
            ("Rd1로 d5 나이트를 노려요.", []),
            ("Rd1은 두 칸 위의 a3 폰을 지켜요.", []),
            ("Rd1은 두 개의 칸을 지켜요.", []),
        ])
        self.check_table(composed_sheet(ROOK_E3, best=("Re8+", "e3e8")), [
            ("Rd1로 d5 나이트를 노려요.", [("illegal_move", "Rd1")]),       # no rook on d1 — no naming wording, so a move
        ])

    def test_one_issue_per_wrong_name(self):
        # "the Rd1 rook" reads both as a name (`Rd1`) and as square + piece ("the d1 rook"), but warns once. A name
        # that is right on a board along the line is not re-checked as square + piece.
        self.check_table(composed_sheet(ROOK_E3, best=("Re8+", "e3e8")),
                         [("Rd1 룩이 갇혀 있어요.", [("piece_mismatch", "Rd1")])])
        sheet = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"])
        self.check_table(sheet, [("수순 끝의 Rb5 룩이 좋아요.", [])])

    def test_advice_after_ro_stays_a_name(self):
        # If a piece already stands on that square, advice after the instrumental particle may mean "keep doing it with
        # that piece", so it is read as a name: a false "not playable" warning is worse than missing an invented move.
        self.check_table(composed_sheet(ROOK_A8, best=("Rxd5", "d1d5")), [
            ("Ra8로 룩을 지키세요.", []),
            ("Ra8로 룩을 지켜야 해요.", []),
            ("Ra8로 b8을 지키세요.", []),
            ("Ra8로 b8을 계속 지키세요.", []),
            ("Ra8로 b8을 지켜요.", []),
            ("Rd1이 갇혀 있어요.", []),
            ("Ra7로 룩을 지키세요.", [("unsupported_move", "Ra7")]),     # a playable move stays a move
        ])
        self.check_table(composed_sheet(ROOK_D8), [
            ("Rd8로 d파일을 지키는 걸 잊지 마세요.", []),
            ("Rd8로 d파일을 지키는 점을 기억하세요.", []),
            ("Rd8로 d5 폰을 노리는 걸 눈여겨보세요.", []),
        ])
        self.check_table(composed_sheet(ROOK_D1, best=("Rxd5", "d1d5")), [
            ("Rd1로 d파일을 지키는 걸 기억하세요.", []),
            ("상대는 Rd1로 d파일을 지켜야 해요.", []),
            ("Rd1로 d파일을 지키세요.", []),
            ("Rd1로 버티세요.", []),
            ("Rd1로 d5 나이트를 압박하세요.", []),
        ])

    def test_capture_named_by_piece(self):
        # "take the d5 knight with Rd1" = the d1 rook capturing on d5 (Rxd5), checked as that legal move.
        self.check_table(composed_sheet(ROOK_D1, best=("Rxd5", "d1d5")), [
            ("Rd1로 d5 나이트를 잡으세요.", []),
            ("Rd1로 나이트를 잡아야 해요.", []),
        ])
        self.check_table(composed_sheet(ROOK_D1), [("Rd1로 d5 나이트를 잡으세요.", [("unsupported_move", "Rxd5")])])
        self.check_table(composed_sheet(ROOKS_A_FILE, best=("Rxa3", "a8a3")), [
            ("Ra8로 a3 룩을 잡으세요.", []),
            ("Ra8로 a3 룩을 잡아야 해요.", []),
        ])
        self.check_table(composed_sheet(ROOKS_A_FILE), [("Ra8로 a3 룩을 잡으세요.", [("unsupported_move", "Rxa3")])])
        # With no square or piece named, it passes if any of the rook's legal captures is in the sheet, otherwise
        # `unsupported_move` (not `illegal_move`).
        self.check_table(composed_sheet(ROOK_TWO_CAPTURES, best=("Rxh8", "a8h8")), [
            ("Ra8로 기물을 잡으세요.", []),
            ("Ra8로 잡으세요.", []),
        ])
        self.check_table(composed_sheet(ROOK_TWO_CAPTURES), [
            ("Ra8로 기물을 잡으세요.", [("unsupported_move", "Ra8")]),
            ("Ra8로 잡으세요.", [("unsupported_move", "Ra8")]),
        ])
        self.check_table(composed_sheet(ROOK_D1), [
            ("Rd1로 기물을 잡으세요.", [("unsupported_move", "Rxd5")]),      # Rxd5 is the only legal capture
            ("Rd1로 d5 비숍을 잡으세요.", [("piece_mismatch", "d5")]),      # d5 is a knight — only the square + piece warning
        ])

    def test_bench_piece_name(self):
        # A bench answer, "White's Re1 (the rook on e1)", was once flagged as an illegal move; there is a white rook on e1.
        self.check_table(llm_sheets.evergreen_qxf3(), [("백의 Re1(e1의 룩)이 Rxe7+로 즉시 공격해요.", [])])


class MaterialTests(TableMixin, unittest.TestCase):
    """Material claims (1/3/3/5/9) are checked against the board with no tolerance; the side is the one named (the
    viewer if none)."""

    def test_true_claims_pass(self):
        self.check_table(composed_sheet(ROOK_D1), [
            ("물량은 내가 2점 앞서요.", []),
            ("물량은 상대가 2점 뒤져요.", []),
            ("백이 물량에서 2점 앞서요.", []),
            ("흑은 물량이 2점 불리해요.", []),
            ("내가 2점 더 많은 물량을 갖고 있어요.", []),
            ("결국 물량 3점을 잃어요.", []),                          # a change, not the material on the board
            ("물량은 같지 않아요.", []),
        ])

    def test_false_claims_are_flagged(self):
        self.check_table(composed_sheet(ROOK_D1), [
            ("물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            ("물량은 상대가 2점 앞서요.", [("material_mismatch", "물량은 상대가 2점 앞서")]),
            ("물량 2점 손해예요.", [("material_mismatch", "물량 2점 손해")]),
            ("흑이 2점 더 많은 물량을 갖고 있어요.", [("material_mismatch", "2점 더 많은 물량")]),
            ("물량은 같아요.", [("material_mismatch", "물량은 같")]),
        ])

    def test_black_viewer(self):
        self.check_table(composed_sheet(ROOK_D1, viewer="black"), [
            ("물량 2점 손해예요.", []),
            ("물량은 내가 2점 앞서요.", [("material_mismatch", "물량은 내가 2점 앞서")]),
            ("백이 물량에서 2점 앞서요.", []),
        ])

    def test_even(self):
        self.check_table(composed_sheet(EVEN), [
            ("물량이 같아요.", []),
            ("물량 동등이에요.", []),
            ("물량은 내가 1점 앞서요.", [("material_mismatch", "물량은 내가 1점 앞서")]),
        ])

    def test_side_attached_to_material(self):
        # The side is read from words such as the possessive, "from X's standpoint", "than X", "now". White +2.
        self.check_table(composed_sheet(ROOK_D1), [
            ("흑의 물량이 2점 적어요.", []),
            ("상대편의 물량은 2점 적어요.", []),
            ("백의 물량이 2점 많아요.", []),
            ("흑 입장에서는 물량이 2점 뒤져요.", []),
            ("흑 기준으로 물량이 2점 적어요.", []),
            ("흑은 백보다 물량이 2점 적어요.", []),
            ("상대는 지금 물량에서 2점 뒤져요.", []),
            ("흑 쪽에서 보면 물량이 2점 불리해요.", []),
            ("상대보다 물량이 2점 많아요.", []),                          # the comparison target is not the side → viewer
            ("상대의 물량이 2점 많아요.", [("material_mismatch", "물량이 2점 많아")]),
            ("흑 입장에서는 물량이 2점 앞서요.", [("material_mismatch", "물량이 2점 앞서")]),
        ])

    def test_unattached_side_is_not_judged(self):
        # A side word in the sentence that may not attach to the material claim: not judged.
        self.check_table(composed_sheet(ROOK_D1), [("상대 나이트가 강하지만 물량은 2점 뒤져요.", [])])

    def test_negation_change_and_hypothesis(self):
        self.check_table(composed_sheet(ROOK_D1), [
            ("물량이 똑같지는 않아요.", []),
            ("물량은 동등하지 않아요.", []),
            ("물량은 대등하지 않아요.", []),
            ("물량 2점 손해는 아니에요.", []),
            ("물량은 내가 3점 앞서지는 않아요.", []),
            ("물량은 내가 3점 앞서나요?", []),
            ("물량이 같아지려면 폰 두 개를 더 잡아야 해요.", []),
            ("물량은 내가 3점 앞서야 해요.", []),
            ("이기려면 물량은 내가 3점 앞서요.", []),                      # leading hypothetical (`MATERIAL_HYPO_RE`)
            ("상대가 3점 더 많은 물량을 갖고 있지 않아요.", []),           # negation at the end of the sentence
            ("물량은 내가 3점 앞선 상태가 아니에요.", []),
            ("물량 2점 손해를 감수하더라도 공격이 좋아요.", []),
            ("이 수로 물량 2점 손해가 나요.", []),
            ("물량 2점 손해를 보는 수예요.", []),
            ("룩을 내줘서 물량에서 2점 손해예요.", []),
            ("1.5점 더 많은 물량을 갖고 있어요.", []),                    # the 5 of "1.5 points" is not read
        ])

    def test_conditional_and_change_use_the_lines(self):
        line = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"])
        self.check_table(line, [
            ("폰까지 잡으면 물량은 내가 6점 앞서요.", []),
            ("끝까지 진행되면 물량은 내가 6점 앞서요.", []),
            ("수순대로 이어지면 물량은 내가 6점 앞서요.", []),
            ("룩으로 나이트와 폰을 잡아 물량은 내가 6점 앞서게 돼요.", []),
            ("폰까지 잡으면 물량은 내가 7점 앞서요.", [("material_mismatch", "물량은 내가 7점 앞서")]),
            ("Rxd5 b5 뒤에 물량이 같아져요.", [("material_mismatch", "물량이 같")]),
        ])
        # Without the line, conditional and change wordings are not judged.
        self.check_table(composed_sheet(ROOK_D1), [
            ("나이트를 잡으면 물량은 같아요.", []),
            ("물량이 같아져요.", []),
        ])

    def test_detail_states_the_board(self):
        detail = verify("상대의 물량이 2점 많아요.", composed_sheet(ROOK_D1))["issues"][0]["detail"]
        self.assertEqual(detail, "‘물량이 2점 많아’ — 이 포지션은 상대가 2점 뒤져요.")
        detail = verify("물량은 내가 1점 앞서요.", composed_sheet(EVEN))["issues"][0]["detail"]
        self.assertEqual(detail, "‘물량은 내가 1점 앞서’ — 이 포지션은 물량이 같아요.")

    def test_after_the_best_move(self):
        # On the board after the best move Rxd5 (one of the three reference boards) White is 5 up.
        self.check_table(composed_sheet(ROOK_D1, best=("Rxd5", "d1d5")), [
            ("Rxd5 뒤에는 물량이 내가 5점 앞서요.", []),
            ("물량은 내가 5점 앞서요.", []),
        ])

    def test_later_line_claims(self):
        sheet = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"])
        self.check_table(sheet, [
            ("최선 수순을 끝까지 두면 물량은 내가 6점 앞서요.", []),        # after Rxb5
            ("물량: 최선수를 두면 내가 6점 앞서요.", []),                   # card comparison-table form
            ("최선 수순을 끝까지 두면 물량은 내가 7점 앞서요.",
             [("material_mismatch", "물량은 내가 7점 앞서")]),
            ("물량은 내가 6점 앞서요.", [("material_mismatch", "물량은 내가 6점 앞서")]),   # about the current board
        ])
        # Without the line, after-the-line wordings are not judged.
        self.check_table(composed_sheet(ROOK_D1, best=("Rxd5", "d1d5")), [
            ("최선 수순을 끝까지 두면 물량은 내가 7점 앞서요.", []),
        ])

    def test_present_anchor_uses_the_current_board(self):
        # The current board is White +2, +5 after the best move Rxd5, +6 at the end of the line (Rxb5).
        sheet = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"])
        self.check_table(sheet, [
            ("현재 물량은 내가 2점 앞서요.", []),
            ("지금 물량은 내가 2점 앞서요.", []),
            ("물량은 지금 내가 2점 앞서요.", []),
            ("이 포지션에서 물량은 내가 2점 앞서요.", []),
            ("현재 물량은 내가 5점 앞서요.", [("material_mismatch", "물량은 내가 5점 앞서")]),     # true only after the best move
            ("지금 보드에서 물량은 내가 5점 앞서요.", [("material_mismatch", "물량은 내가 5점 앞서")]),
            ("물량은 지금 상대가 5점 뒤져요.", [("material_mismatch", "물량은 지금 상대가 5점 뒤져")]),
            # A claim with no anchor word only has to match one of the three reference boards.
            ("물량은 내가 5점 앞서요.", []),
            # Even with "now", a line wording is checked along the line; a move or capture wording before it may mean the
            # board after that move.
            ("지금 최선 수순을 끝까지 두면 물량은 내가 6점 앞서요.", []),
            ("지금 Rxd5로 나이트를 잡아 물량은 내가 5점 앞서요.", []),
            ("지금 룩으로 나이트를 잡아 물량은 내가 5점 앞서요.", []),
        ])
        detail = verify("현재 물량은 내가 5점 앞서요.", sheet)["issues"][0]["detail"]
        self.assertEqual(detail, "‘물량은 내가 5점 앞서’ — 이 포지션은 내가 2점 앞서요.")

    def test_present_includes_the_board_after_the_played_move(self):
        # Chat verifies against the board before the played move, the screen shows the board after it: "now" means both.
        # +5 after the played Rxd5 (takes the knight), +2 before it; the best move Kc2 does not change material.
        took = composed_sheet(ROOK_D1, best=("Kc2", "b1c2"), played=("Rxd5", "d1d5"))
        self.check_table(took, [
            ("좋은 수예요. 지금 물량은 내가 5점 앞서요.", []),
            ("둔 수가 나이트를 가져와서 지금 물량은 내가 5점 앞서요.", []),
            ("지금 물량은 내가 2점 앞서요.", []),
            ("지금 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
        ])
        # +2 after the played Rd2, +5 after the best move Rxd5, which is not "now"; the warning describes the screen.
        moved = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), played=("Rd2", "d1d2"))
        self.check_table(moved, [
            ("지금 물량은 내가 5점 앞서요.", [("material_mismatch", "물량은 내가 5점 앞서")]),
            ("지금 룩으로 나이트를 없애서 물량은 내가 5점 앞서요.", []),     # capture wording: may be about the best move
            ("지금 룩으로 나이트를 처리하고 나면 물량은 내가 5점 앞서요.", []),
        ])
        detail = verify("지금 물량은 내가 5점 앞서요.", moved)["issues"][0]["detail"]
        self.assertEqual(detail, "‘물량은 내가 5점 앞서’ — 화면의 판(둔 수 뒤)은 내가 2점 앞서요.")

    def test_non_conditional_markers(self):
        # "whereas", "position" (a noun), "to sum up", "so far", "at present", "overall" and "behind, but" are not
        # other-position words: the material claim after them is judged.
        sheet = composed_sheet(ROOK_D1)
        self.check_table(sheet, [
            ("반면 물량은 내가 2점 앞서요.", []),
            ("반면 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            ("이 국면 전체로 보면 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            ("정리하면 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            ("지금까지 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            ("물량은 현재로는 내가 3점 앞서요.", [("material_mismatch", "물량은 현재로는 내가 3점 앞서")]),
            ("전체적으로는 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            ("공간에서는 뒤지지만 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            ("요약하면 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            ("다시 말하면 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            ("상황을 정리하면, 물량은 내가 3점 앞서요.", [("material_mismatch", "물량은 내가 3점 앞서")]),
            # Real conditionals are still other-position words (not judged without a line).
            ("나이트를 잡으면 물량은 내가 3점 앞서요.", []),
            ("나이트를 잡은 뒤에는 물량은 내가 3점 앞서요.", []),
        ])

    def test_tidying_up_pieces_is_a_conditional(self):
        # "clear off the pieces" (the "to sum up" verb after an object) is the position after the trades, not a discourse
        # marker.
        line = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"],
                              pv_san=["Rxd5", "b5", "Rxb5"])
        self.check_table(line, [
            ("교환으로 기물을 정리하면 물량은 내가 6점 앞서요.", []),          # true at the end of the line (Rxb5)
            ("상대 기물을 정리하면 최선은 Rxb5예요.", []),                    # best move in another position — role not judged
            ("정리하면 최선은 Rxb5예요.", [("role_mismatch", "Rxb5")]),       # sentence start: discourse marker, claim now
            # Even with a comma, "clear off" after an object is a conditional.
            ("교환으로 기물을 정리하면, 물량은 내가 6점 앞서요.", []),
            ("기물을 모두 정리하면, 물량은 내가 6점 앞서요.", []),
            ("상대 기물을 정리하면, 최선은 Rxb5예요.", []),
            # At a sentence start, "summing up so far / the situation" is a discourse marker: judged about the current board.
            ("지금까지를 정리하면, 물량은 내가 6점 앞서요.", [("material_mismatch", "물량은 내가 6점 앞서")]),
            ("상황을 정리하면, 최선은 Rxb5예요.", [("role_mismatch", "Rxb5")]),
        ])


class NumberTests(TableMixin, unittest.TestCase):
    """Evaluations are pawn-unit scores: any percentage is a wrong number, and a drop is matched only against the drop
    value."""

    def test_any_percent_is_flagged(self):
        sheet = llm_sheets.evergreen_qxf3()
        for text in ("승률이 61%p 떨어집니다.", "승률이 61%포인트 떨어집니다.",
                     "승률이 61퍼센트포인트 떨어집니다.", "승률이 61% 떨어집니다.",
                     "승률 차이는 61%다.", "승률이 44.6%에서 시작한다."):
            with self.subTest(text=text):
                self.assertEqual([k for k, _ in kinds(text, sheet)], ["number_mismatch"])

    def test_correct_numbers_pass(self):
        self.check_table(llm_sheets.evergreen_qxf3(), [
            ("Qxf3는 큰 실수다(5.2점 하락).", []),
            ("평가가 약 5점 떨어졌다.", []),
            ("평가가 −0.1에서 −5.2로 5.2 떨어졌다.", []),
            ("상대는 Rxe7+로 기물을 잡는 수를 낸다(5.7점 손해).", []),
            ("참고로 Bd4를 둬도 평가는 −0.1이라 앞서는 국면은 아니다.", []),
            ("백 쪽에서 보면 평가는 +5.2다.", []),                       # value from the other side's view
            ("나이트를 내주면 3점 손해다.", []),                          # material talk with a unit
        ])

    def test_wrong_numbers_are_flagged(self):
        self.check_table(llm_sheets.evergreen_qxf3(), [
            ("평가가 516 떨어진다.", [("number_mismatch", "516 떨어")]),       # raw centipawns
            ("평가가 2.6 떨어진다.", [("number_mismatch", "2.6 떨어")]),
            ("평가가 2.6점을 잃는다.", [("number_mismatch", "2.6점을 잃")]),
            ("하락 폭은 7.5다.", [("number_mismatch", "하락 폭은 7.5")]),
            ("이 수 뒤 평가는 +3.5다.", [("number_mismatch", "+3.5")]),
        ])

    def test_monte_carlo_centipawns_never_pass(self):
        # The model states raw centipawns (×100); none may pass.
        rng = random.Random(1)
        passed = total = 0
        for _ in range(3000):
            before = round(rng.uniform(-4.0, 4.0), 2)
            drop = round(rng.uniform(0.5, 6.0), 2)
            after = round(before - drop, 2)
            total += 1
            sheet = {"engine": {"judgement": {"drop": drop, "score_before": before, "score_after": after}},
                     "threats": {}}
            if not _number_issues(f"평가가 {round(drop * 100)} 떨어진다", sheet):
                passed += 1
        self.assertEqual(passed, 0, f"{passed}/{total}")


class ToneTests(TableMixin, unittest.TestCase):
    """A negation is not an assertion; playing down a big mistake is caught too."""

    def test_negation_is_not_assertion(self):
        ok_sheet = llm_sheets.with_judgement(llm_sheets.italian(), label="ok", label_text="괜찮은 수",
                                             drop=0.1)
        self.check_table(ok_sheet, [
            ("Bc4는 블런더는 아니다. 심각한 문제는 없다.", []),
            ("Bc4를 큰 실수라고 보기는 어렵다.", []),
            ("Bc4는 블런더다.", [("tone", "블런더")]),
        ])
        unjudged = llm_sheets.with_judgement(llm_sheets.italian(), label="unjudged", label_text="판정 안 함")
        self.check_table(unjudged, [
            ("Bc4는 실수가 아니다.", []),
            ("이미 기운 국면이라 이 수가 실수인지는 따지지 않는다.", []),
            ("이미 이긴 국면이라 좋은 수, 나쁜 수를 따지지 않는다.", []),
            ("Bc4는 실수다.", [("tone", "실수")]),
        ])

    def test_minimizing_a_mistake_is_flagged(self):
        self.check_table(llm_sheets.italian(), [          # judgement: mistake
            ("Bc4는 괜찮은 수다. 차이가 작다.", [("tone", "괜찮은 수")]),
            ("둔 수 Bc4는 최선과 차이가 작다.", [("tone", "차이가 작")]),
            ("Bc4는 좋은 수처럼 보이지만 실수다.", []),
            ("Bc4는 나쁘지 않아 보이지만 e4를 버린다.", []),
            ("Bc4 대신 Bb5가 좋은 수였다.", []),
            ("Bc4는 좋은 수가 아니다.", []),
            ("이 수는 최선과 큰 차이가 없다.", [("tone", "큰 차이가 없")]),
        ])


class CoachAnswerTests(unittest.TestCase):
    """Coach-style answers and template answers. Only known wrong answers may be flagged."""

    SHEETS = (llm_sheets.evergreen_qxf3, llm_sheets.blitz_qe5, llm_sheets.tal_rf7)
    BENCH_SHEETS = REPO / "private" / "bench" / "llm_sheets.py"
    """Sheets of the positions the local benches ran on (`ply30`, `ply32`, `ply46`); untracked."""
    KNOWN_BAD: dict[str, str] = {}
    """Known wrong bench answers, token → kind. Percentages are skipped: the bench answers use a win-probability scale
    the sheets do not carry."""

    def bench_sheets(self) -> dict:
        if not self.BENCH_SHEETS.exists():
            return {}
        spec = importlib.util.spec_from_file_location("bench_llm_sheets", self.BENCH_SHEETS)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return {30: module.ply30, 32: module.ply32, 46: module.ply46}

    def bench_rows(self, sheets: dict):
        for name in ("llm_models.json", "llm_models_latin.json", "llm_models_nothink.json"):
            path = REPO / "private" / "bench" / name
            if not path.exists():
                continue
            for row in json.loads(path.read_text(encoding="utf-8"))["rows"]:
                if row.get("text") and row.get("ply") in sheets:
                    yield f"{name}:{row.get('model')}:{row.get('position')}", row["ply"], row["text"]

    def test_bench_answers(self):
        if os.environ.get("CHESS_TUTOR_GOLDEN_HARVEST"):
            self.skipTest("private bench answers stay out of the tracked verifier corpus")
        sheets = self.bench_sheets()
        rows = list(self.bench_rows(sheets))
        if not rows:
            self.skipTest("private/bench answers or their sheets are not there")
        for name, ply, text in rows:
            with self.subTest(name=name):
                issues = verify(text, sheets[ply]())["issues"]
                for issue in issues:
                    if issue["kind"] == "number_mismatch" and "%" in (issue["token"] or ""):
                        continue             # win-probability percentages: never on the sheet
                    self.assertEqual(self.KNOWN_BAD.get(issue["token"]), issue["kind"], issue)

    def test_hand_written_answers(self):
        # Hand-written answers shaped like real coach answers (bold conclusion, reason line, Refutation line).
        answers = [
            (llm_sheets.evergreen_qxf3,
             "**Qxf3는 방어해야 할 약점을 나뒀다.**\n\ne7의 나이트가 e1 룩에 공격받고 있는데, 퀸이 킹 곁을 떠났다. "
             "Qxf3를 두니 흰색이 Rxe7+로 킹을 직접 친다. 반면 Bd4를 두면 c3의 폰을 비숍으로 노려서 이 공격이 "
             "먹히지 않는다. 결과: 평가가 5.2점 떨어진다."),
            (llm_sheets.evergreen_qxf3,
             "평가가 −0.1에서 −5.2로 5.2 떨어졌습니다. 가장 큰 문제는 **e 파일의 킹이 그대로 "
             "노출**되어 상대가 Rxe7+로 강하게 쳐들어간다는 점입니다. 최선의 Bd4는 이 위협을 정확히 막습니다."),
            (llm_sheets.tal_rf7,
             "큰 실수입니다(2.8점 하락).\n\n**문제:** Rf7 두고 나니 e7의 비숍은 지켰지만 h4 뒤 g6으로 킹 앞이 "
             "열려요.\n\n**최고수:** Bd8이라면 e7의 비숍을 먼저 빼면서 상대 e1의 룩 공격도 피합니다."),
            (llm_sheets.blitz_qe5,
             "Qe5는 퀸이 b 파일을 떠나 Qb7+ 체크를 당하는 큰 실수입니다.\n- Refutation: Qb7+(c7의 퀸이 "
             "체크) Ka4 이후 계속\n- h5·Qb1이었다면 평가를 지킬 수 있었음"),
        ]
        for sheet, text in answers:
            with self.subTest(text=text[:30]):
                self.assertEqual(verify(text, sheet())["issues"], [])

    def test_templates_pass(self):
        # Template answers are verified too (chat.py does when there is no LLM answer); none may be flagged.
        sheets = [f() for f in self.SHEETS] + [llm_sheets.tal_qc7_other_side()]
        for sheet in sheets:
            for question in (None, "왜 이 수가 나쁘지?", "대신 최선수는 뭐가 다른가?"):
                text = render_template_event(sheet, question)["text"]
                with self.subTest(text=text[:40]):
                    self.assertEqual(verify(text, sheet)["issues"], [])

    def test_result_shape_is_unchanged(self):
        result = verify("최선은 Bc4다.", llm_sheets.italian())
        self.assertEqual(set(result), {"ok", "issues"})
        self.assertFalse(result["ok"])
        self.assertEqual(set(result["issues"][0]), {"kind", "detail", "token"})


class SanBeatsPieceWordTests(TableMixin, unittest.TestCase):
    """A SAN in the same sentence beats the capture inferred from a piece name; the square/piece said to be captured
    must match that SAN."""

    def test_explicit_san_wins_over_the_inferred_capture(self):
        # "take a pawn with Qa4" must not be inferred as Qa4's legal Qxa7 when the sentence names a SAN, else a missing
        # Qxa7 warns about a move the answer never said.
        self.check_table(composed_sheet(QUEEN_A4), [
            ("Qa4로 폰을 잡을 수 있어요(Qxb7).", [("illegal_move", "Qxb7")]),
            ("Qa4로 폰을 잡아요, 바로 Qxb7로요.", [("illegal_move", "Qxb7")]),
            # A SAN in another sentence may not be that capture's move — the inferred capture is checked.
            ("Qa4로 폰을 잡을 수 있어요. 바로 Qxb7이에요.", [("unsupported_move", "Qxa7"), ("illegal_move", "Qxb7")]),
            ("Qxb7로 폰을 잡을 수 있어요.", [("illegal_move", "Qxb7")]),
            ("Qa4로 폰을 잡아요(Qxa7).", [("unsupported_move", "Qxa7")]),
            # Without a SAN, the piece's legal captures are checked.
            ("Qa4로 폰을 잡을 수 있어요.", [("unsupported_move", "Qxa7")]),
        ])
        self.check_table(composed_sheet(QUEEN_A4, best=("Qxa7", "a4a7")), [
            ("Qa4로 폰을 잡을 수 있어요(Qxb7).", [("illegal_move", "Qxb7")]),
            ("Qa4로 폰을 잡아요(Qxa7).", []),
            ("Qa4로 폰을 잡을 수 있어요.", []),
        ])

    def test_capture_words_must_agree_with_the_san(self):
        sheet = composed_sheet(QUEEN_A4, best=("Qxa7", "a4a7"))
        self.check_table(sheet, [
            ("Qxa7로 a7 폰을 잡아요.", []),
            ("Qxa7로 폰을 잡아요.", []),
            ("Qxa7로 잡아요.", []),                                          # no square or piece named
            ("Qxa7로 b7 폰을 잡아요.", [("piece_mismatch", "Qxa7")]),        # Qxa7 takes the a7 pawn
            ("Qxa7로 나이트를 잡아요.", [("piece_mismatch", "Qxa7")]),
            ("Qa4로 나이트를 잡아요(Qxa7).", [("piece_mismatch", "Qxa7")]),  # piece name + SAN in the same sentence
            ("Qxa7로 b7 나이트를 잡아요.", [("piece_mismatch", "b7")]),      # no knight on b7 — only the square + piece warning
        ])
        detail = verify("Qxa7로 b7 폰을 잡아요.", sheet)["issues"][0]["detail"]
        self.assertEqual(detail, "‘Qxa7로 b7 폰을 잡아’ — Qxa7이 잡는 기물은 a7의 폰이에요.")

    def test_two_captures_compared_in_one_sentence(self):
        # A sentence comparing a piece-name capture with another capturing SAN: an unattached SAN is not matched.
        sheet = composed_sheet(QUEEN_B5, best=("Qxa7", "a4a7"), pv_san=["Qxa7", "Ke7", "Qxb5"])
        self.check_table(sheet, [
            ("Qa4로 b5 폰을 잡을 수 있지만 Qxa7이 더 나아요.", []),
            ("Qa4로 b5 폰을 잡을 수도 있고 Qxa7도 좋아요.", []),
            ("Qa4로 폰을 잡을 수 있지만 Qxa7이 더 나아요.", []),            # a correct capture (Qxa7 takes a pawn)
            ("Qa4로 b5 폰을 잡아요(Qxa7).", [("piece_mismatch", "Qxa7")]),   # an attached SAN is matched
            ("Qa4로 b5 폰을 잡아요(Qxb5).", []),
            # A SAN after the capture verb, or before "than / later / not", is not that capture's move.
            ("Qa4로 b5 폰을 잡으면 Qxa7보다 나아요.", []),
            ("Qa4로 b5 폰을 잡아도 Qxa7보다는 못해요.", []),
            ("Qa4로 b5 폰을 잡으세요, Qxa7은 나중에요.", []),
            ("Qa4로 b5 폰을 잡는 게 Qxa7보다 나아요.", []),
            ("Qa4로 b5 폰을 잡아요(Qxa7이 아니라 Qxb5).", []),
            ("Qa4로 b5 폰을 잡아요(Qxa7 대신).", []),
            # A SAN that is surely that capture's move: (b) in brackets right after the verb ending, (c) after
            # "i.e. / namely / that is".
            ("Qa4로 b5 폰을 잡을 수 있어요(Qxa7).", [("piece_mismatch", "Qxa7")]),
            ("Qa4로 b5 폰을 잡아요, 즉 Qxa7.", [("piece_mismatch", "Qxa7")]),
            ("Qa4로 b5 폰을 잡아요, 바로 Qxa7로요.", [("piece_mismatch", "Qxa7")]),
            ("Qa4로 b5 폰을 잡아요 곧 Qxa7.", [("piece_mismatch", "Qxa7")]),
            ("Qa4로 b5 폰을 잡아요, 즉 Qxb5.", []),
            # (a) a SAN used as the instrument (right before the "with" particle): that SAN is the capture.
            ("Qxa7로 b5 폰을 잡아요.", [("piece_mismatch", "Qxa7")]),
            ("Qxb5로 b5 폰을 잡아요.", []),
        ])
        # Without Qxb5 in the sheet, the Qa4 capture in a comparing sentence is checked as its legal move (Qxb5).
        self.check_table(composed_sheet(QUEEN_B5, best=("Qxa7", "a4a7")), [
            ("Qa4로 b5 폰을 잡을 수 있지만 Qxa7이 더 나아요.", [("unsupported_move", "Qxb5+")]),
        ])

    def test_san_not_playable_now_is_left_to_the_san_check(self):
        # What a later move in the line captures is unknown on the current board — not matched with the capture.
        sheet = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"],
                               pv_san=["Rxd5", "b5", "Rxb5"])
        self.check_table(sheet, [("Rxb5로 나이트를 잡아요.", [])])


class MaterialWithoutTheWordTests(TableMixin, unittest.TestCase):
    """Material claims without the word "material", as side + points or pawn count. Claims outside the boundary
    (evaluation, overall position) are not judged."""

    def test_points_both_sides(self):
        # ROOK_D1: White +2. Side words: White, Black, I, opponent.
        self.check_table(composed_sheet(ROOK_D1), [
            ("지금 백이 2점 앞서요.", []),
            ("흑이 2점 뒤져요.", []),
            ("내가 2점 앞서요.", []),
            ("상대는 2점 뒤져 있어요.", []),
            ("지금 백이 4점 앞서요.", [("material_mismatch", "백이 4점 앞서")]),
            ("흑이 2점 앞서요.", [("material_mismatch", "흑이 2점 앞서")]),
            ("상대가 2점 더 많아요.", [("material_mismatch", "상대가 2점 더 많아")]),
        ])
        self.check_table(composed_sheet(ROOK_D1, viewer="black"), [
            ("내가 2점 뒤져요.", []),
            ("상대가 2점 앞서요.", []),
            ("내가 2점 앞서요.", [("material_mismatch", "내가 2점 앞서")]),
        ])
        detail = verify("지금 백이 4점 앞서요.", composed_sheet(ROOK_D1))["issues"][0]["detail"]
        self.assertEqual(detail, "‘백이 4점 앞서’ — 이 포지션은 백이 2점 앞서요.")

    def test_pawn_counts(self):
        # ROOK_PAWNS: material White +3, Black has 2 pawns more. Passes if either difference matches.
        self.check_table(composed_sheet(ROOK_PAWNS), [
            ("흑이 폰 두 개 더 많아요.", []),
            ("흑이 폰이 2개 더 많아요.", []),
            ("백이 폰 세 개 앞서요.", []),                                   # true as a material difference (+3)
            ("흑이 폰 하나 더 많아요.", [("material_mismatch", "흑이 폰 하나 더 많아")]),
            ("백이 폰 하나 더 많아요.", [("material_mismatch", "백이 폰 하나 더 많아")]),
        ])

    def test_positional_and_evaluation_leads_stay_unchecked(self):
        # No number or side word, or an evaluation word/value in the same sentence: not a material claim.
        self.check_table(composed_sheet(ROOK_D1), [
            ("백이 앞서요.", []),
            ("내가 조금 앞서요.", []),
            ("승률이 앞서요.", []),
            ("평가가 4점 앞서요.", []),
            ("4점 앞서요.", []),
            ("평가로는 백이 4점 앞서요.", []),
            ("엔진은 백이 4점 앞선다고 봐요.", []),
            ("백이 4점 앞서요(평가 +4.1).", []),
        ])

    def test_decimal_point_is_not_a_sentence_end(self):
        # Splitting at the dot of `+2.3` would hide the evaluation word/value. EVEN has level material and no evaluation.
        self.check_table(composed_sheet(EVEN), [
            ("평가는 +2.3으로 백이 2점 앞서요.", []),
            ("엔진 평가 +2.3, 즉 지금 백이 2점 앞서요.", []),
            ("백이 2점 앞서요(+2.3).", []),
            ("물량은 같지만 위치상 백이 2점 앞서요.", []),
            ("활동성으로는 백이 2점 앞서요.", []),
            ("지금 백이 2점 앞서요. 1.5점 하락은 커요.", [("material_mismatch", "백이 2점 앞서")]),   # another sentence
        ])

    def test_questions_and_negations_are_not_claims(self):
        self.check_table(composed_sheet(EVEN), [
            ("백이 2점 앞서는지 확인해 보세요.", []),
            ("백이 2점 앞서 있다고 보기 어려워요.", []),
            ("백이 2점 앞선다고 할 수 없어요.", []),
            ("백이 2점 앞서나요?", []),
        ])
        # Negation counts only within the same clause (up to the next connective).
        self.check_table(composed_sheet(EVEN), [
            ("백이 9점 앞서서 질 수가 없어요.", [("material_mismatch", "백이 9점 앞서")]),
            ("백이 9점 앞서요, 하지만 아직 끝나지 않았어요.", [("material_mismatch", "백이 9점 앞서")]),
            ("백이 9점 앞서고 상대는 반격할 수 없어요.", [("material_mismatch", "백이 9점 앞서")]),
            ("백이 9점 앞서지는 않아요.", []),
        ])

    def test_wing_pawn_majorities(self):
        # Pawn counts on a wing or file are not whole-board counts. EVEN: pawns level (White a3, Black b7).
        self.check_table(composed_sheet(EVEN), [
            ("퀸사이드에서는 백이 폰 하나 더 많아요.", []),
            ("킹사이드에서 흑이 폰 두 개 더 많아요.", []),
            ("중앙에서 백이 폰 하나 더 많아요.", []),
            ("d파일에서 흑이 폰 하나 더 많아요.", []),
            ("백이 폰 하나 더 많아요.", [("material_mismatch", "백이 폰 하나 더 많아")]),
        ])

    def test_pawn_counts_are_never_the_evaluation(self):
        # A pawn-count claim is surely about material: no evaluation tolerance. EVEN: pawns level, evaluation +1.2.
        sheet = composed_sheet(EVEN)
        sheet["engine"]["judgement"] = {"label": "ok", "score_before": 1.2, "score_after": None, "drop": 0.0,
                                        "near_threshold": False, "honesty_text": ""}
        self.check_table(sheet, [
            ("백이 1점 앞서요.", []),                                                    # points may be the evaluation
            ("백이 폰 하나 더 많아요.", [("material_mismatch", "백이 폰 하나 더 많아")]),
        ])

    def test_count_claim_may_be_the_evaluation(self):
        # A points claim without the word "material" warns only when it matches neither the material difference nor that
        # board's evaluation (|N − eval| < 1).
        self.check_table(with_eval(1.9), [
            ("백이 2점 앞서요.", []),
            ("지금 내가 2점 앞서요.", []),
            ("흑이 2점 뒤져요.", []),
            ("백이 3점 앞서요.", [("material_mismatch", "백이 3점 앞서")]),       # |3 − 1.9| ≥ 1
            ("흑이 2점 앞서요.", [("material_mismatch", "흑이 2점 앞서")]),       # from Black's view the evaluation is −1.9
            ("물량은 백이 2점 앞서요.", [("material_mismatch", "물량은 백이 2점 앞서")]),   # saying "material" makes it material
        ])
        self.check_table(with_eval(0.3), [("백이 2점 앞서요.", [("material_mismatch", "백이 2점 앞서")])])
        self.check_table(with_eval(0.3, after=2.2), [("백이 2점 앞서요.", [])])     # evaluation after the played move
        # With Black to move, sheet scores are from Black's view.
        black = with_eval(1.9, fen=EVEN.replace(" w ", " b "), viewer="black")
        self.check_table(black, [("흑이 2점 앞서요.", []), ("백이 2점 앞서요.", [("material_mismatch", "백이 2점 앞서")])])

    def test_eval_values_in_another_sentence_do_not_hide_the_claim(self):
        self.check_table(composed_sheet(ROOK_D1), [
            ("평가는 +0.0이에요. 백이 4점 앞서요.", [("material_mismatch", "백이 4점 앞서")]),
        ])

    def test_hedges_and_changes(self):
        # Decimals and approximations are evaluation values; "better/worse off" is read only together with
        # "material". Negations, questions, hypotheticals and losing words are skipped as for "material" claims.
        self.check_table(composed_sheet(ROOK_D1), [
            ("백이 1.5점 앞서요.", []),
            ("백이 약 4점 앞서요.", []),
            ("백이 4점 정도 앞서요.", []),
            ("백이 4점 유리해요.", []),
            ("백이 4점 앞서지 않아요.", []),
            ("백이 4점 앞서나요?", []),
            ("이기려면 백이 4점 앞서야 해요.", []),
            ("룩을 내줘서 백이 4점 뒤져요.", []),
            ("백의 룩이 상대 나이트보다 2점 더 가치가 있어요.", []),
        ])

    def test_another_position_uses_the_lines(self):
        line = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"])
        self.check_table(line, [
            ("Rxd5를 두면 백이 5점 앞서요.", []),
            ("최선 수순을 끝까지 두면 백이 6점 앞서요.", []),
            ("최선 수순을 끝까지 두면 백이 9점 앞서요.", [("material_mismatch", "백이 9점 앞서")]),
            # The comparison table's second claim ("with the played move …") is checked along the line too.
            ("물량: 최선수를 두면 내가 5점 앞서요. 둔 수로는 내가 2점 앞서요.", []),
            ("물량: 최선수를 두면 내가 5점 앞서요. 둔 수로는 내가 9점 앞서요.", [("material_mismatch", "내가 9점 앞서")]),
            ("Rxd5 뒤엔 흑이 폰 하나 더 많아요.", []),                       # pawn counts after a line are not judged
        ])

    def test_refutation_given_only_as_san(self):
        # A refutation given only as SAN is checked along that line after the played move. After the played Ka2:
        # Nc3+ Kb2 Nxd1+ Black has won the rook and I am 3 down (the three reference boards are all White +2).
        sheet = composed_sheet(ROOK_D1, played=("Ka2", "b1a2"))
        sheet["engine"]["played"]["refutation_san"] = ["Nc3+", "Kb2", "Nxd1+"]
        self.check_table(sheet, [
            ("Ka2를 둔 후엔 내가 3점 뒤져요.", []),
            ("Ka2를 둔 후엔 내가 7점 앞서요.", [("material_mismatch", "내가 7점 앞서")]),
        ])


class OpponentMovesTests(unittest.TestCase):
    """A token the answer calls an opponent's move but that I could play on the current board goes into `opponent_moves`
    (the UI does not turn it into a chip)."""

    def sheet(self, viewer: str = "white") -> dict:
        sheet = composed_sheet(PAWN_RACE, viewer=viewer, best=("Nf3", "g1f3"))
        sheet["threats"] = {"before_my_move": {"moves_san": ["d5", "Nf3"], "gain": 1.0}}
        return sheet

    def test_opponent_tokens_that_i_could_play(self):
        sheet = self.sheet()
        result = verify("상대의 위협은 d5예요.", sheet)
        self.assertEqual((issue_pairs(result), result.get("opponent_moves")), ([], ["d5"]))
        result = verify("상대의 위협은 Ne2예요.", sheet)              # mine to play, not in the sheet: warning + no try-it
        self.assertEqual((issue_pairs(result), result.get("opponent_moves")), ([("unsupported_move", "Ne2")], ["Ne2"]))
        result = verify("상대의 최선은 d5예요. 최선은 Nf3이에요.", sheet)
        self.assertEqual(result.get("opponent_moves"), ["d5"])

    def test_my_tokens_and_unplayable_tokens_are_not_listed(self):
        sheet = self.sheet()
        for text in ("최선은 Nf3이에요.", "내가 둔 수는 Nf3이에요.", "상대의 위협은 Kd7이에요.", "d5를 두면 좋아요."):
            with self.subTest(text=text):
                self.assertNotIn("opponent_moves", verify(text, sheet))

    def test_viewer_is_not_the_mover(self):
        # With Black as viewer, "the opponent" is the side to move (White): "the opponent's best is d5" is a best-move
        # claim, not an opponent move.
        sheet = self.sheet(viewer="black")
        self.assertNotIn("opponent_moves", verify("상대의 최선은 Nf3이에요.", sheet))
        self.assertEqual(verify("내 위협은 d5예요.", sheet).get("opponent_moves"), ["d5"])


class PreviousMoveTests(unittest.TestCase):
    """The previous move that led to this board (from the board's move stack) is a supported move, though it is not in
    the fact sheet."""

    def board_and_sheet(self) -> tuple[chess.Board, dict]:
        board = chess.Board(BISHOP_TAKES)
        board.push_san("Bxc6")
        return board, composed_sheet(board.fen())

    def test_previous_move_is_a_reference(self):
        board, sheet = self.board_and_sheet()
        text = "상대가 방금 Bxc6을 둬서 현재 물량은 내가 3점 뒤져요."
        self.assertEqual(issue_pairs(verify(text, sheet, board=board)), [])
        # A board without a move stack (cards, `/positions`) keeps it an unplayable move.
        self.assertEqual(issue_pairs(verify(text, sheet)), [("illegal_move", "Bxc6")])
        # A locale that does not read words (`partial`) accepts the previous move too.
        self.assertEqual(issue_pairs(verify(text, sheet, board=board, locale="keys")), [])

    def test_previous_move_keeps_the_present_anchor(self):
        board, sheet = self.board_and_sheet()
        sheet["engine"]["multipv"] = [{"rank": 1, "san": "Kd2", "uci": "e1d2", "score": 0.0, "pv_san": ["Kd2"],
                                       "pv_uci": ["e1d2"]}]
        self.assertEqual(issue_pairs(verify("상대가 방금 Bxc6을 둬서 현재 물량은 내가 2점 뒤져요.", sheet, board=board)),
                         [("material_mismatch", "물량은 내가 2점 뒤져")])

    def test_other_illegal_moves_are_still_flagged(self):
        board, sheet = self.board_and_sheet()
        self.assertEqual(issue_pairs(verify("상대가 방금 Bxd7을 뒀어요.", sheet, board=board)), [("illegal_move", "Bxd7")])
        # Calling the previous move the best move is caught by the role check.
        sheet["engine"]["multipv"] = [{"rank": 1, "san": "Kd2", "uci": "e1d2", "score": 0.0, "pv_san": ["Kd2"],
                                       "pv_uci": ["e1d2"]}]
        self.assertEqual(issue_pairs(verify("최선은 Bxc6이에요.", sheet, board=board)), [("role_mismatch", "Bxc6")])


class PieceUnitMaterialTests(TableMixin, unittest.TestCase):
    """Material claims in piece units pass if either that piece's count difference or the material difference
    (count × value) matches."""

    def test_true_and_false_claims_both_sides(self):
        # ROOK_D1: White rook, Black knight, one pawn each — material White +2, exchange White +1, Black one knight
        # more.
        self.check_table(composed_sheet(ROOK_D1), [
            ("백이 퀄리티 하나 이득이에요.", []),
            ("내가 퀄리티 하나 앞서요.", []),
            ("흑이 퀄리티 하나 손해예요.", []),
            ("흑이 나이트 하나 더 많아요.", []),
            ("내가 룩을 하나 더 가지고 있어요.", []),
            ("상대가 기물 하나 앞서요.", []),                                   # Black has one minor piece more
            ("백이 퀄리티 하나 손해예요.", [("material_mismatch", "백이 퀄리티 하나 손해")]),
            ("백이 나이트 하나 더 많아요.", [("material_mismatch", "백이 나이트 하나 더 많아")]),
            ("내가 룩을 하나 덜 가지고 있어요.", [("material_mismatch", "내가 룩을 하나 덜 가지")]),
            ("백이 기물 하나 앞서요.", [("material_mismatch", "백이 기물 하나 앞서")]),
            ("내가 퀸 하나 앞서요.", [("material_mismatch", "내가 퀸 하나 앞서")]),
        ])
        self.check_table(composed_sheet(ROOK_D1, viewer="black"), [
            ("내가 퀄리티 하나 손해예요.", []),
            ("내가 퀄리티 하나 이득이에요.", [("material_mismatch", "내가 퀄리티 하나 이득")]),
        ])

    def test_both_readings(self):
        # "a knight up" reads both as that piece's count and as material of the same value (3).
        self.check_table(composed_sheet(KNIGHT_PAWNS), [
            ("백이 나이트 하나 앞서요.", []),                                   # true only as a count (material +2)
            ("백이 비숍 하나 적어요.", []),
        ])
        self.check_table(composed_sheet(BISHOP_UP), [
            ("백이 나이트 하나 앞서요.", []),                                   # true only as material (+3; knights level)
            ("백이 기물 하나 앞서요.", []),
            ("백이 룩 하나 앞서요.", [("material_mismatch", "백이 룩 하나 앞서")]),   # neither count nor material (5)
        ])

    def test_wording_answers_in_the_claim_unit(self):
        detail = verify("백이 나이트 하나 더 많아요.", composed_sheet(ROOK_D1))["issues"][0]["detail"]
        self.assertEqual(detail, "‘백이 나이트 하나 더 많아’ — 이 포지션은 백이 나이트 1개 더 적어요.")
        detail = verify("내가 퀸 하나 앞서요.", composed_sheet(ROOK_D1))["issues"][0]["detail"]
        self.assertEqual(detail, "‘내가 퀸 하나 앞서’ — 이 포지션은 퀸 수가 같아요.")
        detail = verify("백이 퀄리티 하나 손해예요.", composed_sheet(ROOK_D1))["issues"][0]["detail"]
        self.assertEqual(detail, "‘백이 퀄리티 하나 손해’ — 이 포지션은 백이 2점 앞서요.")   # the exchange is a value gap, so in points

    def test_not_claims(self):
        # Not judged without a side word or count, or in evaluation sentences, wing words, questions, negations,
        # losing words, hypotheticals and after-the-line wordings.
        line = composed_sheet(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"])
        self.check_table(line, [
            ("퀄리티 하나 손해예요.", []),
            ("백이 퀄리티 손해예요.", []),
            ("내가 나이트를 하나 가지고 있어요.", []),
            ("평가로는 백이 퀸 하나 앞서요.", []),
            ("킹사이드에서 백이 나이트 하나 더 많아요.", []),
            ("백이 퀸 하나 앞서나요?", []),
            ("백이 퀸 하나 앞서지는 않아요.", []),
            ("룩을 내줘서 백이 퀸 하나 뒤져요.", []),
            ("이기려면 백이 퀸 하나 앞서야 해요.", []),
            ("Rxd5를 두면 백이 퀸 하나 앞서요.", []),
            ("백이 나이트 하나를 잡아요. 백이 룩 하나로 지켜요.", []),
        ])

    def test_present_anchor_uses_the_shown_board(self):
        # The board on screen after the played Rxd5: White rook and pawn, Black pawn — "now" matches only the boards
        # before and after the played move; a wrong claim is answered with the counts on screen.
        sheet = composed_sheet(ROOK_D1, played=("Rxd5", "d1d5"))
        self.check_table(sheet, [
            ("지금 흑이 나이트 하나 더 많아요.", []),                            # the board before the played move
            ("지금 백이 룩 하나 더 많아요.", []),
            ("지금 백이 퀸 하나 더 많아요.", [("material_mismatch", "백이 퀸 하나 더 많아")]),
        ])
        detail = verify("지금 백이 퀸 하나 더 많아요.", sheet)["issues"][0]["detail"]
        self.assertEqual(detail, "‘백이 퀸 하나 더 많아’ — 화면의 판(둔 수 뒤)은 퀸 수가 같아요.")


class PawnCountWordingTests(unittest.TestCase):
    """Warnings on pawn-count claims answer in pawn counts, not points."""

    def test_pawn_count_is_answered_in_pawns(self):
        detail = verify("흑이 폰 하나 더 많아요.", composed_sheet(ROOK_PAWNS))["issues"][0]["detail"]
        self.assertEqual(detail, "‘흑이 폰 하나 더 많아’ — 이 포지션은 흑이 폰 2개 더 많아요.")
        detail = verify("백이 폰 하나 더 많아요.", composed_sheet(EVEN))["issues"][0]["detail"]
        self.assertEqual(detail, "‘백이 폰 하나 더 많아’ — 이 포지션은 폰 수가 같아요.")
        # A points claim is still answered in points.
        detail = verify("지금 백이 4점 앞서요.", composed_sheet(ROOK_D1))["issues"][0]["detail"]
        self.assertEqual(detail, "‘백이 4점 앞서’ — 이 포지션은 백이 2점 앞서요.")


class PreviousOwnerTests(unittest.TestCase):
    """Who the answer says played the previous move: the side not to move played it."""

    def board_and_sheet(self, viewer: str = "white") -> tuple[chess.Board, dict]:
        board = chess.Board(BISHOP_TAKES)
        board.push_san("Bxc6")                                    # Black played it — White to move
        return board, composed_sheet(board.fen(), viewer=viewer)

    def test_wrong_owner_is_flagged_both_viewers(self):
        board, sheet = self.board_and_sheet()                     # viewer = White: the previous move is the opponent's
        for text, expected in (
                ("내가 방금 Bxc6을 둬서 물량이 뒤져요.", [("role_mismatch", "Bxc6")]),
                ("제가 방금 둔 Bxc6은 좋은 수예요.", [("role_mismatch", "Bxc6")]),
                ("내가 둔 수 Bxc6은 좋아요.", [("role_mismatch", "Bxc6")]),
                ("상대가 방금 Bxc6을 둬서 물량이 뒤져요.", []),
                ("상대가 Bxc6을 뒀어요.", []),
                ("내가 Bxc6을 뒀다면 좋았을 거예요.", []),            # a hypothetical is not a move already played
        ):
            with self.subTest(text=text):
                self.assertEqual(issue_pairs(verify(text, sheet, board=board)), expected)
        detail = verify("내가 방금 Bxc6을 둬서 물량이 뒤져요.", sheet, board=board)["issues"][0]["detail"]
        self.assertEqual(detail, "Bxc6은 내가 둔 수가 아니에요. 상대가 방금 둔 수예요.")
        board, sheet = self.board_and_sheet(viewer="black")       # viewer = Black: the previous move is mine
        self.assertEqual(issue_pairs(verify("내가 방금 Bxc6을 둬서 앞서요.", sheet, board=board)), [])
        result = verify("상대가 방금 Bxc6을 둬서 앞서요.", sheet, board=board)
        self.assertEqual(issue_pairs(result), [("role_mismatch", "Bxc6")])
        self.assertEqual(result["issues"][0]["detail"], "Bxc6은 상대가 둔 수가 아니에요. 내가 방금 둔 수예요.")

    def test_without_a_move_stack_nothing_changes(self):
        board, sheet = self.board_and_sheet()
        self.assertEqual(issue_pairs(verify("내가 방금 Bxc6을 둬서 물량이 뒤져요.", sheet)), [("illegal_move", "Bxc6")])


class BlunderCheckAdviceTests(TableMixin, unittest.TestCase):
    """Advice to "blunder check" is a habit, not a judgement calling the played move a blunder."""

    def test_advice_is_not_a_verdict(self):
        self.check_table(ok_sheet(ROOK_D1), [
            ("수를 두기 전에 블런더 체크를 해 보세요.", []),
            ("블런더를 확인하는 습관을 들여요. 블런더 점검이 중요해요.", []),
            ("두기 전에 blunder check를 해 보세요.", []),
            ("블런더 체크를 해 보세요. 이 수는 블런더예요.", [("tone", "블런더")]),     # a judgement is still caught
            ("이 수는 블런더예요.", [("tone", "블런더")]),
        ])
        unjudged = ok_sheet(ROOK_D1)
        unjudged["engine"]["judgement"].update(label="unjudged", label_text="판정 안 함")
        self.check_table(unjudged, [("수를 두기 전에 블런더 체크를 해 보세요.", [])])

    def test_a_confirmed_blunder_is_a_verdict(self):
        # The subject particle with "is confirmed" is a judgement, not exempted as habit advice.
        self.check_table(ok_sheet(ROOK_D1), [
            ("이 수는 엔진 분석에서 블런더가 확인돼요.", [("tone", "블런더")]),
            ("블런더가 확인됐어요.", [("tone", "블런더")]),
            ("블런더 확인 결과 이 수예요.", [("tone", "블런더")]),
            ("블런더를 막으려면 매 수 확인하세요.", []),
        ])


class PieceUnitRound1Tests(TableMixin, unittest.TestCase):
    """The number of pieces in development, attack or defence is not a material claim. The value reading is used only
    on boards with a piece imbalance."""

    def test_development_and_attack_counts_are_not_claims(self):
        self.check_table(composed_sheet(EVEN), [
            ("전개에서 백이 기물 세 개 앞서요.", []),
            ("전개는 백이 기물 하나 앞서요.", []),
            ("공격에는 백이 기물 두 개 더 많아요.", []),
            ("f7 주변에서 백이 기물 하나 더 많아요.", []),
            ("킹 근처에는 흑이 나이트 하나 더 많아요.", []),
            ("e5 칸을 두고는 백이 기물 하나 더 많아요.", []),
            ("수비에 참여한 기물은 흑이 하나 더 많아요. 흑이 룩 하나 더 많이 활동해요.", []),
            ("백이 룩 하나 더 많아요.", [("material_mismatch", "백이 룩 하나 더 많아")]),     # whole-board claims are still checked
            # development/attack words count only in the claim's own clause
            ("전개는 늦었지만 백이 기물 하나 앞서요.", [("material_mismatch", "백이 기물 하나 앞서")]),
            ("백이 기물 하나 앞서서 공격해요.", [("material_mismatch", "백이 기물 하나 앞서")]),
        ])

    def test_value_reading_needs_a_piece_imbalance(self):
        # With pieces level and only pawns different (−3), "a knight up" is false even though the material (3)
        # matches.
        self.check_table(composed_sheet(PAWNS_ONLY), [
            ("흑이 나이트 하나 앞서요.", [("material_mismatch", "흑이 나이트 하나 앞서")]),
            ("흑이 기물 하나 앞서요.", [("material_mismatch", "흑이 기물 하나 앞서")]),
            ("백이 비숍 하나 뒤져요.", [("material_mismatch", "백이 비숍 하나 뒤져")]),
            ("흑이 폰 세 개 더 많아요.", []),
        ])
        # With a piece imbalance the value reading still applies (BISHOP_UP: one bishop, +3).
        self.check_table(composed_sheet(BISHOP_UP), [("백이 나이트 하나 앞서요.", [])])


class OpponentRoleAfterTests(unittest.TestCase):
    """Role words after the token, and "the opponent played …" on a board without the previous move, are also
    collected as moves of the side not to move."""

    def test_role_after_the_token(self):
        sheet = OpponentMovesTests().sheet()
        self.assertEqual(verify("d5가 상대의 최선 응수예요.", sheet).get("opponent_moves"), ["d5"])
        self.assertEqual(verify("Ne2는 상대의 위협이에요.", sheet).get("opponent_moves"), ["Ne2"])
        self.assertNotIn("opponent_moves", verify("d5가 상대의 최선 응수예요.", OpponentMovesTests().sheet("black")))

    def test_played_by_the_opponent_without_a_stack(self):
        sheet = composed_sheet(chess.STARTING_FEN)
        self.assertEqual(verify("상대가 방금 d4를 뒀어요.", sheet).get("opponent_moves"), ["d4"])
        self.assertNotIn("opponent_moves", verify("내가 방금 d4를 뒀어요.", sheet))


if __name__ == "__main__":
    unittest.main()

"""The fact panel's "my/opponent's" is from the viewer's point of view, not the mover's (`my_color`).

Checks: the piece on a square named after "my/opponent's" belongs to that side (against the board); material, delta and
honesty sentences use the viewer's numbers; own-move sentences match snapshots byte for byte; `trim_facts` uses the
same POV. Positions and `Analysis` objects are hand-made.
"""
from __future__ import annotations

import copy
import json
import re
import unittest

import chess

from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis import features as F
from chess_tutor.analysis import severity as S
from chess_tutor.analysis import threats as T
from chess_tutor.analysis.chessutil import material_points
from tests.fact_helpers import analysis as _analysis, mirror_uci as _mirror_uci, row as _row, texts as _texts
from tests.fact_helpers import evidence as _evidence, honesty_text as _honesty_text
from chess_tutor.llm import coach_prompt as P
from chess_tutor.locales.ko import render as R

# White to move. White's Bb2 is blocked by the c1 king and c3 pawn; black Rd8 and white e4 are attacked and undefended.
# White is 3 points behind.
FEN = "3r2k1/pp3ppp/5n2/4p3/4P1b1/2P5/PB3PPP/2KR4 w - - 0 24"
BEST = ["d1d8", "f6e8", "d8e8"]                 # Rxd8+ Ne8 Rxe8#
QUIET_BEST = ["d1d8", "f6e8", "h2h3"]           # Rxd8+ Ne8 h3: no mate, so the comparison rows are there
PLAYED = ["c1c2", "g4d1", "c2b1", "d1e2"]       # Kc2? Bxd1+ Kb1 Be2
NULL_THREAT = "f6e4"                            # if white passes, black Nxe4
AFTER_THREAT = "g4d1"                           # after Kc2, black Bxd1+


def _threat(board: chess.Board, uci: str, gain: float) -> T.Threat:
    move = chess.Move.from_uci(uci)
    target = chess.square_name(move.to_square)
    return T.Threat(moves_san=[board.san(move)], moves_uci=[uci], gain=gain, kind="capture",
                    targets=[target], from_square=chess.square_name(move.from_square), to_square=target,
                    material=6)        # more than the rook the mover can take, so the pass probe still counts


def build(*, mirrored: bool, viewer: bool, score_before: float = 3.0, score_after: float = -2.0,
          best_line: list[str] = BEST) -> dict:
    """Fact sheet for the hand-made position. `mirrored` flips the colours (black to move); `viewer` is the viewer's colour."""
    board = chess.Board(FEN)
    best, played_pv, null_threat, after_threat = best_line, PLAYED, NULL_THREAT, AFTER_THREAT
    sign = 1
    if mirrored:
        board = board.mirror()
        best = [_mirror_uci(u) for u in best_line]
        played_pv = [_mirror_uci(u) for u in PLAYED]
        null_threat, after_threat = _mirror_uci(NULL_THREAT), _mirror_uci(AFTER_THREAT)
        sign = -1
    mover = board.turn
    base = _analysis(board, [_row(board, 1, best, 300 * sign), _row(board, 2, played_pv, -200 * sign)], mover)
    played = chess.Move.from_uci(played_pv[0])
    after = board.copy(stack=False)
    after.push(played)
    after_played = _analysis(after, [_row(after, 1, played_pv[1:], -200 * sign)], mover)
    passed = board.copy(stack=False)
    passed.push(chess.Move.null())
    judgement = S.judge(score_before, score_after, ok_moves=[base.multipv[0].san],
                        best_san=base.multipv[0].san, played_san=board.san(played))
    threats = {"before_my_move": _threat(passed, null_threat, 1.0), "after_best": None,
               "after_played": _threat(after, after_threat, round(score_before - score_after, 2))}
    context = {"game_id": "test", "ply": 47 if not mirrored else 48,
               "viewer_color": "white" if viewer == chess.WHITE else "black",
               "mover_is_viewer": viewer == mover}
    return FS.build_factsheet(board_before=board, my_color=mover, base=base, played_move=played,
                              after_played=after_played, judgement=judgement, threats=threats,
                              context=context)


def _boards(sheet: dict) -> tuple[chess.Board, chess.Board, chess.Board]:
    """(before the played move, end of the best line, end of the played line): the two positions the delta table
    compares."""
    board = chess.Board(sheet["context"]["fen"])
    engine = sheet["engine"]
    best_pv = FS.moves_from_uci(engine["multipv"][0]["pv_uci"])
    played_pv = FS.moves_from_uci([engine["played"]["uci"]] + engine["played"]["refutation_uci"])
    best_end, _, _ = FS.walk_quiet(board, best_pv, FS.DELTA_PLIES)
    played_end, _, _ = FS.walk_quiet(board, played_pv, FS.DELTA_PLIES)
    return board, best_end, played_end


OWNER_RE = re.compile(r"(?<![가-힣])(내|나의|상대의|상대)(?=\s)")
"""Person used as a possessive; "I am 2 points ahead" (subject) has no square, so it is not checked."""

SQUARE_RE = re.compile(r"(?<![A-Za-z])[KQRBN]?([a-h][1-8])(?![0-9])")
"""The square in `c3`, `Bb2`. A **move** like `Bxc6` is not matched (that is a destination, not ownership)."""

SEGMENT_END = (" — ", ". ", "(공격하는 기물")
"""Where a person's scope ends: a dash, a sentence end, or the "(attacking pieces: …)" note."""


def owned_squares(text: str) -> list[tuple[str, str]]:
    """(person, square) pairs in a sentence. A person's scope runs from it to the next person or `SEGMENT_END`."""
    out = []
    marks = list(OWNER_RE.finditer(text))
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        segment = text[mark.end():end]
        for stop in SEGMENT_END:
            if stop in segment:
                segment = segment[:segment.index(stop)]
        out += [(mark.group(1), sq.group(1)) for sq in SQUARE_RE.finditer(segment)]
    return out


def attacker_squares(text: str) -> list[str]:
    match = re.search(r"\(공격하는 기물: ([^)]*)\)", text)
    return SQUARE_RE.findall(match.group(1)) if match else []


class OpponentPlyOwnershipTest(unittest.TestCase):
    """Viewing the opponent's move, every "my/opponent's + piece/square" points at the right side (at least 6 squares)."""

    def _check(self, sheet: dict, viewer: bool) -> int:
        before, best_end, played_end = _boards(sheet)
        checked = 0
        for line in R.render_fact_lines(sheet):
            if line["kind"] not in ("hanging", "feature", "delta", "positional"):
                continue      # squares in judgement/best/threat lines are moves (destinations), not ownership
            parts = [(line["text"], before)]
            if line["kind"] == "positional":
                # Weaknesses/outposts are facts of the board after the played move (what the review board shows).
                after = before.copy(stack=False)
                after.push(chess.Move.from_uci(sheet["engine"]["played"]["uci"]))
                parts = [(line["text"], after)]
            if line["kind"] == "delta":
                best_part, played_part = line["text"].split(". 둔 수로는 ")
                parts = [(best_part, best_end), (played_part, played_end)]
            for text, board in parts:
                for owner, square in owned_squares(text):
                    mine = owner in ("내", "나의")
                    piece = board.piece_at(chess.parse_square(square))
                    with self.subTest(line=line["text"], owner=owner, square=square):
                        self.assertIsNotNone(piece, f"{square}에 기물이 없다")
                        self.assertEqual(piece.color, viewer if mine else not viewer)
                    checked += 1
                    for attacker in attacker_squares(text):
                        attacking = board.piece_at(chess.parse_square(attacker))
                        self.assertEqual(attacking.color, (not viewer) if mine else viewer)
        return checked

    def test_white_move_seen_by_black(self):
        sheet = build(mirrored=False, viewer=chess.BLACK)
        self.assertFalse(sheet["context"]["mover_is_viewer"])
        self.assertGreaterEqual(self._check(sheet, chess.BLACK), 6)

    def test_black_move_seen_by_white(self):
        sheet = build(mirrored=True, viewer=chess.WHITE)
        self.assertFalse(sheet["context"]["mover_is_viewer"])
        self.assertGreaterEqual(self._check(sheet, chess.WHITE), 6)

    def test_own_plies_pass_the_same_check(self):
        """The same check passes on my own moves too, so the checker is not biased to one side."""
        self.assertGreaterEqual(self._check(build(mirrored=False, viewer=chess.WHITE), chess.WHITE), 6)
        self.assertGreaterEqual(self._check(build(mirrored=True, viewer=chess.BLACK), chess.BLACK), 6)

    def test_worst_piece_blockers_are_the_opponents(self):
        """Repro: "the opponent's most restricted piece is Bb2 ... my pieces c1, c3 block it" (c1 and c3 are white)."""
        texts = _texts(build(mirrored=False, viewer=chess.BLACK))
        worst = [t for t in texts if "가장 답답한" in t]
        self.assertEqual(len(worst), 1)
        self.assertIn("상대 기물 중 가장 답답한 건 Bb2예요", worst[0])
        self.assertIn("상대 기물 c1, c3이 길을 막고 있어요", worst[0])
        self.assertNotIn("내 기물", worst[0])


class OpponentPlyViewerNumbersTest(unittest.TestCase):
    """Material, delta and honesty sentences are from the viewer's POV."""

    @staticmethod
    def _material(board: chess.Board, viewer: bool) -> str:
        diff = material_points(board, viewer) - material_points(board, not viewer)
        if diff == 0:
            return "물량이 같아요"
        return f"내가 {abs(diff)}점 {'앞서요' if diff > 0 else '뒤져요'}"

    def _delta(self, texts: list[str], label: str) -> tuple[str, str]:
        row = [t for t in texts if t.startswith(f"{label}: 최선수를 두면 ")]
        self.assertEqual(len(row), 1, texts)
        best, played = row[0][len(f"{label}: 최선수를 두면 "):].rstrip(".").split(". 둔 수로는 ")
        return best, played

    def test_material_line_and_delta_follow_viewer(self):
        for mirrored, viewer in ((False, chess.BLACK), (True, chess.WHITE),
                                 (False, chess.WHITE), (True, chess.BLACK)):
            with self.subTest(mirrored=mirrored, viewer=viewer):
                sheet = build(mirrored=mirrored, viewer=viewer, best_line=QUIET_BEST)
                before, best_end, played_end = _boards(sheet)
                texts = _texts(sheet)
                diff = material_points(before, viewer) - material_points(before, not viewer)
                self.assertIn("물량은 같아요." if diff == 0 else
                              f"물량은 내가 {abs(diff)}점 {'앞서요' if diff > 0 else '뒤져요'}.", texts)
                best, played = self._delta(texts, "물량")
                self.assertEqual(best, self._material(best_end, viewer))
                self.assertEqual(played, self._material(played_end, viewer))

    def test_white_move_seen_by_black_strings(self):
        """A white move seen by black: white 3 points behind reads "I am 3 points ahead", and the hanging white pawn
        is "the opponent's" pawn."""
        texts = _texts(build(mirrored=False, viewer=chess.BLACK))
        self.assertIn("물량은 내가 3점 앞서요.", texts)
        self.assertNotIn("물량은 내가 3점 뒤져요.", texts)
        self.assertIn("상대 e4 폰은 지켜 주는 기물 없이 공격받고 있어요(공격하는 기물: f6).", texts)
        self.assertFalse(any("내 e4 폰" in t for t in texts))

    def test_decided_honesty_is_viewer_pov(self):
        """A position already lost for the mover (−6.0) is already won (+6.0) for the viewer."""
        own = build(mirrored=False, viewer=chess.WHITE, score_before=-6.0, score_after=-7.0)
        opp = build(mirrored=False, viewer=chess.BLACK, score_before=-6.0, score_after=-7.0)
        self.assertEqual(own["engine"]["judgement"]["label"], "unjudged")
        # The on-screen sentence (polite, viewer score) and the LLM instruction (`honesty_text`, mover POV) are separate.
        self.assertTrue(_texts(own)[0].startswith("이미 승부가 기운 포지션이에요(내 평가 \u22126.0)."))
        self.assertTrue(_texts(opp)[0].startswith("이미 승부가 기운 포지션이에요(내 평가 +6.0)."))
        self.assertEqual(_honesty_text(opp), _texts(opp)[0])
        # The chat answer states who is ahead, from the viewer's side, without the decided-position rule.
        self.assertTrue(R.render_answer(opp).startswith("지금 +6.0으로 크게 앞서 있어요. "))
        self.assertTrue(R.render_answer(own).startswith("지금 \u22126.0으로 크게 불리해요. "))
        self.assertTrue(R.honesty_for_viewer(own).startswith("이미 진 포지션이다(평가 \u22126.0)."))
        self.assertTrue(R.honesty_for_viewer(opp).startswith("이미 이긴 포지션이다(평가 +6.0)."))
        for text in _texts(opp) + _texts(own) + [R.render_answer(opp), R.render_answer(own)]:
            self.assertNotIn("할 것", text)          # the LLM instruction doesn't leak onto the screen

    def test_delta_lines_are_polite_sentences(self):
        """Delta lines are polite sentences too; they do not end in noun forms like "ahead by 1" or "material equal"."""
        for mirrored, viewer in ((False, chess.BLACK), (False, chess.WHITE)):
            sheet = build(mirrored=mirrored, viewer=viewer, best_line=QUIET_BEST)
            rows = [line["text"] for line in R.render_fact_lines(sheet) if line["kind"] == "delta"]
            rows += [e for e in _evidence(sheet) if "최선수를 두면" in e]
            self.assertGreaterEqual(len(rows), 2)
            for text in rows:
                with self.subTest(text=text):
                    self.assertNotRegex(text, r"(앞섬|뒤짐|같음|있음|없음)[.,]")
                    self.assertRegex(text, r"^[^:]+: 최선수를 두면 .+(요)\. 둔 수로는 .+요\.$")

    def test_template_answer_uses_viewer_delta(self):
        """The template answer's evidence candidates (`_evidence`) use the same delta wording as the fact panel."""
        evidence = _evidence(build(mirrored=False, viewer=chess.BLACK, best_line=QUIET_BEST))
        self.assertIn("물량: 최선수를 두면 내가 2점 뒤져요. 둔 수로는 내가 8점 앞서요.", evidence)
        self.assertFalse(any("내가 2점 앞서요" in e for e in evidence))


def _quiet(sheet: dict, *, best: bool = True) -> dict:
    """Clears the threat and engine plan so the template answer's "what to look at next" uses the best line (or the fallback)."""
    sheet = copy.deepcopy(sheet)
    sheet["threats"]["before_my_move"] = None
    sheet["engine_plan"] = {"maneuvers": [], "trades": [], "pawn_breaks": [], "castling": None}
    if not best:
        sheet["engine"]["multipv"] = []
        sheet["engine"].update({"recommended": None, "no_recommendation": "no_lines", "alternatives": []})
    return sheet


class TemplateAnswerPerspectiveTest(unittest.TestCase):
    """The chat's template answer (`render_answer`) also uses "me/opponent" from the viewer's side.

    The best move is the mover's, so the reply after it belongs to the mover's opponent.
    """

    def test_no_generic_next_line_on_either_side(self):
        """Outside a draw there is nothing specific to look at next, so neither side's answer ends with a "next" line."""
        for mirrored, viewer in ((False, chess.BLACK), (True, chess.WHITE), (False, chess.WHITE)):
            for best in (True, False):
                with self.subTest(mirrored=mirrored, viewer=viewer, best=best):
                    self.assertNotIn("다음에 볼 것", R.render_answer(_quiet(build(mirrored=mirrored, viewer=viewer),
                                                                            best=best)))

    def test_whole_answer_names_the_right_side(self):
        """The whole template answer on an opponent move: the mover is "the opponent"; the side threatening on a pass and
        the refuting side are "me"."""
        sheet = build(mirrored=False, viewer=chess.BLACK)
        # The tactic sentence leads the evidence, so the length cap (200-350 chars) drops later evidence: check its person
        # first, then the rest with the tactics block cleared.
        motif_answer = R.render_answer(sheet)
        self.assertIn("상대가 내 위협을 놓쳤어요. 두기 전부터 공격받던 상대 d1 룩을 내가 Bxd1+로 잡아요.", motif_answer)
        self.assertIn("상대의 더 좋은 수 Rxd8+에는 백랭크 메이트가 있었어요.", motif_answer)
        for wrong in ("내 d1 룩", "상대가 Bxd1+", "내 위협을 내가", "나의 "):
            self.assertNotIn(wrong, motif_answer)
        sheet["tactics"].update(refutation=None, missed=None)
        answer = R.render_answer(sheet)
        self.assertIn("상대가 한 번 쉬면 나는 Nxe4를", answer)
        self.assertIn("상대 수 뒤 내 최선 응수는 Bxd1+이고, 그 수순에서 상대가 5.0점을 잃어요", answer)
        self.assertIn("상대의 최선수는 Rxd8+", answer)        # the best move belongs to the mover (opponent)
        self.assertIn("상대의 Kc2는 큰 실수예요", answer)
        for wrong in ("내가 한 번 쉬면", "내 수 뒤", "상대의 최선 응수", "상대의 다음 수", "나의 "):
            self.assertNotIn(wrong, answer)
        quiet = R.render_answer(_quiet(sheet))
        for wrong in ("내 수 뒤", "상대의 최선 응수", "상대의 다음 수", "내 e4 폰", "나의 "):
            self.assertNotIn(wrong, quiet)


class OldSheetFallbackTest(unittest.TestCase):
    """Viewing an opponent move on an old or partial sheet without structured values drops the line instead of
    emitting a flipped sentence."""

    def test_missing_structured_values_drop_the_line(self):
        sheet = build(mirrored=False, viewer=chess.BLACK)
        for row in sheet["features"]["delta"]:
            row.pop("best_data")
            row.pop("played_data")
        sheet["features"]["now"]["material"].pop("diff")
        texts = _texts(sheet)
        self.assertFalse(any(t.startswith(("물량", "걸린 기물:", "공간:")) for t in texts))
        self.assertFalse(any("점 앞" in t or "점 뒤" in t for t in texts))
        # My own move without structured values drops the delta line too: stored sentences are for the LLM, not the screen.
        own = build(mirrored=False, viewer=chess.WHITE)
        for row in own["features"]["delta"]:
            row.pop("best_data")
            row.pop("played_data")
        self.assertIn("물량은 내가 3점 뒤져요.", _texts(own))
        self.assertFalse(any(t.startswith("물량: 최선") for t in _texts(own)))

    def test_unjudged_without_score_says_no_numbers(self):
        sheet = build(mirrored=False, viewer=chess.BLACK, score_before=-6.0, score_after=-7.0)
        sheet["engine"]["judgement"].pop("score_before")
        self.assertTrue(R.honesty_for_viewer(sheet).startswith("이미 승부가 기운 포지션이다. 판정하지 않는다."))
        self.assertEqual(_honesty_text(sheet), "이미 승부가 기운 포지션이에요. 그래서 이 수를 좋다 나쁘다로 가르지 않아요.")


# Snapshots of the fact panel and template answer for my own move (`mover_is_viewer=True`); update them with any wording change.
SNAPSHOT_WHITE_OWN = {
    "lines": [
        "내가 둔 수 Kc2 — 큰 실수 ??, 5.0점 하락.",
        "상대의 위협을 놓쳤어요. 두기 전부터 공격받던 내 d1 룩을 상대가 Bxd1+로 잡아요. 대신 더 좋은 수 Rxd8+에는 백랭크 메이트가 있었어요.",
        "전술: 걸린 기물 · 상대 수 Bxd1+",
        "놓친 전술: 백랭크 메이트 · 내 수 Rxd8+",
        "최선수는 Rxd8+이에요. 이어지는 수순: Rxd8+ Ne8 Rxe8#.",
        "내가 한 번 쉬면 상대는 Nxe4를 둘 수 있어요. 내 e4 폰을 잡는 수이고, 내가 1.0점을 잃어요.",
        "상대 d8 룩은 지켜 주는 기물 없이 공격받고 있어요(공격하는 기물: d1).",
        "내 e4 폰은 지켜 주는 기물 없이 공격받고 있어요(공격하는 기물: f6).",
        "내 기물 중 가장 답답한 건 Bb2예요. 갈 수 있는 칸이 2개뿐이에요. 내 기물 c1, c3이 길을 막고 있어요.",
        "내 킹은 c1에 있어요. 킹 주변을 노리는 상대 기물은 2개예요.",
        "물량은 내가 3점 뒤져요.",
        "엔진 최선 수순 속 내 계획: 룩 d1 → d8 → e8.",
        "괜찮은 수가 하나뿐인 포지션이에요. 손해는 약 1수 뒤에 물량 차이로 드러나요.",
    ],
    "answer": "Kc2는 큰 실수예요(5.0점 하락). 상대의 위협을 놓쳤어요. 두기 전부터 공격받던 내 d1 룩을 상대가 Bxd1+로 잡아요. 대신 더 좋은 수 Rxd8+에는 백랭크 메이트가 있었어요. 내가 한 번 쉬면 상대는 Nxe4를 둘 수 있어요(내 e4 폰을 잡는 수, 1.0점 손해). 원칙: 수를 고르기 전에 상대의 직전 수가 무엇을 노리는지 먼저 봐요. 더 큰 반격이 있으면 예외예요.",
}
SNAPSHOT_BLACK_OWN = {
    "lines": [
        "1.1점 하락은 ‘부정확’과 ‘실수’의 경계예요. 다시 계산하면 판정이 바뀔 수 있으니 등급보다 이유를 봐 주세요.",
        "내가 둔 수 Kc7 — 1.1점 하락. 부정확과 실수 사이예요.",
        "상대의 위협을 놓쳤어요. 두기 전부터 공격받던 내 d8 룩을 상대가 Bxd8+로 잡아요. 대신 더 좋은 수 Rxd1+에는 백랭크 메이트가 있었어요.",
        "전술: 걸린 기물 · 상대 수 Bxd8+",
        "놓친 전술: 백랭크 메이트 · 내 수 Rxd1+",
        "최선수는 Rxd1+이에요. 이어지는 수순: Rxd1+ Ne1 Rxe1#.",
        "내가 한 번 쉬면 상대는 Nxe5를 둘 수 있어요. 내 e5 폰을 잡는 수이고, 내가 1.0점을 잃어요.",
        "상대 d1 룩은 지켜 주는 기물 없이 공격받고 있어요(공격하는 기물: d8).",
        "내 e5 폰은 지켜 주는 기물 없이 공격받고 있어요(공격하는 기물: f3).",
        "내 기물 중 가장 답답한 건 Bb7이에요. 갈 수 있는 칸이 2개뿐이에요. 내 기물 c6, c8이 길을 막고 있어요.",
        "내 킹은 c8에 있어요. 킹 주변을 노리는 상대 기물은 2개예요.",
        "물량은 내가 3점 뒤져요.",
        "엔진 최선 수순 속 내 계획: 룩 d8 → d1 → e1.",
        "괜찮은 수가 하나뿐인 포지션이에요. 손해는 약 1수 뒤에 물량 차이로 드러나요.",
    ],
    "answer": "Kc7은 실수예요(1.1점 하락). 상대의 위협을 놓쳤어요. 두기 전부터 공격받던 내 d8 룩을 상대가 Bxd8+로 잡아요. 대신 더 좋은 수 Rxd1+에는 백랭크 메이트가 있었어요. 내가 한 번 쉬면 상대는 Nxe5를 둘 수 있어요(내 e5 폰을 잡는 수, 1.0점 손해). 원칙: 수를 고르기 전에 상대의 직전 수가 무엇을 노리는지 먼저 봐요. 더 큰 반격이 있으면 예외예요.",
}


class OwnPlySnapshotTest(unittest.TestCase):
    """The fact panel and template answer for my own move (`mover_is_viewer=True`) are unchanged by the perspective fix."""

    def test_white_own_ply_is_byte_identical(self):
        sheet = build(mirrored=False, viewer=chess.WHITE)
        self.assertEqual(_texts(sheet), SNAPSHOT_WHITE_OWN["lines"])
        self.assertEqual(R.render_answer(sheet), SNAPSHOT_WHITE_OWN["answer"])

    def test_black_own_ply_is_byte_identical(self):
        """My own move in a game played as black. Near the threshold, so the honesty line comes first."""
        sheet = build(mirrored=True, viewer=chess.BLACK, score_before=0.5, score_after=-0.6)
        self.assertEqual(_texts(sheet), SNAPSHOT_BLACK_OWN["lines"])
        self.assertEqual(R.render_answer(sheet), SNAPSHOT_BLACK_OWN["answer"])


class CoachPromptPerspectiveTest(unittest.TestCase):
    """Sentences from `trim_facts` use the same viewer POV as the fact panel and don't call the mover `my_*`."""

    def test_opponent_ply_facts_are_viewer_pov(self):
        sheet = build(mirrored=False, viewer=chess.BLACK, best_line=QUIET_BEST)
        facts = P.trim_facts(sheet)
        self.assertEqual(facts["context"]["mover_color"], "white")
        self.assertEqual(facts["context"]["viewer_color"], "black")
        self.assertIs(facts["context"]["mover_is_viewer"], False)
        self.assertEqual(facts["features"]["now"]["material"]["text"], "내가 3점 앞선다")
        rows = {row["feature"]: row for row in facts["features"]["delta"]}
        self.assertEqual((rows["material"]["best"], rows["material"]["played"]), ("내가 2점 뒤진다", "내가 8점 앞선다"))
        decided = P.trim_facts(build(mirrored=False, viewer=chess.BLACK, score_before=-6.0, score_after=-7.0))
        self.assertTrue(decided["engine"]["judgement"]["honesty_text"].startswith("이미 이긴 포지션이다"))
        dumped = json.dumps(facts, ensure_ascii=False)
        for stale in ('"my_color"', "my_remaining_s", "before_my_move", "내 걸린 기물", "내 기물",
                      "best_data", "이미 진 포지션"):
            self.assertNotIn(stale, dumped)
        self.assertIn("같은 편 기물 c1, c3", dumped)      # worst_piece.reason is colour-neutral

    def test_own_ply_sentences_are_the_sheet_sentences(self):
        sheet = build(mirrored=True, viewer=chess.BLACK, best_line=QUIET_BEST)
        facts = P.trim_facts(sheet)
        self.assertTrue(sheet["features"]["delta"])
        self.assertEqual(facts["features"]["now"]["material"]["text"],
                         sheet["features"]["now"]["material"]["text"])
        self.assertEqual([(r["best"], r["played"]) for r in facts["features"]["delta"]],
                         [(r["best"], r["played"]) for r in sheet["features"]["delta"]])
        self.assertEqual(facts["engine"]["judgement"]["honesty_text"], sheet["engine"]["judgement"]["honesty_text"])

    def test_system_prompt_names_the_viewer(self):
        self.assertIn("context.viewer_color", P.system_prompt("ko"))
        self.assertIn("context.mover_color", P.system_prompt("ko"))

    def test_trim_does_not_mutate_the_sheet(self):
        sheet = build(mirrored=False, viewer=chess.BLACK)
        before = copy.deepcopy(sheet)
        P.trim_facts(sheet)
        self.assertEqual(sheet, before)


class MirrorHelperTest(unittest.TestCase):
    def test_mirror_uci_keeps_the_promotion_piece(self) -> None:
        self.assertEqual(_mirror_uci("e2e4"), "e7e5")
        self.assertEqual(_mirror_uci("a7a8q"), "a2a1q")
        self.assertEqual(_mirror_uci("b2c1n"), "b7c8n")


if __name__ == "__main__":
    unittest.main()

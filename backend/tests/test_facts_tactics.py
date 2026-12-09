"""The fact sheet's `tactics` block and its screen, prompt and verification. No engine, network or LLM.

`factsheet.tactics_section` shape and gates, the "why" sentence per motif in `locales/ko/render.py` (particles, person,
abstentions), the template answer's principle, `coach_prompt` tactic rules and facts, and `verify` catching tactic
names not in the sheet.
"""
from __future__ import annotations

import json
import re
import unittest

import chess

from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis import severity as S
from chess_tutor.locales.ko import core as KO
from chess_tutor.dev.factsheet_lint import lint_factsheet
from chess_tutor.llm import coach_prompt as P
from chess_tutor.locales.ko import render as R
from chess_tutor.llm import verify as V
from tests.fact_helpers import analysis as _analysis, motif_lines as _motif_lines, principle as _principle
from tests.fact_helpers import row as _row, ucis, why_line as _why_line


def build(fen: str, played: str, refutation: str, best: str, *, score_before: float = 0.5,
          score_after: float = -3.0, viewer_is_mover: bool = True) -> dict:
    """Fact sheet for a hand-made position (engine values entered by hand). Scores are from the mover's POV."""
    board = chess.Board(fen)
    mover = board.turn
    sign = 1 if mover == chess.WHITE else -1
    best_pv = ucis(fen, best)
    played_move = board.parse_san(played)
    after = board.copy(stack=False)
    after.push(played_move)
    rows = [_row(board, 1, best_pv, int(score_before * 100) * sign)]
    base = _analysis(board, rows, mover)
    after_played = _analysis(after, [_row(after, 1, ucis(after.fen(), refutation), int(score_after * 100) * sign)],
                             mover)
    judgement = S.judge(score_before, score_after, ok_moves=[base.multipv[0].san],
                        best_san=base.multipv[0].san, played_san=played)
    viewer = mover if viewer_is_mover else not mover
    context = {"viewer_color": "white" if viewer == chess.WHITE else "black", "mover_is_viewer": viewer_is_mover}
    return FS.build_factsheet(board_before=board, my_color=mover, base=base, played_move=played_move,
                              after_played=after_played, judgement=judgement, threats={}, context=context)


# White plays Bc4 into the d5 pawn's attack; refutation dxc4.
HANG = ("4k3/8/2n5/3p4/8/8/3N4/4KB2 w - - 0 1", "Bc4", "dxc4 Nxc4 Kd7 Ke2 Ke6 Ke3", "Bb5 Kd7 Bxc6+ Kxc6")
# White allows a knight fork: …Nb3+ on king and rook.
FORK = ("4k3/8/8/8/3n4/8/8/R3K3 w - - 0 1", "Kd2", "Nb3+ Kc3 Nxa1 Kb2 Ke7 Kxa1", "Ra8+ Kd7 Ra7+ Kc6")
# White plays h3 and misses Nc7+ (king-rook fork). The black rook escapes to a5.
MISSED_FORK = ("r3k3/8/8/1N6/8/8/7P/4K3 w - - 0 1", "h3", "Ra5 Nc3 Kd7 Ke2 Kd6 Kd3", "Nc7+ Kd7 Nxa8 Kc8")


def mirror_case(fen: str, played: str, refutation: str, best: str) -> tuple[str, str, str, str]:
    """The same case with colours swapped (position, played move, refutation line, best line; SAN)."""
    board = chess.Board(fen)
    flipped = board.mirror()

    def flip(start: chess.Board, start_flipped: chess.Board, sans: str) -> str:
        a, b, out = start.copy(), start_flipped.copy(), []
        for san in sans.split():
            move = a.parse_san(san)
            twin = chess.Move(chess.square_mirror(move.from_square), chess.square_mirror(move.to_square),
                              move.promotion)
            out.append(b.san(twin))
            a.push(move)
            b.push(twin)
        return " ".join(out)

    played_flipped = flip(board, flipped, played)
    after, after_flipped = board.copy(), flipped.copy()
    after.push_san(played)
    after_flipped.push_san(played_flipped)
    return flipped.fen(), played_flipped, flip(after, after_flipped, refutation), flip(board, flipped, best)


def sheet_dict(ref=None, missed=None, *, viewer: bool = True, label: str = "blunder", pins=None,
               mate_threats=None) -> dict:
    """Minimal sheet for checking on-screen sentences only (mover = white, played Bc4, best Nf3)."""
    return {
        "schema": FS.SCHEMA,
        "context": {"my_color": "white", "mover_is_viewer": viewer, "viewer_color": "white" if viewer else "black"},
        "engine": {
            "multipv": [{"rank": 1, "san": "Nf3", "uci": "g1f3", "score": 0.3, "pv_san": ["Nf3"], "pv_uci": ["g1f3"]}],
            "played": {"san": "Bc4", "uci": "f1c4", "refutation_san": ["dxc4"], "refutation_uci": ["d5c4"]},
            "judgement": {"label": label, "label_text": KO.LABEL_KO.get(label, label), "drop": 3.0,
                          "in_best_set": False, "score_before": 0.3, "score_after": -2.7},
        },
        "threats": {},
        "tactics": {"hanging": [], "refutation": ref, "missed": missed, "pins": pins or [],
                    "mate_threats": mate_threats or []},
        "features": {"now": {}, "delta": []},
        "depth_width": {},
        "coverage": {"not_computed": []},
    }


def motif(kind: str, **kw) -> dict:
    out = {"motif": kind, "reason_key": kind, "piece_square": None, "target_squares": [], "target_pieces": [],
           "line_plies": 8, "gain": 3, "start_ply": 0, "key_ply": 0, "move_uci": "d5c4", "move_san": "dxc4",
           "pre_uci": [], "captured": None}
    out.update(kw)
    return out


def why(sheet: dict) -> str:
    line = _why_line(sheet)
    return line["text"] if line else ""


class FactsheetTacticsTest(unittest.TestCase):
    def test_shape_and_schema(self):
        sheet = build(*HANG)
        self.assertEqual(sheet["schema"], "factsheet/v1.5")
        tactics = sheet["tactics"]
        self.assertEqual(set(tactics), {"hanging", "hanging_basis", "refutation", "missed", "pins", "mate_threats",
                                        "forks_available"})
        ref = tactics["refutation"]
        self.assertEqual((ref["motif"], ref["sub"], ref["move_san"]), ("hanging", "moved_into_attack", "dxc4"))
        self.assertEqual(ref["target_squares"], ["c4"])
        for key in ("reason_key", "piece_square", "target_squares", "line_plies", "gain", "start_ply"):
            self.assertIn(key, ref)
        self.assertIsInstance(tactics["pins"], list)
        self.assertIsInstance(tactics["mate_threats"], list)
        self.assertIsNone(tactics["forks_available"])
        not_computed = sheet["coverage"]["not_computed"]
        self.assertIn("tactics.forks_available", not_computed)
        for gone in ("tactics.pins", "tactics.mate_threats", "tactics.refutation", "tactics.missed"):
            self.assertNotIn(gone, not_computed)
        self.assertTrue(lint_factsheet(sheet)["ok"], lint_factsheet(sheet))
        json.dumps(sheet)                                 # serializable (goes out through the API as is)

    def test_missed_motif_from_the_best_line(self):
        missed = build(*MISSED_FORK, score_before=3.0, score_after=0.0)["tactics"]["missed"]
        self.assertEqual((missed["motif"], missed["move_san"], missed["captured"]), ("fork", "Nc7+", "R"))
        self.assertIn("missed", build(*HANG)["tactics"])

    def test_fork_refutation(self):
        ref = build(*FORK)["tactics"]["refutation"]
        self.assertEqual((ref["motif"], ref["move_san"], ref["captured"]), ("fork", "Nb3+", "R"))

    def test_not_measured_for_good_moves(self):
        fen, played, refutation, _best = HANG
        sheet = build(fen, played, refutation, "Bc4 dxc4", score_before=-2.5, score_after=-2.7)
        self.assertIsNone(sheet["tactics"]["refutation"])
        self.assertIsNone(sheet["tactics"]["missed"])
        self.assertIn("tactics.refutation", sheet["coverage"]["not_computed"])
        self.assertTrue(lint_factsheet(sheet)["ok"])

    def test_refutation_that_happens_in_the_best_line_too_is_not_the_difference(self):
        """Two pieces are attacked at once; the best move (saving the rook) loses the knight too, so a refutation that wins
        the knight is not this move's fault."""
        fen = "4k3/8/8/1p6/N1R5/8/8/4K3 w - - 0 1"       # the b5 pawn attacks both the a4 knight and the c4 rook
        sheet = build(fen, "Kd2", "bxc4 Nc3 Kd7 Ke3 Kd6 Kd4 Ke6", "Rc5 bxa4 Kd2 Kd7 Kc3 Kd6 Kb4 Ke6",
                      score_before=-3.0, score_after=-5.5)
        self.assertEqual(sheet["tactics"]["refutation"]["motif"], "hanging")    # losing the rook is this move's fault
        sheet = build(fen, "Rc7", "bxa4 Kd2 Kd8 Rh7 a3 Kc2 a2", "Rc5 bxa4 Kd2 Kd7 Kc3 Kd6 Kb4 Ke6",
                      score_before=-2.4, score_after=-3.0)
        ref = sheet["tactics"]["refutation"]
        self.assertEqual((ref["motif"], ref["why"]), ("none", "not_the_difference"))
        # Material is not compared against a truncated best PV (2 plies); losing the same a4 knight within it still means
        # it is not this move's fault.
        short = build(fen, "Rc7", "bxa4 Kd2 Kd8 Rh7 a3 Kc2 a2", "Rc5 bxa4", score_before=-2.4, score_after=-3.0)
        self.assertEqual(short["tactics"]["refutation"]["why"], "not_the_difference")
        # If the short best line does something else (saves the knight), the refutation keeps its name, no gate.
        saved = build(fen, "Rc7", "bxa4 Kd2 Kd8 Rh7 a3 Kc2 a2", "Nc3 bxc4", score_before=-2.4, score_after=-3.0)
        self.assertEqual(saved["tactics"]["refutation"]["motif"], "hanging")

    def test_short_best_line_that_loses_the_same_piece(self):
        """Even when the best PV is only 2 plies and material cannot be compared, losing the same piece on the same square
        within it means we do not say "missed the threat" (cxd3 takes the d3 bishop after Ra7 or Kd2)."""
        fen = "4k3/8/8/8/2p5/3B4/8/R3K3 w - - 0 1"
        sheet = build(fen, "Ra7", "cxd3 Ra8+ Kd7 Ra7+ Kc6 Ra6+ Kb5", "Kd2 cxd3")
        ref = sheet["tactics"]["refutation"]
        self.assertEqual((ref["motif"], ref["why"], ref.get("lost_in_best_line")), ("none", "not_the_difference", True))
        self.assertNotIn("위협을 놓쳤어요", _why_line(sheet)["text"])
        # If the short best line saves that bishop, the refutation keeps its name.
        kept = build(fen, "Ra7", "cxd3 Ra8+ Kd7 Ra7+ Kc6 Ra6+ Kb5", "Bxc4 Kd7")
        self.assertEqual(kept["tactics"]["refutation"]["motif"], "hanging")

    def test_missed_motif_that_the_played_move_also_won(self):
        """Both the best move Qxd5 and the played move Nxd5 win the knight → not a "missed tactic"."""
        fen = "4k3/8/8/3n4/8/2N5/8/3QK3 w - - 0 1"
        sheet = build(fen, "Nxd5", "Kd7 Ke2 Kd6 Nc3 Ke5 Ke3 Kf5", "Qxd5 Ke7 Ke2 Kf6 Kf3 Kg6 Kg4 Kh6",
                      score_before=3.5, score_after=2.8)
        missed = sheet["tactics"]["missed"]
        self.assertEqual((missed["motif"], missed["why"]), ("none", "also_won_by_played"))

    def test_missed_capture_the_played_move_made_with_another_piece_white(self):
        """The played Kxf3 takes the bishop that just captured on f3, like the best move gxf3 (and later loses the c4 bishop
        to the ...Ne5+ fork). The material gap is 2 or more, but it is not a "missed capture of a hanging piece"."""
        fen = "4k3/8/2n5/8/2B5/5b2/4K1P1/8 w - - 0 1"
        sheet = build(fen, "Kxf3", "Ne5+ Ke4 Nxc4 Kd4 Nd6 Kd5 Kd7", "gxf3 Ne5 Bb5+ Kd8 Ke3 Ke7 Ke4 Kd6",
                      score_before=2.5, score_after=-0.5)
        missed = sheet["tactics"]["missed"]
        self.assertEqual((missed["motif"], missed["why"]), ("none", "same_capture_played"))
        self.assertEqual(sheet["tactics"]["refutation"]["motif"], "fork")          # the refutation keeps its name
        self.assertNotIn("있었어요", _why_line(sheet)["text"])                  # the card doesn't say "missed tactic"

    def test_missed_capture_the_played_move_made_with_another_piece_black(self):
        """Same case for black: …Kxf6 took the f6 bishop but loses the c5 bishop to Ne4+. Best is …gxf6."""
        fen = "8/4k1p1/5B2/2b5/8/2N5/8/4K3 b - - 0 1"
        sheet = build(fen, "Kxf6", "Ne4+ Ke5 Nxc5 Kd5 Nd3 Kd4 Ke2", "gxf6 Ne4 Bb4+ Kf1 Ke6 Ke2 Ke5 Kf3",
                      score_before=2.5, score_after=-0.5)
        missed = sheet["tactics"]["missed"]
        self.assertEqual((missed["motif"], missed["why"]), ("none", "same_capture_played"))

    def test_a_different_missed_motif_is_still_named_after_another_capture(self):
        """If the played move captured on another square (Rxh7), the best line's fork (Nc7+, king and a8 rook) is still a
        "missed tactic"."""
        fen = "r3k3/7p/8/1N6/8/8/7R/4K3 w - - 0 1"
        sheet = build(fen, "Rxh7", "Ra5 Nc3 Kd8 Ke2 Kc8 Ke3 Kb8", "Nc7+ Kd7 Nxa8 Kc8 Rxh7 Kb8",
                      score_before=6.0, score_after=1.0)
        missed = sheet["tactics"]["missed"]
        self.assertEqual((missed["motif"], missed["move_san"]), ("fork", "Nc7+"))

    def test_review_card_names_the_hanging_queen_not_a_later_pin(self):
        """Black's ...Qd6 moved the queen onto a square the rook attacks (the b4 knight hung from the start too). The b4-c5-d6
        pin during the refutation is not the reason for the gain: hanging queen (moved into attack), not "pin"."""
        case = ("8/2p1q3/1p5k/2n5/1n6/7K/8/3RB3 b - - 0 1", "Qd6",
                "Bxb4 Kh5 Rxd6 cxd6 Kg3 Kg5 Kf3 Kf5", "Kh5 Kg3 Kh6 Kh3 Kh5 Kg3 Kh6 Kh3")
        for fen, played, refutation, best in (case, mirror_case(*case)):
            ref = build(fen, played, refutation, best, score_before=0.0, score_after=-10.0)["tactics"]["refutation"]
            self.assertEqual((ref["motif"], ref.get("sub"), ref["captured"]), ("hanging", "moved_into_attack", "Q"),
                             ref)

    def test_static_pins_and_mate_threats(self):
        fen = "r5k1/5ppp/2n5/2B5/8/8/5PPP/6K1 w - - 0 1"
        sheet = build(fen, "h3", "Ra1+ Kh2 Kh8 g3 Kg8 Kg2", "g3 Kh8 Kg2 Kg8")
        pins = sheet["tactics"]["pins"]
        self.assertEqual([(p["pinned_square"], p["against"], p["absolute"]) for p in pins], [])
        threats = sheet["tactics"]["mate_threats"]
        self.assertEqual(threats, [{"color": "black", "to_move": False, "san": "Ra1#", "uci": "a8a1", "by": "opponent"}])
        pinned = build("4k3/8/2n5/1B6/8/8/8/4K3 b - - 0 1", "Kd7", "Bxc6+ Kxc6 Ke2 Kd5 Kd3 Ke5",
                       "Kf7 Ke2 Ke6 Kd3")
        self.assertEqual([(p["pinned_square"], p["against"]) for p in pinned["tactics"]["pins"]], [("c6", "mover")])


class RenderMotifTest(unittest.TestCase):
    def test_fork_on_king_and_queen(self):
        ref = motif("fork", move_san="Nf6+", move_uci="g4f6", piece_square="f6", piece="n",
                    target_squares=["e8", "d7"], target_pieces=["K", "Q"], captured="Q", gain=9)
        sheet = sheet_dict(ref)
        sheet["context"]["my_color"] = "white"
        text = why(sheet)
        # Particles follow pronunciation: 6 is read "yuk" (`_jong`).
        self.assertIn("Bc4 뒤 상대 Nf6+이 내 킹과 d7 퀸을 함께 노리는 포크예요 — 퀸을 잃어요.", text)

    def test_hanging_subtypes(self):
        base = dict(target_squares=["c4"], target_pieces=["B"], captured="B", gain=3, piece_square="d5")
        cases = {
            "moved_into_attack": "Bc4는 공격받는 칸으로 옮긴 수예요. 상대가 dxc4로 내 c4 비숍을 잡아요.",
            "ignored_threat": "상대의 위협을 놓쳤어요. 두기 전부터 공격받던 내 c4 비숍을 상대가 dxc4로 잡아요.",
            "defender_moved_away": "Bc4로 내 c4 비숍의 수비가 빠졌어요. 상대가 dxc4로 그 기물을 잡아요.",
            "line_opened": "Bc4로 막고 있던 줄이 열려 내 c4 비숍이 공격받게 됐어요. 상대가 dxc4로 잡아요.",
        }
        for sub, want in cases.items():
            with self.subTest(sub=sub):
                text = why(sheet_dict(motif("hanging", sub=sub, reason_key=f"hanging_{sub}", **base)))
                self.assertIn(want, text)
        plain = why(sheet_dict(motif("hanging", **base)))
        self.assertIn("Bc4 뒤 상대 dxc4가 내 c4 비숍을 잡아요.", plain)

    def test_every_motif_has_a_sentence_in_both_perspectives(self):
        """Every name in the motif table becomes one polite-register sentence, and the person flips on the opponent's move."""
        targets = dict(target_squares=["c4", "e8"], target_pieces=["B", "K"], piece_square="d5", piece="p",
                       captured="B", gain=3)
        for kind in R.MOTIF_KO:
            for viewer in (True, False):
                with self.subTest(kind=kind, viewer=viewer):
                    text = why(sheet_dict(motif(kind, **targets), viewer=viewer))
                    self.assertRegex(text, r"요(\(\d수\))?(\.| —)")
                    self.assertNotIn("None", text)
                    self.assertNotRegex(text, r"을를|를을|이가|가이|은는|는은")
                    if viewer:
                        self.assertNotIn("상대 c4", text)
                    else:
                        self.assertNotIn("내 c4", text)

    def test_sentence_shape_has_one_subject_per_clause(self):
        """One clause (between periods and dashes) never has two subjects (piece name or SAN + subject particle), e.g. for
        trapped and promotion."""
        subject = re.compile(r"(?:킹|퀸|룩|비숍|나이트|폰|[A-Za-z][A-Za-z0-9+#=x-]*\d[+#]?|O-O(?:-O)?)(?:이|가)(?=\s)")
        targets = dict(target_squares=["a7", "e8"], target_pieces=["B", "K"], piece_square="d5", piece="r",
                       captured="B", gain=3, move_san="Kb7", move_uci="c6b7")
        for kind in R.MOTIF_KO:
            for pre in ([], ["a2a3", "h7h6"]):
                with self.subTest(kind=kind, pre=bool(pre)):
                    text = why(sheet_dict(motif(kind, pre_uci=pre, key_ply=len(pre), **targets)))
                    first = text.split(" 대신 ")[0]
                    for clause in re.split(r"[.—]", first):
                        self.assertLessEqual(len(subject.findall(clause)), 1, clause)
        trapped = why(sheet_dict(motif("trapped", **targets)))
        self.assertIn("Bc4 뒤 상대 Kb7로 내 a7 비숍이 도망칠 칸 없이 갇혀요", trapped)
        promo = why(sheet_dict(motif("promotion", move_san="a1=Q", move_uci="a2a1q", target_squares=["a1"],
                                     target_pieces=["q"], gain=8)))
        self.assertIn("Bc4 뒤 상대 a1=Q로 폰이 승격해요", promo)

    def test_particles_follow_the_san(self):
        text = why(sheet_dict(motif("hanging", sub="ignored_threat", target_squares=["e3"], target_pieces=["N"],
                                    move_san="dxe3", move_uci="d4e3", captured="N")))
        self.assertIn("dxe3으로", text)                    # "sam" → long form
        text = why(sheet_dict(motif("hanging", sub="ignored_threat", target_squares=["e1"], target_pieces=["R"],
                                    move_san="Bxe1", move_uci="b4e1", captured="R", gain=5)))
        self.assertIn("Bxe1로", text)                      # "il" (rieul) → short form

    def test_missed_sentence(self):
        missed = motif("discovered_attack", move_san="Bxf7+", move_uci="c4f7", captured="Q", gain=9,
                       target_squares=["d8"], target_pieces=["q"], piece="R", piece_square="e1")
        sheet = sheet_dict(None, missed)
        sheet["engine"]["multipv"][0].update(san="Bxf7+", uci="c4f7")
        self.assertIn("대신 더 좋은 수 Bxf7+에는 디스커버드 공격이 있었어요 — 퀸을 딸 수 있었어요.", why(sheet))
        theirs = sheet_dict(None, missed, viewer=False)
        theirs["engine"]["multipv"][0].update(san="Bxf7+", uci="c4f7")
        self.assertIn("상대의 더 좋은 수 Bxf7+에는", why(theirs))

    def test_gain_smaller_than_the_captured_piece_says_material(self):
        text = why(sheet_dict(motif("fork", target_squares=["e8", "a8"], target_pieces=["k", "r"],
                                    captured="R", gain=2, move_san="Nc7+")))
        self.assertIn("— 물량 2점을 잃어요.", text)

    def test_abstentions(self):
        """A bad move with no material change gets only sentences that do not assert a cause (no "it's a placement problem").
        The quiet-line note goes only to the coach, never into the card's "why" or the chat summary: it explains what
        the search did not find, not the move."""
        quiet = {"motif": "none", "why": "no_material", "gain": 0, "line_plies": 12, "exchanged": False}

        def note(sheet: dict) -> str:
            return R.positional_note(sheet) or ""

        blunder = note(sheet_dict(quiet))
        self.assertEqual("4수 안에 기물을 잃는 수순은 보이지 않아요. 엔진이 본 이유는 더 깊은 수순에 있어요.", blunder)
        self.assertNotIn("4수 안에", why(sheet_dict(quiet)))
        self.assertNotIn("4수 안에", R.render_answer(sheet_dict(quiet)))
        self.assertNotIn("더 깊은 수순", R.render_answer(sheet_dict(quiet)))
        mistake = sheet_dict(quiet, label="mistake")
        mistake["engine"]["judgement"]["drop"] = 1.2
        self.assertEqual("4수 안에 기물을 잃는 수순은 보이지 않아요. 엔진은 이 수 뒤 포지션을 더 나쁘게 봐요.", note(mistake))
        trade = note(sheet_dict(dict(quiet, exchanged=True)))
        self.assertIn("맞교환이라 물량은 그대로예요.", trade)
        self.assertNotIn("기물을 잃는", trade)
        for text in (blunder, note(mistake), trade):
            self.assertNotIn("자리", text)
        # Silent cases: even one pawn is lost, a line shorter than the window, other abstentions.
        silent_refutations = (dict(quiet, gain=1), dict(quiet, line_plies=6),
                              {"motif": "none", "why": "material_unexplained", "gain": 3, "line_plies": 12},
                              {"motif": "none", "why": "not_the_difference", "gain": 3, "line_plies": 12})
        for silent in silent_refutations:
            with self.subTest(refutation=silent):
                text = why(sheet_dict(silent)) + note(sheet_dict(silent))
                for phrase in ("4수 안에", "맞교환", "더 나쁘게", "더 깊은", "포크", "걸린 기물", "전술"):
                    self.assertNotIn(phrase, text)
        self.assertEqual(_motif_lines(sheet_dict(quiet)), [])
        # If the best line wins material (even unnamed), do not say "material didn't move".
        for missed in ({"motif": "none", "why": "material_unexplained", "gain": 5, "line_plies": 7},
                       {"motif": "none", "why": "no_material", "gain": 1, "line_plies": 12}):
            with self.subTest(missed=missed):
                self.assertNotIn("4수 안에", note(sheet_dict(quiet, missed)))
        self.assertIn("4수 안에", note(sheet_dict(quiet, dict(quiet))))
        pin = motif("pin", reason_key="pin_absolute", move_san="d5", target_squares=["c6", "e8"],
                    target_pieces=["n", "k"], piece_square="a4", piece="Q", captured="N")
        text = why(sheet_dict(quiet, pin))
        self.assertNotIn("4수 안에", text)
        self.assertIn("핀이 있었어요 — 나이트를 딸 수 있었어요", text)

    def test_material_clause_needs_a_matching_drop(self):
        """With a judgement drop under 1.5, no material clause like "- you lose the knight"."""
        ref = motif("discovered_attack", move_san="Bxh2+", target_squares=["d4"], target_pieces=["N"],
                    piece="q", piece_square="d8", captured="N", gain=3)
        sheet = sheet_dict(ref, label="inaccuracy")
        sheet["engine"]["judgement"]["drop"] = 0.77
        text = why(sheet)
        self.assertIn("디스커버드 공격이에요.", text)
        self.assertNotIn("잃어요", text)
        sheet["engine"]["judgement"]["drop"] = 3.0
        self.assertIn("— 나이트를 잃어요.", why(sheet))
        loose = sheet_dict(motif("loose_material", captured="P", gain=3, move_san="Rxf7+"), label="inaccuracy")
        loose["engine"]["judgement"]["drop"] = 0.9
        self.assertNotIn("물량 3점", why(loose))

    def test_loose_material_speaks_the_total(self):
        text = why(sheet_dict(motif("loose_material", captured="P", gain=3, move_san="Rxf7+")))
        self.assertIn("— 물량 3점을 잃어요.", text)
        self.assertNotIn("폰을 잃어요", text)

    def test_motif_lines_for_the_card(self):
        ref = motif("fork", move_san="Nc2+", move_uci="d4c2", piece_square="c2", piece="n",
                    target_squares=["e1", "a1"], target_pieces=["K", "R"], pre_uci=["a1a2", "d4c2"], key_ply=2)
        missed = motif("pin", reason_key="pin_absolute", move_san="Bb5", move_uci="f1b5", piece_square="b5",
                       piece="B", target_squares=["c6", "e8"], target_pieces=["n", "k"])
        lines = _motif_lines(sheet_dict(ref, missed))
        self.assertEqual([line["kind"] for line in lines], ["motif", "motif_missed"])
        self.assertEqual(lines[0]["text"], "전술: 포크 · 상대 수 Nc2+")
        self.assertEqual(lines[1]["text"], "놓친 전술: 핀 · 내 수 Bb5")
        self.assertEqual(lines[0]["motif"]["base"], "after")
        self.assertEqual(lines[0]["motif"]["pre_uci"], ["a1a2", "d4c2"])
        self.assertEqual((lines[0]["motif"]["semantic"], lines[1]["motif"]["semantic"]), ("threat", "pin"))
        # Glyphs use the same roles as board arrows: the viewer's move = best (●), the opponent's = threat (✕).
        plain_missed = motif("fork", move_san="Nc7+", move_uci="b5c7", target_squares=["e8", "a8"],
                             target_pieces=["k", "r"])
        mine = _motif_lines(sheet_dict(ref, plain_missed))
        self.assertEqual([x["motif"]["semantic"] for x in mine], ["threat", "best"])
        theirs = _motif_lines(sheet_dict(ref, plain_missed, viewer=False))
        self.assertEqual([x["motif"]["semantic"] for x in theirs], ["best", "threat"])
        self.assertEqual(lines[1]["motif"]["base"], "before")
        self.assertIn("e8", lines[1]["squares"])
        # No tactic lines for ok moves or moves in the best-move set.
        self.assertEqual(_motif_lines(sheet_dict(ref, missed, label="ok")), [])
        in_set = sheet_dict(ref, missed)
        in_set["engine"]["judgement"]["in_best_set"] = True
        self.assertEqual(_motif_lines(in_set), [])

    def test_fact_lines_include_pins_and_mate_threats(self):
        pins = [{"pinned_color": "white", "absolute": True, "pinner_square": "b4", "pinner_piece": "b",
                 "pinned_square": "c3", "pinned_piece": "N", "behind_square": "e1", "behind_piece": "K",
                 "against": "mover"}]
        threats = [{"color": "black", "to_move": False, "san": "Ra1#", "uci": "a8a1", "by": "opponent"}]
        texts = [line["text"] for line in R.render_fact_lines(sheet_dict(pins=pins, mate_threats=threats))]
        self.assertIn("내 c3 나이트가 상대 b4 비숍에 묶여 있어요(뒤에 킹).", texts)
        self.assertIn("내가 한 번 쉬면 상대는 Ra1#로 메이트할 수 있어요.", texts)


class PrincipleTest(unittest.TestCase):
    def test_no_unsupported_fallback(self):
        """No supporting fact, no principle line (no generic "develop and keep the king safe" fallback)."""
        sheet = sheet_dict(label="mistake")
        self.assertEqual(_principle(sheet), "")
        self.assertNotIn("원칙", R.render_answer(sheet))
        self.assertNotIn("전개하고 킹을 안전하게", R.render_answer(sheet))

    def test_quiet_principle_needs_a_stuck_piece_the_better_move_frees(self):
        sheet = sheet_dict(label="mistake")
        sheet["depth_width"] = {"class": "quiet", "width_ok_moves": 3}
        self.assertEqual(_principle(sheet), "")
        sheet["features"]["now"]["worst_piece"] = {"white": {"piece": "Nh1", "square": "h1", "type": "knight",
                                                             "mobility": 1}}
        sheet["engine"].update({"recommended": {"san": "Ng3", "uci": "h1g3", "reason": "top", "pv_san": ["Ng3"],
                                                "pv_uci": ["h1g3"]}, "no_recommendation": None, "alternatives": []})
        self.assertIn("가장 답답한 기물", _principle(sheet))
        # A better move that leaves the piece where it is is not about that piece.
        sheet["engine"]["recommended"]["uci"] = "e1d2"
        self.assertEqual(_principle(sheet), "")

    def test_motif_habit(self):
        ref = motif("hanging", sub="moved_into_attack", reason_key="hanging_moved_into_attack",
                    target_squares=["c4"], target_pieces=["B"])
        self.assertEqual(_principle(sheet_dict(ref)), R.PRINCIPLE_BY_MOTIF["hanging_moved_into_attack"])
        self.assertEqual(_principle(sheet_dict(motif("loose_material"))), "")     # skipped when not in the table


class CoachPromptTest(unittest.TestCase):
    def test_persona_and_rules(self):
        prompt = P.system_prompt("ko")
        self.assertIn("사용자는 아마추어 플레이어다.", prompt)
        self.assertNotIn("1100", prompt)
        self.assertIn("사실 시트에 전술이 없으면 전술 이름을 말하지 말 것", prompt)
        self.assertIn("원칙은 사실 시트에 있을 때만", prompt)
        self.assertNotIn("4. 원칙 이름을 붙이되", prompt)

    def test_motif_facts_are_passed(self):
        ref = motif("fork", move_san="Nf6+", target_squares=["e8", "d7"], target_pieces=["K", "Q"],
                    captured="Q", gain=6)
        facts = P.trim_facts(sheet_dict(ref, {"motif": "none", "why": "no_material", "gain": 0, "line_plies": 8}))
        tactics = facts["tactics"]
        self.assertEqual(tactics["refutation"]["name"], "포크")
        self.assertIn("포크예요", tactics["refutation"]["sentence"])
        self.assertEqual(tactics["refutation"]["habit"], R.PRINCIPLE_BY_MOTIF["fork"])
        self.assertEqual(tactics["missed"], {"motif": "none", "why": "no_material"})
        positional = P.trim_facts(sheet_dict({"motif": "none", "why": "no_material", "gain": 0, "line_plies": 12}))
        self.assertEqual(positional["tactics"]["refutation"]["note"], R.positional_note(sheet_dict(
            {"motif": "none", "why": "no_material", "gain": 0, "line_plies": 12})))
        self.assertNotIn("자리", positional["tactics"]["refutation"]["note"])
        self.assertNotIn("자리(위치) 문제", P.system_prompt("ko"))
        self.assertIn("원인(자리·구조 등)을 지어내지 않는다", P.system_prompt("ko"))

    def test_threat_fork_kind_is_not_a_tactic_name(self):
        sheet = sheet_dict()
        sheet["threats"] = {"after_played": {"moves_san": ["Nc2+"], "gain": 3.0, "kind": "fork", "targets": []}}
        self.assertEqual(P.trim_facts(sheet)["threats"]["after_played"]["kind"], "double_attack")

    def test_no_llm_is_called(self):
        """Prompt assembly only builds strings (one message, no LLM call)."""
        messages = P.build_messages([], sheet_dict(), "왜 나빠요?")
        self.assertEqual(len(messages), 1)
        self.assertIn("FACTS", messages[0].content)


class VerifyTacticTest(unittest.TestCase):
    def kinds(self, text: str, sheet: dict) -> list[str]:
        return [i["kind"] for i in V.verify(text, sheet)["issues"] if i["kind"] == "unsupported_tactic"]

    def test_motif_name_not_in_facts_is_flagged(self):
        sheet = sheet_dict({"motif": "none", "why": "no_material", "gain": 0, "line_plies": 12})
        self.assertEqual(self.kinds("상대의 포크에 걸렸어요.", sheet), ["unsupported_tactic"])
        self.assertEqual(self.kinds("핀으로 묶여서 졌어요.", sheet), ["unsupported_tactic"])
        self.assertEqual(self.kinds("A classic skewer.", sheet), ["unsupported_tactic"])

    def test_supported_and_negated_names_pass(self):
        fork = sheet_dict(motif("fork", target_squares=["e8", "d7"], target_pieces=["K", "Q"]))
        self.assertEqual(self.kinds("상대의 포크로 퀸을 잃었어요.", fork), [])
        none = sheet_dict({"motif": "none", "why": "no_material", "gain": 0, "line_plies": 12})
        self.assertEqual(self.kinds("포크는 아니에요. 자리 문제예요.", none), [])
        self.assertEqual(self.kinds("포크 같은 전술은 없어요.", none), [])
        self.assertEqual(self.kinds("핀이나 스큐어 같은 수는 없어요.", none), ["unsupported_tactic"])   # the pin is not negated
        self.assertEqual(self.kinds("포크로 막을 수가 없어요.", none), ["unsupported_tactic"])

    def test_double_attack_is_allowed_when_a_threat_fact_backs_it(self):
        """If the threat class is "attacks two at once" (fork -> double_attack in the prompt), "double attack" is a fact;
        "fork" is still blocked."""
        sheet = sheet_dict({"motif": "none", "why": "no_material", "gain": 0, "line_plies": 12})
        sheet["threats"] = {"after_played": {"moves_san": ["Nc2+"], "gain": 3.0, "kind": "fork", "targets": []}}
        self.assertEqual(self.kinds("상대 Nc2+가 이중 공격이에요.", sheet), [])
        self.assertEqual(self.kinds("더블 어택이에요.", sheet), [])
        self.assertEqual(self.kinds("포크예요.", sheet), ["unsupported_tactic"])
        sheet["threats"]["after_played"]["kind"] = "capture"
        self.assertEqual(self.kinds("이중 공격이에요.", sheet), ["unsupported_tactic"])

    def test_synonyms_are_flagged(self):
        none = sheet_dict({"motif": "none", "why": "no_material", "gain": 0, "line_plies": 12})
        for text in ("나이트 양득에 당했어요.", "이중 공격으로 퀸을 잃었어요.", "더블 어택이에요.", "꼬치 전술로 룩을 잃었어요.",
                     "스큐워로 룩을 잃었어요.", "발견 공격이에요.", "엑스레이 공격이에요.", "데스페라도예요."):
            with self.subTest(text=text):
                self.assertEqual(self.kinds(text, none), ["unsupported_tactic"])
        skewer = sheet_dict(motif("skewer", target_squares=["d5", "d8"], target_pieces=["k", "q"]))
        self.assertEqual(self.kinds("꼬치 전술로 퀸을 잃었어요.", skewer), [])
        self.assertEqual(self.kinds("엑스레이예요.", skewer), ["unsupported_tactic"])     # unmeasured: always unsupported
        pins = sheet_dict(pins=[{"pinned_color": "white", "absolute": True, "pinner_square": "b4",
                                 "pinner_piece": "b", "pinned_square": "c3", "pinned_piece": "N",
                                 "behind_square": "e1", "behind_piece": "K", "against": "mover"}])
        self.assertEqual(self.kinds("c3 나이트가 핀에 묶여 있어요.", pins), [])
        self.assertEqual(self.kinds("핀치에 몰렸어요.", none), [])        # a different word


if __name__ == "__main__":
    unittest.main()

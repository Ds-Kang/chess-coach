"""Card golden snapshot corpus: hand-built cases frozen in `tests/fixtures/card_golden/<case>.json` (`test_card_golden.py`).
No engine: `analyse_cached` returns scripted lines; judgements, threats and motifs come from the real analysis code.
Regenerate from `backend/`: `python -m tests.card_corpus --write [--keep-sheets] [--locale en]`; `--coverage` lists
unreached renderer lines; `--keep-sheets` keeps frozen sheets and rewrites outputs only.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import copy
import json
import os
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from unittest import mock

import chess

from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis import threats as T
from chess_tutor.analysis.cache import Analysis, pos_key
from chess_tutor.analysis.chessutil import color_name

GOLDEN_DIR = Path(__file__).resolve().parent / "fixtures" / "card_golden"
GOLDEN_DIRS = {"ko": GOLDEN_DIR, "en": GOLDEN_DIR.parent / "card_golden_en"}
"""Locale → snapshot folder. The English pack's snapshots freeze sheets rebuilt in English."""
LOCALES = tuple(GOLDEN_DIRS)
QUESTION = "이 수가 왜 나빠요?"
"""The question passed to the `template` event; it does not change the answer."""

ENGINE_ID = "golden-fake/1"

Score = float | str
"""Score from the mover's view (pawns), or mate `"M2"` (mover mates in 2) / `"-M1"` (mover gets mated in 1)."""



def _row(board: chess.Board, rank: int, pv: str, score: Score, mover: bool) -> dict:
    """One SAN line → the cache's white-view line (`Analysis.lines_white`)."""
    probe = board.copy(stack=False)
    sans, ucis = [], []
    for san in pv.split():
        move = probe.parse_san(san)
        sans.append(probe.san(move))
        ucis.append(move.uci())
        probe.push(move)
    sign = 1 if mover == chess.WHITE else -1
    if isinstance(score, str):
        cp_white, mate_white = None, int(score.replace("M", "")) * sign
    else:
        cp_white, mate_white = int(round(score * 100)) * sign, None
    return {"rank": rank, "san": sans[0], "uci": ucis[0], "cp_white": cp_white, "mate_white": mate_white,
            "pv_san": sans, "pv_uci": ucis}


class ScriptedEngine:
    """Stand-in for `analyse_cached`: hand-written lines per (pos_key, budget name); empty analysis otherwise."""

    def __init__(self, mover: bool) -> None:
        self.mover = mover
        self.rows: dict[tuple[str, str], list[dict]] = {}

    def put(self, board: chess.Board, lines: list[tuple[str, Score]], budget: str = "*") -> None:
        self.rows[(pos_key(board), budget)] = [_row(board, i, pv, score, self.mover)
                                               for i, (pv, score) in enumerate(lines, 1)]

    async def analyse_cached(self, pool, board, budget, my_color, **_kw) -> Analysis:
        key = pos_key(board)
        rows = self.rows.get((key, budget.name)) or self.rows.get((key, "*")) or []
        return Analysis(pos_key=key, engine_id=ENGINE_ID, budget=budget.name, budget_key=budget.key,
                        depth=18, nodes=1_000_000, time_ms=500, exact=True,
                        lines_white=copy.deepcopy(rows), my_color=my_color, seldepth=24)


_POOL = types.SimpleNamespace(name="chat")
"""Pool argument for `build_factsheet_async`; the fake `analyse_cached` ignores it."""


def scripted(fen: str, played: str | None = None, *, base: list[tuple[str, Score]],
             after: tuple[str, Score] | None = None, null: tuple[str, Score] | None = None,
             viewer: bool | None = None, viewer_known: bool = True, cf: tuple[str, list] | None = None,
             book: dict | None = None, clock: dict | None = None, time_class: str | None = None,
             opening: dict | None = None, ply: int | None = None, pre: str | None = None,
             claimed_draw: str | None = None, allowed_draw: str | None = None) -> dict:
    """Builds a real fact sheet from the script; scores are from the mover's view (side to move in `fen`).

    `base`: MultiPV before the move; `after`: opponent's best line after it; `null`: after a pass (threat budget);
    `cf`: `(SAN, lines after)`. `viewer`/`viewer_known=False`: game owner's colour (unknown owner = white). `book`:
    `{eco, name}` (patches `book_move`). `pre`: SAN moves played first from `fen` (castling state comes from the stack).
    `claimed_draw`/`allowed_draw`: the played move ended the game with a claimed draw / allowed the opponent's.
    """
    board = chess.Board(fen)
    for san in (pre or "").split():
        board.push_san(san)
    assert board.is_valid(), f"잘못 짠 포지션: {fen}"
    mover = board.turn
    engine = ScriptedEngine(mover)
    engine.put(board, base)
    played_move = board.parse_san(played) if played else None
    if played_move is not None and after is not None:
        board_after = board.copy(stack=False)
        board_after.push(played_move)
        engine.put(board_after, [after])
    if null is not None:
        passed = T.null_move_board(board)
        assert passed is not None, f"널무브를 둘 수 없는 포지션: {fen}"
        engine.put(passed, [null], budget="threat")
    cf_move = None
    if cf is not None:
        cf_move = board.parse_san(cf[0])
        probe = board.copy(stack=False)
        probe.push(cf_move)
        engine.put(probe, cf[1])
    if not viewer_known:
        viewer = chess.WHITE
    viewer_color = mover if viewer is None else viewer
    context = {
        "game_id": "golden", "ply": ply, "url": None, "time_class": time_class,
        "clock": clock or {"my_remaining_s": None, "spent_on_move_s": None, "time_class": time_class},
        "opening": opening or {"eco": None, "name": None},
        "viewer_color": color_name(viewer_color), "mover_is_viewer": viewer_color == mover,
        "viewer_known": viewer_known,
    }
    if claimed_draw:
        context["claimed_draw"] = claimed_draw
    if allowed_draw:
        context["allowed_draw"] = allowed_draw
    with mock.patch.object(FS, "analyse_cached", engine.analyse_cached), \
            mock.patch.object(T, "analyse_cached", engine.analyse_cached), \
            mock.patch.object(FS, "book_move", lambda *_a, **_k: dict(book) if book else None):
        sheet = asyncio.run(FS.build_factsheet_async(_POOL, board, mover, played_move=played_move,
                                                     context=context, counterfactual_move=cf_move))
    sheet["coverage"]["generated_at"] = 0          # the build time is kept out of the snapshot
    return sheet


def refutation_setup(fen: str, spare: str) -> str:
    """Textbook FEN switched to defender to move, plus one extra defender pawn (`spare`, e.g. "h7").

    The defender pushes that pawn (the played move); the attacker then plays the textbook line.
    """
    board = chess.Board(fen)
    defender = not board.turn
    board.set_piece_at(chess.parse_square(spare), chess.Piece(chess.PAWN, defender))
    board.turn = defender
    board.ep_square = None
    assert board.is_valid(), f"잘못 짠 포지션: {board.fen()}"
    return board.fen()


def variant(base: str, change: Callable[[dict], None]) -> Callable[[], dict]:
    """Edits the sheet of case `base` to give old or partial sheets the real path cannot build.

    `case()` records the source as `variant of <base>`.
    """
    def run() -> dict:
        sheet = next(c.build for c in CASES if c.name == base)()
        change(sheet)
        return sheet
    run.base = base  # type: ignore[attr-defined]
    return run



@dataclass(frozen=True)
class Case:
    name: str
    covers: str
    build: Callable[[], dict]
    source: str = "composed"


W, B = chess.WHITE, chess.BLACK
CASES: list[Case] = []


def case(name: str, covers: str, build: Callable[[], dict]) -> None:
    base = getattr(build, "base", None)
    source = f"variant of {base}" if base else "composed"
    CASES.append(Case(name, covers, build, source))


# Hanging-piece refutation branches
case("hanging_moved_into_attack",
     "Refutation hanging/moved_into_attack, a best set of two (\"several good moves\"), principle hanging_moved_into_attack",
     lambda: scripted("4k3/8/8/3p4/8/8/8/4KB2 w - - 0 1", "Bc4",
                      base=[("Be2 Kd7 Kd2 Kd6", 2.6), ("Bb5+ Kd8 Kd2", 2.5), ("Kd2 Kd7 Kd3", 1.9)],
                      after=("dxc4 Ke2 Kd7", -0.9)))
case("hanging_moved_into_attack_seen_by_opponent",
     "The same refutation seen by the opponent (Black) owner: \"the opponent's Bc4\", the refuting side is \"I\"",
     lambda: scripted("4k3/8/8/3p4/8/8/8/4KB2 w - - 0 1", "Bc4",
                      base=[("Be2 Kd7 Kd2 Kd6", 2.6), ("Bb5+ Kd8 Kd2", 2.5), ("Kd2 Kd7 Kd3", 1.9)],
                      after=("dxc4 Ke2 Kd7", -0.9), viewer=B))
case("hanging_ignored_threat",
     "Refutation hanging/ignored_threat, a null-move threat (a capture, named piece), the threat remains (threat_allowed), the best move stops a threat (threat_prevented), principle \"first the move the opponent is aiming at\"",
     lambda: scripted("4k3/8/8/3p4/4N3/8/7P/4K3 w - - 0 1", "h3",
                      base=[("Nc3 Kd7 Kd2 Kd6", 2.2)], after=("dxe4 Ke2 Kd7", -0.8),
                      null=("dxe4 Ke2 Kd7", -0.8)))
case("hanging_defender_moved_away",
     "Refutation hanging/defender_moved_away, principle hanging_defender_moved_away",
     lambda: scripted("4k3/8/1b6/8/3N4/2P5/8/4K3 w - - 0 1", "c4",
                      base=[("Kd2 Ke7 Ke3 Kd6", 0.6)], after=("Bxd4 Ke2 Ke7", -2.4)))
case("hanging_line_opened",
     "Refutation hanging/line_opened, principle hanging_line_opened",
     lambda: scripted("3k4/8/8/8/1b6/2N5/8/4R1K1 w - - 0 1", "Nd5",
                      base=[("Kf1 Kd7 Re2", 2.4)], after=("Bxe1 Kf1 Bb4", -2.3)))


# Last move that ended the game with a claimed draw
case("claimed_draw_gave_up",
     "A draw by repeating moves in a game I was winning (+5.2): honesty claimed_draw (I was ahead), why.claimed_draw + a move that keeps the game going (the engine's top move is the played move, so the second is used), conclusion claimed_draw (drop), judgement line blunder",
     lambda: scripted("8/8/5k2/3R3p/8/2K5/1R6/8 w - - 0 1", "Rd6+",
                      base=[("Rd6+ Kf5 Rd5+", 5.2), ("Rb6+ Ke7 Rh6", 5.1)], claimed_draw="repetition"))
case("claimed_draw_saved_seen_by_winner",
     "The losing opponent (−5.2) saved a draw by repeating checks — seen by me, the winning side: honesty \"the opponent … saved a draw\" and \"I was ahead\", conclusion \"a move that saved a worse game as a draw\", judgement line decent move",
     lambda: scripted("6rk/5r2/8/8/8/8/4Q1PK/8 w - - 0 1", "Qe5+",
                      base=[("Qe5+ Rgg7 Qe8+", -5.2), ("Qd1 Rxf2", -7.0)], viewer=B, claimed_draw="repetition"))
case("claimed_draw_saved_me",
     "I saved a draw in a lost game (−8.9) by repeating checks. The engine's top move ignores the repetition and plays another move in the lost position (Qd1): no best, no line to play instead, no comparison table, no plan; the why line says \"saved a worse game as a draw\", judgement line decent move",
     lambda: scripted("6rk/5r2/8/8/8/8/4Q1PK/8 w - - 0 1", "Qe5+",
                      base=[("Qd1 Rxg2+ Kh3", -8.9), ("Qe5+ Rgg7 Qe8+", -9.0)],
                      null=("Rxg2+ Kh1 Rg1+", -9.5), claimed_draw="repetition"))
case("claimed_draw_fifty_level_unknown_owner",
     "Fifty-move rule, a level game (+0.1), owner unknown (scores from White's view): honesty \"over 50 moves … the evaluation was level too\", conclusion level game",
     lambda: scripted("8/8/3k4/3r4/8/3RK3/8/8 w - - 0 1", "Rc3",
                      base=[("Rc3 Ke6", 0.1), ("Rd2 Ke6", 0.0)], viewer_known=False, claimed_draw="fifty"))


# Last move that ended the game on the board
case("game_over_checkmate",
     "My move mates: why.game_over (checkmate) and conclusion.game_over only; no best line, alternatives, threats, hanging pieces, features, principle or next step",
     lambda: scripted("7k/6pp/8/8/8/8/4K3/R7 w - - 0 1", "Ra8#",
                      base=[("Ra8#", "M1"), ("Ra7 Kg8 Ra8#", "M2"), ("Kd3 Kg8", 6.0)]))
case("game_over_stalemate_blunder",
     "Stalemate that throws away a mate in 1: why.game_over (stalemate) + the move that mates, conclusion.game_over + conclusion.bad, judgement line blunder, nothing else",
     lambda: scripted("7k/8/6K1/8/8/8/8/5Q2 w - - 0 1", "Qf7",
                      base=[("Qf8#", "M1"), ("Qb1 Kg8 Qb8#", "M2")]))


# Move that allowed the opponent's claimed draw
case("allowed_draw_repetition",
     "In a game I was winning (+5.2), the opponent repeated moves for a draw after my move: honesty allowed_draw (I was ahead), why.allowed_draw + a move that does not allow the draw (the engine's top move is the played move, so the second is used), conclusion allowed_draw, principle and what to look for next, judgement line blunder",
     lambda: scripted("8/8/5k2/3R3p/8/2K5/1R6/8 w - - 0 1", "Rd5+", pre="Rd6+ Kf5 Rd5+ Kf6 Rd6+ Kf5",
                      base=[("Rd5+ Kf6 Rd6+", 5.2), ("Rb5+ Kg4 Rg6+", 5.1)], after=("Kf6 Rd6+ Kf5", 5.2),
                      allowed_draw="repetition"))
case("allowed_draw_level",
     "In a level game (+0.2), the opponent repeated for a draw after my move: judgement decent move, why and conclusion \"not a big loss\", no principle; the other move (−0.4) is worse than the draw, so there is no \"play instead\" and no best line",
     lambda: scripted("8/8/5k2/3R3p/8/2K5/1R6/8 w - - 0 1", "Rd5+", pre="Rd6+ Kf5 Rd5+ Kf6 Rd6+ Kf5",
                      base=[("Rd5+ Kf6 Rd6+", 0.2), ("Rb5+ Kg4 Rg6+", -0.4)], after=("Kf6 Rd6+ Kf5", 0.3),
                      allowed_draw="repetition"))
case("allowed_draw_fifty_seen_by_claimer",
     "After the opponent's move (+1.5) I drew by the fifty-move rule — seen by me, the claimer: honesty \"after this move I … by the fifty-move rule\"; every MultiPV move allows the same draw, so there is no best line, no alternative and no \"move that keeps the game going\"",
     lambda: scripted("8/8/3k4/3r4/8/3RK3/8/8 b - - 98 80", "Kc7",
                      base=[("Kc7 Rc3+ Kb6", 1.5), ("Ke6 Ke4 Kf6", 1.4)], after=("Rc3+ Kb6 Rb3+", 1.5), viewer=W,
                      allowed_draw="fifty"))


# Missed tactics: a tactic is available but a quiet move is played
def missed(fen: str, line: str, played: str, reply: str, *, best: Score = 4.0, after: Score = 0.4,
           viewer: bool | None = None) -> Callable[[], dict]:
    return lambda: scripted(fen, played, base=[(line, best)], after=(reply, after), viewer=viewer)


case("missed_fork",
     "Missed tactic fork (king and rook), material phrase \"could have won the rook\"; the refutation is a quiet 8-ply line, but since a tactic was missed the no-material line sentence is not said",
     missed("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+ Kd7 Nxa8", "Ke2", "Ra5 Nc3 Kd7 Kd2 Kd6 Kd3 Kc5 Kc2",
            after=-1.5))
case("missed_pin_absolute", "Missed tactic pin (absolute pin; the key move goes to the pinning piece's square: \"a pin that ties down\")",
     missed("4k3/7p/2n5/8/3P4/8/8/4KB2 w - - 0 1", "Bb5 h6 d5 h5 dxc6", "Ke2", "Nxd4+ Kd3 Nf5",
            best=2.5, after=-1.0))
case("missed_pin_existing", "Missed tactic pin (attacking an existing pin: \"aim at that gap\")",
     missed("1k2q3/pp6/2n5/1B6/3P4/8/8/1K6 w - - 0 1", "d5 Ka8 dxc6 bxc6", "Kb2", "Ka8 Kc2 Kb8",
            best=1.0, after=-2.5))
case("missed_same_capture_played", "Missed tactic abstains same_capture_played (the played move already captured the same piece)",
     missed("1k2q3/pp6/2n5/1B6/3P4/8/8/1K6 w - - 0 1", "d5 Ka8 dxc6 bxc6", "Bxc6", "Qxc6 Kb2 Qd5",
            best=1.0, after=-2.5))
case("missed_skewer", "Missed tactic skewer",
     missed("3q4/8/8/3k4/8/8/8/1R2K3 w - - 0 1", "Rd1+ Ke4 Rxd8", "Ke2", "Kc4 Kf2 Kd4", best=4.5, after=-4.0))
case("missed_discovered_check", "Missed tactic discovered_check (rook on the opened line)",
     missed("3qk3/8/8/4N3/8/8/8/4R1K1 w - - 0 1", "Nc6+ Kf7 Nxd8+", "Kf1", "Kf8 Kg2 Kg8", best=4.5, after=-3.5))
case("missed_removal_of_defender", "Missed tactic removal_of_defender",
     missed("1k6/ppp5/2n5/4b3/8/8/6B1/1K2R3 w - - 0 1", "Bxc6 bxc6 Rxe5", "Kc2", "Kc8 Kd3 Kd7",
            best=3.0, after=-1.0))
case("missed_overload", "Missed tactic overload",
     missed("1k2q3/p1p1b3/1pb5/6B1/8/2Q5/8/1K6 w - - 0 1", "Bxe7 Qxe7 Qxc6", "Kb2", "Kb7 Ka1 Ka8",
            best=1.0, after=-2.0))
case("missed_back_rank_mate", "Missed tactic back_rank_mate (a mate has no material phrase)",
     missed("6k1/5ppp/8/8/8/8/8/4R1K1 w - - 0 1", "Re8#", "Kf1", "Kf8 Ke2 Ke7", best="M1", after=1.5))
case("missed_trapped", "Missed tactic trapped",
     missed("6k1/5ppp/8/8/8/8/bPK5/8 w - - 0 1", "b3 Kf8 Kb2 Ke7 Kxa2", "Kd3", "Bd5 Ke3 Kf8",
            best=0.5, after=-2.5))
case("missed_promotion", "Missed tactic promotion",
     missed("8/P1k5/8/8/8/8/8/4K3 w - - 0 1", "a8=Q Kd6 Qd8+", "Kd2", "Kb7 Kd3 Kxa7", best=9.0, after=0.0))
case("missed_pinned_defender", "Missed tactic pinned_defender",
     missed("4k3/8/2n5/1B6/3b4/8/8/3R2K1 w - - 0 1", "Rxd4", "Kh1", "Bc5 Kg2 Ke7", best=3.0, after=0.0))
case("missed_hanging", "Missed tactic hanging (\"take the hanging piece\")",
     missed("4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1", "Qxd5", "Ke2", "Nf4+ Kf3 Ng6", best=4.5, after=2.0))
case("missed_discovered_attack", "Missed tactic discovered_attack (8-ply line)",
     missed("1k6/3p4/4p3/R1N4b/8/7p/8/1K6 w - - 0 1", "Nxe6 Kc8 Kc2 dxe6 Rxh5 Kd7 Rxh3 Ke7", "Kc2",
            "Bg6+ Kd2 Kc7", best=2.0, after=-1.0))
case("missed_loose_material", "Missed tactic loose_material (Black is the mover, summed material phrase)",
     missed("2r5/8/8/8/7K/2P1P3/k7/8 b - - 0 1", "Rxc3 Kg4 Rxe3 Kg5 Kb2 Kf6 Kc2 Kf7", "Kb3",
            "Kg4 Kc4 Kf3", best=4.0, after=2.0))
case("missed_threatens_mate", "Missed tactic threatens_mate",
     missed("1k2q3/p1p5/1p2Q3/8/3n4/8/6B1/1K6 w - - 0 1", "Qd5 Qc6 Qxc6 Nxc6 Bxc6", "Qe4", "Qxe4+ Bxe4 Kc8",
            best=3.0, after=-1.0))
case("missed_fork_seen_by_opponent", "The missed fork seen by the opponent owner (\"the opponent's better move\")",
     missed("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+ Kd7 Nxa8", "Ke2", "Ra5 Nc3 Kd7", after=-1.5, viewer=B))


# Refuting tactics: the defender pushes a pawn, the attacker plays the textbook line
def refuted(fen: str, spare: str, line: str, best_line: str, *, before: Score = -0.3, after: Score = -4.0,
            viewer: bool | None = None) -> Callable[[], dict]:
    start = refutation_setup(fen, spare)
    step = -1 if chess.Board(start).turn == chess.BLACK else 1
    push = f"{spare[0]}{int(spare[1]) + step}"
    return lambda: scripted(start, push, base=[(best_line, before)], after=(line, after), viewer=viewer)


case("refuted_fork", "Refutation fork, \"— loses the rook\", principle fork",
     refuted("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "h7", "Nc7+ Kd7 Nxa8", "Kd7 Ke2 Kc6", before=1.8, after=-3.2))
case("refuted_pin_absolute", "Refutation pin (absolute pin), principle pin",
     refuted("4k3/7p/2n5/8/3P4/8/8/4KB2 w - - 0 1", "g7", "Bb5 h6 d5 h5 dxc6", "Kd7 Ke2 Kd6",
             before=0.2, after=-2.8))
case("refuted_pin_existing", "Refutation pin (attacking an existing pin), seen by the opponent owner",
     refuted("1k2q3/pp6/2n5/1B6/3P4/8/8/1K6 w - - 0 1", "h7", "d5 Ka8 dxc6 bxc6", "Kc7 Kc2 Kd6",
             before=0.5, after=-2.5, viewer=W))
case("refuted_skewer", "Refutation skewer, principle skewer",
     refuted("3q4/8/8/3k4/8/8/8/1R2K3 w - - 0 1", "h7", "Rd1+ Ke4 Rxd8", "Qh4+ Kf1 Qh1+", before=3.5, after=-4.5))
case("refuted_discovered_check", "Refutation discovered_check",
     refuted("3qk3/8/8/4N3/8/8/8/4R1K1 w - - 0 1", "h7", "Nc6+ Kf7 Nxd8+", "Qd5 Nf3 Kf7", before=2.0, after=-3.5))
case("refuted_removal_of_defender", "Refutation removal_of_defender",
     refuted("1k6/ppp5/2n5/4b3/8/8/6B1/1K2R3 w - - 0 1", "h7", "Bxc6 bxc6 Rxe5", "Bf6 Kc2 Kc8",
             before=0.8, after=-2.4))
case("refuted_overload", "Refutation overload, principle overload",
     refuted("1k2q3/p1p1b3/1pb5/6B1/8/2Q5/8/1K6 w - - 0 1", "h7", "Bxe7 Qxe7 Qxc6", "Bf6 Bxf6 Qe1+",
             before=1.0, after=-2.2))
case("refuted_not_the_difference", "Refutation abstains not_the_difference (the best line loses the same piece too) → told as a threat sentence",
     refuted("1k2q3/p1p1b3/1pb5/6B1/8/2Q5/8/1K6 w - - 0 1", "h7", "Bxe7 Qxe7 Qxc6", "Bxg5 Qxc6 Qe1+",
             before=1.0, after=-2.2))
case("refuted_back_rank_mate", "Refutation back_rank_mate, principle back_rank_mate, a judgement that ends in mate",
     refuted("6k1/5ppp/8/8/8/8/8/4R1K1 w - - 0 1", "a7", "Re8#", "h6 Re7 a5", before=-1.5, after="-M1"))
case("refuted_trapped", "Refutation trapped",
     refuted("6k1/5ppp/8/8/8/8/bPK5/8 w - - 0 1", "a7", "b3 Kf8 Kb2 Ke7 Kxa2", "Bb1 Kxb1 a5",
             before=-0.5, after=-3.0))
case("refuted_promotion", "Refutation promotion (the king moved away from the promotion square)",
     lambda: scripted("8/P1k5/8/8/8/8/8/4K3 b - - 0 1", "Kd6", base=[("Kb7 Kd2 Kxa7", 0.0)],
                      after=("a8=Q Ke5 Qe8+", -9.0)))
case("refuted_pinned_defender", "Refutation pinned_defender, principle pinned_defender",
     refuted("4k3/8/2n5/1B6/3b4/8/8/3R3K w - - 0 1", "h7", "Rxd4", "Bc5 Kg2 Ke7", before=0.5, after=-2.5))
case("refuted_discovered_attack", "Refutation discovered_attack (8 plies)",
     refuted("1k6/3p4/4p3/R1N4b/8/7p/8/1K6 w - - 0 1", "f7", "Nxe6 Kc8 Kc2 dxe6 Rxh5 Kd7 Rxh3 Ke7",
             "Bg6+ Ka1 Kc8", before=-0.5, after=-2.5))
case("refuted_loose_material", "Refutation loose_material (White is the mover)",
     refuted("2r5/8/8/8/7K/2P1P3/k7/8 b - - 0 1", "g2", "Rxc3 Kg4 Rxe3 Kg5 Kb2 Kf6 Kc2 Kf7",
             "Kg5 Kb3 Kf4", before=-1.0, after=-3.0))
case("refuted_threatens_mate", "Refutation threatens_mate",
     refuted("1k2q3/p1p5/1p2Q3/8/3n4/8/6B1/1K6 w - - 0 1", "h7", "Qd5 Qc6 Qxc6 Nxc6 Bxc6",
             "Qxe6 Bd5 h5", before=0.5, after=-2.5))
case("refuted_mate", "Refutation mate (a mate that is not a back-rank mate)",
     refuted("q7/8/8/7k/5K2/8/8/6Q1 w - - 0 1", "b7", "Qg5#", "Qa4+ Kf5 Qd7+", before=-0.5, after="-M1"))
case("refuted_mate_engine", "Refutation mate (engine mate count, no mate in the line: \"leads to mate (2 moves)\")",
     refuted("6k1/5ppp/8/8/8/8/8/4R1K1 w - - 0 1", "a7", "Kf1", "h6 Re7 a5", before=-1.5, after="-M2"))


# Weaknesses and strong squares (mostly position-only analysis, `basis: before`)
def position(fen: str, best: str, score: Score = 0.3, *, viewer: bool | None = None,
             second: tuple[str, Score] | None = None) -> Callable[[], dict]:
    """A sheet of the position alone, without a played move."""
    lines = [(best, score)] + ([second] if second else [])
    return lambda: scripted(fen, None, base=lines, viewer=viewer)


case("positional_weak_isolated_heavy_two",
     "weak_pawn isolated, two attackers including a rook (\"including …\"), a defender exists, tag \"opponent's weakness\" and ●, a sheet without a played move",
     position("8/7n/2k5/1p5p/5P2/N1P4K/4r3/1R6 w - - 0 31", "Kg3 Kd5", 0.4, second=("Kh4 Kd5", 0.3)))
case("positional_weak_isolated_seen_by_owner",
     "The same weakness seen by the pawn's owner (Black): \"my weakness\" and ✕, the opponent to move (\"the opponent's best move\")",
     position("8/7n/2k5/1p5p/5P2/N1P4K/4r3/1R6 w - - 0 31", "Kg3 Kd5", 0.4, viewer=B))
case("positional_weak_isolated_rook_only", "weak_pawn isolated, the only attacker is the rook on the file (\"… is aiming at it\")",
     position("8/7n/2k5/1p5p/5P2/2P4K/4r3/1R6 w - - 0 31", "Kg3 Kd5", -0.5))
case("positional_weak_isolated_no_file", "weak_pawn isolated, no file fact (\"1 enemy piece is aiming at it\")",
     position("8/7n/2k5/1p5p/5P2/NNP4K/4r3/1R6 w - - 0 31", "Kg3 Kd5", 0.4))
case("positional_weak_backward", "weak_pawn backward, no defender (\"none of my pieces defends it\")",
     position("6r1/8/3k4/5p1p/1p3P1P/6P1/R2K4/8 w - - 0 36", "Kd3 Ke6", -0.3))
case("positional_king_damaged", "king_shelter two damaged shield files + \"the opponent's queen is on the board\"",
     position("8/8/4qpk1/4p3/2P5/P7/7Q/1K6 w - - 0 27", "Qh4 Qxc4", -0.6))
case("positional_king_heavy_file", "king_shelter an enemy rook on a file without pawns (open-line mark open_file)",
     position("8/7k/2r3p1/4q3/8/P2R2Q1/1P6/1K6 w - - 0 29", "Qf2 Qe4+", 0.0))
case("positional_king_colour", "king_shelter colour holes (\"only the opponent has a dark-squared bishop\")",
     position("8/7k/6pb/3q4/8/PPP2N2/4Q3/1K6 w - - 0 24", "Qe4 Qd1+", -0.4))
case("positional_king_queen_file", "king_shelter already named the enemy queen on the file, so \"the queen is on the board\" is not repeated",
     position("7k/8/1r6/q7/8/8/2P5/1K1Q4 w - - 0 31", "Kc1 Rb1+", -0.5))
case("positional_passed_pawn_mine", "passed_pawn (the passed pawn belongs to the viewer: \"my strength\" and ●), White views with Black to move",
     position("1r6/5k2/2P3p1/8/8/8/5K2/R7 b - - 0 40", "Rc8 Ra6", 0.0, viewer=W))
case("positional_passed_pawn_theirs", "passed_pawn (the opponent's: \"opponent's strength\" and ✕)",
     position("1r6/5k2/2P3p1/8/8/8/5K2/R7 b - - 0 40", "Rc8 Ra6", 0.0))
case("positional_outpost_knight", "outpost_piece knight (key_square mark)",
     position("7r/3b4/5k2/pNp5/P1P5/6K1/4R3/8 w - - 0 32", "Kf4 Kg6", 0.3))
case("positional_outpost_bishop", "outpost_piece bishop, seen by the opponent (Black) owner",
     position("7r/3b4/5k2/pBp5/P1P5/6K1/4R3/8 w - - 0 32", "Kf4 Kg6", 0.3, viewer=B))
case("positional_rook_seventh_back_rank", "rook_seventh no pawns on that rank (\"the king is on the back rank\")",
     position("8/R7/4k2p/1p6/6P1/1P6/5r2/2K5 w - - 0 38", "Rh7 Rf1+", 0.0))
case("positional_rook_seventh_pawns", "rook_seventh pawns on that rank (weak_point mark)",
     position("8/R7/4k2p/1p6/6P1/1P6/5r1P/2K5 w - - 0 38", "Rh7 Rf1+", 0.0))
case("positional_three_items_cap", "With three items only the first two are shown, in order (king shield + passed pawn)",
     position("8/8/4qpk1/3Np3/2P2p2/P5p1/7Q/1K6 w - - 0 27", "Qh4 Kf7", 0.2))
case("positional_after_played_best",
     "Weakness on the board after the played move (basis after_played), played move = best move (best set), Black is the mover",
     lambda: scripted("8/7k/2r3p1/4q3/8/P2R2Q1/1P6/1K6 b - - 0 29", "Kg7",
                      base=[("Kg7 Qf2 Kh7", 0.5), ("Kg8 Qf2 Kh7", 0.45)], after=("Qf2 Kh7 Qe2", 0.5)))


# Judgement, honesty, best set, threats
KN = "4k3/8/8/3p4/4N3/8/7P/4K3 w - - 0 1"
"""The black d5 pawn attacks the white e4 knight (dxe4 if white passes)."""
KP = "8/5k2/8/8/8/2K5/1P6/8 w - - 0 1"
"""King and pawn vs king. For quiet judgement sentences."""

case("best_played_prevents_threat",
     "Played move = best move (best set of two, \"… is also a good move with no difference\"), a threat before the move no longer works after it (threat_prevented), a decent-alternative line",
     lambda: scripted(KN, "Nc3", base=[("Nc3 Kd7 Kd2 Kd6", 2.2), ("Ng3 Kd7 Kd2", 2.1), ("Nd2 Kd7 Ke2", 1.8)],
                      after=("Kd7 Kd2 Kd6", 2.2), null=("dxe4 Ke2 Kd7", -0.8)))
case("best_played_prevents_threat_seen_by_opponent", "The same game seen by the opponent (Black) owner (\"after the opponent's move Nc3\")",
     lambda: scripted(KN, "Nc3", base=[("Nc3 Kd7 Kd2 Kd6", 2.2), ("Ng3 Kd7 Kd2", 2.1), ("Nd2 Kd7 Ke2", 1.8)],
                      after=("Kd7 Kd2 Kd6", 2.2), null=("dxe4 Ke2 Kd7", -0.8), viewer=B))
case("best_played_defuses_threat",
     "Played move = best move, but the reply is still a threatening move; it just does not lose more than 0.5 points (threat_defused)",
     lambda: scripted("4k3/8/8/3p4/4N3/5P2/8/4K3 w - - 0 1", "Kd2", base=[("Kd2 Kd7 Ke3", 0.4)],
                      after=("dxe4 fxe4 Kd7", 0.2), null=("dxe4 fxe4 Kd7", -1.6)))
case("equal_move_defuses_threat",
     "A move as good as the engine's first one (no better move), whose reply is still the threatening move but loses too little: the threat_defused line (the engine's best move says it in its why line instead)",
     lambda: scripted("4k3/8/8/3p4/4N3/5P2/8/4K3 w - - 0 1", "Ke2",
                      base=[("Kd2 Kd7 Ke3", 0.4), ("Ke2 Kd7 Ke3", 0.4)],
                      after=("dxe4 fxe4 Kd7", 0.2), null=("dxe4 fxe4 Kd7", -1.6)))
case("best_played_mate_threat_prevented",
     "A mate threat (null-move threat kind mate, no piece name: \"a move that leads to mate\"), a mate in 1 on the current board (opponent's), played move = best move",
     lambda: scripted("k1r5/pp6/8/8/8/8/6PP/7K w - - 0 1", "h3",
                      base=[("h3 Rc2 Kh2", -4.6), ("g3 Rc2 h4", -4.7)], after=("Rc2 Kh2 Kb8", -4.6),
                      null=("Rc1#", "-M1")))
case("threat_after_fork",
     "After the played move the opponent's best reply is a pawn fork that wins a piece in the line (threat_after with the forked pieces, evidence.threat_after)",
     lambda: scripted("3r2k1/5ppp/8/3p4/8/2N1B3/PP3PPP/6K1 w - - 0 1", "h3",
                      base=[("Bd4 Kf8 Kf1", 1.0)], after=("d4 Bf4 dxc3 bxc3", -1.5)))
case("threat_after_attack",
     "After the played move the opponent's best reply attacks one piece (the trapped a7 bishop) and the line wins it (threat_after naming the attacked piece)",
     lambda: scripted("8/B1k2ppp/1p6/8/8/8/5PPP/6K1 w - - 0 1", "h3",
                      base=[("Bxb6+ Kxb6 Kf1", 0.0)], after=("Kb7 g4 Kxa7", -1.5)))
case("best_played_prevents_fork_threat",
     "A null-move fork threat named by its targets (\"hits your rook on a1 and your king at once\"), stopped by the played best move",
     lambda: scripted("4k3/8/8/8/1n6/8/8/R3K3 w - - 0 1", "Kd2",
                      base=[("Kd2 Kd7 Kc3", 2.0), ("Ra4 Nd5 Kd2", 1.9), ("Kd1 Kd7", 1.5)],
                      after=("Kd7 Kc3 Nd5+", 2.0), null=("Nc2+ Kd2 Nxa1", -3.0)))
case("best_played_prevents_attack_threat",
     "A null-move threat on one piece (\"attacks your knight on d4\"), stopped by the played best move",
     lambda: scripted("4k3/4p3/8/8/3N4/8/8/4K3 w - - 0 1", "Nf3",
                      base=[("Nf3 Kd7 Kd2", 3.0), ("Nb3 Kd7", 2.9), ("Ne2 Kd7", 2.7)],
                      after=("Kd7 Kd2 Ke6", 3.0), null=("e5 Kd2 exd4", 0.0)))
case("best_played_prevents_infiltration_threat",
     "A null-move threat by a rook reaching the second rank and hitting the knight there (kind infiltrate), stopped by the played best move",
     lambda: scripted("r3k3/8/8/8/8/8/2N3PP/6K1 w - - 0 1", "Ne3",
                      base=[("Ne3 Ke7 Kf1", -1.5), ("Nd4 Ke7 Kf1", -1.6)],
                      after=("Ke7 Kf1 Ke6", -1.5), null=("Ra2 h3 Rxc2", -4.5)))
case("losing_threat_still_there",
     "A decided (losing) move that leaves a threat in place: no why line names it, so the threat_allowed line does",
     lambda: scripted("7k/8/4q3/8/8/2K5/R7/8 w - - 0 1", "Kd4",
                      base=[("Ra8+ Kg7 Ra7+", -6.0)], after=("Qxa2 Ke5 Qe2+", -10.0),
                      null=("Qxa2 Kd3 Kg7", -10.0)))
case("losing_reply_wins_material",
     "A decided (losing) move whose best reply wins material: no why line names the reply, so the threat_after line does",
     lambda: scripted("8/8/4k3/8/8/2K5/R6q/8 w - - 0 1", "Kd4",
                      base=[("Ra6+ Kd5 Ra5+", -6.0)], after=("Qxa2 Ke4 Qe2+", -10.0)))
case("quiet_loss_frees_the_stuck_piece",
     "A quiet inaccuracy where the better move frees the stuck knight on h1 (1 square to go to): principle quiet_worst_piece",
     lambda: scripted("8/4k3/4p3/3p4/3P4/4P3/P4P2/4K2N w - - 0 1", "a3",
                      base=[("Ng3 Kd6 Kd2", 0.8), ("Kd2 Kd6 Ng3", 0.5), ("Ke2 Kd6 Ng3", 0.4)],
                      after=("Kd6 Ng3 Ke7", 0.1)))
case("ok_small_drop_single", "Decent move (0.25-point difference, far from a threshold), one best move (\"the engine's best is …\")",
     lambda: scripted(KP, "Kd4", base=[("Kb4 Ke6 Kc5 Kd7", 0.9)], after=("Ke6 Kc5 Kd7", 0.65)))
case("ok_small_drop_many", "Decent move, several better moves (\"several better moves such as …\")",
     lambda: scripted(KP, "Kd4", base=[("Kb4 Ke6 Kc5", 0.9), ("Kb3 Ke6 Ka4", 0.8), ("Kd4 Ke6", 0.65)],
                      after=("Ke6 Kc5 Kd7", 0.65)))
case("best_set_not_first",
     "The second move inside the best set (\"no difference from the best move, no drop\" + the calculation-error sentence), \"the engine's first choice is\"",
     lambda: scripted(KP, "Kd4", base=[("Kb4 Ke6 Kc5", 0.9), ("Kd4 Ke6 Kc5", 0.8)], after=("Ke6 Kc5", 0.75)))
case("near_threshold_inaccuracy",
     "Near a threshold (0.6 points, between decent move and inaccuracy): the honesty line comes first and is also prefixed to the answer",
     lambda: scripted(KP, "Kd3", base=[("Kb4 Ke6 Kc5", 0.9)], after=("Ke6 Kc4 Kd6", 0.3)))
case("inaccuracy_plain", "Inaccuracy (0.75 points, far from a threshold), badge ?!",
     lambda: scripted(KP, "Kd3", base=[("Kb4 Ke6 Kc5", 0.9)], after=("Ke6 Kc4 Kd6", 0.15)))
case("mistake_plain", "Mistake (1.5 points), badge ?, no honesty line",
     lambda: scripted(KP, "Kd3", base=[("Kb4 Ke6 Kc5", 1.2)], after=("Ke6 Kc4 Kd6", -0.3)))
case("blunder_long_refutation",
     "A long refutation line: the depth at which the loss shows (\"shows as a material difference in about 1 move\"), the refutation's first move is a capture (forcing)",
     lambda: scripted("4k3/8/8/3p4/8/8/8/4KB2 w - - 0 1", "Bc4",
                      base=[("Be2 Kd7 Kd2 Kd6", 2.6)], after=("dxc4 Ke2 Kd7 Kd2 Kd6 Kc3 Kc5 Kc2", -0.9)))
case("winning_decided", "Decided position (winning side): honesty line \"a position already far ahead\", not counted as a mistake",
     lambda: scripted("8/8/4k3/8/8/2K5/1Q6/8 w - - 0 1", "Qb3+",
                      base=[("Qb6+ Kd7 Kd4", 9.0)], after=("Kd6 Kd4 Kc6", 8.5)))
case("winning_decided_seen_by_opponent", "The winning side's move seen by the losing owner (\"the opponent is already far ahead\", −5.0 or worse)",
     lambda: scripted("8/8/4k3/8/8/2K5/1Q6/8 w - - 0 1", "Qb3+",
                      base=[("Qb6+ Kd7 Kd4", 9.0)], after=("Kd6 Kd4 Kc6", 8.5), viewer=B))
case("winning_decided_viewer_unknown", "Black's move in a game with an unknown owner (\"scores from White's view\", \"Black\")",
     lambda: scripted("8/8/4K3/8/8/2k5/1q6/8 b - - 0 1", "Qb3+",
                      base=[("Qb6+ Kd7 Kd4", 9.0)], after=("Kd6 Kd4 Kc6", 8.5), viewer_known=False))
case("losing_unjudged", "Decided position (losing side): judgement withheld, the honesty sentence is the conclusion",
     lambda: scripted("8/8/4k3/8/8/2K5/7q/8 w - - 0 1", "Kd4",
                      base=[("Kb4 Qb2+ Ka5", -9.0)], after=("Qd2+ Ke4 Qe2+", -9.0)))
case("losing_unjudged_viewer_unknown", "Judgement withheld + a game with an unknown owner (\"scores from White's view\")",
     lambda: scripted("8/8/4k3/8/8/2K5/7q/8 w - - 0 1", "Kd4",
                      base=[("Kb4 Qb2+ Ka5", -9.0)], after=("Qd2+ Ke4 Qe2+", -9.0), viewer_known=False))


# Book moves (composed positions are counted as book moves via `book`)
SCANDI = {"eco": "B01", "name": "Scandinavian Defense"}
case("book_best", "Theory move = the engine's best move (\"theory, a known opening move\", \"it is also the best move\")",
     lambda: scripted(KP, "Kb4", base=[("Kb4 Ke6 Kc5", 0.9), ("Kd4 Ke6", 0.5)], after=("Ke6 Kc5", 0.9),
                      book=SCANDI))
case("book_not_best", "A theory move while the engine's first choice is another move (even a 0.6-point difference is not counted as an inaccuracy)",
     lambda: scripted(KP, "Kd3", base=[("Kb4 Ke6 Kc5", 0.9), ("Kd3 Ke6", 0.3)], after=("Ke6 Kc4", 0.3),
                      book=SCANDI))
case("book_mistake", "A move in theory that still loses 1.5 points (\"a move in theory (…), but\")",
     lambda: scripted(KP, "Kd3", base=[("Kb4 Ke6 Kc5", 1.2)], after=("Ke6 Kc4 Kd6", -0.3), book=SCANDI))
case("book_near_threshold", "Near a threshold for a theory move (1.1 points, between decent move and mistake)",
     lambda: scripted(KP, "Kd3", base=[("Kb4 Ke6 Kc5", 1.2)], after=("Ke6 Kc4 Kd6", 0.1), book=SCANDI))
case("book_without_name", "Book information without a name (ECO only)",
     lambda: scripted(KP, "Kb4", base=[("Kb4 Ke6 Kc5", 0.9)], after=("Ke6 Kc5", 0.9),
                      book={"eco": "B01", "name": None}))


# Features, plans, principles, coach input
case("castled_king_and_stuck_knight",
     "Castled (move stack), enemy pieces aiming at the king's surroundings, a knight with no squares (\"my … is blocking the way\")",
     lambda: scripted("4k3/8/8/7q/8/1P5P/2P3P1/N3K2R w K - 0 1", "Kh2", pre="O-O Kd7",
                      base=[("Kh2 Ke7 Rf4 Qg5", -1.0), ("Rf4 Qg5 Rg4", -1.1)], after=("Ke7 Rf4 Qg5", -1.0)))
case("coach_clock_and_counterfactual",
     "Coach input: clock (time left, time used, time control), opening name, counterfactual move (\"instead Nc5?\"). The card sentences are the same as hanging_ignored_threat",
     lambda: scripted(KN, "h3", base=[("Nc3 Kd7 Kd2 Kd6", 2.2)], after=("dxe4 Ke2 Kd7", -0.8),
                      null=("dxe4 Ke2 Kd7", -0.8), cf=("Nc5", [("Kd8 Nb3 Kc7", 2.0)]), ply=31,
                      clock={"my_remaining_s": 95, "spent_on_move_s": 12, "time_class": "blitz"},
                      time_class="blitz", opening={"eco": "B01", "name": "Scandinavian Defense"}))
case("quiet_line_positional_note",
     "A bad move where material does not change (quiet 8-ply line, no missed tactic either): \"within 4 moves … does not show. The engine rates … worse\"",
     lambda: scripted(KP, "Kd3", base=[("Kb4 Ke6 Kc5 Kd7 Kb6 Kc8 Ka7 Kc7", 0.9)],
                      after=("Ke6 Kc4 Kd6 Kb5 Kc7 Ka6 Kb8 b4", 0.15)))
case("even_trade_deeper_note",
     "A blunder whose line has only even trades (\"an even trade, so material stays the same\") (\"the reason is in a deeper line\")",
     lambda: scripted("3rk3/8/8/8/8/8/1P6/3RK3 w - - 0 1", "b4",
                      base=[("Rxd8+ Kxd8 Kd2 Kc7 Kc3 Kb6 Kb4 Ka6", 0.5)],
                      after=("Rxd1+ Kxd1 Kd7 Kd2 Kc6 Kc3 Kb5 Kb3", -2.2)))
case("missed_fork_among_many", "Missed tactic + a best set of two (\"there were several good moves such as …; one of them, …\")",
     lambda: scripted("3q4/8/8/3k4/8/8/8/1R2K3 w - - 0 1", "Ke2",
                      base=[("Rd1+ Ke4 Rxd8", 4.5), ("Rb5+ Kc4 Rb8", 4.4)], after=("Kc4 Kf2 Kd4", -4.0)))
case("recapture_allows_mate", "Missed tactic recapture_allows_mate (recapturing allows a back-rank mate)",
     missed("3r3k/6pp/8/3b4/8/8/8/K2RR3 w - - 0 1", "Rxd5 Rb8 Rd7", "Kb1", "Bb3 Kc1 Bd5", best=3.0, after=-1.0))

case("refuted_recapture_allows_mate", "Refutation recapture_allows_mate (\"recapturing is mate, so it is effectively free\")",
     refuted("3r3k/6pp/8/3b4/8/8/8/K2RR3 w - - 0 1", "a7", "Rxd5 Rb8 Rd7", "Bc6 Kb2 Kg8", before=-0.5,
             after=-3.5))
case("bishop_pair_lost", "The bishop pair in the comparison table (the best line keeps it, the played line loses it)",
     lambda: scripted("4k3/8/8/3p4/8/8/8/2B1KB2 w - - 0 1", "Bc4",
                      base=[("Be2 Kd7 Kd2 Kd6", 5.6)], after=("dxc4 Ke2 Kd7", 2.1)))


# Old and partial sheets (edit a built sheet)
def _judgement(sheet: dict) -> dict:
    return sheet["engine"]["judgement"]


def _set(**fields) -> Callable[[dict], None]:
    """Edits the judgement fields; `label_text=LABEL_NAME` writes the locale's judgement name for "mistake"."""
    def change(sheet: dict) -> None:
        values = dict(fields)
        if values.get("label_text") is LABEL_NAME:
            from chess_tutor.locales import core_text
            values["label_text"] = core_text().label(values["label"])
        _judgement(sheet).update(values)
    return change


LABEL_NAME = object()
"""`_set(label_text=LABEL_NAME)`: the judgement name of an old sheet, taken from the core text."""


def _drop_keys(*keys: str) -> Callable[[dict], None]:
    def change(sheet: dict) -> None:
        for key in keys:
            _judgement(sheet).pop(key, None)
    return change


case("old_sheet_best_set_recomputed",
     "Old sheet: no judgement.in_best_set or best_set → recomputed from the MultiPV scores (same wording as best_set_not_first)",
     variant("best_set_not_first", _drop_keys("in_best_set", "best_set")))
case("old_sheet_played_best_but_bad",
     "Old sheet: played move = the engine's best move but the judgement is a mistake (set flag false) → \"the same move as the engine's best, but in this calculation\"",
     variant("best_played_prevents_threat",
             _set(label="mistake", label_text=LABEL_NAME, badge="?", drop=1.2, in_best_set=False)))
case("old_sheet_negative_drop",
     "Old sheet: decent move with a negative drop and set flag false → \"no worse than the engine's best line\"",
     variant("ok_small_drop_single", _set(drop=-0.3, in_best_set=False, near_threshold=False)))
case("old_sheet_unjudged_without_decided", "Old sheet: judgement withheld without decided → read as the losing side",
     variant("losing_unjudged", _drop_keys("decided")))
case("old_sheet_losing_without_score", "Judgement withheld without a before-move score (an honesty sentence without numbers)",
     variant("losing_unjudged", _drop_keys("score_before", "mate_before")))
case("old_sheet_winning_without_score", "A winning position without a before-move score",
     variant("winning_decided", _drop_keys("score_before", "mate_before")))
case("old_sheet_winning_opponent_without_score", "The opponent is the winning side and there is no before-move score",
     variant("winning_decided_seen_by_opponent", _drop_keys("score_before", "mate_before")))
case("old_sheet_near_same_label", "Near a threshold, but both ends of the label band are the same (\"close to the judgement threshold\")",
     variant("mistake_plain", _set(near_threshold=True, label_band=["mistake", "mistake"])))


def _no_fen(sheet: dict) -> None:
    sheet["context"].pop("fen", None)


case("old_sheet_without_fen", "Old sheet without a FEN: the threat's piece cannot be named, so it is told by kind name and \"the square it aims at\"",
     variant("best_played_prevents_threat", _no_fen))
case("old_sheet_mate_threat_without_fen", "A mate threat in an old sheet without a FEN",
     variant("best_played_mate_threat_prevented", _no_fen))


def _no_judgement(sheet: dict) -> None:
    sheet["engine"]["judgement"] = None


def _no_engine(sheet: dict) -> None:
    for key in ("engine", "threats", "tactics", "positional", "features", "depth_width", "engine_plan"):
        sheet.pop(key, None)


case("partial_without_judgement", "A sheet without a judgement (\"no judgement yet\", \"not judged yet\")",
     variant("mistake_plain", _no_judgement))
case("partial_without_engine", "A sheet without an engine section (\"the engine has not looked yet\")",
     variant("mistake_plain", _no_engine))


def _motif(which: str, **fields) -> Callable[[dict], None]:
    return lambda sheet: sheet["tactics"][which].update(fields)


case("motif_double_check", "A double check of motif discovered_check (reason_key double_check)",
     variant("missed_discovered_check", _motif("missed", reason_key="double_check")))
case("motif_discovered_without_piece", "A discovered check or attack where the piece on the opened line is unknown",
     variant("refuted_discovered_check", _motif("refutation", piece=None)))
case("motif_discovered_attack_without_piece", "A discovered attack where the piece on the opened line is unknown",
     variant("refuted_discovered_attack", _motif("refutation", piece=None)))
case("motif_fork_single_target", "A fork with only one target (told only by the motif name)",
     variant("refuted_fork", _motif("refutation", target_squares=["a8"], target_pieces=["r"])))
case("motif_unknown_name", "An unknown motif name (old sheet) → no tactic talk",
     variant("refuted_fork", _motif("refutation", motif="smothered_mate")))



def _without(*path: str) -> Callable[[dict], None]:
    def change(sheet: dict) -> None:
        node = sheet
        for key in path[:-1]:
            node = node[key]
        node.pop(path[-1], None)
    return change


def _threats(**fields) -> Callable[[dict], None]:
    return lambda sheet: sheet["threats"].update(fields)


def _no_delta_data(sheet: dict) -> None:
    for row in sheet["features"]["delta"]:
        row.pop("best_data", None)
        row.pop("played_data", None)


def _no_best_pv(sheet: dict) -> None:
    sheet["engine"]["multipv"][0]["pv_san"] = []
    sheet["engine"]["multipv"][0]["pv_uci"] = []
    if sheet["engine"].get("recommended"):  # the recommended move is that line, so clear it too
        sheet["engine"]["recommended"]["pv_san"] = []
        sheet["engine"]["recommended"]["pv_uci"] = []


case("old_sheet_hanging_without_sub", "Sheet whose hanging-piece refutation has no sub-kind (\"takes …\")",
     variant("hanging_moved_into_attack", _motif("refutation", sub=None)))
case("old_sheet_without_tactics", "Sheet without a tactics block: told as a threat sentence and \"an idea that was there before the move\"",
     variant("hanging_ignored_threat", _without("tactics")))
case("old_sheet_mate_without_tactics", "A move that loses to mate in a sheet without a tactics block (\"playing … leads to mate\")",
     variant("refuted_back_rank_mate", _without("tactics")))
case("motif_with_old_threat", "A confirmed motif + a threat that existed before the move (the sub-kind is not ignored_threat)",
     variant("refuted_fork", _threats(still_there_after_played=True)))
case("old_sheet_delta_without_data", "An old delta line (no structured values) seen by the opponent owner → the comparison line is not said",
     variant("hanging_moved_into_attack_seen_by_opponent", _no_delta_data))
case("old_sheet_best_without_pv", "A sheet without the best move's line (no \"following line\")",
     variant("mistake_plain", _no_best_pv))


# Renderer branches no natural case reaches
def _long_book_name(sheet: dict) -> None:
    sheet["engine"]["judgement"]["book"]["name"] = "Synthetic Opening: " + "Very Long Variation, " * 15 + "End"


case("old_sheet_attack_threat_without_fen",
     "An attack threat in an old sheet without a FEN: told by its kind name (KIND_KO other) and its target squares",
     variant("best_played_prevents_attack_threat", _no_fen))
case("old_sheet_infiltration_threat_without_fen",
     "An infiltration threat in an old sheet without a FEN: told by its kind name (KIND_KO infiltrate)",
     variant("best_played_prevents_infiltration_threat", _no_fen))
case("old_sheet_fork_threat_without_fen",
     "A fork threat in an old sheet without a FEN: the threat line uses the threat kind name (KIND_KO fork) instead of a piece name",
     variant("best_played_prevents_fork_threat", _no_fen))
case("missed_partial_gain",
     "A missed tactic whose final material gain (1 point) is far below the captured piece (a knight) and under 2 points → no material phrase (gain \"\")",
     variant("missed_hanging", _motif("missed", gain=1)))
case("answer_truncated",
     "No evidence combination fits 200–350 characters and the head alone exceeds 350 → cut at 350 and append \"…\". Real opening names are never this long, so an invented long name is used (defensive path)",
     variant("book_not_best", _long_book_name))
def _longer_book_name(sheet: dict) -> None:
    sheet["engine"]["judgement"]["book"]["name"] = "Synthetic Opening: " + "Very Long Variation, " * 36 + "End"


case("answer_truncated_long",
     "The English template answer (420–740 characters) also exceeds the cap with the head alone → cut at the cap and append \"…\" (the English defensive path)",
     variant("book_not_best", _longer_book_name))
case("positional_king_queen_named",
     "An enemy queen on king_shelter's pawnless file (the first reason is the queen) → \"the opponent's queen is on the board\" is not repeated. positional_king_queen_file did not reach this branch because its first reason is the rook",
     position("7k/8/8/q7/8/8/2P5/1K1Q4 w - - 0 31", "Kc1 Qa1+", -0.5))


# Sheet whose hanging piece has no English name (`piece_en`)
def _no_piece_en(sheet: dict) -> None:
    for item in sheet["tactics"]["hanging"]:
        item.pop("piece_en", None)
    for item in sheet["features"]["now"].get("hanging") or []:
        item.pop("piece_en", None)


case("old_sheet_hanging_without_piece_en",
     "A sheet whose hanging piece has no English name (piece_en): only the Korean name and a notation like \"Ne4\" (my knight on e4)",
     variant("hanging_ignored_threat", _no_piece_en))


# Recommended move: stale lines in a node-budget MultiPV (shallow values above the top line)
case("played_above_first_line",
     "The played move's line (MultiPV 2) scores above line 1 = a stale line, not evidence — the recommended move is line 1 (Kb4), the judgement uses the after-move search",
     lambda: scripted(KP, "Kd4", base=[("Kb4 Ke6 Kc5", 0.9), ("Kd4 Ke6 Kc5 Kd7", 1.2)], after=("Ke6 Kc5 Kd7", 1.15)))
case("played_above_first_line_mistake",
     "The played move's line scores above line 1 but is stale, and the after-move search drops 1.0 points: a borderline mistake as judged, best is line 1, the stale move is not called a \"good move\"",
     lambda: scripted(KP, "Kd4", base=[("Kb4 Ke6 Kc5", 0.9), ("Kd4 Ke6 Kc5 Kd7", 1.2)], after=("Ke6 Kc4 Kd6", -0.1)))
case("played_equal_first_line",
     "The played move (line 2) is within 0.05 of line 1 (equal value): no recommended move — \"no difference from the best move\", line 1 is an alternative",
     lambda: scripted(KP, "Kd4", base=[("Kb4 Ke6 Kc5", 0.9), ("Kd4 Ke6 Kc5", 0.87)], after=("Ke6 Kc5", 0.85)))
case("second_line_above_first",
     "MultiPV 2 clearly scores above line 1 = a stale line: it is not promoted above line 1 (best is line 1), the played move is outside MultiPV",
     lambda: scripted(KP, "Kd3", base=[("Kb4 Ke6 Kc5", 0.9), ("Kb3 Ke6 Ka4", 1.4)], after=("Ke6 Kc4 Kd6", 0.3)))


def _without_recommendation(sheet: dict) -> None:
    for key in ("recommended", "no_recommendation", "alternatives"):
        sheet["engine"].pop(key, None)
    for line in sheet["engine"]["multipv"]:
        line.pop("stale", None)


case("old_sheet_without_recommendation",
     "Sheet without the recommended-move fields or stale-line flags: the card recomputes with the same function (`recommend`) and says the same as played_above_first_line",
     variant("played_above_first_line", _without_recommendation))



def ko_pack() -> Any:
    """The Korean locale pack, always fetched by name `ko` (the snapshots are Korean output)."""
    return pack_for("ko")


def pack_for(locale: str) -> Any:
    from chess_tutor.locales import get_pack
    return get_pack(locale)


@contextlib.contextmanager
def built_under(locale: str):
    """Builds sheets under `CHESS_TUTOR_LOCALE=locale`; the core fills human-text fields in that locale."""
    from chess_tutor.locales import ENV_VAR
    old = os.environ.get(ENV_VAR)
    os.environ[ENV_VAR] = locale
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(ENV_VAR, None)
        else:
            os.environ[ENV_VAR] = old


def renderer_module(pack: Any = None) -> types.ModuleType:
    """The module holding the pack's card renderer (currently `locales/ko/render.py`)."""
    pack = pack or ko_pack()
    return sys.modules[pack.render_fact_lines.__module__]


def outputs(sheet: dict, pack: Any = None) -> dict:
    """All Korean output of one fact sheet (panel lines, template answer, `template` event, coach FACTS).

    Each call copies the sheet, which also guards that the renderer does not modify it.
    """
    from chess_tutor.llm.coach_prompt import trim_facts
    pack = pack or ko_pack()
    return {
        "fact_lines": pack.render_fact_lines(copy.deepcopy(sheet)),
        "answer": pack.render_answer(copy.deepcopy(sheet)),
        "template": pack.render_template_event(copy.deepcopy(sheet), QUESTION),
        "coach_facts": trim_facts(copy.deepcopy(sheet), getattr(pack, "TAG", None)),
    }


def dump(obj: Any) -> str:
    """One-line JSON for comparison. Key order is kept as is (a line's key order is part of the output)."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


LAYOUT: dict = {"sheet": {"*": None}, "out": {"fact_lines": "rows", "coach_facts": {"*": None}, "*": None}, "*": None}
"""File layout: one line per fact panel line and per section, so a changed sentence is a one-line diff."""


def _layout(value: Any, spec: Any, pad: str) -> str:
    if isinstance(spec, dict) and isinstance(value, dict) and value:
        inner = pad + " "
        rows = [f"{inner}{dump(k)}: {_layout(v, spec.get(k, spec.get('*')), inner)}" for k, v in value.items()]
        return "{\n" + ",\n".join(rows) + "\n" + pad + "}"
    if spec == "rows" and isinstance(value, list) and value:
        inner = pad + " "
        return "[\n" + ",\n".join(inner + dump(v) for v in value) + "\n" + pad + "]"
    return dump(value)


def dump_fixture(fixture: dict) -> str:
    return _layout(fixture, LAYOUT, "") + "\n"


UNREAD = (("features", "after_best_line"), ("features", "after_played_line"), ("features", "delta_info"))
"""Sheet fields read by neither the renderer nor coach FACTS; dropped when freezing to keep files small."""


def _strip_unread(sheet: dict) -> dict:
    out = copy.deepcopy(sheet)
    for section, key in UNREAD:
        if isinstance(out.get(section), dict):
            out[section].pop(key, None)
    return out


def fixture_path(name: str, locale: str = "ko") -> Path:
    return GOLDEN_DIRS[locale] / f"{name}.json"


def load_fixture(name: str, locale: str = "ko") -> dict:
    return json.loads(fixture_path(name, locale).read_text(encoding="utf-8"))


BLOCK_TEXT_KEYS = {"motif": ("name",), "positional": ("tag",)}
"""The board-block fields a pack writes (`locales.pack_common.line_dict`); everything else in a block is neutral."""


def neutral_line(line: dict) -> tuple:
    """A fact line without the pack's words: key order, kind, squares, moves and the board blocks minus their text."""
    blocks = {k: {kk: vv for kk, vv in v.items() if kk not in BLOCK_TEXT_KEYS.get(k, ())}
              for k, v in line.items() if isinstance(v, dict)}
    return list(line), line["kind"], line["squares"], line["moves"], blocks


def fixture_names(locale: str = "ko") -> list[str]:
    return sorted(p.stem for p in GOLDEN_DIRS[locale].glob("*.json"))


def all_plans(sheet: dict) -> list:
    """Every plan from one sheet: fact panel lines, the template answer, and sentences reachable only through public
    functions (honesty, conclusion, the coach's quiet-line note, weakness and motif sentences)."""
    from chess_tutor.card import select as S

    plans: list = [S.fact_line_plans(sheet), S.answer_plan(sheet), S.honesty_plan(sheet), S.conclusion_plan(sheet),
                   S.positional_note_plan(sheet),
                   S.motif_sentence_plan(sheet, "refutation"), S.motif_sentence_plan(sheet, "missed")]
    for item in ((sheet.get("positional") or {}).get("items") or []):
        plans.append(S.positional_sentence_plan(item))
    return plans


def build_sheet(item: Case, locale: str = "ko") -> dict:
    with built_under(locale):
        return json.loads(json.dumps(item.build(), ensure_ascii=False))


def build_fixture(item: Case, sheet: dict | None = None, locale: str = "ko") -> dict:
    """Snapshot of one case; given a frozen `sheet`, it is kept and only the output is rebuilt.

    The sheet is round-tripped through JSON once (the shape the screen receives); a new sheet is built under `locale`.
    """
    pack = pack_for(locale)
    if sheet is None:
        full = build_sheet(item, locale)
        sheet = _strip_unread(full)
        assert dump(outputs(full, pack)) == dump(outputs(sheet, pack)), f"{item.name}: 뺀 칸을 렌더러가 읽는다({UNREAD})"
    return {"case": item.name, "source": item.source, "covers": item.covers, "sheet": sheet,
            "out": outputs(sheet, pack)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="카드 골든 스냅숏 다시 만들기(일부러 바꿀 때만)")
    parser.add_argument("--write", action="store_true", help="스냅숏 파일을 쓴다(안 주면 바뀌는 것만 보여 준다)")
    parser.add_argument("--keep-sheets", action="store_true", help="얼린 사실 시트는 두고 출력만 다시 만든다")
    parser.add_argument("--coverage", action="store_true", help="말뭉치가 한 번도 안 지난 렌더러 줄을 보여 준다")
    parser.add_argument("--only", nargs="*", default=None, help="이 이름의 사례만")
    parser.add_argument("--locale", choices=(*LOCALES, "all"), default="ko",
                        help="스냅숏 로캘(기본 ko). en은 시트를 영어로 다시 만들고, all은 둘 다 만든다")
    args = parser.parse_args(argv)
    if args.coverage:
        return coverage_report()

    names = {c.name for c in CASES}
    assert len(names) == len(CASES), "사례 이름이 겹친다"
    for locale in (LOCALES if args.locale == "all" else (args.locale,)):
        _write_locale(locale, args, names)
    return 0


def _write_locale(locale: str, args: Any, names: set[str]) -> None:
    GOLDEN_DIRS[locale].mkdir(parents=True, exist_ok=True)
    changed = []
    for item in CASES:
        if args.only and item.name not in args.only:
            continue
        path = fixture_path(item.name, locale)
        old = path.read_text(encoding="utf-8") if path.exists() else None
        frozen = load_fixture(item.name, locale)["sheet"] if args.keep_sheets and old is not None else None
        new = dump_fixture(build_fixture(item, frozen, locale))
        if new != old:
            changed.append(item.name)
            if args.write:
                path.write_text(new, encoding="utf-8", newline="\n")
    stale = [n for n in fixture_names(locale) if n not in names]
    for name in stale:
        if args.write and not args.only:
            fixture_path(name, locale).unlink()
    print(f"[{locale}] cases {len(CASES)}, changed {len(changed)}, stale {len(stale)}"
          + ("" if args.write else " (dry run: --write to save)"))
    for name in changed:
        print("  changed:", name)
    for name in stale:
        print("  stale:", name)


def coverage_report() -> int:
    """Lines of the card modules (selection layer `card/select.py` and the pack's renderer) that the corpus (frozen
    sheets) never runs. Uses only standard-library tracing."""
    from chess_tutor.card import select
    pack = ko_pack()
    modules = [select, renderer_module(pack)]
    targets = {m.__file__: set() for m in modules}

    def tracer(frame, event, _arg):
        hit = targets.get(frame.f_code.co_filename)
        if hit is not None:
            hit.add(frame.f_lineno)
            return tracer
        return None

    sheets = [load_fixture(n)["sheet"] for n in fixture_names()]
    sys.settrace(tracer)
    try:
        for sheet in sheets:
            outputs(sheet, pack)
    finally:
        sys.settrace(None)
    for module in modules:
        path = Path(module.__file__).resolve()
        lines = path.read_text(encoding="utf-8").splitlines()
        code = compile("\n".join(lines) + "\n", str(path), "exec")
        executable: set[int] = set()

        def walk(obj) -> None:
            executable.update(line for _s, _e, line in obj.co_lines() if line)
            for const in obj.co_consts:
                if isinstance(const, types.CodeType):
                    walk(const)

        walk(code)
        # The module top level (definitions, constants) already ran at import — look only at function bodies.
        top = {line for _s, _e, line in code.co_lines() if line}
        missing = sorted(executable - targets[module.__file__] - top)
        body = len(executable - top)
        print(f"{path.name}: {body - len(missing)}/{body} function-body lines hit by {len(sheets)} sheets")
        for number in missing:
            print(f"  {number:5d}  {lines[number - 1].strip()[:110]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

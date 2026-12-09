"""Snapshot corpus of the Korean texts the analysis core emits (judgements, honesty, features, names).
Frozen per input table by `tests/test_core_strings_golden.py`; the texts must not change by a single byte. No engine, DB or LLM.
`python -m tests.core_strings` shows changes; `--write` rewrites only for intended changes.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable

import chess

from chess_tutor.analysis import chessutil as U
from chess_tutor.analysis import features as F
from chess_tutor.analysis import severity as S
from chess_tutor.locales.ko import core as KO

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "core_strings.json"

SCANDI = {"eco": "B01", "name": "Scandinavian Defense"}


def _judge(score_before: float, score_after: float, **kw: Any) -> dict:
    return S.judge(score_before, score_after, **kw).to_dict()


# Judgements: the five labels and every honesty branch
JUDGEMENTS: dict[str, Callable[[], Any]] = {
    "ok_small_drop": lambda: _judge(0.5, 0.3),
    "ok_negative_drop": lambda: _judge(0.3, 0.6),
    "near_ok_inaccuracy": lambda: _judge(1.0, 0.4),
    "near_inaccuracy_mistake": lambda: _judge(1.0, 0.1),
    "near_mistake_blunder": lambda: _judge(2.0, 0.1),
    "inaccuracy": lambda: _judge(1.0, 0.25),
    "mistake": lambda: _judge(1.5, 0.0),
    "blunder": lambda: _judge(3.0, 0.0),
    "losing_unjudged": lambda: _judge(-6.0, -7.0),
    "losing_mate": lambda: _judge(-10.0, -10.0, mate_before=-3, mate_after=-2),
    "winning": lambda: _judge(7.4, 6.0),
    "winning_mate": lambda: _judge(10.0, 10.0, mate_before=3, mate_after=2),
    "winning_blown": lambda: _judge(6.0, 1.0),
    "best_set_rank1": lambda: _judge(0.5, -0.2, played_rank=1),
    "best_set_small": lambda: _judge(0.5, 0.42),
    "best_set_named": lambda: _judge(0.8, 0.45, played_san="Nf3", best_set=["e4", "Nf3"]),
    "best_set_book": lambda: _judge(0.5, 0.42, book=SCANDI),
    "best_set_book_no_name": lambda: _judge(0.5, 0.42, book={"eco": None, "name": None}),
    "book_ok": lambda: _judge(0.9, 0.3, book=SCANDI),
    "book_ok_near": lambda: _judge(1.0, 0.1, book=SCANDI),
    "book_mistake": lambda: _judge(1.5, 0.0, book=SCANDI),
    "book_blunder_near": lambda: _judge(2.1, 0.0, book=SCANDI),
    "book_eco_only": lambda: _judge(0.9, 0.3, book={"eco": "C20", "name": None}),
    "book_name_only": lambda: _judge(0.9, 0.3, book={"eco": None, "name": "King's Pawn Game"}),
    "book_winning": lambda: _judge(7.0, 6.5, book=SCANDI),
    # Last move that ended the game by a claimed draw (drawing a win, saving a loss, level game, fifty-move rule).
    "claimed_draw_gave_up": lambda: _judge(5.2, 0.0, played_rank=1, played_san="Rd1", ok_moves=["Rd1", "Qd5"],
                                           draw_rule="repetition"),
    "claimed_draw_saved": lambda: _judge(-5.2, 0.0, mate_before=None, draw_rule="repetition"),
    "claimed_draw_level": lambda: _judge(0.2, 0.0, draw_rule="repetition"),
    "claimed_draw_fifty_mate": lambda: _judge(10.0, 0.0, mate_before=4, draw_rule="fifty"),
    "claimed_draw_near": lambda: _judge(0.9, 0.0, draw_rule="fifty"),
}

TEXTS: dict[str, Callable[[], Any]] = {
    "LABEL_KO": lambda: dict(KO.LABEL_KO),
    "NO_DROP_KO": lambda: KO.NO_DROP_KO,
    "BOOK_LABEL_KO": lambda: KO.BOOK_LABEL_KO,
    "BEST_SET_HONESTY_KO": lambda: KO.BEST_SET_HONESTY_KO,
    "label_ko_unknown": lambda: S.Judgement(drop=0.0, label="weird", near_threshold=False,
                                            label_band=["weird", "weird"]).label_text,
    "format_drop_ko": lambda: [KO.format_drop_ko(d) for d in (None, -0.3, 0, 0.04, 0.05, 0.6, 1.26, 9.99)],
    "decided_honesty_ko": lambda: [KO.decided_honesty_ko(kind, score, mate)
                                   for kind in ("winning", "losing")
                                   for score, mate in ((None, None), (6.3, None), (-6.3, None), (10.0, 3),
                                                       (-10.0, -2), (10.0, 0), (-10.0, 0))],
    "honesty_text": lambda: [KO.honesty(S.honesty_reason(drop, S.near_threshold(drop), before, None, mate_before=mate))
                           for drop, before, mate in ((0.1, 0.3, None), (-0.4, 0.2, None), (0.6, 1.0, None),
                                                      (0.75, 1.0, None), (1.5, 1.5, None), (2.6, 3.0, None),
                                                      (1.0, 6.5, None), (2.0, -5.5, None), (0.0, -10.0, -1))],
    "book_name_ko": lambda: [KO.book_name_ko(b) for b in (None, {}, SCANDI, {"eco": "C20"}, {"name": "X"},
                                                         {"eco": "", "name": ""})],
    "book_honesty_ko": lambda: [KO.honesty(S.book_honesty_reason(book, drop, S.label_for(drop, book=True),
                                                                 S.near_threshold(drop, book=True)))
                                for book in (SCANDI, None)
                                for drop in (0.3, 0.9, 1.5, 2.1, 3.0)],
}


# Features: hand-built positions (three castling states, no king, blocked piece, hanging piece)
def _board(fen: str, moves: str = "") -> chess.Board:
    board = chess.Board(fen)
    for san in moves.split():
        board.push_san(san)
    return board


HOME = "4k3/8/8/8/8/8/8/1N2KB2 w - - 0 1"
"""Both kings and two white minors on their home squares; the start position overlaps every game, so it is not used."""

BOARDS = {
    "home": lambda: _board(HOME),
    "castled_white": lambda: _board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1", "O-O O-O-O"),
    "king_walked": lambda: _board("4k3/8/8/8/8/8/3P4/4K3 w - - 0 1", "Kf2 Kd7 Kg3"),
    "stuck_knight": lambda: _board("4k3/8/8/7q/8/1P5P/2P3P1/N3K2R w K - 0 1", "O-O Kd7"),
    "hanging_pieces": lambda: _board("4k3/8/2n5/3p4/4N3/8/1q6/R3K3 w - - 0 1"),
    "material_down": lambda: _board("4k3/8/8/3q4/8/8/8/4K2R b - - 0 1"),
    "no_black_king": lambda: chess.Board("8/8/8/8/8/8/8/4K3 w - - 0 1"),
}

FEATURES: dict[str, Callable[[], Any]] = {
    "PIECE_KO": lambda: {chess.piece_name(k): v for k, v in KO.PIECE_NAME_KO.items()},
    "CASTLED_KO": lambda: {str(k): v for k, v in KO.CASTLED_KO.items()},
    "DELTA_LABELS": lambda: dict(KO.DELTA_LABELS),
    "material_text_ko": lambda: [KO.material_text_ko(d) for d in (0, 1, 3, -2, -9)],
    "worst_reason_ko": lambda: [KO.worst_reason_ko(0, 8, ["b3", "c2"]), KO.worst_reason_ko(5, 13, []),
                                KO.worst_reason_ko(2, 14, ["a1"], owner="내")],
    "delta_text": lambda: [KO.delta_text(feature, data, mover_is_viewer=viewer)
                           for viewer in (True, False)
                           for feature, data in (
                               ("material", {"diff": 0}), ("material", {"diff": 3}), ("material", {"diff": -2}),
                               ("bishop_pair", {"has": True}), ("bishop_pair", {"has": False}),
                               ("passed_pawns", {"count": 0}), ("passed_pawns", {"count": 2}),
                               ("king_safety", {"attackers": 2, "castled": True}),
                               ("king_safety", {"attackers": 0, "castled": False}),
                               ("king_safety", {"attackers": 1, "castled": None}),
                               ("king_safety", {"attackers": 1, "castled": "x"}),
                               ("development", {"score": 3}),
                               ("unknown", {}))],
}
for _name, _make in BOARDS.items():
    for _color in (chess.WHITE, chess.BLACK):
        FEATURES[f"features_now/{_name}/{U.color_name(_color)}"] = (
            lambda make=_make, color=_color: F.features_now(make(), color))
FEATURES["delta/castled_vs_walked"] = lambda: F.delta(F.features_now(BOARDS["castled_white"](), chess.WHITE),
                                                      F.features_now(BOARDS["king_walked"](), chess.WHITE))
FEATURES["delta/stuck_vs_hanging"] = lambda: F.delta(F.features_now(BOARDS["stuck_knight"](), chess.WHITE),
                                                     F.features_now(BOARDS["hanging_pieces"](), chess.WHITE), limit=8)
# Every row: material, bishop pair, passed pawns, two more pieces aimed at the king, two more minors developed.
FEATURES["delta/every_row"] = lambda: F.delta(
    F.features_now(chess.Board("6k1/1p6/8/8/8/8/PPP5/RNB1KB2 w - - 0 1"), chess.WHITE),
    F.features_now(chess.Board("4r1k1/8/8/8/7b/2NB4/PPP5/R3K3 w - - 0 1"), chess.WHITE), limit=8)
FEATURES["delta/home_vs_down"] = lambda: F.delta(F.features_now(BOARDS["home"](), chess.BLACK),
                                                  F.features_now(BOARDS["material_down"](), chess.BLACK), limit=8)

SECTIONS = {"judgements": JUDGEMENTS, "texts": TEXTS, "features": FEATURES}


def build() -> dict:
    return {section: {name: make() for name, make in table.items()} for section, table in SECTIONS.items()}


def dump(data: dict) -> str:
    """One line per section and per case, so a changed text is a one-line diff."""
    out = ["{"]
    sections = list(data.items())
    for i, (section, cases) in enumerate(sections):
        out.append(f" {json.dumps(section)}: {{")
        rows = list(cases.items())
        for j, (name, value) in enumerate(rows):
            comma = "," if j < len(rows) - 1 else ""
            out.append(f"  {json.dumps(name, ensure_ascii=False)}: "
                       f"{json.dumps(value, ensure_ascii=False, separators=(',', ':'))}{comma}")
        out.append(" }" + ("," if i < len(sections) - 1 else ""))
    out.append("}")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="코어 문구 스냅숏 다시 만들기(일부러 바꿀 때만)")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    new = dump(build())
    old = FIXTURE.read_text(encoding="utf-8") if FIXTURE.exists() else None
    if args.write and new != old:
        FIXTURE.write_text(new, encoding="utf-8", newline="\n")
    print(f"cases {sum(len(t) for t in SECTIONS.values())}, changed {new != old}"
          + ("" if args.write else " (dry run: --write to save)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

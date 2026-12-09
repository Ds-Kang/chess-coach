"""Hand-made fact-sheet inputs shared by the `test_facts_*` modules; `Analysis` objects replace the engine."""
from __future__ import annotations

import chess

from chess_tutor.analysis.cache import Analysis, pos_key
from chess_tutor.card import select as S
from chess_tutor.locales.ko import render as R


def texts(sheet: dict) -> list[str]:
    return [line["text"] for line in R.render_fact_lines(sheet)]


# One part of the Korean card, rendered the way `render_fact_lines` / `render_answer` render it.

def why_line(sheet: dict) -> dict | None:
    """The summary card's one-line "why"; None when there is none."""
    plan = S.why_plan(sheet)
    return R.render_line(plan) if plan else None


def motif_lines(sheet: dict) -> list[dict]:
    return [R.render_line(plan) for plan in S.motif_line_plans(sheet)]


def positional_lines(sheet: dict) -> list[dict]:
    return [R.render_line(plan) for plan in S.positional_line_plans(sheet)]


def honesty_text(sheet: dict) -> str:
    """The honesty sentence on screen; `""` without a judgement."""
    return R.say(S.honesty_plan(sheet))


def evidence(sheet: dict) -> list[str]:
    """The template answer's evidence candidates."""
    return [R.say(plan) for plan in S.evidence_plans(sheet)]


def principle(sheet: dict) -> str:
    """The template answer's principle; `""` unless it attaches to an engine-confirmed fact."""
    return R.say(S.principle_plan(sheet))


def ucis(fen: str, sans: str) -> list[str]:
    board = chess.Board(fen)
    out = []
    for san in sans.split():
        move = board.parse_san(san)
        out.append(move.uci())
        board.push(move)
    return out


def mirror_uci(uci: str) -> str:
    move = chess.Move.from_uci(uci)
    return chess.Move(chess.square_mirror(move.from_square), chess.square_mirror(move.to_square),
                      promotion=move.promotion).uci()


def row(board: chess.Board, rank: int, pv: list[str], cp_white: int) -> dict:
    probe = board.copy(stack=False)
    sans = []
    for uci in pv:
        move = chess.Move.from_uci(uci)
        sans.append(probe.san(move))
        probe.push(move)
    return {"rank": rank, "san": sans[0], "uci": pv[0], "cp_white": cp_white, "mate_white": None,
            "pv_san": sans, "pv_uci": list(pv)}


def analysis(board: chess.Board, rows: list[dict], mover: bool) -> Analysis:
    return Analysis(pos_key=pos_key(board), engine_id="fake", budget="chat", budget_key="chat",
                    depth=10, nodes=1, time_ms=1, exact=True, lines_white=rows, my_color=mover)

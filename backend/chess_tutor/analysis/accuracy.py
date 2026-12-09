"""Move accuracy (0–100) from stored judgements, for the game list.

The pawn scores of a judgement (mover's view) become win percentages on a logistic curve,
`win% = 50 + 50 · (2 / (1 + exp(−0.00368208 · cp)) − 1)` (a forced mate is 100 or 0), and a move's accuracy is
`103.1668 · exp(−0.04354 · Δ) − 3.1669` clamped to 0–100, with Δ the mover's win-percentage drop (never below 0).
A player's game accuracy is the plain mean over their counted moves. Left out: book moves (opening theory is never a
mistake here) and moves the app does not grade (`unjudged`: a decided loss, or a position that was not measured).
A move labelled `ok` that was the engine's top move (MultiPV rank 1) scores 100, as the best-move set treats its
measured drop as search noise. Win percentages are internal to this number; screens still show pawns.
"""
from __future__ import annotations

import math
from typing import Iterable, Mapping

WIN_SLOPE = 0.00368208
"""Logistic slope per centipawn."""

ACCURACY_SCALE = 103.1668
ACCURACY_DECAY = 0.04354
ACCURACY_OFFSET = 3.1669


def win_percent(score: float, mate: int | None = None) -> float:
    """The mover's winning chance in percent for a pawn score; with a mate count, 100 or 0 by the score's sign."""
    if mate is not None:
        return 100.0 if score > 0 else 0.0
    return 50.0 + 50.0 * (2.0 / (1.0 + math.exp(-WIN_SLOPE * score * 100.0)) - 1.0)


def move_accuracy(win_before: float, win_after: float) -> float:
    """0–100 from the mover's win percentage before and after the move."""
    drop = max(0.0, win_before - win_after)
    return min(100.0, max(0.0, ACCURACY_SCALE * math.exp(-ACCURACY_DECAY * drop) - ACCURACY_OFFSET))


def row_accuracy(row: Mapping, *, book: bool = False) -> float | None:
    """One judgement row's accuracy, or None when the move is not counted (book, unjudged, no scores)."""
    label = row.get("label")
    if book or label in (None, "unjudged"):
        return None
    before, after = row.get("score_before"), row.get("score_after")
    if before is None or after is None:
        return None
    if label == "ok" and row.get("played_rank") == 1:
        return 100.0
    return move_accuracy(win_percent(before, row.get("mate_before")), win_percent(after, row.get("mate_after")))


def game_accuracy(rows: Iterable[Mapping], *, white_first: bool = True,
                  book_plies: Iterable[int] = ()) -> dict[str, float | None]:
    """`{white, black}`: each side's mean accuracy over its counted moves (one row per ply), rounded to 0.1; None for a
    side without one. `white_first`: White made ply 1."""
    book = set(book_plies)
    scores: dict[str, list[float]] = {"white": [], "black": []}
    for row in rows:
        ply = row["ply"]
        value = row_accuracy(row, book=ply in book)
        if value is None:
            continue
        side = "white" if (ply % 2 == 1) == white_first else "black"
        scores[side].append(value)
    return {side: round(sum(values) / len(values), 1) if values else None for side, values in scores.items()}


__all__ = ["WIN_SLOPE", "win_percent", "move_accuracy", "row_accuracy", "game_accuracy"]

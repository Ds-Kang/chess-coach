"""Prewarm route and the eval graph filled from its results (the prewarm itself: `jobs/prewarm.py`).
`mainline-evals` is one cache lookup of the prewarmed `chat` results, converted as the live stream converts `done`
(viewer's view, White if unknown); uncached plies are skipped. Points are `GameFacts.effective_for` values: the last
ply of a finished game is the result, and ply n-1 before a claimed draw carries the cap (`capped: true`)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request

from ..analysis import cache
from ..analysis.chessutil import color_name
from ..analysis.engine_loop import Engines
from ..analysis.gamefacts import game_facts
from ..importers import Ply, plies_of, start_board_of
from ..jobs.prewarm import PrewarmRunner
from .deps import budget_for, get_engines, get_state, load_analyzable_row, state_part
from .errors import engine_unavailable
from .games import viewer_of

router = APIRouter(tags=["analysis"])


def get_prewarm(request: Request) -> PrewarmRunner:
    return state_part(request, "prewarm", lambda: engine_unavailable(detail_key="detail.no_prewarm_runner"))


@router.post("/games/{game_id}/prewarm")
async def post_prewarm(game_id: str, request: Request,
                       _engines: Engines = Depends(get_engines)) -> dict:
    """Pre-measure the game's main line on the batch pool; returns at once, and the same game returns the same prewarm."""
    handle = await get_prewarm(request).start(game_id)
    return handle.row()


def mainline_points(row: dict, plies: list[Ply], engine_id: str) -> list[dict]:
    """Sync. `{ply, score, mate}` for main-line plies 0..n (viewer's view, pawns). Cache values take the live stream's
    path (`cache.get` row, `Analysis` flipped by `my_color`, best line's `to_dict()`) so they come out equal; stops at
    an illegal move."""
    budget = budget_for("chat")                  # the screen's stream budget (default `multipv` 3, so the key matches)
    viewer = viewer_of(row)
    facts = game_facts(row, plies, start_board_of(row))
    keys = [cache.pos_key(board) for board in facts.boards]
    found = cache.get_many(keys, engine_id, budget.key, "", my_color=viewer, budget_name=budget.name)
    points: list[dict] = []
    for ply, key in enumerate(keys):
        analysis = found.get(key)
        best = analysis.best if analysis is not None else None
        line = best.to_dict() if best is not None else None
        value = facts.effective_for(ply, viewer, None if line is None else line["score"],
                                    None if line is None else line["mate"])
        if value is None:                        # not cached and not a finished game
            continue
        point = {"ply": ply, "score": round(value[0], 2), "mate": value[1]}
        if facts.capped_sides(ply) and line is not None and (point["score"], point["mate"]) != (line["score"],
                                                                                               line["mate"]):
            # A draw cap changed the value; the screen shows a reason chip.
            point["capped"] = True
        points.append(point)
    return points


def _mainline_evals(game_id: str, engine_id: str) -> tuple[dict, int, list[dict]]:
    """Sync. (game row, plies, points). 404 if missing, 400 if not standard chess (as `POST /prewarm`)."""
    row = load_analyzable_row(game_id)
    plies = plies_of(row)
    return row, len(plies), mainline_points(row, plies, engine_id)


@router.get("/games/{game_id}/mainline-evals")
async def get_mainline_evals(game_id: str, request: Request,
                             engines: Engines = Depends(get_engines)) -> dict:
    """Cached `chat` evals of the main line for the eval graph, no engine calls."""
    row, total, points = await asyncio.to_thread(_mainline_evals, game_id, engines.chat.engine_id)
    runner = get_state(request).prewarm
    current = runner.current if runner is not None else None
    prewarm = current.row() if current is not None and current.game_id == game_id else None
    return {
        "game_id": game_id,
        "color": color_name(viewer_of(row)),
        "budget": "chat",
        "total": total,
        "points": points,
        "prewarm": prewarm,
    }


__all__ = ["router", "get_prewarm", "mainline_points"]

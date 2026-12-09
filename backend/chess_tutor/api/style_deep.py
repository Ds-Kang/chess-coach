"""Playstyle deep analysis (contract section 2 "Playstyle — deep analysis").

    GET  /api/style/deep/status?time_class=bullet   -> {engine, job, version, budget_key, estimate}
    POST /api/style/deep        {time_class, games} -> job (returns at once; progress via status)
    POST /api/style/deep/cancel                     -> job | null
    GET  /api/style/deep/report?time_class=bullet   -> the deep-analysis block (`style.deep_aggregate.build`) + motif names

Runs only when the user presses the button; opening the report or starting the server never starts it. Without
engines, starting returns 503 and reports already measured still read fine. The screen re-reads `status` every 1.5 s
while a job runs, or while `estimate.pending` is above 0. `estimate` is computed only when no job runs (the games in
the report's range, their stored position keys and one cache query, ~0.1 s); while running, `job.eta_s` takes its
place. Older games without keys are filled in the background.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from ..card.select import MOTIFS
from ..locales import coach_text
from ..style import deep, deep_aggregate
from .deps import get_state, time_class_from_str
from .errors import ApiError, bad_request, engine_unavailable

router = APIRouter(tags=["style"])


class DeepStart(BaseModel):
    time_class: str
    games: int


def _runner(request: Request) -> deep.DeepRunner | None:
    return get_state(request).style_deep


def _job_row(runner: deep.DeepRunner | None) -> dict | None:
    job = runner.current if runner is not None else None
    return job.row() if job is not None else None


@router.get("/style/deep/status")
async def deep_status(request: Request, time_class: str | None = Query(None)) -> dict:
    tc = time_class_from_str(time_class)
    runner = _runner(request)
    job = _job_row(runner)
    live = job is not None and job["state"] in deep.LIVE_STATES
    # Reading the cache needs the engine id; without an engine nothing can start anyway, so the cache is skipped.
    engine_id = runner.engines.engine_id if runner is not None else None
    estimate = None
    if not live:
        # Keys of earlier-measured games are not built here: replaying inside the GET delayed `/api/games` by seconds.
        # The estimate counts such a game in plies and marks it `pending`; the runner's `KeyFiller` fills the keys in
        # the background.
        to_fill: list[str] = []
        skip = runner.keys.failed if runner is not None else ()
        estimate = await asyncio.to_thread(deep.estimate, tc, deep.budget().key, engine_id=engine_id,
                                           to_fill=to_fill, skip_fill=set(skip))
        if to_fill and runner is not None:
            runner.keys.request(to_fill)
    return {
        "engine": runner is not None,
        "job": job,
        "version": deep.STYLE_DEEP_VERSION,
        "budget_key": deep.budget().key,
        "workers": deep.DEEP_WORKERS,
        "seconds_per_position": deep.SECONDS_PER_POSITION,
        "reclassify_seconds_per_game": deep.RECLASSIFY_SECONDS_PER_GAME,
        "estimate": estimate,
    }


@router.post("/style/deep")
async def deep_start(body: DeepStart, request: Request) -> dict:
    tc = time_class_from_str(body.time_class)
    if body.games not in deep.GAME_CHOICES:
        raise bad_request("bad_games", "error.bad_games", detail=body.games)
    runner = _runner(request)
    if runner is None:
        raise engine_unavailable(detail_key="detail.no_deep_runner")
    try:
        job = await runner.start(tc, body.games)
    except deep.DeepBusy as exc:
        raise ApiError("deep_busy", "error.deep_busy", status=409, detail=str(exc)) from exc
    except deep.DeepClosed as exc:
        raise ApiError("shutting_down", "error.shutting_down", status=503) from exc
    return job.row()


@router.post("/style/deep/cancel")
async def deep_cancel(request: Request) -> dict:
    runner = _runner(request)
    job = await runner.cancel() if runner is not None else None
    return {"job": job.row() if job is not None else None}


def _with_names(block: dict) -> dict:
    """Add the current locale's name (`coach.motif_name`, the same table as the review card and coach FACTS) to each
    motif; an unknown motif key stays as the key."""
    coach = coach_text()
    for key in ("suffered", "missed"):
        for item in (block.get(key) or {}).get("motifs", []):
            motif = item["motif"]
            item["name"] = coach.motif_name(motif) if motif in MOTIFS else motif
    return block


def _report(tc: str) -> dict:
    block = deep_aggregate.build(deep.load_games(tc, deep.budget().key))
    return {**_with_names(block), "time_class": tc, "version": deep.STYLE_DEEP_VERSION,
            "budget_key": deep.budget().key}


@router.get("/style/deep/report")
async def deep_report(time_class: str | None = Query(None)) -> dict:
    tc = time_class_from_str(time_class)
    return await asyncio.to_thread(_report, tc)


__all__ = ["router"]

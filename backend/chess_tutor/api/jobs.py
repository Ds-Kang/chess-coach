"""Job routes (the three job lines of contract section 2 "Analysis").

    POST /api/games/{game_id}/jobs {budget: "base", auto?: bool}   -> {job_id}
    GET  /api/jobs/{job_id}/events                   -> SSE (Last-Event-ID replay)
    POST /api/jobs/{job_id}/cancel                    -> {state}

## Reconnect
The stream replays from a `Last-Event-ID` header (the frontend's fetch-based `lib/sse.ts` sends it itself) or a
`?last_event_id=` query. A request outside the 512-event buffer sends `error{code:"stream_gap"}` → `snapshot`
(contract section 3).
"""
from __future__ import annotations

from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel

from ..analysis.engine_loop import BUDGETS
from .deps import get_jobs
from .errors import bad_request, not_found
from .sse import ring_stream, sse_response

router = APIRouter(tags=["jobs"])


class JobBody(BaseModel):
    budget: str = "base"
    auto: bool = False


@router.post("/games/{game_id}/jobs")
async def create_job(game_id: str, body: JobBody, runner=Depends(get_jobs)) -> dict:
    """Start the base pass for one game. If a job is already running, return its id. `auto` = started by opening the
    game: it cancels other games' automatic passes (`JobRunner.start_game_pass`)."""
    if body.budget not in BUDGETS:
        raise bad_request("bad_budget", "error.bad_budget", params={"name": body.budget})
    handle = await runner.start_game_pass(game_id, body.budget, auto=body.auto)
    return {"job_id": handle.id}


async def _require_row(runner, job_id: str) -> dict:
    """One job row (memory → DB). 404 if missing."""
    row = await runner.fetch_row(job_id)
    if row is None:
        raise not_found("error.not_found.job", detail=job_id)
    return row


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, runner=Depends(get_jobs)) -> dict:
    """Cancels the task; the cancellation propagates to the engine."""
    await _require_row(runner, job_id)
    state = await runner.cancel(job_id)
    return {"state": state}


def _job_events(handle, last_event_id: str | None) -> AsyncIterator[Any]:
    """Replay then live over the job's ring (`sse.ring_stream`); a late `done` carries counts and elapsed time."""
    return ring_stream(handle.ring, last_event_id, snapshot=handle.snapshot,
                       final_done=lambda: {"state": handle.state, "done": handle.done,
                                           "total": handle.total, "elapsed_s": handle.elapsed_s()})


@router.get("/jobs/{job_id}/events")
async def job_events(
    job_id: str,
    last_event_id: str | None = Query(None),
    header_last_event_id: str | None = Header(None, alias="Last-Event-ID"),
    runner=Depends(get_jobs),
):
    """SSE progress. `snapshot` → `progress`×N → `done`."""
    handle = runner.get(job_id)
    if handle is None:
        row = await _require_row(runner, job_id)
        # A job only in the DB (e.g. after a restart): send its final state once.
        async def _final() -> AsyncIterator[Any]:
            yield ("snapshot", {"state": row["state"], "done": row["done"], "total": row["total"],
                                "started_at": row.get("started_at"), "eta_s": None}, 1)
            yield ("done", {"state": row["state"], "done": row["done"], "total": row["total"],
                            "elapsed_s": 0.0}, 2)
        return sse_response(_final())

    return sse_response(_job_events(handle, header_last_event_id or last_event_id))


__all__ = ["router"]

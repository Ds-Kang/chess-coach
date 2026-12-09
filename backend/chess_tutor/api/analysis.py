"""Analysis and fact sheets (`docs/WEBAPP_CONTRACT.md` section 2); no LLM calls here.
Scores are from "my" view: the mover inside a game (`deps.GameNode.mover`), White for one-off `/positions/*`
(`color=black` flips it), so the eval bar does not flip every ply."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, AsyncIterator, Awaitable, TypeVar

import chess
from fastapi import APIRouter, Depends, Query, Request
from starlette.types import Receive

from ..analysis import cache
from ..analysis.engine_loop import Budget, Engines
from ..analysis.factsheet import build_factsheet_async
from ..analysis.gamefacts import board_terminal
from ..analysis.recommend import recommend, stale_flags
from ..locales import active_locale, get_pack
from .deps import (
    GameNode,
    board_from_fen,
    budget_for,
    color_from_str,
    get_engines,
    resolve_node,
)
from .errors import ApiError, error_body
from .sse import discard_task_result, sse_response

log = logging.getLogger(__name__)

T = TypeVar("T")

router = APIRouter(tags=["analysis"])

DEPTH_MARKS = (6, 10, 14)
"""Depths the progressive stream sends (plus the last); every depth would flicker faster than anyone can read."""


def _position_args(fen: str, budget: str, multipv: int,
                   color: str | None) -> tuple[chess.Board, Budget, bool]:
    """Shared `/positions/*` query parsing; validated in order FEN, budget, colour."""
    board = board_from_fen(fen)
    budget_obj = budget_for(budget, multipv)
    my_color = color_from_str(color, default=chess.WHITE)
    return board, budget_obj, my_color


@router.get("/positions/analysis")
async def get_analysis(
    fen: str = Query(..., description="Position to analyse (FEN)"),
    budget: str = Query("chat"),
    multipv: int = Query(3, ge=1, le=5),
    color: str | None = Query(None, description="Point of view for score and mate; default white"),
    engines: Engines = Depends(get_engines),
) -> dict:
    board, budget_obj, my_color = _position_args(fen, budget, multipv, color)
    analysis = await cache.analyse_cached(engines.chat, board, budget_obj, my_color)
    return analysis.to_dict()


def _depth_payload(infos: list[dict], board: chess.Board, my_color: bool, depth: int) -> dict:
    nodes = max((i.get("nodes") or 0 for i in infos), default=0)
    seconds = max((i.get("time") or 0.0 for i in infos), default=0.0)
    return {
        "depth": depth,
        "nodes": int(nodes),
        "time_ms": int(round(seconds * 1000)),
        "multipv": [line.to_dict() for line in cache.to_lines(infos, board, my_color)],
    }


async def _stream_analysis(engines: Engines, board: chess.Board, budget: Budget,
                           my_color: bool) -> AsyncIterator[Any]:
    """Per-depth infos from `EngineHandle.stream()`, passing on only d6, d10, d14 and the last. Runs on the engine's own
    loop (results reach the queue via `call_soon_threadsafe`). Single flight: a search already running for the same key
    is joined (only `done`); a client disconnect calls `Flight.leave`, cancelling to UCI `stop` if nobody else waits."""
    key = cache.pos_key(board)
    pool = engines.chat

    async def joined(flight: cache.Flight) -> AsyncIterator[Any]:
        try:
            analysis = await flight.result(my_color, budget)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - turn an engine failure into a user message
            log.warning("Analysis stream failed: %s", exc)
            yield ("error", error_body("analysis_failed", "error.analysis_failed", type(exc).__name__))
            return
        yield ("done", analysis.to_dict())

    flight = cache.find_flight(pool, board, budget)
    if flight is None:
        hit = await asyncio.to_thread(
            cache.get, key, pool.engine_id, budget.key, "",
        )
        if hit is not None:
            yield ("done", hit.for_color(my_color).to_dict())
            return
        flight = cache.find_flight(pool, board, budget)
    if flight is not None:
        async for item in joined(flight):
            yield item
        return

    out_loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    expected = min(budget.multipv, max(1, board.legal_moves.count()))

    def emit(item: Any) -> None:
        out_loop.call_soon_threadsafe(queue.put_nowait, item)

    async def runner(handle, own: cache.Flight) -> tuple[list[dict], float] | cache.Analysis:
        own.mark_started()                         # engine loop thread, right after getting the lease
        # Another search may have stored the result while this one queued: return it without searching (only `done`).
        hit = await cache.lookup_after_lease(lambda: cache.get(key, pool.engine_id, budget.key, ""))
        if hit is not None:
            return hit
        started = time.perf_counter()
        seen: dict[int, int] = {}
        async with handle.stream(board, budget) as analysis:
            async for info in analysis:
                if not info.get("pv"):
                    continue                       # drop intermediate lines such as currmove
                depth = info.get("depth")
                if depth not in DEPTH_MARKS:
                    continue
                count = seen.get(depth, 0) + 1
                seen[depth] = count
                if count == expected:              # all MultiPV lines of that depth are in
                    emit(("depth", depth, [dict(i) for i in analysis.multipv]))
            final = [dict(i) for i in analysis.multipv]
        return final, time.perf_counter() - started

    async def search(own: cache.Flight) -> cache.Analysis:
        out = await pool.submit(lambda handle: runner(handle, own))
        if isinstance(out, cache.Analysis):
            return out                             # found in the cache after the lease; not stored again
        final_infos, elapsed = out
        analysis = cache.build_analysis(final_infos, board, budget, pool.engine_id,
                                        chess.WHITE, elapsed_s=elapsed)
        await asyncio.to_thread(cache.put, analysis)
        return analysis

    flight = cache.open_flight(pool, board, budget, "", search)
    flight.task.add_done_callback(lambda _t: queue.put_nowait(None))
    flight.join()
    try:
        while True:
            item = await queue.get()
            if item is None:
                break
            _kind, depth, infos = item
            yield ("depth", _depth_payload(infos, board, my_color, depth))

        analysis = await asyncio.shield(flight.task)
        yield ("done", analysis.for_color(my_color).to_dict())
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - turn an engine failure into a user message
        log.warning("Analysis stream failed: %s", exc)
        yield ("error", error_body("analysis_failed", "error.analysis_failed", type(exc).__name__))
    finally:
        # Sync cleanup first: cancels the engine search if nobody else waits for it.
        flight.leave()


def annotated_payload(payload: dict, board: chess.Board, my_color: bool) -> dict:
    """Add stale-line flags and the recommended move to stream events (`analysis/recommend.py`). Line scores are from
    `my_color`'s view, so they are flipped when the opponent is to move. No played move here, so the recommendation is
    line 1; a finished board has none."""
    flip = board.turn != my_color
    lines = [dict(line) for line in payload.get("multipv") or []]
    for line, old in zip(lines, stale_flags(lines, flip=flip)):
        if old:
            line["stale"] = True
    rec = recommend(lines, terminal=board_terminal(board) is not None, flip=flip)
    return {**payload, "multipv": lines, "recommended": rec.to_dict(), "no_recommendation": rec.none_reason}


async def _annotated_events(events: AsyncIterator[Any], board: chess.Board, my_color: bool) -> AsyncIterator[Any]:
    async for item in events:
        if isinstance(item, tuple) and len(item) == 2 and item[0] in ("depth", "done") and isinstance(item[1], dict):
            yield (item[0], annotated_payload(item[1], board, my_color))
        else:
            yield item


@router.get("/positions/stream")
async def stream_analysis(
    fen: str = Query(...),
    budget: str = Query("chat"),
    multipv: int = Query(3, ge=1, le=5),
    color: str | None = Query(None),
    engines: Engines = Depends(get_engines),
):
    """SSE: `depth`×N → `done`. No replay."""
    board, budget_obj, my_color = _position_args(fen, budget, multipv, color)
    return sse_response(_annotated_events(_stream_analysis(engines, board, budget_obj, my_color), board, my_color))


async def build_node_factsheet(engines: Engines,
                               node: GameNode,
                               budget: Budget,
                               *,
                               counterfactual_move: chess.Move | None = None) -> dict:
    """The fact sheet of one node; `chat.py` uses it too (engine call order lives in one place). `build_factsheet_async`
    decides the searches (base, after the played move, the null-move threat probe, + counterfactual), all through the
    cache. `fact_lines` is a sibling key outside the sheet schema, rendered by the locale pack (Python only)."""
    sheet = await build_factsheet_async(
        engines.chat,
        node.board_before,
        node.mover,
        played_move=node.played_move,
        budget=budget,
        context=node.context,
        counterfactual_move=counterfactual_move,
    )
    sheet["fact_lines"] = get_pack(active_locale()).render_fact_lines(sheet)
    return sheet


CLIENT_GONE = "client_gone"
CLIENT_GONE_STATUS = 499
"""499 (nginx convention): the client left, so the response is never actually sent."""


async def _wait_for_disconnect(receive: Receive) -> None:
    """Wait until the connection drops: once the body is read, `receive()` blocks until it gives `http.disconnect`
    (how `StreamingResponse` notices)."""
    while True:
        message = await receive()
        if message.get("type") == "http.disconnect":
            return


async def _unless_client_leaves(request: Request, work: Awaitable[T]) -> T:
    """Run `work`; if the client disconnects, cancel it and raise a 499 `ApiError` (Starlette does not watch for that in
    non-streaming handlers, so abandoned fact sheets piled up searches). The cancel reaches `Flight.result`: the search
    stops down to UCI `stop` only if nobody else waits for it (`Flight.leave`)."""
    task = asyncio.ensure_future(work)
    gone = asyncio.ensure_future(_wait_for_disconnect(request.receive))
    gone.add_done_callback(discard_task_result)
    try:
        await asyncio.wait({task, gone}, return_when=asyncio.FIRST_COMPLETED)
        if not task.done() and not gone.cancelled() and gone.exception() is not None:
            # The disconnect watch itself failed (no disconnect happened): build to the end.
            log.debug("Disconnect watch failed (ignored, building to the end): %r", gone.exception())
            await asyncio.wait({task})
    finally:
        gone.cancel()
        if not task.done():
            # Disconnected (499 below) or the handler was cancelled (shutdown): let go of the search.
            task.cancel()
            task.add_done_callback(discard_task_result)
            # Wait for the cancel to run through `Flight.leave`; if cancelled again, stop waiting.
            await asyncio.wait({task})
    if task.cancelled():
        raise ApiError(CLIENT_GONE, "error.client_gone", status=CLIENT_GONE_STATUS)
    return task.result()


def _hand_to_prewarm(request: Request, game_id: str, ply: int) -> None:
    """Send a main-line move left behind to the front of this game's running prewarm (`jobs/prewarm.py`), so coming
    back to it is a cache hit. No-op without a prewarm, for another game, or when finished."""
    state = getattr(request.app.state, "tutor", None)
    runner = getattr(state, "prewarm", None)
    if runner is not None:
        runner.prioritize(game_id, [ply])


@router.get("/games/{game_id}/factsheet")
async def get_factsheet(
    request: Request,
    game_id: str,
    ply: int = Query(..., ge=0),
    line: str = Query("", description="Variation as UCI moves; empty on the main line"),
    budget: str = Query("chat"),
    engines: Engines = Depends(get_engines),
) -> dict:
    """The fact sheet of the move `ply` (+`line`) points at; no LLM call. If the client disconnects, building stops
    (`_unless_client_leaves`) and a main-line `chat` sheet is handed to the prewarm (variations are not)."""
    node = await resolve_node(game_id, ply, line)
    budget_obj = budget_for(budget)
    try:
        return await _unless_client_leaves(request, build_node_factsheet(engines, node, budget_obj))
    except ApiError as exc:
        if exc.code == CLIENT_GONE and not line and budget_obj.key == budget_for("chat").key:
            _hand_to_prewarm(request, game_id, ply)
        raise


__all__ = ["router", "build_node_factsheet", "DEPTH_MARKS"]

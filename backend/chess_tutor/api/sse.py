"""The app's one SSE implementation (no `sse-starlette`, contract section 0): `text/event-stream` header, 15 s
heartbeat and disconnect cleanup on `StreamingResponse`. Never add `GZipMiddleware`: it holds the first event in its
buffer. Only streams with `id:` support `Last-Event-ID` replay (jobs and imports do; analysis and chat do not)."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, AsyncIterator, Callable

from fastapi.responses import StreamingResponse

from ..events import EventRing, RingEvent
from .errors import error_body

log = logging.getLogger(__name__)

HEARTBEAT_S = 15.0
"""Heartbeat interval (contract section 3); keeps proxies from dropping idle connections."""

HEARTBEAT_LINE = ": hb\n\n"
"""A comment line (starts with `:`), not counted as an event by the client."""

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-store, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


def _dump(data: Any) -> str:
    """The event body as one-line JSON; non-ASCII text is not escaped (contract section 2)."""
    if isinstance(data, str):
        return data
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)


def format_event(name: str, data: Any, seq: int | None = None) -> str:
    """Format one SSE event; newlines in `data` become several `data:` lines (matters only for plain text)."""
    payload = _dump(data)
    head = f"id: {seq}\n" if seq is not None else ""
    body = "".join(f"data: {line}\n" for line in payload.split("\n"))
    return f"{head}event: {name}\n{body}\n"


class _Seq:
    """Numbers events so each has an `id:`; an item with its own seq (`RingEvent`, 3-tuple) keeps it and raises the
    counter, so mixing stays monotonic."""

    __slots__ = ("value",)

    def __init__(self) -> None:
        self.value = 0

    def format(self, item: Any) -> str:
        if isinstance(item, str):
            return item                      # an already formatted line such as the heartbeat
        if isinstance(item, RingEvent):
            name, data, seq = item.name, item.data, item.seq
        elif isinstance(item, tuple) and len(item) == 3:
            name, data, seq = item
        elif isinstance(item, tuple) and len(item) == 2:
            name, data, seq = item[0], item[1], None
        else:
            raise TypeError(f"The SSE generator emitted an unknown item: {type(item)!r}")
        if seq is None:
            self.value += 1
            seq = self.value
        else:
            self.value = max(self.value, int(seq))
        return format_event(name, data, seq)


def discard_task_result(task: asyncio.Future) -> None:
    """Done callback for a task dropped in cleanup: retrieves its exception so asyncio does not log "never retrieved"."""
    if not task.cancelled():
        task.exception()


async def _pump(source: AsyncIterator[Any], heartbeat_s: float) -> AsyncIterator[str]:
    """Pass on the source, inserting heartbeats when idle. On disconnect `finally` cancels the pending `__anext__` and
    waits for it (`aclose()` would raise "already running"; if cancelled again while waiting, stop waiting), then
    `aclose()`s the source, whose `finally` cancels the engine search and unsubscribes."""
    agen = source.__aiter__()
    pending: asyncio.Task | None = None
    seq = _Seq()
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(agen.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=heartbeat_s)
            if not done:
                yield HEARTBEAT_LINE
                continue
            task, pending = pending, None
            try:
                item = task.result()
            except StopAsyncIteration:
                return
            yield seq.format(item)
    finally:
        if pending is not None:
            pending.cancel()
            pending.add_done_callback(discard_task_result)
            await asyncio.wait({pending})
        try:
            await agen.aclose()
        except Exception:  # noqa: BLE001 - a cleanup failure must not kill the response
            log.debug("SSE source cleanup failed", exc_info=True)


async def _guarded(source: AsyncIterator[Any], heartbeat_s: float) -> AsyncIterator[str]:
    """On an exception send one final `event: error` and end. Closing this generator closes the inner pump at once
    (`async for` would defer the source cleanup to garbage collection)."""
    pump = _pump(source, heartbeat_s)
    try:
        async for chunk in pump:
            yield chunk
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("The SSE stream ended with an exception")
        yield format_event("error", error_body("stream_failed", "error.stream_failed", type(exc).__name__))
    finally:
        await pump.aclose()


def sse_response(generator: AsyncIterator[Any],
                 *,
                 status_code: int = 200,
                 headers: dict[str, str] | None = None,
                 heartbeat_s: float = HEARTBEAT_S) -> StreamingResponse:
    """One SSE response (headers as in contract section 3). The generator yields `(name, data)`, `(name, data, seq)`,
    `RingEvent` or strings."""
    merged = dict(SSE_HEADERS)
    if headers:
        merged.update(headers)
    return StreamingResponse(
        _guarded(generator, heartbeat_s),
        status_code=status_code,
        media_type="text/event-stream",
        headers=merged,
    )


async def ring_stream(ring: EventRing, last_event_id: str | None, *, snapshot: Callable[[], dict],
                      final_done: Callable[[], dict]) -> AsyncIterator[Any]:
    """Replay then live for a job-like stream (jobs, imports); on a gap, report it and resync with a `snapshot`. The
    snapshot's id is the ring's seq taken with it and passed to `follow()`, so events emitted while paused at `yield`
    are replayed. A late attach to a finished stream gets a synthetic `done`."""
    _replay, gap = ring.replay_since(last_event_id)
    follow_from: str | int | None = last_event_id
    if gap or not last_event_id:
        seq = ring.last_seq
        current = snapshot()
        if gap:
            yield ("error", error_body("stream_gap", "error.stream_gap"), seq)
        # A first attach gets the current state first (contract section 3).
        yield ("snapshot", current, seq)
        follow_from = seq

    saw_done = False
    async for event in ring.follow(follow_from):
        saw_done = saw_done or event.name == "done"
        yield event

    if not saw_done and ring.closed:
        yield ("done", final_done(), ring.last_seq)


__all__ = ["HEARTBEAT_S", "HEARTBEAT_LINE", "SSE_HEADERS", "format_event", "sse_response", "ring_stream",
           "discard_task_result"]

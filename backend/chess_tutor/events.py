"""Job stream replay buffer (`EventRing`), independent of FastAPI so the job layer need not import the API layer. Every
event has a monotonically increasing `seq` (the SSE `id:`); a client reattaching with `Last-Event-ID` gets the last
`RING_MAXLEN` events replayed."""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass
from typing import Any, AsyncIterator

log = logging.getLogger(__name__)

RING_MAXLEN = 512


@dataclass(frozen=True)
class RingEvent:
    seq: int
    name: str
    data: Any


class EventRing:
    """Ring buffer + a tiny pub/sub for job streams. On the gap flag of `replay_since()` the route sends
    `error{code:"stream_gap"}` and a `snapshot`. One event loop only: `publish()` calls `put_nowait`."""

    def __init__(self, maxlen: int = RING_MAXLEN) -> None:
        self.maxlen = maxlen
        self._items: deque[RingEvent] = deque(maxlen=maxlen)
        self._seq = 0
        self._subs: set[asyncio.Queue] = set()
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def last_seq(self) -> int:
        return self._seq

    def __len__(self) -> int:
        return len(self._items)

    def publish(self, name: str, data: Any) -> RingEvent:
        self._seq += 1
        event = RingEvent(self._seq, name, data)
        self._items.append(event)
        for queue in list(self._subs):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:  # queues are unbounded, so this practically never happens
                log.warning("The job event queue is full. Dropping the event: %s", name)
        return event

    def close(self) -> None:
        """No more events will come: subscribers receive None and end."""
        if self._closed:
            return
        self._closed = True
        for queue in list(self._subs):
            queue.put_nowait(None)

    def replay_since(self, last_event_id: str | int | None) -> tuple[list[RingEvent], bool]:
        """(events to replay, whether there is a gap); a stretch already pushed out of the buffer is a gap."""
        if last_event_id in (None, ""):
            return [], False
        try:
            since = int(last_event_id)
        except (TypeError, ValueError):
            return [], True
        if since > self._seq:
            # An id this stream never emitted (another job's, or out of sync): resync.
            return [], True
        if not self._items:
            return [], False
        oldest = self._items[0].seq
        if since + 1 < oldest:
            return [], True
        return [e for e in self._items if e.seq > since], False

    def subscribe(self) -> asyncio.Queue:
        """A new subscription queue; always give it back with `unsubscribe()` in a `finally`."""
        queue: asyncio.Queue = asyncio.Queue()
        self._subs.add(queue)
        if self._closed:
            queue.put_nowait(None)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subs.discard(queue)

    async def follow(self, last_event_id: str | int | None = None) -> AsyncIterator[RingEvent]:
        """Replay, then live events, until the stream closes. Subscribes before replaying; events published in between
        are filtered by seq."""
        queue = self.subscribe()
        try:
            replay, _gap = self.replay_since(last_event_id)
            sent = 0
            for event in replay:
                sent = event.seq
                yield event
            while True:
                event = await queue.get()
                if event is None:
                    return
                if event.seq <= sent:
                    continue
                sent = event.seq
                yield event
        finally:
            self.unsubscribe(queue)


__all__ = ["RING_MAXLEN", "RingEvent", "EventRing"]

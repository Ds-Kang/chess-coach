"""Hands a synchronous `LLM.stream_events()` generator over to asyncio: a worker thread runs it and passes chunks
through a bounded `asyncio.Queue` (back-pressure for slow clients), so the event loop never blocks on a provider.
Leaving the `async for` sets a `threading.Event`; the worker stops at the provider's next chunk and closes its
generator."""
from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Sequence
from concurrent import futures
from typing import Any, AsyncIterator

from .base import LLM, Chunk, LLMError, Message

log = logging.getLogger(__name__)

QUEUE_SIZE = 64
"""Queue length (stated in the contract)."""

PUT_TIMEOUT_S = 1.0
"""Seconds the worker waits on a full queue before re-checking `stop`."""

_DONE = object()


class _Failure:
    """Carries an exception raised in the worker over to the consumer."""

    __slots__ = ("error",)

    def __init__(self, error: BaseException) -> None:
        self.error = error


async def _offer(queue: asyncio.Queue, item: Any, timeout: float) -> bool:
    try:
        await asyncio.wait_for(queue.put(item), timeout)
        return True
    except asyncio.TimeoutError:
        return False


def _pump(llm: LLM,
          system: str,
          messages: Sequence[Message],
          kwargs: dict,
          loop: asyncio.AbstractEventLoop,
          queue: asyncio.Queue,
          stop: threading.Event) -> None:
    """Worker thread body; the only code that touches the sync generator."""

    def put(item: Any) -> bool:
        """Puts into the queue; False if the consumer is gone. On a full queue `stop` is re-checked every
        `PUT_TIMEOUT_S`: a slow client keeps the answer, a vanished one frees the thread."""
        while not stop.is_set():
            if loop.is_closed():
                return False
            try:
                future = asyncio.run_coroutine_threadsafe(
                    _offer(queue, item, PUT_TIMEOUT_S), loop)
            except RuntimeError:
                return False
            try:
                delivered = future.result(timeout=PUT_TIMEOUT_S * 3)
            except futures.TimeoutError:
                future.cancel()
                continue              # the loop is busy; check stop and retry
            except Exception:  # noqa: BLE001 - loop shutdown etc.
                future.cancel()
                return False
            if delivered:
                return True
        return False

    stream = None
    try:
        # The kind (text/thinking) is passed through; astream() filters for consumers that only want text.
        stream = llm.stream_events(system, list(messages), **kwargs)
        for chunk in stream:
            if stop.is_set():
                break
            # Drop empty chunks, but keep empty thinking: it is itself the "still alive" signal.
            if not getattr(chunk, "text", chunk) and getattr(chunk, "kind", "text") != "thinking":
                continue
            if not put(chunk):
                break
    except BaseException as exc:  # noqa: BLE001 - hand the provider's exception to the consumer as is
        put(_Failure(exc))
        return
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            try:
                close()
            except Exception:  # noqa: BLE001
                log.debug("LLM generator cleanup failed", exc_info=True)
    put(_DONE)


async def astream_events(llm: LLM,
                  system: str,
                  messages: Sequence[Message],
                  *,
                  temperature: float | None = None,
                  max_tokens: int | None = None,
                  queue_size: int = QUEUE_SIZE) -> AsyncIterator[Chunk]:
    """`llm.stream_events(...)` as an async generator, chunks passed on as they arrive. Raises `LLMError` (the provider's
    exception is the cause)."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue(maxsize=max(1, queue_size))
    stop = threading.Event()

    kwargs: dict[str, Any] = {}
    if temperature is not None:
        kwargs["temperature"] = temperature
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens

    worker = threading.Thread(
        target=_pump, args=(llm, system, messages, kwargs, loop, queue, stop),
        name="llm-pump", daemon=True,
    )
    worker.start()
    try:
        while True:
            item = await queue.get()
            if item is _DONE:
                return
            if isinstance(item, _Failure):
                error = item.error
                if isinstance(error, LLMError):
                    raise error
                raise LLMError("llm.failed", error=type(error).__name__) from error
            yield item
    finally:
        # Synchronous cleanup first; the worker leaves at the next chunk or queue timeout.
        stop.set()
        try:
            while True:
                queue.get_nowait()        # unblock a waiting worker
        except asyncio.QueueEmpty:
            pass


async def astream(llm: LLM, system: str, messages: Sequence[Message], **kwargs) -> AsyncIterator[str]:
    """Yields only the answer text; `astream_events()` also yields thinking progress."""
    async for chunk in astream_events(llm, system, messages, **kwargs):
        if chunk.kind == "text" and chunk.text:
            yield chunk.text


__all__ = ["astream", "astream_events", "QUEUE_SIZE"]

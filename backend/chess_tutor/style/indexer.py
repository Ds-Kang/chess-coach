"""Background indexer that fills missing or stale `style_features` rows. One per app.

Started lazily by `/api/style/status` and `/report` (never at startup). CPU only; commits per chunk. Large backlogs
run in one worker process because thread compute holds the GIL and slowed `/api/games` (measured: 33 ms → 616 ms
median). `shutdown()` runs before the DB and engine pools close and waits for the game being computed.
"""
from __future__ import annotations

import asyncio
import logging
import multiprocessing
import os
import threading
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Callable

from . import store
from .extract import STYLE_FEATURES_VERSION

log = logging.getLogger(__name__)

CHUNK_GAMES = 25
"""Games computed and committed at a time."""

PROCESS_MIN_GAMES = CHUNK_GAMES
"""With more missing games than this, computation runs in a separate process."""

YIELD_S = 0.02
"""Pause between chunks."""

WORKER_ENV = "CHESS_TUTOR_STYLE_WORKER"
"""`0` disables the worker process; the test harness sets it."""


def worker_enabled() -> bool:
    return os.environ.get(WORKER_ENV, "1").strip() != "0"


def new_worker() -> ProcessPoolExecutor:
    """A pool with one `spawn` worker, so it inherits no threads, event loop, engine handles or DB connections.

    It loads no engine loop or FastAPI (a test checks). The frozen exe re-runs itself; `packaging/entry.py` calls
    `multiprocessing.freeze_support()` first.
    """
    return ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"),
                               initializer=_warm_worker)


async def finish_then_raise(fut: asyncio.Future, *, on_cancel: Callable[[], Any] | None = None,
                            on_result: Callable[[Any], Any] | None = None,
                            on_error: Callable[[BaseException], Any] | None = None) -> Any:
    """Awaits `fut` shielded. On cancellation: calls `on_cancel()`, waits for `fut` (threads and workers cannot be
    stopped), passes its result to `on_result` or exception to `on_error`, then re-raises."""
    try:
        return await asyncio.shield(fut)
    except asyncio.CancelledError:
        if on_cancel is not None:
            on_cancel()
        await asyncio.wait([fut])
        if not fut.cancelled() and (on_result is not None or on_error is not None):
            exc = fut.exception()
            if exc is None:
                if on_result is not None:
                    on_result(fut.result())
            elif on_error is not None:
                on_error(exc)
        raise


def loaded_modules() -> list[str]:
    """Names of loaded modules (a test checks what the worker imported)."""
    import sys
    return sorted(sys.modules)


def _warm_worker() -> None:
    """Worker init: loads the opening book and starts a watchdog that exits with the server (after `taskkill /F`
    the worker would otherwise stay an orphan on Windows). It ignores SIGINT/SIGBREAK; the parent handles shutdown."""
    import signal

    for name in ("SIGINT", "SIGBREAK"):
        number = getattr(signal, name, None)
        if number is not None:
            signal.signal(number, signal.SIG_IGN)
    from ..analysis import book
    book.get_book()
    parent = multiprocessing.parent_process()
    if parent is not None:
        threading.Thread(target=_exit_with_parent, args=(parent,), name="style-worker-watchdog",
                         daemon=True).start()


def _exit_with_parent(parent) -> None:
    parent.join()
    os._exit(0)


class StyleIndexer:
    """One per app; the lifespan creates it and calls `shutdown()`."""

    def __init__(self, *, chunk: int = CHUNK_GAMES, pause_s: float = YIELD_S,
                 process_min: int | None = PROCESS_MIN_GAMES, use_worker: bool | None = None) -> None:
        self.chunk = max(1, chunk)
        self.pause_s = max(0.0, pause_s)
        self.process_min = process_min          # None: always a thread
        self.use_worker = worker_enabled() if use_worker is None else use_worker
        self._task: asyncio.Task | None = None
        self._stop = threading.Event()
        self._closed = False
        self.runs = 0
        self.computed = 0
        self.used_process = False
        self.error: str | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def ensure_started(self) -> bool:
        """True if newly started, False if closed or already running."""
        if self._closed or self.running:
            return False
        self.runs += 1
        self.error = None
        self._task = asyncio.create_task(self._run(), name="style-indexer")
        return True

    async def status(self, *, start: bool = True) -> dict:
        """`{state, done, total, version}`; state is `running`, `done`, or `idle` (rows missing, not running)."""
        counts = await asyncio.to_thread(store.counts)
        if start and counts["done"] < counts["total"]:
            self.ensure_started()
        if self.running:
            state = "running"
        elif counts["done"] >= counts["total"]:
            state = "done"
        else:
            state = "idle"
        return {"state": state, "done": counts["done"], "total": counts["total"],
                "version": STYLE_FEATURES_VERSION}

    async def wait(self) -> None:
        task = self._task
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    async def shutdown(self) -> None:
        self._closed = True
        self._stop.set()
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _run(self) -> None:
        executor: ProcessPoolExecutor | None = None
        self.used_process = False
        try:
            while not self._stop.is_set():
                ids = await asyncio.to_thread(store.missing_ids)
                if not ids:
                    return
                if (executor is None and self.use_worker and self.process_min is not None
                        and len(ids) > self.process_min):
                    executor = new_worker()
                    self.used_process = True
                for start in range(0, len(ids), self.chunk):
                    if self._stop.is_set():
                        return
                    chunk = ids[start:start + self.chunk]
                    if executor is not None:
                        await self._index_in_process(executor, chunk)
                    else:
                        await self._index_in_thread(chunk)
                    await asyncio.sleep(self.pause_s)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the next visit starts it again
            self.error = type(exc).__name__
            log.exception("The playstyle indexer stopped")
        finally:
            if executor is not None:
                # Await the close even when cancelled, so no worker outlives the pools.
                await finish_then_raise(
                    asyncio.ensure_future(asyncio.to_thread(executor.shutdown, True, cancel_futures=True)))

    async def _index_in_thread(self, ids: list[str]) -> None:
        work = asyncio.ensure_future(asyncio.to_thread(store.index_games, ids, self._stop))
        self.computed += await finish_then_raise(
            work, on_cancel=self._stop.set,
            on_error=lambda exc: log.warning("Could not write a playstyle chunk during shutdown", exc_info=exc))

    async def _index_in_process(self, executor: ProcessPoolExecutor, ids: list[str]) -> None:
        """One chunk in the worker, one game at a time (so shutdown waits for one game)."""
        loop = asyncio.get_running_loop()
        rows = await asyncio.to_thread(store.fetch_rows, ids)
        done: list[tuple[str, str]] = []
        try:
            for row in rows:
                if self._stop.is_set():
                    break
                work = loop.run_in_executor(executor, store.compute_json, row)
                game_id = row["id"]
                done.append((game_id, await finish_then_raise(
                    work, on_cancel=self._stop.set, on_result=lambda result: done.append((game_id, result)))))
        finally:
            if done:
                # Wait for the write even if cancelled, or the DB closes mid-write.
                write = asyncio.ensure_future(asyncio.to_thread(store.write_computed, done))
                self.computed += await finish_then_raise(write, on_result=self._add_computed)

    def _add_computed(self, count: int) -> None:
        self.computed += count


__all__ = ["StyleIndexer", "CHUNK_GAMES", "PROCESS_MIN_GAMES", "YIELD_S", "WORKER_ENV", "worker_enabled",
           "new_worker", "loaded_modules", "finish_then_raise"]

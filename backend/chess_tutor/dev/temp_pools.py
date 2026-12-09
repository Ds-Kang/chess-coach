"""Registry of temporary experiment engine pools and bench subprocesses, plus app-shutdown cleanup (`shutdown_all`).
Tests that swap `EnginePool`, `kill_pids` or `SHUTDOWN_WAIT_S` patch this module."""
from __future__ import annotations

import asyncio
import subprocess
import threading
import time
from typing import Any

from ..analysis.engine_loop import EnginePool, kill_pids
from .devjobs import JOBS
from .errors import ExperimentError
from .subproc import _kill_tree_sync

# Registered so `shutdown_all` can close them at exit; the app lifespan does not know them (engines would be orphaned).
_REG_LOCK = threading.Lock()
_TEMP_POOLS: set[EnginePool] = set()
_PROCS: set[subprocess.Popen] = set()


async def _open_pool(engines: Any, name: str, size: int, threads: int, hash_mb: int) -> EnginePool:
    """Starts a pool for one experiment on the app's engine loop."""
    if engines is None:
        raise ExperimentError("The engines are not ready yet. Wait for the server to start.")
    pool = EnginePool(name, size, loop=engines.loop, exe=engines.exe,
                      threads=threads, hash_mb=hash_mb)
    with _REG_LOCK:
        _TEMP_POOLS.add(pool)
    try:
        # start() blocks, so it runs off the event loop.
        await asyncio.to_thread(pool.start)
    except BaseException:
        # A partly started pool is closed here; the caller never gets it.
        await _close_pool(pool)
        raise
    return pool


async def _close_pool(pool: EnginePool | None) -> None:
    if pool is None:
        return
    try:
        await asyncio.to_thread(_close_quietly, pool)
    finally:
        with _REG_LOCK:
            _TEMP_POOLS.discard(pool)


# Longest wait in shutdown_all() for pools to quit cleanly (the lifespan calls it on the event loop thread); engines
# still up after this are killed.
SHUTDOWN_WAIT_S = 3.0


def _close_quietly(pool: EnginePool) -> None:
    try:
        pool.close()
    except Exception:  # noqa: BLE001 - if closing fails, kill the remaining pids directly
        try:
            kill_pids(pool.pids())
        except Exception:  # noqa: BLE001
            pass


def shutdown_all() -> None:
    """Called at app exit; synchronous and idempotent. Cancels running experiments, kills bench subprocesses as a tree,
    then closes the temporary pools (each on its own thread, up to `SHUTDOWN_WAIT_S`, then pids are killed directly).
    Call it before `Engines.close()`; later, with no loop, it falls straight to `kill_pids()`."""
    for job in JOBS.active():
        try:
            job.cancel_event.set()
            task = job._task
            if task is not None and not task.done():
                # Via the task's own loop, so this is safe from another thread.
                task.get_loop().call_soon_threadsafe(task.cancel)
        except Exception:  # noqa: BLE001 - on the shutdown path any failure moves on to the next step
            pass
    with _REG_LOCK:
        procs = list(_PROCS)
        pools = list(_TEMP_POOLS)
        _PROCS.clear()
        _TEMP_POOLS.clear()
    for proc in procs:
        try:
            _kill_tree_sync(proc, timeout=SHUTDOWN_WAIT_S)
        except Exception:  # noqa: BLE001
            pass
    closers = []
    for pool in pools:
        thread = threading.Thread(target=_close_quietly, args=(pool,),
                                  name=f"dev-close-{pool.name}", daemon=True)
        thread.start()
        closers.append((pool, thread))
    deadline = time.monotonic() + SHUTDOWN_WAIT_S
    for pool, thread in closers:
        thread.join(max(0.0, deadline - time.monotonic()))
        if thread.is_alive():
            try:
                kill_pids(pool.pids())
            except Exception:  # noqa: BLE001
                pass


__all__ = ["SHUTDOWN_WAIT_S", "shutdown_all"]

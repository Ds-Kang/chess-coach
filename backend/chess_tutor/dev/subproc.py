"""Bench subprocess helpers (line pump, tree kill) shared by the `bench_script` experiment and `shutdown_all()`."""
from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys


def _pump_lines(proc: subprocess.Popen, loop: asyncio.AbstractEventLoop,
                queue: asyncio.Queue) -> None:
    """Reads the subprocess stdout as bytes into the queue: `text=True` would decode with the Windows console codec
    (cp949) and raise, so the consumer decodes with `errors="replace"`."""
    try:
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            loop.call_soon_threadsafe(queue.put_nowait, raw)
    except Exception as exc:  # noqa: BLE001
        loop.call_soon_threadsafe(queue.put_nowait, ("__error__", str(exc)))
    finally:
        loop.call_soon_threadsafe(queue.put_nowait, None)


def _kill_tree_sync(proc: subprocess.Popen, *, timeout: float = 10.0) -> str:
    """Kills the subprocess with its children; blocking (at most `timeout` s). On Windows `proc.kill()` alone orphans
    the engines a bench script started, so the tree kill comes first (`taskkill /T` cannot find children once the
    parent is dead)."""
    if proc.poll() is not None:
        return "already_exited"
    note = "tree_killed"
    if sys.platform == "win32":
        try:
            # No text=True: it breaks on cp949.
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=timeout)
        except Exception:  # noqa: BLE001
            note = "taskkill_failed"
    else:
        try:
            # The process was started with start_new_session=True, so its process group id is the pid.
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:  # noqa: BLE001
            note = "killpg_failed"
    try:
        proc.kill()      # last resort if the tree kill failed
    except Exception:  # noqa: BLE001
        pass
    return note


async def _terminate(proc: subprocess.Popen) -> str:
    """Tree kill, then wait up to 2 s for the exit."""
    note = await asyncio.to_thread(_kill_tree_sync, proc)
    for _ in range(20):
        if proc.poll() is not None:
            return note
        await asyncio.sleep(0.1)
    return f"{note}+still_running"

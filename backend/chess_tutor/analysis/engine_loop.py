"""The only module that touches engine processes (besides `engine_probe` and `winjob`): an engine-only loop and pool.
The loop is a ProactorEventLoop on its own thread: uvicorn `--reload`/workers pick a SelectorEventLoop that cannot
spawn subprocesses on Windows. One engine takes one command at a time (a new one cancels the previous), so engines
are leased exclusively. Threads=1 everywhere: only T1 results reproduce, so only they can be cached."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import sys
import threading
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator, Iterable, Iterator

import chess
import chess.engine

from .winjob import bind_to_server_lifetime, kill_pids

log = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parents[3]

KNOWN_ENGINE = Path("stockfish") / "stockfish" / "stockfish-windows-x86-64-universal.exe"


def find_engine() -> Path:
    """First stockfish executable under tools/ (keep one build there). Candidates are sorted because rglob order is
    file-system dependent; off Windows `stockfish` also matches the folder, so only files count."""
    tools = REPO / "tools"
    if (tools / KNOWN_ENGINE).is_file():
        return tools / KNOWN_ENGINE
    exe = next((p for p in sorted(tools.rglob("stockfish*.exe")) if p.is_file()), None)
    if exe is None:
        exe = next((p for p in sorted(tools.rglob("stockfish")) if p.is_file()), None)
    if exe is None:
        raise FileNotFoundError("No stockfish executable found under tools/.")
    return exe


def custom_engine(path: str | None) -> Path | None:
    """The Settings › Engine path when it is an absolute path to an existing file. None means the bundled engine
    (nothing saved, or unusable and logged)."""
    if not path:
        return None
    exe = Path(path)
    if not exe.is_absolute():
        log.warning("The saved engine path is not absolute (%s). Using the bundled engine.", path)
        return None
    if not exe.is_file():
        log.warning("The saved engine was not found (%s). Using the bundled engine.", path)
        return None
    return exe


def engine_fingerprint(exe: Path) -> str:
    """Cache-key identifier: a content hash, since a file named 'universal' can be a bmi2 build."""
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()[:12]
    return f"sf-{digest}"


KEY_HASH_MB = 256
"""The Hash size (MB) an `engine_id` without suffix stands for. Do not change it, even if
`settings.DEFAULT_HASH_MB` does: stored rows were measured with 256."""


def pool_engine_id(fingerprint: str, threads: int, hash_mb: int) -> str:
    """Content hash + `/T{threads}`, plus `/H{mb}` unless Hash is `KEY_HASH_MB` (Hash changes TT behaviour, so
    results differ even at the same node budget)."""
    ident = f"{fingerprint}/T{threads}"
    if hash_mb != KEY_HASH_MB:
        ident += f"/H{hash_mb}"
    return ident


# Limits

class LimitError(ValueError):
    """A Limit without a time cap."""


class EngineHung(chess.engine.EngineTerminatedError):
    """No answer within the time cap + `WAIT_MARGIN_S`; the engine has been killed. Caught by `EngineTerminatedError`
    handlers."""


WAIT_MARGIN_S = 5.0
"""Python-side margin (s) on top of the time cap; no `bestmove` after cap + this means the engine is stuck."""

KILL_GRACE_S = 2.0
"""Seconds after a kill until python-chess raises `EngineTerminatedError`."""

SPAWN_TIMEOUT_S = 20.0


def build_limit(*, nodes: int | None = None, depth: int | None = None, time_s: float) -> chess.engine.Limit:
    """The only way to build a Limit. `time=` becomes UCI `movetime` (engine-side cap); async `Protocol.analyse()` has
    no Python-side timeout, so `EngineHandle.analyse()`/`stream()` cut a stuck engine at `Budget.wait_s`."""
    if time_s is None or time_s <= 0:
        raise LimitError("Every Limit needs a positive time_s cap.")
    if nodes is None and depth is None:
        raise LimitError("One of nodes or depth is required.")
    return chess.engine.Limit(nodes=nodes, depth=depth, time=time_s)


@dataclass(frozen=True)
class Budget:
    """One search budget; part of the cache key."""
    name: str
    nodes: int | None
    depth: int | None
    time_s: float
    multipv: int

    @property
    def limit(self) -> chess.engine.Limit:
        return build_limit(nodes=self.nodes, depth=self.depth, time_s=self.time_s)

    @property
    def wait_s(self) -> float:
        return self.time_s + WAIT_MARGIN_S

    @property
    def key(self) -> str:
        if self.nodes is not None and self.depth is not None:
            # Depth goes in the key too, or a shallow depth=8 result would pollute the depth-less budget's rows.
            kind = f"n{self.nodes}/d{self.depth}"
        else:
            kind = f"n{self.nodes}" if self.nodes is not None else f"d{self.depth}"
        return f"{kind}/t{self.time_s:g}/mpv{self.multipv}"

    @property
    def cache_keys(self) -> tuple[str, ...]:
        return shared_budget_keys(self.key)

    @property
    def flight_key(self) -> str:
        """Budget part of the `cache.Flight` key; equal for budgets that share results."""
        return ",".join(sorted(self.cache_keys))


# Measured: T1 nodes=800k takes 0.78 s per search.
BUDGETS = {
    "base": Budget("base", nodes=800_000, depth=None, time_s=15.0, multipv=3),
    # Same node budget as base, only the time cap differs; the cache is shared on read (`SHARED_BUDGETS`).
    "chat": Budget("chat", nodes=800_000, depth=None, time_s=10.0, multipv=3),
    "threat": Budget("threat", nodes=150_000, depth=None, time_s=5.0, multipv=1),
    "screen": Budget("screen", nodes=300_000, depth=None, time_s=7.0, multipv=3),
    # A depth budget, not nodes: a node budget stops mid-iteration and cut the PV to 2 plies in 38% of results, so
    # `motifs.explain_line` (8-ply window) abstains. Depth 16 finishes its iteration (measured: 3 of 300 cut that short).
    "style_deep": Budget("style_deep", nodes=None, depth=16, time_s=3.0, multipv=1),
}


SHARED_BUDGETS = ("base", "chat")
"""Only these two share cached reads and `Budget.flight_key`; writes use the own key.
They differ only in the time cap, and stored rows always used the whole node budget, so results are identical
(measured: 418 of 418 positions matched). Known gap: repetition history is not in the cache key."""


def _share_groups() -> dict[str, tuple[str, ...]]:
    named = [BUDGETS[name] for name in SHARED_BUDGETS]
    groups: dict[str, tuple[str, ...]] = {}
    for budget in named:
        shape = (budget.nodes, budget.depth, budget.multipv)
        # Only same-shaped budgets group, so changing base's node budget alone turns sharing off.
        same = [b.key for b in named if (b.nodes, b.depth, b.multipv) == shape and b.key != budget.key]
        groups[budget.key] = (budget.key, *same)
    return groups


_SHARE_GROUPS = _share_groups()


def shared_budget_keys(budget_key: str) -> tuple[str, ...]:
    """Keys readable as `budget_key`'s result, own key first; just `(budget_key,)` outside `SHARED_BUDGETS`."""
    return _SHARE_GROUPS.get(budget_key, (budget_key,))


# Event loop

class EngineLoop:
    """Runs the engine-only loop on a dedicated thread; one per process."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="engine-loop", daemon=True)
        self._thread.start()
        if not self._ready.wait(10.0):
            raise RuntimeError("The engine loop did not start within 10 s.")

    def _run(self) -> None:
        if sys.platform == "win32":
            # The only loop that can open subprocesses on Windows.
            loop = asyncio.ProactorEventLoop()
        else:
            loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            finally:
                loop.close()

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            raise RuntimeError("The engine loop has not started yet.")
        return self._loop

    def submit(self, coro):
        """A future the calling loop can await; cancelling it cancels the engine-loop task down to UCI `stop`."""
        return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, self.loop))

    def run(self, coro, timeout: float | None = None):
        """Sync wait for an engine-loop coroutine. Giving up cancels it too, or it would keep starting engines."""
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return future.result(timeout)
        except BaseException:
            future.cancel()
            raise

    def stop(self) -> None:
        if self._loop is None:
            return
        self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._loop = None
        self._thread = None
        self._ready.clear()


# Handles and pools

@dataclass
class EngineHandle:
    index: int
    threads: int
    hash_mb: int
    transport: asyncio.SubprocessTransport
    protocol: chess.engine.UciProtocol
    pid: int | None = None
    searches: int = 0
    failures: int = 0
    killed: bool = False
    _starting: asyncio.Task | None = field(default=None, repr=False)
    """The last search's start phase (`_begin`); the next search waits for it."""

    @property
    def alive(self) -> bool:
        return not self.killed and not self.protocol.returncode.done()

    def kill(self) -> None:
        self.killed = True
        self._drop_start(self._starting)
        try:
            self.transport.kill()
        except Exception:  # noqa: BLE001 - ProcessLookupError if already dead
            pass
        try:
            self.transport.close()      # release the pipes now; `connection_lost` still arrives
        except Exception:  # noqa: BLE001
            pass

    def _drop_start(self, start: asyncio.Task | None) -> None:
        """Cancel a killed engine's start task, unless its command is still queued (NEW): `connection_lost` ends that
        one, and cancelling it early logs "failed after returning preliminary result"."""
        if start is None or start.done():
            return
        queued = getattr(self.protocol, "next_command", None)
        if queued is not None and queued.state == chess.engine.CommandState.NEW:
            return
        start.cancel()

    def _deadline_passed(self, wait_s: float) -> None:
        log.warning("Engine pid=%s did not exit within %g s; killing it.", self.pid, wait_s)
        self.kill()

    async def _begin(self, board: chess.Board, budget: Budget, *,
                     root_moves: list[chess.Move] | None = None) -> chess.engine.AnalysisResult:
        """Start a search in its own task, which cancellation does not cut: python-chess 1.11.2 cancelled before
        `readyok` sends `stop` before `go`, so the search then runs its whole budget. The task stops it right after
        `go` (`_stop_orphan`), and the next search waits for this start. A dead engine never resolves it (`dead`)."""
        dead = self.protocol.returncode
        previous = self._starting
        if previous is not None and not previous.done():
            await asyncio.wait({previous, dead}, return_when=asyncio.FIRST_COMPLETED)
            if not previous.done():
                # The engine died during that start and python-chess never resolves it: clean up here.
                previous.cancel()
        start = asyncio.ensure_future(self.protocol.analysis(
            board, budget.limit, multipv=budget.multipv, game=object(), root_moves=root_moves))
        self._starting = start
        try:
            await asyncio.wait({start, dead}, return_when=asyncio.FIRST_COMPLETED)
        except BaseException:
            # Cancelled: the start finishes and is stopped after `go` (`_stop_orphan`); a killed engine's is dropped.
            if self.killed:
                self._drop_start(start)
            start.add_done_callback(_stop_orphan)
            raise
        if start.done() and not start.cancelled():
            return start.result()
        start.cancel()
        raise chess.engine.EngineTerminatedError(f"The engine died before the search started (pid={self.pid}).")

    def _arm(self, wait_s: float) -> asyncio.TimerHandle:
        """Watchdog that kills the engine after `wait_s`. Killing must come first: cancelling first (`asyncio.timeout`)
        leaves `AnalysisResult._finished` cancelled, and when the engine then dies `returncode` is never filled."""
        return asyncio.get_running_loop().call_later(wait_s, self._deadline_passed, wait_s)

    async def analyse(self, board: chess.Board, budget: Budget, *,
                      root_moves: Iterable[chess.Move] | None = None):
        """One-off analysis with the hash isolated by `game=object()` (without it, reruns move the drop by a median
        0.023, so cached values would not reproduce). Not finished within `budget.wait_s`: the engine is killed and
        `EngineHung` raised."""
        self.searches += 1
        was_killed = self.killed
        watchdog = self._arm(budget.wait_s)

        async def run() -> list[chess.engine.InfoDict]:
            # As `Protocol.analyse()`, with `_begin` as the start.
            analysis = await self._begin(board, budget, root_moves=list(root_moves) if root_moves else None)
            with analysis:
                await analysis.wait()
            return analysis.multipv

        try:
            # Backstop for when killing does not resolve things; `timeout`, not `wait_for` (see `stream`).
            async with asyncio.timeout(budget.wait_s + KILL_GRACE_S):
                return await run()
        except (asyncio.TimeoutError, chess.engine.EngineTerminatedError):
            if was_killed or not self.killed:
                raise
            raise EngineHung(f"The engine did not answer within {budget.wait_s:g} s (pid={self.pid}).") from None
        finally:
            watchdog.cancel()

    @asynccontextmanager
    async def stream(self, board: chess.Board, budget: Budget):
        """Per-depth info live. Leaving the context sends UCI `stop`; still open after `budget.wait_s`, the watchdog
        kills the engine and `async for` ends with `EngineTerminatedError`."""
        self.searches += 1
        was_killed = self.killed
        watchdog = self._arm(budget.wait_s)
        try:
            try:
                # python-chess never resolves a start-phase engine that dies; `_begin` also waits on `returncode`, and
                # this deadline is the backstop. Not `wait_for`: in 3.11 it can swallow a cancellation that arrives as
                # the inner call finishes, and the consumer then runs the search to the end.
                async with asyncio.timeout(budget.wait_s + KILL_GRACE_S):
                    analysis = await self._begin(board, budget)
            except (asyncio.TimeoutError, chess.engine.EngineTerminatedError) as exc:
                if isinstance(exc, chess.engine.EngineTerminatedError) and (was_killed or not self.killed):
                    raise
                raise EngineHung(f"The engine did not start the search within {budget.wait_s:g} s (pid={self.pid}).") from None
            try:
                yield analysis
            finally:
                analysis.stop()
        finally:
            watchdog.cancel()

    async def close(self) -> None:
        try:
            await asyncio.wait_for(self.protocol.quit(), timeout=3.0)
        except Exception:  # noqa: BLE001 - on shutdown any failure moves on to the next step
            pass
        self.kill()


def _stop_orphan(start: asyncio.Task) -> None:
    """Stop the search that a start (`EngineHandle._begin`) whose waiter left has just begun."""
    if start.cancelled() or start.exception() is not None:
        return      # never started; reading the exception avoids a "never retrieved" log
    start.result().stop()


@dataclass
class PoolStats:
    name: str
    size: int
    available: int
    searches: int
    failures: int
    leases_waited: int
    engine_id: str
    threads: int
    hash_mb: int


class EnginePool:
    """Leases N engines exclusively: a second concurrent command silently kills the first (`CancelledError`)."""

    def __init__(self, name: str, size: int, *, loop: EngineLoop, exe: Path,
                 threads: int = 1, hash_mb: int = 256) -> None:
        self.name = name
        self.size = size
        self.threads = threads
        self.hash_mb = hash_mb
        self._loop = loop
        self._exe = exe
        self._queue: asyncio.Queue[EngineHandle] | None = None
        self._handles: list[EngineHandle] = []
        self._leases_waited = 0
        self._closing = False
        self.engine_id = pool_engine_id(engine_fingerprint(exe), threads, hash_mb)

    async def _spawn(self, index: int) -> EngineHandle:
        transport, protocol = await chess.engine.popen_uci(str(self._exe))
        try:
            # Only options the engine offers: python-chess refuses unknown ones and a user's engine may lack one.
            options = {"Threads": self.threads, "Hash": self.hash_mb}
            await protocol.configure({k: v for k, v in options.items() if k in protocol.options})
        except BaseException:
            # Nothing knows this process yet; kill it before it is orphaned.
            try:
                transport.kill()
            except Exception:  # noqa: BLE001
                pass
            raise
        pid = None
        try:
            pid = transport.get_pid()
        except Exception:  # noqa: BLE001
            pass
        bind_to_server_lifetime(pid)
        return EngineHandle(index=index, threads=self.threads, hash_mb=self.hash_mb,
                            transport=transport, protocol=protocol, pid=pid)

    async def _start_on_engine_loop(self) -> None:
        self._closing = False
        if self._queue is None:
            # Created once: a new queue after close() would strand leases waiting on the old one.
            self._queue = asyncio.Queue()
        for i in range(self.size):
            handle = await self._spawn(i)
            self._handles.append(handle)
            self._queue.put_nowait(handle)
        log.info("Engine pool %s: started %d (Threads=%d, Hash=%dMB)", self.name, self.size, self.threads, self.hash_mb)

    def start(self) -> None:
        """Blocking. On a failure midway, closes what was started."""
        try:
            self._loop.run(self._start_on_engine_loop(), timeout=60.0)
        except BaseException:
            self.close()
            raise

    @asynccontextmanager
    async def lease(self, *, timeout: float | None = None) -> AsyncIterator[EngineHandle]:
        """Lease one engine exclusively; runs on the engine loop (from the outer loop use `submit`). The handle always
        goes back, replaced if dead. After a cancelled search it can be lent at once: python-chess queues the next
        command until the old `bestmove`, and `wait_s` kills the engine if it never comes (start phase: `_begin`)."""
        assert self._queue is not None, "The pool has not been start()ed yet."
        if self._queue.empty():
            self._leases_waited += 1
        if timeout is None:
            handle = await self._queue.get()
        else:
            handle = await asyncio.wait_for(self._queue.get(), timeout=timeout)
        try:
            yield handle
        except chess.engine.EngineTerminatedError:
            handle.failures += 1
            raise
        finally:
            await self._give_back(handle)

    def _owns(self, handle: EngineHandle) -> bool:
        return any(h is handle for h in self._handles)

    async def _give_back(self, handle: EngineHandle) -> None:
        if self._closing or not self._owns(handle):
            return      # close() cleans up
        if handle.alive:
            self._queue.put_nowait(handle)
            return
        log.warning("Engine %s#%d died. Starting a new one.", self.name, handle.index)
        handle.kill()
        try:
            fresh = await asyncio.wait_for(self._spawn(handle.index), timeout=SPAWN_TIMEOUT_S)
        except BaseException as exc:
            # Keep the pool size: the dead handle returned makes the next lease retry.
            if not self._closing and self._owns(handle):
                self._queue.put_nowait(handle)
            if not isinstance(exc, Exception):
                raise
            log.warning("Could not restart engine %s#%d: %s", self.name, handle.index, exc)
            return
        if self._closing or not self._owns(handle):
            fresh.kill()    # close() started during the restart
            return
        self._handles[:] = [fresh if h is handle else h for h in self._handles]
        self._queue.put_nowait(fresh)

    def submit(self, make_coro, *, timeout: float | None = None):
        """Entry point for the outer loop: runs `make_coro(handle)` on the engine loop, awaitable from outside."""
        async def _run():
            async with self.lease(timeout=timeout) as handle:
                return await make_coro(handle)

        return self._loop.submit(_run())

    def stats(self) -> PoolStats:
        return PoolStats(
            name=self.name, size=self.size,
            available=self._queue.qsize() if self._queue else 0,
            searches=sum(h.searches for h in self._handles),
            failures=sum(h.failures for h in self._handles),
            leases_waited=self._leases_waited,
            engine_id=self.engine_id, threads=self.threads, hash_mb=self.hash_mb,
        )

    def pids(self) -> list[int]:
        return [h.pid for h in self._handles if h.pid]

    @property
    def engine_name(self) -> str | None:
        """The UCI `id name` from the handshake, or None."""
        for handle in self._handles:
            name = getattr(handle.protocol, "id", {}).get("name")
            if isinstance(name, str) and name.strip():
                return name.strip()
        return None

    async def _close_on_engine_loop(self) -> None:
        self._closing = True
        if self._queue is not None:
            # No closed handles in the queue.
            while not self._queue.empty():
                self._queue.get_nowait()
        for handle in list(self._handles):
            await handle.close()
            if handle.protocol.returncode.done():
                # Only engines whose exit is confirmed; close() kills the rest by pid.
                self._handles[:] = [h for h in self._handles if h is not handle]

    def close(self) -> None:
        """Dead engines are not restarted while closing. `kill_pids` only gets engines whose exit was not confirmed:
        `taskkill /T` on a reused pid could kill another process."""
        self._closing = True
        try:
            self._loop.run(self._close_on_engine_loop(), timeout=15.0)
        except Exception:  # noqa: BLE001
            log.warning("Engine pool %s did not shut down cleanly. Falling back to a forced kill.", self.name)
        kill_pids(self.pids())
        self._handles.clear()


@dataclass
class Engines:
    """Engine resources shared by the whole app, owned by the FastAPI lifespan."""
    loop: EngineLoop
    chat: EnginePool
    batch: EnginePool
    exe: Path
    engine_id: str = field(default="")
    custom: bool = False
    """True for the user's own engine, False for the bundled Stockfish."""
    name: str | None = None

    @classmethod
    def start(cls, *, chat_size: int = 2, batch_size: int = 4, hash_mb: int = 256,
              engine_path: str | None = None) -> "Engines":
        """Uses the saved engine when usable; one that is missing or fails to start falls back to the bundled one
        (logged). Read once: a changed choice applies on the next start."""
        exe = custom_engine(engine_path)
        if exe is not None:
            try:
                return cls._launch(exe, custom=True, chat_size=chat_size, batch_size=batch_size, hash_mb=hash_mb)
            except Exception:  # noqa: BLE001 - any failure of the user's engine falls back to the bundled one
                log.exception("The saved engine %s did not start. Using the bundled engine.", exe)
        return cls._launch(find_engine(), custom=False, chat_size=chat_size, batch_size=batch_size, hash_mb=hash_mb)

    @classmethod
    def _launch(cls, exe: Path, *, custom: bool, chat_size: int, batch_size: int, hash_mb: int) -> "Engines":
        loop = EngineLoop()
        loop.start()
        pools: list[EnginePool] = []
        try:
            chat = EnginePool("chat", chat_size, loop=loop, exe=exe, threads=1, hash_mb=hash_mb)
            pools.append(chat)
            batch = EnginePool("batch", batch_size, loop=loop, exe=exe, threads=1, hash_mb=hash_mb)
            pools.append(batch)
            chat.start()
            batch.start()
        except BaseException:
            # Half-started engines and the loop thread would be orphaned (`api/app.py` only sets engines=None).
            for pool in reversed(pools):
                pool.close()
            loop.stop()
            raise
        return cls(loop=loop, chat=chat, batch=batch, exe=exe, engine_id=chat.engine_id, custom=custom,
                   name=chat.engine_name)

    def close(self) -> None:
        """Pools first, the loop last, even when a pool raises (else the rest are orphaned)."""
        try:
            try:
                self.chat.close()
            finally:
                self.batch.close()
        finally:
            self.loop.stop()


@contextmanager
def standalone_pool(name: str, size: int, *, exe: Path | None = None, threads: int = 1,
                    hash_mb: int = 256) -> Iterator[tuple[EngineLoop, EnginePool]]:
    """A loop + pool for scripts and benches; closes pool → loop on exit (`loop.stop()` alone orphans engine
    processes). Without `exe`, `find_engine()` is used."""
    exe = find_engine() if exe is None else exe
    loop = EngineLoop()
    loop.start()
    try:
        pool = EnginePool(name, size, loop=loop, exe=exe, threads=threads, hash_mb=hash_mb)
    except BaseException:
        loop.stop()
        raise
    try:
        pool.start()
        yield loop, pool
    finally:
        try:
            pool.close()
        finally:
            loop.stop()

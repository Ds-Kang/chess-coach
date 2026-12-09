"""Engine result cache (the `evals` table) and the `Analysis`/`Line` shapes.
Cacheable because every search runs with `Threads=1` and fresh hash, so (pos_key, engine_id, budget_key,
root_moves_key) reproduces. `base` and `chat` read each other's rows; time-capped or cut searches are not stored.
The DB holds cp/mate from White's view; `Line.score` is from my point of view."""
from __future__ import annotations

import asyncio
import dataclasses
import functools
import json
import logging
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Iterable

import chess

from .chessutil import color_sign, pv_strings
from .engine_loop import Budget, EnginePool, shared_budget_keys
from .severity import pawns_from_cp_mate

log = logging.getLogger(__name__)

PV_MAX_PLIES = 12
"""Maximum stored PV length; enough for the line strip and drop analysis, keeps the JSON small."""

ENGINE_MAX_DEPTH = 245
"""Last depth at which Stockfish stops on its own (`MAX_PLY` 246 - 1); reaching it counts as complete
(`_short_of_budget`). Measured: every search that ended on its own was exactly 245, stopped ones reached at most 243."""


class CacheUnavailable(RuntimeError):
    """The DB is missing or cannot be opened; analysis must still work without the cache."""


# Keys

def pos_key(board: chess.Board) -> str:
    return " ".join(board.fen().split(" ")[:5])


def root_moves_key(moves: Iterable[chess.Move] | None) -> str:
    if not moves:
        return ""
    return ",".join(sorted(m.uci() for m in moves))


# Line / Analysis

@dataclass(frozen=True)
class Line:
    """One MultiPV line; `score` (pawns), `cp` and `mate` are from my point of view."""

    rank: int
    san: str
    uci: str
    cp: int | None
    mate: int | None
    score: float
    pv_san: list[str] = field(default_factory=list)
    pv_uci: list[str] = field(default_factory=list)
    depth: int | None = None
    """Depth at which the line was last measured; lower lines of a node-stopped search are one ply shallower
    (`recommend.stale_flags`). None in old cache rows."""

    def to_dict(self) -> dict:
        out = {
            "rank": self.rank, "san": self.san, "uci": self.uci,
            "cp": self.cp, "mate": self.mate, "score": round(self.score, 2),
            "pv_san": list(self.pv_san), "pv_uci": list(self.pv_uci),
        }
        if self.depth is not None:
            out["depth"] = self.depth
        return out


@dataclass
class Analysis:
    """`lines_white` is the stored form (White's view); `multipv` is flipped to `my_color`."""

    pos_key: str
    engine_id: str
    budget: str
    budget_key: str
    depth: int | None
    nodes: int | None
    time_ms: int | None
    exact: bool
    lines_white: list[dict]
    my_color: bool = chess.WHITE
    seldepth: int | None = None
    cached: bool = False
    root_moves_key: str = ""
    time_capped: bool = False
    truncated: bool = False

    @property
    def multipv(self) -> list[Line]:
        return [_line_from_white(row, self.my_color) for row in self.lines_white]

    @property
    def best(self) -> Line | None:
        lines = self.multipv
        return lines[0] if lines else None

    @property
    def score(self) -> float | None:
        best = self.best
        return None if best is None else best.score

    def for_color(self, my_color: bool) -> "Analysis":
        if my_color == self.my_color:
            return self
        clone = Analysis(**{**self.__dict__})
        clone.my_color = my_color
        return clone

    def to_dict(self) -> dict:
        return {
            "pos_key": self.pos_key,
            "engine_id": self.engine_id,
            "budget": self.budget,
            "budget_key": self.budget_key,
            "depth": self.depth,
            "seldepth": self.seldepth,
            "nodes": self.nodes,
            "time_ms": self.time_ms,
            "exact": bool(self.exact),
            "multipv": [line.to_dict() for line in self.multipv],
            "cached": bool(self.cached),
        }


def _pov_cp(cp_white: int | None, mate_white: int | None, my_color: bool) -> tuple[int | None, int | None, float]:
    """White-view (cp, mate) → my-view (cp, mate, score)."""
    sign = color_sign(my_color)
    if mate_white is not None:
        mate = sign * mate_white
        return None, mate, pawns_from_cp_mate(None, mate)
    if cp_white is None:
        return None, None, pawns_from_cp_mate(None, None)
    cp = sign * int(cp_white)
    return cp, None, pawns_from_cp_mate(cp, None)


def _line_from_white(row: dict, my_color: bool) -> Line:
    cp, mate, score = _pov_cp(row.get("cp_white"), row.get("mate_white"), my_color)
    return Line(
        rank=int(row.get("rank", 1)),
        san=row.get("san", ""),
        uci=row.get("uci", ""),
        cp=cp, mate=mate, score=score,
        pv_san=list(row.get("pv_san", [])),
        pv_uci=list(row.get("pv_uci", [])),
        depth=row["depth"] if isinstance(row.get("depth"), int) else None,
    )


def _lines_white(infos: Any, board: chess.Board) -> list[dict]:
    if isinstance(infos, dict):
        infos = [infos]
    rows: list[dict] = []
    for rank, info in enumerate(infos, 1):
        score = info.get("score")
        pv = info.get("pv") or []
        if score is None or not pv:
            continue
        white = score.white()
        mate_white = white.mate()
        cp_white = None if mate_white is not None else white.score(mate_score=1000)
        sans, ucis = pv_strings(board, pv, PV_MAX_PLIES)
        if not sans:
            continue
        row = {
            "rank": int(info.get("multipv", rank) or rank),
            "san": sans[0], "uci": ucis[0],
            "cp_white": cp_white, "mate_white": mate_white,
            "pv_san": sans, "pv_uci": ucis,
        }
        if isinstance(info.get("depth"), int):
            row["depth"] = int(info["depth"])
        rows.append(row)
    rows.sort(key=lambda r: r["rank"])
    for i, row in enumerate(rows, 1):
        row["rank"] = i
    return rows


def to_lines(infos: Any, board: chess.Board, my_color: bool) -> list[Line]:
    return [_line_from_white(row, my_color) for row in _lines_white(infos, board)]


def _has_bound(infos: Any) -> bool:
    """Conservative: python-chess merges info with `dict.update()`, so a `lowerbound` from an intermediate depth
    sticks and an exact result can get `exact=0`. Does not block caching."""
    if isinstance(infos, dict):
        infos = [infos]
    return any(info.get("lowerbound") or info.get("upperbound") for info in infos)


def _aggregate(infos: Any) -> tuple[int | None, int | None, int | None, float | None]:
    """(depth, seldepth, nodes, time_s): the maximum over MultiPV lines."""
    if isinstance(infos, dict):
        infos = [infos]
    def best_of(key):
        values = [info.get(key) for info in infos if info.get(key) is not None]
        return max(values) if values else None
    return best_of("depth"), best_of("seldepth"), best_of("nodes"), best_of("time")


def _short_of_budget(budget: Budget, depth: int | None, nodes: int | None) -> bool:
    """True when the search was cut by `stop`/`quit`/restart: it reached none of its limits (nodes >= 98% of the node
    budget, as complete runs end at 200,000-200,196 of 200k; depth >= the depth budget). `ENGINE_MAX_DEPTH` counts as
    complete (near a forced mate the engine stops there by itself)."""
    if depth is not None and depth >= ENGINE_MAX_DEPTH:
        return False
    reached = []
    if budget.nodes is not None and nodes is not None:
        reached.append(nodes >= budget.nodes * 0.98)
    if budget.depth is not None and depth is not None:
        reached.append(depth >= budget.depth)
    return bool(reached) and not any(reached)


def build_analysis(infos: Any,
                   board: chess.Board,
                   budget: Budget,
                   engine_id: str,
                   my_color: bool,
                   *,
                   elapsed_s: float | None = None,
                   rm_key: str = "") -> Analysis:
    depth, seldepth, nodes, time_s = _aggregate(infos)
    used_s = time_s if time_s is not None else (elapsed_s or 0.0)
    # Cut by movetime before using the node budget: not reproducible.
    capped = bool(budget.time_s) and used_s >= min(budget.time_s * 0.98, budget.time_s - 0.05)
    truncated = _short_of_budget(budget, depth, nodes)
    exact = (not capped) and (not truncated) and (not _has_bound(infos))
    return Analysis(
        pos_key=pos_key(board),
        engine_id=engine_id,
        budget=budget.name,
        budget_key=budget.key,
        depth=depth,
        seldepth=seldepth,
        nodes=nodes,
        time_ms=int(round(used_s * 1000)) if used_s else None,
        exact=exact,
        lines_white=_lines_white(infos, board),
        my_color=my_color,
        cached=False,
        root_moves_key=rm_key,
        time_capped=capped,
        truncated=truncated,
    )


# DB

def _resolve_conn(conn: sqlite3.Connection | None) -> sqlite3.Connection:
    """The given connection or a new one; a failed `db` import only raises `CacheUnavailable`."""
    if conn is not None:
        return conn
    try:
        from .. import db
    except Exception as exc:  # noqa: BLE001
        raise CacheUnavailable(f"chess_tutor.db is unavailable: {exc}") from exc
    return db.connect()


def _begin_immediate(conn: sqlite3.Connection) -> None:
    """`BEGIN IMMEDIATE` unless a transaction is already open."""
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        if "within a transaction" not in str(exc):
            raise


def get(pos_key_: str,
        engine_id: str,
        budget_key: str,
        root_moves_key_: str = "",
        *,
        my_color: bool = chess.WHITE,
        conn: sqlite3.Connection | None = None,
        budget_name: str = "") -> Analysis | None:
    """None when missing or the DB is unusable (never raises). Shared keys count; the own key's row wins."""
    try:
        cx = _resolve_conn(conn)
    except CacheUnavailable:
        return None
    keys = shared_budget_keys(budget_key)
    marks = ",".join("?" * len(keys))
    try:
        rows = cx.execute(
            "SELECT depth, seldepth, nodes, time_ms, exact, multipv_json FROM evals "
            f"WHERE pos_key=? AND engine_id=? AND root_moves_key=? AND budget_key IN ({marks}) "
            "ORDER BY budget_key=? DESC",
            (pos_key_, engine_id, root_moves_key_, *keys, budget_key),
        ).fetchall()
    except sqlite3.Error as exc:
        log.debug("evals lookup failed (ignored, going to the engine): %s", exc)
        return None
    # Own key's row first; if its JSON is broken, fall back to the shared row (as in `get_many`).
    for row in rows:
        analysis = _analysis_from_row(tuple(row), pos_key_, engine_id, budget_key, root_moves_key_,
                                      my_color=my_color, budget_name=budget_name)
        if analysis is not None:
            return analysis
    return None


def _analysis_from_row(row: tuple, pos_key_: str, engine_id: str, budget_key: str, root_moves_key_: str,
                       *, my_color: bool, budget_name: str) -> Analysis | None:
    """`row` = (depth, seldepth, nodes, time_ms, exact, multipv_json). None when the JSON is broken."""
    depth, seldepth, nodes, time_ms, exact, multipv_json = row[:6]
    try:
        lines_white = json.loads(multipv_json)
    except (TypeError, ValueError):
        return None
    return Analysis(
        pos_key=pos_key_, engine_id=engine_id, budget=budget_name or "cached",
        budget_key=budget_key, depth=depth, nodes=nodes, time_ms=time_ms,
        exact=bool(exact), lines_white=lines_white, my_color=my_color,
        seldepth=seldepth, cached=True, root_moves_key=root_moves_key_,
    )


GET_MANY_CHUNK = 500
"""Positions per query, below SQLite's bound-variable limit (999 in old builds)."""


def _select_many(columns: str, pos_keys: Iterable[str], engine_id: str, budget_key: str, root_moves_key_: str,
                 conn: sqlite3.Connection | None) -> list[tuple] | None:
    """Batch lookup over `budget_key` and its shared keys. None when the DB is unusable or the query fails."""
    keys = list(dict.fromkeys(pos_keys))
    if not keys:
        return []
    try:
        cx = _resolve_conn(conn)
    except CacheUnavailable:
        return None
    budget_keys = shared_budget_keys(budget_key)
    budget_marks = ",".join("?" * len(budget_keys))
    rows: list[tuple] = []
    for start in range(0, len(keys), GET_MANY_CHUNK):
        chunk = keys[start:start + GET_MANY_CHUNK]
        marks = ",".join("?" * len(chunk))
        try:
            rows.extend(tuple(row) for row in cx.execute(
                f"SELECT {columns} FROM evals "
                f"WHERE engine_id=? AND budget_key IN ({budget_marks}) AND root_moves_key=? "
                f"AND pos_key IN ({marks})",
                (engine_id, *budget_keys, root_moves_key_, *chunk),
            ).fetchall())
        except sqlite3.Error as exc:
            log.debug("evals batch lookup failed (ignored): %s", exc)
            return None
    return rows


def get_many(pos_keys: Iterable[str],
             engine_id: str,
             budget_key: str,
             root_moves_key_: str = "",
             *,
             my_color: bool = chess.WHITE,
             conn: sqlite3.Connection | None = None,
             budget_name: str = "") -> dict[str, Analysis]:
    """`get` for many positions: `{pos_key: Analysis}` for the hits; empty when the DB is unusable."""
    rows = _select_many("pos_key, budget_key, depth, seldepth, nodes, time_ms, exact, multipv_json",
                        pos_keys, engine_id, budget_key, root_moves_key_, conn)
    found: dict[str, Analysis] = {}
    for values in rows or ():
        key, row_budget = values[0], values[1]
        if key in found and row_budget != budget_key:
            continue                # the own key's row wins
        # Broken JSON in the own key's row (None) keeps the shared row already found.
        analysis = _analysis_from_row(values[2:], key, engine_id, budget_key, root_moves_key_,
                                      my_color=my_color, budget_name=budget_name)
        if analysis is not None:
            found[key] = analysis
    return found


def cached_keys(pos_keys: Iterable[str],
                engine_id: str,
                budget_key: str,
                root_moves_key_: str = "",
                *,
                conn: sqlite3.Connection | None = None) -> set[str]:
    """The cached `pos_keys`, without parsing JSON (broken rows count as present: fine for an estimate)."""
    return {values[0] for values in _select_many("pos_key", pos_keys, engine_id, budget_key,
                                                 root_moves_key_, conn) or ()}


def put(analysis: Analysis, *, conn: sqlite3.Connection | None = None) -> bool:
    """True when stored. Time-capped or cut searches are not written (not reproducible)."""
    if analysis.time_capped:
        log.debug("Not caching a search cut by the time cap: %s", analysis.pos_key)
        return False
    if getattr(analysis, "truncated", False):
        log.debug("Not caching a search that ended short of its budget: %s", analysis.pos_key)
        return False
    if not analysis.lines_white:
        return False
    try:
        cx = _resolve_conn(conn)
    except CacheUnavailable:
        return False
    payload = json.dumps(analysis.lines_white, ensure_ascii=False, separators=(",", ":"))
    try:
        _begin_immediate(cx)
        cx.execute(
            "INSERT OR REPLACE INTO evals "
            "(pos_key, engine_id, budget_key, root_moves_key, depth, seldepth, nodes, time_ms, "
            " exact, multipv_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (analysis.pos_key, analysis.engine_id, analysis.budget_key, analysis.root_moves_key,
             analysis.depth, analysis.seldepth, analysis.nodes, analysis.time_ms,
             1 if analysis.exact else 0, payload, int(time.time())),
        )
        cx.commit()
        return True
    except sqlite3.Error as exc:
        log.debug("evals store failed (ignored): %s", exc)
        try:
            cx.rollback()
        except sqlite3.Error:
            pass
        return False


# Single flight (one search per key)

class Flight:
    """One running search; calls wanting the same key wait for it instead of searching again.

    The last waiter to leave cancels the search (reaches UCI `stop`). Another pool's search is joined only once it
    has leased an engine (`started`), or an interactive call could wait minutes behind a batch queue.
    """

    def __init__(self, key: tuple, pool: Any, budget: Budget | None = None) -> None:
        self.key = key
        self.pool = pool
        self.budget = budget
        self.task: asyncio.Task | None = None
        self.started = False          # set from the engine loop thread; a single assignment is safe
        self.waiters = 0

    def mark_started(self) -> None:
        self.started = True

    def joinable_by(self, pool: Any) -> bool:
        if self.task is None or self.task.done():
            return False
        return self.pool is pool or self.started

    def join(self) -> None:
        self.waiters += 1

    def leave(self) -> None:
        self.waiters -= 1
        if self.waiters <= 0 and self.task is not None and not self.task.done():
            _drop_flight(self)
            self.task.cancel()

    async def result(self, my_color: bool, budget: Budget | None = None) -> Analysis:
        """A copy from `my_color`'s view; with `budget`, it carries that budget's name and key like a cache hit."""
        self.join()
        try:
            analysis = await asyncio.shield(self.task)
        finally:
            self.leave()
        if budget is not None and analysis.budget_key != budget.key:
            return dataclasses.replace(analysis, my_color=my_color, budget=budget.name, budget_key=budget.key)
        return dataclasses.replace(analysis, my_color=my_color)


_FLIGHTS: dict[tuple, dict[Any, Flight]] = {}
"""(loop, pos_key, engine_id, `Budget.flight_key`, root_moves_key) → {pool: search}. Slots are per pool: one slot per
key let a queued batch search (which chat cannot join) overwrite a running chat search."""


def _flight_key(board: chess.Board, engine_id: str, budget: Budget, rm_key: str, *, rerun: bool = False) -> tuple:
    """Slot is `Budget.flight_key`, so sharing budgets join each other. `rerun` uses a separate own-budget slot
    (`_rerun_after_cap`) that normal calls do not join."""
    slot = f"rerun:{budget.key}" if rerun else budget.flight_key
    return (asyncio.get_running_loop(), pos_key(board), engine_id, slot, rm_key)


def _drop_flight(flight: Flight) -> None:
    slots = _FLIGHTS.get(flight.key)
    if slots is None or slots.get(flight.pool) is not flight:
        return
    del slots[flight.pool]
    if not slots:
        del _FLIGHTS[flight.key]


def find_flight(pool: Any, board: chess.Board, budget: Budget, rm_key: str = "", *,
                rerun: bool = False) -> Flight | None:
    """A running search this pool may join: its own pool's first, else another pool's that already leased an engine."""
    slots = _FLIGHTS.get(_flight_key(board, pool.engine_id, budget, rm_key, rerun=rerun))
    if not slots:
        return None
    same = slots.get(pool)
    if same is not None and same.joinable_by(pool):
        return same
    return next((f for f in slots.values() if f is not same and f.joinable_by(pool)), None)


def open_flight(pool: Any, board: chess.Board, budget: Budget, rm_key: str,
                search: Callable[[Flight], Awaitable[Analysis]], *, rerun: bool = False) -> Flight:
    """Register and start a search; `search(flight)` must call `flight.mark_started()` right after leasing."""
    key = _flight_key(board, pool.engine_id, budget, rm_key, rerun=rerun)
    flight = Flight(key, pool, budget)
    flight.task = asyncio.ensure_future(search(flight))
    flight.task.add_done_callback(lambda _t: _drop_flight(flight))
    _FLIGHTS.setdefault(key, {})[pool] = flight
    return flight


def flights_in_progress() -> int:
    return sum(1 for slots in _FLIGHTS.values() for f in slots.values()
               if f.task is not None and not f.task.done())


# Engine + cache

async def analyse_cached(pool: EnginePool,
                         board: chess.Board,
                         budget: Budget,
                         my_color: bool,
                         *,
                         root_moves: Iterable[chess.Move] | None = None,
                         conn: sqlite3.Connection | None = None,
                         timeout: float | None = None,
                         use_cache: bool = True,
                         store: bool = True) -> Analysis:
    """Cache lookup → engine on a miss → store. The engine is touched only via `EnginePool.submit()` (two commands on
    one engine silently kill the first). Cache DB calls run in a thread (`BEGIN IMMEDIATE` waits up to 5 s for the
    lock); a passed-in `conn` is bound to its thread, so it is called directly. `use_cache=False` skips the recheck."""
    rm = list(root_moves) if root_moves else None
    rm_key = root_moves_key(rm)
    key = pos_key(board)
    caller = asyncio.get_running_loop()
    lookup = functools.partial(get, key, pool.engine_id, budget.key, rm_key,
                               my_color=my_color, conn=conn, budget_name=budget.name)

    async def _lookup() -> Analysis | None:
        return await asyncio.to_thread(lookup) if conn is None else lookup()

    async def _recheck() -> Analysis | None:
        # Runs on the engine loop right after the lease: a search queued behind another may already be cached
        # (measured: duplicate 800k-node searches dropped from 38 to 7 per game).
        return await lookup_after_lease(lookup, on_loop=None if conn is None else caller)

    async def search(flight: Flight | None, *, recheck: bool = True) -> Analysis:
        if flight is not None:
            # An earlier search may have stored its result and left the registry just before this call looked.
            hit = await _lookup()
            if hit is not None:
                return hit

        async def run(handle):
            if flight is not None:
                flight.mark_started()
            if recheck:
                hit = await _recheck()
                if hit is not None:
                    return hit
            return await handle.analyse(board, budget, root_moves=rm)

        started = time.perf_counter()
        infos = await pool.submit(run, timeout=timeout)
        if isinstance(infos, Analysis):
            return infos
        elapsed = time.perf_counter() - started
        analysis = build_analysis(infos, board, budget, pool.engine_id, my_color,
                                  elapsed_s=elapsed, rm_key=rm_key)
        if store:
            if conn is None:
                await asyncio.to_thread(put, analysis)
            else:
                put(analysis, conn=conn)
        return analysis

    if not (use_cache and store):
        # Cache-bypassing calls neither join nor host other searches.
        if use_cache:
            hit = await _lookup()
            if hit is not None:
                return hit
        return await search(None, recheck=use_cache)

    # Join a search already running for this key without looking at the cache.
    flight = find_flight(pool, board, budget, rm_key)
    if flight is None:
        hit = await _lookup()
        if hit is not None:
            return hit
        # Someone may have started the same search while the lookup ran in a thread.
        flight = find_flight(pool, board, budget, rm_key)
        if flight is None:
            flight = open_flight(pool, board, budget, rm_key, search)
    analysis = await flight.result(my_color, budget)
    if _rerun_after_cap(flight, analysis, budget):
        # Joined a shorter-cap search (chat t10) that hit its cap: search again with this budget's cap (base t15).
        rerun = find_flight(pool, board, budget, rm_key, rerun=True)
        if rerun is None:
            rerun = open_flight(pool, board, budget, rm_key, search, rerun=True)
        return await rerun.result(my_color, budget)
    return analysis


async def _call_on(loop: asyncio.AbstractEventLoop, fn: Callable[[], Any]) -> Any:
    """Call `fn()` on `loop`'s thread and wait (directly when already on it); cancellation propagates both ways."""
    if asyncio.get_running_loop() is loop:
        return fn()

    async def call() -> Any:
        return fn()

    return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(call(), loop))


async def lookup_after_lease(lookup: Callable[[], Analysis | None], *,
                             on_loop: asyncio.AbstractEventLoop | None = None) -> Analysis | None:
    """Cache lookup right after leasing the engine; a failure counts as a miss. With `on_loop` it runs on that loop's
    thread (a passed-in connection is thread-bound). Shared with `api.analysis._stream_analysis`."""
    try:
        if on_loop is None:
            return await asyncio.to_thread(lookup)
        return await _call_on(on_loop, lookup)
    except Exception as exc:  # noqa: BLE001 - the lookup is a bonus; on failure the search still answers
        log.debug("Cache lookup after leasing the engine failed (ignored, searching): %s", exc)
        return None


def _rerun_after_cap(flight: Flight, analysis: Analysis, budget: Budget) -> bool:
    """True when the joined search was cut by someone else's shorter time cap (the reverse is not re-searched)."""
    opener = flight.budget
    return bool(analysis.time_capped) and opener is not None and budget.time_s > opener.time_s


__all__ = [
    "Analysis", "Line", "CacheUnavailable", "PV_MAX_PLIES",
    "pos_key", "root_moves_key", "to_lines", "build_analysis",
    "get", "get_many", "cached_keys", "put", "analyse_cached", "lookup_after_lease",
    "Flight", "find_flight", "open_flight", "flights_in_progress",
]

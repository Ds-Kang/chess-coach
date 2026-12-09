"""Playstyle deep analysis: on user request, re-measures my moves in the last N games with the engine.

Per game: positions before and after each of my moves are measured (cache and single flight reused, so cancelling
and restarting continues where it stopped), judged like the base pass, and bad moves get motifs. Rows and the
completion mark are written in one transaction. Runs on the batch pool only; `shutdown()` goes before closing pools.
"""
from __future__ import annotations

import asyncio
import collections
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Collection, Sequence

import chess

from ..analysis import cache
from ..analysis.book import is_standard_board
from ..analysis.gamefacts import GameFacts, game_facts
from ..analysis.engine_loop import BUDGETS, Budget, Engines
from ..analysis.factsheet import tactics_section
from ..analysis.motifs import WINDOW
from ..analysis.severity import BAD_LABELS, Judgement
from ..importers import plies_of, start_board_of
from ..importers.model import parse_time_control
from ..jobs.runner import cancel_and_wait, judge_played
from . import rules
from .deep_db import (
    PLAN_VERSION,
    STYLE_DEEP_VERSION,
    candidates,
    done_ids,
    fetch_rows,
    load_games,
    load_keys,
    measured_ids,
    store_key_rows,
    write_game,
)
from .extract import PHASES, phase_index
from .indexer import finish_then_raise

log = logging.getLogger(__name__)

BUDGET_NAME = "style_deep"

DEEP_WORKERS = 2
"""Positions measured at once (same cap as the prewarm's `PREWARM_WORKERS`)."""

SECONDS_PER_POSITION = 0.18
"""Seconds per position per engine at depth 16 (measured: 0.184)."""

RECLASSIFY_SECONDS_PER_GAME = 0.115
"""Seconds to reclassify one game without engine searches (measured: about 0.11)."""

GAME_CHOICES = (50, 100, 200)

ERROR_LABELS = BAD_LABELS

LIVE_STATES = ("queued", "running")

def budget() -> Budget:
    """Built only through `BUDGETS`/`build_limit` (engine loop rule)."""
    return BUDGETS[BUDGET_NAME]


@dataclass
class GamePlan:
    game_id: str
    boards: list[chess.Board]
    moves: list[chess.Move]
    owner_moves: list[int]
    """Indices i of my moves (ply i+1); position i is before the move, i+1 after."""
    positions: list[int]
    """Position indices to measure, ascending, without finished positions."""
    clock_states: dict[int, str | None]
    standard_start: bool
    facts: GameFacts
    pos_keys: dict[int, str] = field(default_factory=dict)
    my_color: str | None = None

    def judge_rules(self, ply: int) -> dict[str, str | None]:
        return self.facts.judge_rules(ply)

    def is_terminal(self, k: int) -> bool:
        return self.facts.is_terminal(k)

    def keys(self) -> list[str]:
        return [self.pos_keys[i] for i in self.positions]


def clock_states(plies: Sequence[Any], boards: Sequence[chess.Board], owner: bool,
                 base: int | None) -> dict[int, str | None]:
    """My move index → `rules.CLOCK_LOW`/`CLOCK_OK`; all None without clocks or base time.

    Uses the clock before the move (after my previous move), unlike `extract.py`'s clock after the move.
    """
    out: dict[int, str | None] = {}
    has_clock = bool(base) and any(getattr(p, "clock_s", None) is not None for p in plies)
    last: dict[bool, float | None] = {chess.WHITE: base, chess.BLACK: base} if has_clock else {}
    for i, item in enumerate(plies[: len(boards) - 1]):
        side = boards[i].turn
        if side == owner:
            prev = last.get(side)
            low = prev is not None and prev < rules.TIME_TROUBLE_SHARE * base
            out[i] = None if prev is None else (rules.CLOCK_LOW if low else rules.CLOCK_OK)
        if has_clock and item.clock_s is not None:
            last[side] = item.clock_s
    return out


def plan_game(row: dict) -> GamePlan:
    """**Sync**. Game row → positions to measure (only as far as broken moves replay)."""
    owner = chess.WHITE if row.get("my_color") == "white" else chess.BLACK
    plies = plies_of(row)
    start = start_board_of(row)
    facts = game_facts(row, plies, start)
    boards, moves = list(facts.boards), list(facts.moves)
    owner_moves = [i for i in range(len(moves)) if boards[i].turn == owner]
    wanted = sorted({j for i in owner_moves for j in (i, i + 1)})
    positions = [j for j in wanted if not facts.is_terminal(j)]
    base, _inc = parse_time_control(row.get("time_control"))
    return GamePlan(game_id=row["id"], boards=boards, moves=moves,
                    owner_moves=owner_moves, positions=positions,
                    clock_states=clock_states(plies, boards, owner, base),
                    standard_start=is_standard_board(start),
                    pos_keys={i: cache.pos_key(boards[i]) for i in positions}, my_color=row.get("my_color"),
                    facts=facts)


def code_of(item: dict | None) -> str | None:
    """`tactics.refutation`/`missed` → motif name, abstention reason, or None if not measured."""
    if not isinstance(item, dict):
        return None
    motif = item.get("motif")
    if motif and motif != "none":
        return str(motif)
    why = item.get("why")
    return str(why) if why else None


SHORT_LINE = "short_line"
"""`no_material` on a line shorter than the window: a truncated PV must not count as "no material changed hands"."""


def line_code(item: dict | None) -> str | None:
    code = code_of(item)
    if code == "no_material" and isinstance(item, dict) and (item.get("line_plies") or 0) < WINDOW:
        return SHORT_LINE
    return code


def _compact(item: dict | None) -> dict | None:
    if not isinstance(item, dict):
        return None
    keep = ("motif", "why", "gain", "line_plies", "exchanged", "key_ply", "move_san", "target_squares",
            "target_pieces", "captured", "sub", "mate_in", "material_gap")
    return {k: item[k] for k in keep if k in item and item[k] is not None}


def classify_move(plan: GamePlan, i: int, before: cache.Analysis | None,
                  after: cache.Analysis | None) -> dict:
    """One `style_deep` row; `label` is None when the move could not be measured."""
    board_before, board_after, move = plan.boards[i], plan.boards[i + 1], plan.moves[i]
    row: dict[str, Any] = {
        "ply": i + 1, "label": None, "drop": None, "motif_refutation": None, "motif_missed": None,
        "subtype": None, "phase": PHASES[phase_index(board_before)], "clock_state": plan.clock_states.get(i),
        "detail": {"san": board_before.san(move)},
    }
    terminal = plan.is_terminal(i + 1)
    if before is None or (after is None and not terminal):
        return row
    verdict: Judgement | None = judge_played(board_before=board_before, move=move, board_after=board_after,
                                             before=before, after=None if terminal else after,
                                             standard_start=plan.standard_start, **plan.judge_rules(i + 1))
    if verdict is None:
        return row
    row["label"] = verdict.label
    row["drop"] = round(verdict.drop, 2)
    if verdict.label not in ERROR_LABELS or verdict.in_best_set:
        return row
    mover = board_before.turn
    # A drop from an allowed draw comes from the opponent's claim, so the line after the move is no refutation.
    refuted = terminal or after is None or verdict.allowed_draw is not None
    try:
        tactics = tactics_section(board_before, mover, before.for_color(mover), move,
                                  None if refuted else after.for_color(mover), verdict, [])
    except Exception as exc:  # noqa: BLE001 - if one classifier fails, keep the judgement and stay silent on motifs
        log.warning("Deep analysis motif classification failed (%s ply %d): %s", plan.game_id, i + 1, exc)
        row["detail"]["tactics_error"] = type(exc).__name__
        return row
    ref, missed = tactics.get("refutation"), tactics.get("missed")
    row["motif_refutation"] = line_code(ref)
    row["motif_missed"] = line_code(missed)
    if isinstance(ref, dict) and ref.get("motif") == "hanging":
        row["subtype"] = ref.get("sub")
    row["detail"].update({"ref": _compact(ref), "missed": _compact(missed)})
    return row


def classify_game(plan: GamePlan, analyses: dict[int, cache.Analysis | None]) -> list[dict]:
    """**Sync**. Rows for all my moves; `analyses` is position index → result (None on failure, absent if finished)."""
    return [classify_move(plan, i, analyses.get(i), analyses.get(i + 1)) for i in plan.owner_moves]


def plan_keys(row: dict) -> tuple[str, str | None, list[str]]:
    """**Sync**. Game row → `(game_id, my_color, de-duplicated `GamePlan.keys()`)`."""
    plan = plan_game(row)
    return plan.game_id, plan.my_color, list(dict.fromkeys(plan.keys()))


def store_keys(plans: Sequence[GamePlan]) -> None:
    """**Sync**. Stores planned games' position keys."""
    store_key_rows([(p.game_id, p.my_color, p.keys()) for p in plans])


def estimate(time_class: str, budget_key: str, picked: Sequence[dict] | None = None, *,
             engine_id: str | None = None, to_fill: list[str] | None = None,
             skip_fill: Collection[str] = ()) -> dict:
    """**Sync**. Per selectable game count `{requested, games, todo, positions, searches, seconds, pending, kind}`,
    plus `eligible` and `pending` (games whose keys are still being built).

    `searches` = distinct positions not in this budget's cache (all positions without `engine_id`). Keys come from
    `style_deep_keys`; games without usable keys count by ply total and, if measured earlier, go to `to_fill` unless
    in `skip_fill`. No replaying here.
    """
    games = list(picked) if picked is not None else candidates(time_class)
    biggest = games[: max(GAME_CHOICES)]
    done = done_ids([g["game_id"] for g in biggest], budget_key)
    todo_ids = [g["game_id"] for g in biggest if g["game_id"] not in done]
    keys = load_keys(todo_ids)
    missing = [gid for gid in todo_ids if gid not in keys]
    stale: set[str] = set()
    if missing and engine_id:
        measured = measured_ids(missing, budget_key)
        stale = {gid for gid in missing if gid in measured and gid not in skip_fill}
        if to_fill is not None:
            to_fill.extend(gid for gid in missing if gid in stale)
    cached: set[str] = set()
    if engine_id:
        cached = cache.cached_keys((k for gid in todo_ids for k in keys.get(gid, ())), engine_id, budget_key)
    choices = []
    for n in GAME_CHOICES:
        part = biggest[:n]
        todo = [g for g in part if g["game_id"] not in done]
        seen: set[str] = set()
        positions = searches = 0
        for g in todo:
            game_keys = keys.get(g["game_id"])
            if game_keys is None:
                positions += g["plies"]
                searches += g["plies"]
                continue
            for key in game_keys:
                if key in seen:
                    continue
                seen.add(key)
                positions += 1
                searches += key not in cached
        search_s = searches * SECONDS_PER_POSITION / DEEP_WORKERS
        reclassify_s = len(todo) * RECLASSIFY_SECONDS_PER_GAME
        pending = any(g["game_id"] in stale for g in todo)
        kind = choice_kind(len(todo), searches, search_s, reclassify_s, pending=pending)
        if kind == "few_searches" and searches <= FEW_SEARCHES:
            # The few left after a version-only re-measure are positions that hit the cap and were never stored.
            search_s = searches * budget().time_s
        choices.append({"games": len(part), "requested": n, "todo": len(todo), "positions": positions,
                        "searches": searches, "seconds": round(search_s + reclassify_s), "pending": pending,
                        "kind": kind})
    return {"eligible": len(games), "choices": choices, "pending": len(stale)}


FEW_SEARCHES = 5
"""At most this many new searches counts as "mostly just reclassifying"."""


def choice_kind(todo: int, searches: int, search_s: float, reclassify_s: float, *, pending: bool = False) -> str:
    """Choice kind for the screen wording (`DEEP_COPY.choiceCost`): `done`, `pending`, `reclassify`, `few_searches`
    (searches ≤ `FEW_SEARCHES` or search time < reclassify time) or `search`."""
    if todo == 0:
        return "done"
    if pending:
        return "pending"
    if searches == 0:
        return "reclassify"
    if searches <= FEW_SEARCHES or search_s < reclassify_s:
        return "few_searches"
    return "search"


KEY_FILL_CHUNK = 10

KEY_FILL_MAX_TRIES = 3
"""Failures after which a game is given up for this process; otherwise `pending` never reaches 0."""

KEY_FILL_PAUSE_S = 0.03
"""Pause after replaying one game (about 9 ms holding the GIL), so concurrent requests are not starved."""


class KeyFiller:
    """Builds position keys of earlier-measured games in a background thread, one game at a time with a pause.

    Failing games go to `failed` and are not retried in this process. Newly requested games go to the queue front.
    `shutdown()` awaits the game being replayed and the pending write (threads cannot be stopped).
    """

    def __init__(self, *, chunk: int = KEY_FILL_CHUNK, pause_s: float = KEY_FILL_PAUSE_S) -> None:
        self.chunk = max(1, chunk)
        self.pause_s = max(0.0, pause_s)
        self._queue: dict[str, None] = {}
        self._inflight: set[str] = set()
        self.failed: set[str] = set()
        self._tries: dict[str, int] = {}
        self.filled = 0
        self.replayed = 0
        self.runs = 0
        self._task: asyncio.Task | None = None
        self._closed = False

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def pending(self) -> int:
        return len(self._queue) + len(self._inflight)

    def request(self, ids: Sequence[str]) -> bool:
        """Moves games to the queue front and starts the task if idle. True if newly started; no-op once closed."""
        if self._closed:
            return False
        first = dict.fromkeys(gid for gid in ids if gid not in self.failed and gid not in self._inflight)
        self._queue = {**first, **{gid: None for gid in self._queue if gid not in first}}
        if not self._queue or self.running:
            return False
        self.runs += 1
        self._task = asyncio.create_task(self._run(), name="style-deep-keys")
        return True

    async def wait(self) -> None:
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    async def shutdown(self) -> None:
        self._closed = True
        self._queue.clear()
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _run(self) -> None:
        try:
            while self._queue and not self._closed:
                batch = list(self._queue)[: self.chunk]
                for gid in batch:
                    self._queue.pop(gid, None)
                self._inflight.update(batch)
                try:
                    await self._fill(batch)
                finally:
                    self._inflight.difference_update(batch)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the next status query starts it again
            log.exception("Filling deep-analysis position keys stopped")

    def _tried(self, ids: Sequence[str]) -> None:
        for gid in ids:
            self._tries[gid] = self._tries.get(gid, 0) + 1
            if self._tries[gid] >= KEY_FILL_MAX_TRIES:
                self.failed.add(gid)

    async def _fill(self, batch: list[str]) -> None:
        try:
            rows = await asyncio.to_thread(_rows_to_fill, batch)
        except Exception as exc:  # noqa: BLE001 - the DB may be briefly locked; the next query hands it over again
            log.warning("Could not read a game to fill deep-analysis position keys: %s", exc)
            self._tried(batch)
            return
        batch = [gid for gid in batch if rows.get(gid) is not False]     # skip games that already have usable keys
        done: list[tuple[str, str | None, list[str]]] = []
        try:
            for gid in batch:
                row = rows.get(gid)
                if not row:
                    self.failed.add(gid)                       # no game row (deleted)
                    continue
                self.replayed += 1
                work = asyncio.ensure_future(asyncio.to_thread(plan_keys, row))
                try:
                    # Threads cannot be stopped: on cancellation, what finished is still written.
                    done.append(await finish_then_raise(work, on_result=done.append))
                except Exception as exc:  # noqa: BLE001 - only that game is counted by plies
                    self.failed.add(gid)
                    log.warning("Deep-analysis estimate planning failed (%s): %s", gid, exc)
                await asyncio.sleep(self.pause_s)
        finally:
            if done:
                # Await the write even when cancelled, so the DB is not closed mid-write.
                write = asyncio.ensure_future(asyncio.to_thread(store_key_rows, done))
                written = await finish_then_raise(write, on_result=self._add_filled)
                self.filled += written
                if written < len(done):
                    self._tried([gid for gid, _color, _keys in done])

    def _add_filled(self, count: int) -> None:
        self.filled += count


def _rows_to_fill(ids: Sequence[str]) -> dict[str, dict | bool | None]:
    """**Sync**. `ids` → game rows; `False` if keys already exist, `None` if the game has no row."""
    have = load_keys(ids)
    want = [gid for gid in ids if gid not in have]
    rows = fetch_rows(want) if want else {}
    return {gid: (False if gid in have else rows.get(gid)) for gid in ids}


@dataclass
class DeepJob:
    id: str
    time_class: str
    requested: int
    state: str = "queued"
    games_total: int = 0
    games_done: int = 0
    games_skipped: int = 0
    positions_total: int = 0
    positions_done: int = 0
    failed: int = 0
    """Positions that could not be measured; those moves stay unjudged until the next run."""
    games_failed: int = 0
    """Games not written because classification failed."""
    created_at: int = 0
    started_at: int | None = None
    finished_at: int | None = None
    error: str | None = None
    task: asyncio.Task | None = None
    remaining: set[str] = field(default_factory=set, repr=False)
    _t0: float = 0.0
    _t_end: float = 0.0
    _searching_since: float = 0.0

    @property
    def live(self) -> bool:
        return self.state in LIVE_STATES

    def mark(self, key: str) -> None:
        if key in self.remaining:
            self.remaining.discard(key)
            self.positions_done += 1

    def eta(self) -> tuple[float | None, str | None]:
        """(seconds left, basis): `measured` (this run's throughput, after 10 positions) or `prior` (constants, which
        also count reclassification of the remaining games)."""
        if self.state not in LIVE_STATES:
            return None, None
        left = len(self.remaining)
        if self.state == "queued":
            return round(left * SECONDS_PER_POSITION / DEEP_WORKERS, 1) if left else None, "prior"
        if self.positions_done >= 10 and self._searching_since:
            per = (time.perf_counter() - self._searching_since) / self.positions_done
            return round(left * per, 1), "measured"
        games_left = max(0, self.games_total - self.games_done - self.games_failed)
        return round(left * SECONDS_PER_POSITION / DEEP_WORKERS + games_left * RECLASSIFY_SECONDS_PER_GAME, 1), "prior"

    def row(self) -> dict:
        eta_s, basis = self.eta()
        return {
            "id": self.id, "time_class": self.time_class, "requested": self.requested, "state": self.state,
            "games_total": self.games_total, "games_done": self.games_done, "games_skipped": self.games_skipped,
            "positions_total": self.positions_total, "positions_done": self.positions_done, "failed": self.failed,
            "games_failed": self.games_failed,
            "created_at": self.created_at, "started_at": self.started_at, "finished_at": self.finished_at,
            "elapsed_s": round((self._t_end or time.perf_counter()) - self._t0, 1) if self._t0 else None,
            "eta_s": eta_s, "eta_basis": basis, "error": self.error,
        }


class DeepBusy(RuntimeError):
    """Another time class is already running."""


class DeepClosed(RuntimeError):
    """Shutdown has started."""


class DeepRunner:
    """One per app, created only when an engine is available."""

    def __init__(self, engines: Engines, *, workers: int = DEEP_WORKERS) -> None:
        self.engines = engines
        self.workers = max(1, workers)
        self._current: DeepJob | None = None
        self._closed = False
        self.keys = KeyFiller()

    @property
    def current(self) -> DeepJob | None:
        return self._current

    async def start(self, time_class: str, games: int) -> DeepJob:
        if self._closed:
            raise DeepClosed()
        cur = self._current
        if cur is not None and cur.live:
            if cur.time_class == time_class:
                return cur                               # same class: return the running job (any count)
            raise DeepBusy(cur.time_class)
        job = DeepJob(id=f"deep_{uuid.uuid4().hex[:12]}", time_class=time_class, requested=int(games),
                      created_at=int(time.time()))
        self._current = job                              # claim the slot before the first await
        job._t0 = time.perf_counter()
        job.task = asyncio.create_task(self._run(job), name=f"style_deep:{time_class}")
        return job

    async def cancel(self) -> DeepJob | None:
        job = self._current
        if job is None:
            return None
        task = job.task
        if task is not None and not task.done():
            await cancel_and_wait(task)
        return job

    async def shutdown(self) -> None:
        """Call **before** closing the pools; `start()` creates no tasks afterwards."""
        self._closed = True
        await self.keys.shutdown()
        job = self._current
        if job is not None and job.task is not None and not job.task.done():
            job.task.cancel()
            await asyncio.gather(job.task, return_exceptions=True)

    async def _run(self, job: DeepJob) -> None:
        pool = self.engines.batch
        spec = budget()
        try:
            picked, plans, cached = await _prepare(job.time_class, job.requested, spec.key, pool.engine_id)
            job.games_total = len(picked)
            job.games_skipped = job.games_done = len(picked) - len(plans)
            job.remaining = {key for plan in plans for key in plan.keys()} - cached
            job.positions_total = len(job.remaining)
            job.state = "running"
            job.started_at = int(time.time())
            job._searching_since = time.perf_counter()
            for plan in plans:
                analyses = await self._search(job, plan, pool, spec)
                try:
                    rows = await asyncio.to_thread(classify_game, plan, analyses)
                except Exception as exc:  # noqa: BLE001 - one failed game doesn't stop the rest (retried next run)
                    job.games_failed += 1
                    log.warning("Deep-analysis game classification failed (%s): %s", plan.game_id, exc, exc_info=True)
                    continue
                writing = asyncio.ensure_future(asyncio.to_thread(write_game, plan.game_id, rows, pool.engine_id,
                                                                  spec.key, plan.my_color))
                try:
                    await asyncio.shield(writing)
                except asyncio.CancelledError:
                    # A thread write cannot be stopped; `wait` (unlike `gather`) does not cancel it on repeated cancels.
                    while not writing.done():
                        try:
                            await asyncio.wait([writing])
                        except asyncio.CancelledError:
                            continue
                    raise
                job.games_done += 1
            job.state = "done"
        except asyncio.CancelledError:
            job.state = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001
            job.state = "failed"
            job.error = f"{type(exc).__name__}: {exc}"
            log.exception("Playstyle deep analysis failed")
        finally:
            job.finished_at = int(time.time())
            job._t_end = time.perf_counter()          # elapsed time stops for a finished job

    async def _search(self, job: DeepJob, plan: GamePlan, pool: Any, spec: Budget) -> dict[int, cache.Analysis | None]:
        """Failed positions are None."""
        queue = collections.deque(plan.positions)
        results: dict[int, cache.Analysis | None] = {}

        async def worker() -> None:
            while queue:
                index = queue.popleft()
                board = plan.boards[index]
                try:
                    results[index] = await cache.analyse_cached(pool, board, spec, chess.WHITE)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - one failed position doesn't stop the rest
                    results[index] = None
                    job.failed += 1
                    log.warning("Deep-analysis position failed (%s): %s", plan.game_id, exc)
                job.mark(plan.pos_keys[index])

        count = min(self.workers, len(queue))
        if count:
            async with asyncio.TaskGroup() as group:
                for _ in range(count):
                    group.create_task(worker())
        return results


PLAN_CHUNK = 5
"""Games planned per thread call, so the event loop is not starved by the GIL."""


def _pick(time_class: str, requested: int, budget_key: str) -> tuple[list[dict], list[dict]]:
    """**Sync**. (picked games, rows of those not fully measured yet, newest first)."""
    picked = candidates(time_class)[: max(0, int(requested))]
    ids = [g["game_id"] for g in picked]
    done = done_ids(ids, budget_key)
    rows = fetch_rows([gid for gid in ids if gid not in done])
    return picked, [rows[gid] for gid in ids if gid in rows]


async def _prepare(time_class: str, requested: int, budget_key: str,
                   engine_id: str) -> tuple[list[dict], list[GamePlan], set[str]]:
    """(picked games, plans of games still to measure, position keys already cached)."""
    picked, rows = await asyncio.to_thread(_pick, time_class, requested, budget_key)
    plans: list[GamePlan] = []
    for start in range(0, len(rows), PLAN_CHUNK):
        chunk = rows[start:start + PLAN_CHUNK]
        plans.extend(await asyncio.to_thread(lambda part=chunk: [plan_game(r) for r in part]))
        await asyncio.sleep(0.02)
    await asyncio.to_thread(store_keys, plans)        # so the next pre-start estimate can check the cache
    keys = list(dict.fromkeys(key for plan in plans for key in plan.keys()))
    cached = await asyncio.to_thread(cache.cached_keys, keys, engine_id, budget_key)
    return picked, plans, cached


__all__ = ["STYLE_DEEP_VERSION", "BUDGET_NAME", "DEEP_WORKERS", "SECONDS_PER_POSITION", "RECLASSIFY_SECONDS_PER_GAME",
           "GAME_CHOICES", "PLAN_VERSION", "plan_keys", "store_key_rows", "store_keys", "load_keys", "measured_ids",
           "KeyFiller", "KEY_FILL_CHUNK", "KEY_FILL_PAUSE_S", "KEY_FILL_MAX_TRIES", "FEW_SEARCHES", "choice_kind",
           "ERROR_LABELS", "GamePlan", "plan_game", "clock_states", "code_of", "classify_move", "classify_game",
           "write_game", "done_ids", "candidates", "load_games", "fetch_rows", "estimate", "DeepJob", "DeepRunner",
           "DeepBusy", "DeepClosed", "budget"]

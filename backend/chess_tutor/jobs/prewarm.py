"""Prewarms a game's main-line fact sheets on the `batch` pool (`POST /api/games/{game_id}/prewarm`), so stepping
through moves hits the `evals` cache. Ply N is built exactly like `/factsheet?ply=N` (same cache key); the viewer's
mistakes go first. One prewarm app-wide: starting another cancels the previous one, and `prioritize` moves plies the
viewer left behind to the front."""
from __future__ import annotations

import asyncio
import collections
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

import chess

from .. import db
from ..analysis.engine_loop import Engines
from ..analysis.factsheet import build_factsheet_async
from ..api.deps import budget_for, load_analyzable_row, node_from_row
from ..api.errors import ApiError
from ..api.games import MISTAKE_LABELS, first_mover_is_white, mover_is_white, preferred_rows, viewer_of
from ..importers import Ply, plies_of

log = logging.getLogger(__name__)

PREWARM_WORKERS = 2
"""Plies warmed at the same time = the cap on batch engines the prewarm uses at once."""

FRONT_MAX = 4
"""Cap on front slots (moves left behind); older ones return to their place in the plan, so fast stepping does
not push back the viewer's mistakes."""

PLAN_WORKERS = 1
"""Workers that follow the plan before the front; with all on the front an earlier mistake card slipped from 0.21 to
0.54 s (measured)."""

REUSE_STATES = ("queued", "running", "done")
"""States returned as is when the same game is requested again. Cancelled or failed ones are started again."""


@dataclass
class PrewarmHandle:
    game_id: str
    total: int
    state: str = "queued"
    done: int = 0
    failed: int = 0
    task: asyncio.Task | None = None
    order: tuple[int, ...] = ()
    """Plan order (`plan_order`). Plies pushed out of the front return to their place in this order."""
    front: collections.deque[int] = field(default_factory=collections.deque, repr=False)
    """Moves left behind, most recent first, up to `FRONT_MAX`."""
    rest: collections.deque[int] = field(init=False, repr=False)
    """The remaining plies not taken yet, in plan order."""

    def __post_init__(self) -> None:
        self.rest = collections.deque(self.order)
        self._rank = {ply: i for i, ply in enumerate(self.order)}

    def row(self) -> dict:
        return {"game_id": self.game_id, "state": self.state, "done": self.done, "total": self.total}

    @property
    def pending(self) -> list[int]:
        """Plies no worker has taken yet, in the order one worker would take them (front, then plan)."""
        return [*self.front, *self.rest]

    def take(self, *, plan_only: bool = False) -> int | None:
        """Takes the next ply off the waiting queue (None when empty). A `plan_only` worker follows the plan first and
        helps with the front only once the plan is empty."""
        first, second = (self.rest, self.front) if plan_only else (self.front, self.rest)
        if first:
            return first.popleft()
        if second:
            return second.popleft()
        return None

    def move_to_front(self, plies: Iterable[int], *, limit: int | None = None) -> list[int]:
        """Puts the still-waiting plies of `plies` at the front in the given order; returns the plies moved.
        The front holds up to `limit` (default `FRONT_MAX`); the overflow returns to its place in the plan. Plies not
        waiting (done, being measured, not in this game) are skipped."""
        limit = FRONT_MAX if limit is None else limit
        waiting = set(self.front) | set(self.rest)
        new = [ply for ply in dict.fromkeys(plies) if ply in waiting]
        if not new:
            return []
        lined = list(dict.fromkeys([*new, *self.front]))
        keep, spill = lined[:limit], lined[limit:]
        self.front = collections.deque(keep)
        moved = set(lined)
        back = [ply for ply in self.rest if ply not in moved] + spill
        self.rest = collections.deque(sorted(back, key=self._rank.__getitem__))
        kept = set(keep)
        return [ply for ply in new if ply in kept]


def plan_order(row: dict, plies: list[Ply], judgements: list[dict], engine_id: str | None = None) -> list[int]:
    """Order of plies to warm: the viewer's mistakes (ascending; the judgement `/judgements` shows for `engine_id`),
    then the rest from the start. `[0]` (the start position) when there are no moves."""
    total = len(plies)
    if total == 0:
        return [0]
    best = preferred_rows(judgements, key=lambda j: j["ply"], engine_id=engine_id)
    white_first = first_mover_is_white(row)
    viewer_white = viewer_of(row) == chess.WHITE
    mistakes = sorted(
        ply for ply, j in best.items()
        if 1 <= ply <= total and j.get("label") in MISTAKE_LABELS
        and mover_is_white(ply, white_first) == viewer_white
    )
    first = set(mistakes)
    return mistakes + [ply for ply in range(1, total + 1) if ply not in first]


def _plan(game_id: str, engine_id: str | None = None) -> tuple[dict, list[Ply], list[int]]:
    """Sync. Game row, plies and warm order. 404 if missing, 400 if not standard chess (as `/factsheet`)."""
    row = load_analyzable_row(game_id)
    plies = plies_of(row)
    judgements = db.query("SELECT ply, label, engine_id, budget_key FROM judgements WHERE game_id=?", (game_id,))
    return row, plies, plan_order(row, plies, judgements, engine_id)


class PrewarmRunner:
    """One for the whole app; the lifespan creates it only when an engine is available."""

    def __init__(self, engines: Engines, *, workers: int = PREWARM_WORKERS,
                 plan_workers: int | None = None) -> None:
        self.engines = engines
        self.workers = max(1, workers)
        self.plan_workers = max(0, PLAN_WORKERS if plan_workers is None else plan_workers)
        self._current: PrewarmHandle | None = None
        self._tasks: set[asyncio.Task] = set()       # every unfinished prewarm task (cancelled ones included)
        self._closed = False

    @property
    def current(self) -> PrewarmHandle | None:
        return self._current

    def _reusable(self, game_id: str) -> PrewarmHandle | None:
        cur = self._current
        if cur is not None and cur.game_id == game_id and cur.state in REUSE_STATES:
            return cur
        return None

    def _refuse_if_closed(self) -> None:
        if self._closed:
            # No new tasks once shutdown has started; they would keep running after the pools close.
            raise ApiError("shutting_down", "error.shutting_down", status=503)

    async def start(self, game_id: str) -> PrewarmHandle:
        self._refuse_if_closed()
        existing = self._reusable(game_id)
        if existing is not None:
            return existing
        row, plies, order = await asyncio.to_thread(_plan, game_id, self.engines.engine_id)
        # Shutdown may have finished while the plan was read (in a thread); then no task is created.
        self._refuse_if_closed()
        existing = self._reusable(game_id)
        if existing is not None:
            return existing
        previous = self._current
        handle = PrewarmHandle(game_id=game_id, total=len(order), order=tuple(order))
        self._current = handle                       # take the slot before the next await
        if previous is not None and previous.state in ("queued", "running"):
            # Even a still-`queued` displaced one ends at once, so A, B, A quickly does not leave B queued.
            previous.state = "cancelled"
        waits = [task for task in self._tasks if not task.done()]
        for task in waits:
            task.cancel()
        task = asyncio.create_task(self._run(handle, row, plies, order, waits),
                                   name=f"prewarm:{game_id}")
        handle.task = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return handle

    def prioritize(self, game_id: str, plies: Iterable[int]) -> list[int]:
        """Moves `plies` to the front if this game's prewarm is queued or running; returns the plies moved.
        `/factsheet` calls it for each main-line sheet cancelled because the client left."""
        cur = self._current
        if cur is None or cur.game_id != game_id or cur.state not in ("queued", "running"):
            return []
        return cur.move_to_front(plies)

    async def shutdown(self) -> None:
        """Lifespan shutdown, before the pools close. Marks closed first, so `start()` creates no tasks afterwards."""
        self._closed = True
        tasks = [task for task in self._tasks if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, handle: PrewarmHandle, row: dict, plies: list[Ply], order: list[int],
                   waits: list[asyncio.Task]) -> None:
        try:
            if waits:
                # Wait for every earlier task (`wait`, not `gather`, so cancelling this task leaves them alone); the
                # UCI `stop` of a cancelled search may still reach the engine a little later.
                await asyncio.wait(waits)
        except asyncio.CancelledError:
            handle.state = "cancelled"
            raise
        handle.state = "running"
        pool = self.engines.batch
        budget = budget_for("chat")                  # the `/factsheet` default budget
        count = min(self.workers, len(order))
        # At least one worker takes the front first (with a single worker, that one does).
        plan_only = min(self.plan_workers, count - 1)

        async def worker(follows_plan: bool) -> None:
            # Take from the handle every time: `prioritize()` can reorder the queue.
            while (ply := handle.take(plan_only=follows_plan)) is not None:
                try:
                    node = await asyncio.to_thread(node_from_row, row, handle.game_id, ply, "",
                                                   plies=plies)
                    # No overlap: one worker uses one engine (workers = concurrent searches).
                    await build_factsheet_async(pool, node.board_before, node.mover,
                                                played_move=node.played_move, budget=budget,
                                                context=node.context, overlap_threats=False)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - one failed ply does not stop the rest
                    handle.failed += 1
                    log.warning("Prewarm ply %d failed: %s", ply, exc)
                handle.done += 1

        try:
            async with asyncio.TaskGroup() as group:
                for i in range(count):
                    group.create_task(worker(i < plan_only))
            handle.state = "done"
        except asyncio.CancelledError:
            handle.state = "cancelled"
            raise
        except Exception:  # noqa: BLE001
            handle.state = "failed"
            log.exception("Prewarm failed: %s", handle.game_id)


__all__ = ["PrewarmRunner", "PrewarmHandle", "PREWARM_WORKERS", "FRONT_MAX", "PLAN_WORKERS", "plan_order"]

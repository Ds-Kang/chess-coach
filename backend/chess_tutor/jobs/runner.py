"""asyncio runner for a game's base pass: n+1 position searches (one ply's "after" is the next one's "before") launched
at once, with concurrency set by `EnginePool.lease()` (no extra semaphore). Each judged ply is written as it goes, so
interrupted work stays. A judgement's `my_color` is the mover's side: the owner's would mark opponent blunders `ok`."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable

import chess

from .. import db
from ..analysis import cache
from ..analysis.book import book_move, is_standard_board
from ..analysis.engine_loop import BUDGETS, Budget, Engines
from ..analysis.gamefacts import MOVER, binds_allowed_draw_cap, board_terminal, capped_value, game_facts
from ..analysis.severity import Judgement, judge_lines
from ..events import EventRing
from ..importers import plies_of, start_board_of
from . import eta as eta_rules
from .eta import PassEta, position_weight

log = logging.getLogger(__name__)

LIVE_STATES = ("queued", "running")
CANCEL_WAIT_S = 10.0


async def cancel_and_wait(task: asyncio.Task, timeout: float = CANCEL_WAIT_S) -> None:
    """Cancels `task` and waits up to `timeout` for it to end. `asyncio.wait` raises neither the task's cancellation nor
    its exception, but a cancellation of the caller still propagates (catching `CancelledError` here would swallow it).
    """
    task.cancel()
    await asyncio.wait({task}, timeout=timeout)


@dataclass
class JobHandle:
    id: str
    kind: str
    target: str | None
    params: dict
    state: str = "queued"
    done: int = 0
    total: int = 0
    created_at: int = 0
    started_at: int | None = None
    finished_at: int | None = None
    error: str | None = None
    ring: EventRing = field(default_factory=EventRing)
    task: asyncio.Task | None = None
    _t0: float = 0.0
    _eta: PassEta | None = None

    def row(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "target": self.target, "state": self.state,
            "done": self.done, "total": self.total, "created_at": self.created_at,
            "started_at": self.started_at, "finished_at": self.finished_at, "error": self.error,
        }

    def eta_s(self) -> list[float] | None:
        """[low, high] seconds (`jobs/eta.py`); None with too few samples (progress only)."""
        if self._eta is None or self.state != "running":
            return None
        return self._eta.eta(time.perf_counter())

    def snapshot(self) -> dict:
        return {"state": self.state, "done": self.done, "total": self.total,
                "started_at": self.started_at, "eta_s": self.eta_s()}

    def elapsed_s(self) -> float:
        return round(time.perf_counter() - self._t0, 3) if self._t0 else 0.0

    @property
    def live(self) -> bool:
        return self.state in LIVE_STATES


def _insert_job(handle: JobHandle) -> None:
    with db.write() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO jobs (id, kind, target, params_json, state, done, total, "
            "created_at, started_at, finished_at, error) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (handle.id, handle.kind, handle.target,
             json.dumps(handle.params, ensure_ascii=False),
             handle.state, handle.done, handle.total,
             handle.created_at, handle.started_at, handle.finished_at, handle.error),
        )


def _update_job(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    sets = ", ".join(f"{k}=?" for k in fields)
    with db.write() as conn:
        conn.execute(f"UPDATE jobs SET {sets} WHERE id=?", [*fields.values(), job_id])


JUDGEMENT_SQL = (
    'INSERT OR REPLACE INTO judgements (game_id, ply, engine_id, budget_key, score_before, '
    'score_after, mate_before, mate_after, "drop", label, near_threshold, best_san, played_san, '
    "played_rank, ok_moves_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)
"""`drop` is a SQLite reserved word and needs quotes. Scores are in pawns; the old win-chance columns stay NULL in new
rows (`jobs/rejudge.py` converts old rows)."""

LABEL_COLUMN = 9


def verdict_row(key: tuple, verdict: Judgement) -> tuple:
    """One judged `JUDGEMENT_SQL` row. `key` is `(game_id, ply, engine_id, budget_key)`."""
    return (
        *key,
        round(verdict.score_before, 2), round(verdict.score_after, 2),
        verdict.mate_before, verdict.mate_after, round(verdict.drop, 2),
        verdict.label, 1 if verdict.near_threshold else 0,
        verdict.best_san, verdict.played_san, verdict.played_rank,
        json.dumps(verdict.ok_moves, ensure_ascii=False),
    )


def unjudged_row(key: tuple, score_before: float | None, score_after: float | None, mate_before: int | None,
                 mate_after: int | None, played_san: str | None) -> tuple:
    return (*key, score_before, score_after, mate_before, mate_after, None, "unjudged", 0, None, played_san, None,
            "[]")


def _write_progress(job_id: str, done: int, judgement_row: tuple | None) -> None:
    """One judgement row + the progress count in one transaction. Never writes `state` or lowers `done`: a `to_thread`
    thread outlives task cancellation, so this write can arrive after the final state."""
    with db.write() as conn:
        if judgement_row is not None:
            conn.execute(JUDGEMENT_SQL, judgement_row)
        conn.execute("UPDATE jobs SET done=MAX(COALESCE(done, 0), ?) WHERE id=?", (done, job_id))


def _settle_unstarted(handle: JobHandle) -> None:
    """Task done callback. A task cancelled before its first step never runs `_run_game_pass`'s `finally`, so the job
    would stay `queued` and block its game: end it as cancelled here."""
    if not handle.live:
        return
    handle.state = "cancelled"
    handle.finished_at = int(time.time())
    handle.ring.publish("done", {"state": handle.state, "done": handle.done, "total": handle.total, "elapsed_s": 0.0})
    handle.ring.close()
    asyncio.get_running_loop().run_in_executor(None, _write_cancelled, handle.id, handle.finished_at)


def _write_cancelled(job_id: str, finished_at: int) -> None:
    try:
        _update_job(job_id, state="cancelled", finished_at=finished_at)
    except Exception:  # noqa: BLE001 - the startup cleanup marks a row left live as failed
        log.warning("Could not write the job's final state: %s", job_id)


def _orphaned_to_failed() -> int:
    """Marks `queued`/`running` jobs left behind by a dead process as failed. Once at startup."""
    from ..locales import message

    with db.write() as conn:
        cur = conn.execute(
            "UPDATE jobs SET state='failed', error=?, "
            "finished_at=? WHERE state IN ('queued','running')",
            (message("job.error.restarted"), int(time.time())),
        )
        return cur.rowcount or 0


class JobRunner:

    def __init__(self, engines: Engines) -> None:
        self.engines = engines
        self._jobs: dict[str, JobHandle] = {}

    def get(self, job_id: str) -> JobHandle | None:
        return self._jobs.get(job_id)

    def live_for(self, target: str) -> JobHandle | None:
        return next((h for h in self._jobs.values() if h.target == target and h.live), None)

    def all(self) -> list[JobHandle]:
        return list(self._jobs.values())

    async def fetch_row(self, job_id: str) -> dict | None:
        """The job row, from the DB if not in memory, so past jobs stay visible after a server restart."""
        handle = self.get(job_id)
        if handle is not None:
            return handle.row()
        row = await asyncio.to_thread(db.query_one, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if row is None:
            return None
        row.pop("params_json", None)
        return row

    @staticmethod
    async def recover() -> int:
        """Cleans up orphaned jobs once at boot. Static, so it works even without a runner (engine failed to start)."""
        try:
            return await asyncio.to_thread(_orphaned_to_failed)
        except Exception:  # noqa: BLE001 - a cleanup failure must not keep the server from starting
            log.warning("Orphan job cleanup failed", exc_info=True)
            return 0

    async def start_game_pass(self, game_id: str, budget_name: str = "base", *, auto: bool = False) -> JobHandle:
        """A live job for the game is returned as is (a manual request makes an automatic one manual). `auto` (the
        review page opened a game) cancels the live automatic passes of other games, so browsing does not pile passes
        up on the batch pool; manual passes are never cancelled that way."""
        existing = self.live_for(game_id)
        if existing is not None:
            if not auto:
                existing.params["auto"] = False
            return existing

        if auto:
            for other in self._jobs.values():
                if other.live and other.target != game_id and other.params.get("auto") and other.task is not None:
                    other.task.cancel()

        budget = BUDGETS.get(budget_name) or BUDGETS["base"]
        handle = JobHandle(
            id=f"job_{uuid.uuid4().hex[:12]}",
            kind="game_pass",
            target=game_id,
            params={"budget": budget.name, "budget_key": budget.key, "auto": auto},
            created_at=int(time.time()),
        )
        # Take the slot before the first await, or two concurrent requests both pass `live_for`. It is removed again on
        # failure, or a task-less 'queued' job would block this game forever.
        self._jobs[handle.id] = handle
        try:
            row, plies = await asyncio.to_thread(_load_game, game_id)
            handle.total = len(plies)
            await asyncio.to_thread(_insert_job, handle)
        except BaseException:
            self._jobs.pop(handle.id, None)
            raise
        handle.task = asyncio.create_task(self._run_game_pass(handle, row, plies, budget),
                                          name=f"game_pass:{game_id}")
        handle.task.add_done_callback(lambda _task: _settle_unstarted(handle))
        return handle

    async def cancel(self, job_id: str) -> str:
        handle = self.get(job_id)
        if handle is None:
            row = await self.fetch_row(job_id)
            return (row or {}).get("state", "unknown")
        if handle.task is not None and not handle.task.done():
            await cancel_and_wait(handle.task)
        return handle.state

    async def shutdown(self) -> None:
        for handle in list(self._jobs.values()):
            if handle.task is not None and not handle.task.done():
                handle.task.cancel()
        tasks = [h.task for h in self._jobs.values() if h.task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _run_game_pass(self, handle: JobHandle, row: dict, plies: list,
                             budget: Budget) -> None:
        pool = self.engines.batch
        engine_id = pool.engine_id
        handle.state = "running"
        handle.started_at = int(time.time())
        handle._t0 = time.perf_counter()
        handle.ring.publish("snapshot", handle.snapshot())
        await asyncio.to_thread(_update_job, handle.id, state="running",
                                started_at=handle.started_at, total=handle.total)

        start = start_board_of(row)
        standard_start = is_standard_board(start)
        # The game facts decide finished positions (mate, stalemate, claimed draw) and the draw cap of ply n-1.
        facts = game_facts(row, plies, start)
        boards, moves = list(facts.boards), list(facts.moves)
        n = len(moves)
        searches: list[asyncio.Task | None] = [None] * len(boards)
        for k, board in enumerate(boards):
            if facts.is_terminal(k):
                continue
            searches[k] = asyncio.create_task(
                cache.analyse_cached(pool, board, budget, chess.WHITE))

        # Time left: record each finished search with its weight (fewer pieces run the same nodes faster) and whether
        # it was a cache hit (those resolve at once).
        weights = [position_weight(len(board.piece_map())) for board in boards]
        tracker = PassEta(t0=handle._t0, total=sum(1 for t in searches if t is not None),
                          total_weight=sum(w for w, t in zip(weights, searches) if t is not None))
        handle._eta = tracker

        def _done_callback(weight: float):
            def _search_done(task: asyncio.Task) -> None:
                if task.cancelled():
                    return
                failed = task.exception() is not None
                result = None if failed else task.result()
                # Failed searches leave the remaining work but not the speed (an instant engine error would look fast).
                fresh = not failed and not bool(getattr(result, "cached", False))
                tracker.search_done(time.perf_counter(), cached=not fresh, weight=weight)
            return _search_done

        for task, weight in zip(searches, weights):
            if task is not None:
                task.add_done_callback(_done_callback(weight))

        lock = asyncio.Lock()
        # Heartbeat: after `HEARTBEAT_S` with no progress event (a heavy search is stuck), resend the last progress
        # with `eta_s` re-measured now. No DB write; `finally` stops it.
        last_progress: dict[str, float] = {"at": time.perf_counter(), "done": handle.done, "seconds": 0.0}

        async def heartbeat() -> None:
            while True:
                await asyncio.sleep(max(0.05, last_progress["at"] + eta_rules.HEARTBEAT_S - time.perf_counter()))
                if time.perf_counter() - last_progress["at"] < eta_rules.HEARTBEAT_S:
                    continue
                last_progress["at"] = time.perf_counter()
                eta_now = handle.eta_s()
                if eta_now is None:
                    continue
                last_progress["seconds"] = max(last_progress["seconds"], handle.elapsed_s())
                handle.ring.publish("progress", {
                    "done": int(last_progress["done"]), "total": handle.total, "ply": None,
                    "seconds": last_progress["seconds"], "eta_s": eta_now, "heartbeat": True,
                })

        async def one(index: int) -> None:
            ply = index + 1
            row_to_write: tuple | None = None
            try:
                before = await _result(searches[index])
                after = await _result(searches[index + 1])
                row_to_write = _judgement_row(
                    game_id=handle.target or "", ply=ply, engine_id=engine_id,
                    budget_key=budget.key, board_before=boards[index], move=moves[index],
                    board_after=boards[index + 1], before=before, after=after,
                    standard_start=standard_start, **facts.judge_rules(ply))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - one failed move does not stop the rest
                log.warning("Judging ply %d failed: %s", ply, exc)
            async with lock:
                handle.done += 1
                done = handle.done
                seconds = handle.elapsed_s()
            await asyncio.to_thread(_write_progress, handle.id, done, row_to_write)
            # Write threads finish in any order, so the `done` and `seconds` sent never go below what was sent before.
            last_progress["done"] = max(last_progress["done"], done)
            last_progress["seconds"] = max(last_progress["seconds"], seconds)
            handle.ring.publish("progress", {
                "done": int(last_progress["done"]), "total": handle.total, "ply": ply,
                "seconds": last_progress["seconds"], "eta_s": handle.eta_s(),
                "label": None if row_to_write is None else row_to_write[LABEL_COLUMN],
            })
            last_progress["at"] = time.perf_counter()

        beat = asyncio.create_task(heartbeat(), name=f"game_pass_heartbeat:{handle.target}")
        try:
            # `TaskGroup`, not `gather`: it cancels siblings when one fails and returns only after all finished, so no
            # late sibling overwrites progress after 'failed' or emits into the closed ring.
            async with asyncio.TaskGroup() as group:
                for i in range(n):
                    group.create_task(one(i))
            handle.state = "done"
        except asyncio.CancelledError:
            handle.state = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
                exc = exc.exceptions[0]
            handle.state = "failed"
            handle.error = f"{type(exc).__name__}: {exc}"
            log.exception("Base pass failed: %s", handle.target)
        finally:
            beat.cancel()             # a cancelled task sends nothing even if it wakes, so no heartbeat after `done`
            for task in searches:
                if task is not None and not task.done():
                    task.cancel()
            handle.finished_at = int(time.time())
            elapsed = handle.elapsed_s()
            try:
                await asyncio.shield(asyncio.to_thread(
                    _update_job, handle.id, state=handle.state, done=handle.done,
                    finished_at=handle.finished_at, error=handle.error))
            except Exception:  # noqa: BLE001
                log.warning("Could not write the job's final state: %s", handle.id)
            finally:
                # Even if cancelled again here, `done` and `close()` must go out, or SSE subscribers wait forever.
                handle.ring.publish("done", {"state": handle.state, "done": handle.done,
                                             "total": handle.total, "elapsed_s": elapsed})
                handle.ring.close()


def _load_game(game_id: str) -> tuple[dict, list]:
    """Sync. The game row + all plies. 404 if missing, 400 if not standard chess (Chess960 etc.)."""
    from ..api.deps import load_analyzable_row

    row = load_analyzable_row(game_id)
    return row, plies_of(row)


async def _result(task: asyncio.Task | None):
    return None if task is None else await task


def _mover_scores(board_before: chess.Board, board_after: chess.Board, before, after,
                  draw_rule: str | None = None, allowed_draw: str | None = None,
                  cap_before: Iterable[str] = (), cap_after: Iterable[str] = ()):
    """Mover's view `(before_pov, score_before, mate_before, score_after, mate_after, capped)`; None where unmeasured.
    `draw_rule` zeroes the after-move value (the engine lacks the move history); `cap_before` / `cap_after` apply the
    game facts' draw caps (`gamefacts.capped_value`), and `allowed_draw` caps the mover after the move. `capped` says
    whether the mover's own cap changed the after-move value."""
    mover = board_before.turn
    before_pov = before.for_color(mover) if before is not None else None
    after_pov = after.for_color(mover) if after is not None and not draw_rule else None

    score_before = before_pov.score if before_pov is not None else None
    mate_before = before_pov.best.mate if before_pov is not None and before_pov.best is not None else None
    if score_before is not None and cap_before:
        score_before, mate_before = capped_value(score_before, mate_before, cap_before)
    capped = False
    if after_pov is not None:
        score_after = after_pov.score
        mate_after = after_pov.best.mate if after_pov.best is not None else None
        sides = set(cap_after) | ({MOVER} if allowed_draw else set())
        capped = MOVER in sides and binds_allowed_draw_cap(score_after)
        if sides:
            score_after, mate_after = capped_value(score_after, mate_after, sides)
    else:
        # Finished positions take the game-facts result (`gamefacts.board_terminal`).
        terminal = board_terminal(board_after, draw_rule=draw_rule)
        score_after = None if terminal is None else terminal.score_for(mover)
        mate_after = None if terminal is None else terminal.mate
    return before_pov, score_before, mate_before, score_after, mate_after, capped


def judge_played(*, board_before: chess.Board, move: chess.Move, board_after: chess.Board,
                 before, after, standard_start: bool, draw_rule: str | None = None,
                 allowed_draw: str | None = None, cap_before: Iterable[str] = (),
                 cap_after: Iterable[str] = (), claim_forced: bool = False) -> Judgement | None:
    """The judgement of one move (mover's view); None if the before result or the after score is missing. Shared with
    `style/deep.py`; `after` None means a finished position. The keywords are `GameFacts.judge_rules`."""
    before_pov, score_before, mate_before, score_after, mate_after, capped = _mover_scores(
        board_before, board_after, before, after, draw_rule, allowed_draw, cap_before, cap_after)
    if before_pov is None or score_before is None or score_after is None:
        return None
    return judge_lines(score_before, score_after, before_pov.multipv,
                       played_uci=move.uci(), played_san=board_before.san(move),
                       mate_before=mate_before, mate_after=mate_after,
                       book=book_move(board_before, board_after, standard_start=standard_start),
                       draw_rule=None if claim_forced else draw_rule, allowed_draw=allowed_draw if capped else None)


def _judgement_row(*, game_id: str, ply: int, engine_id: str, budget_key: str,
                   board_before: chess.Board, move: chess.Move, board_after: chess.Board,
                   before, after, standard_start: bool, draw_rule: str | None = None,
                   allowed_draw: str | None = None, cap_before: Iterable[str] = (),
                   cap_after: Iterable[str] = (), claim_forced: bool = False) -> tuple:
    """One `judgements` row, columns in `JUDGEMENT_SQL` order. `standard_start` (see `book.is_standard_board`) is
    passed in because the boards are copies without a move stack."""
    verdict = judge_played(board_before=board_before, move=move, board_after=board_after,
                           before=before, after=after, standard_start=standard_start, draw_rule=draw_rule,
                           allowed_draw=allowed_draw, cap_before=cap_before, cap_after=cap_after,
                           claim_forced=claim_forced)
    key = (game_id, ply, engine_id, budget_key)
    if verdict is None:
        # Keep the row so progress (= judgements rows) matches the ply count.
        _pov, score_before, mate_before, score_after, mate_after, _capped = _mover_scores(
            board_before, board_after, before, after, draw_rule, allowed_draw, cap_before, cap_after)
        return unjudged_row(key, score_before, score_after,
                            mate_before if score_before is not None else None,
                            mate_after if score_after is not None else None,
                            board_before.san(move))
    return verdict_row(key, verdict)


__all__ = ["JobRunner", "JobHandle", "LIVE_STATES", "CANCEL_WAIT_S", "cancel_and_wait", "JUDGEMENT_SQL", "LABEL_COLUMN",
           "judge_played", "verdict_row", "unjudged_row"]

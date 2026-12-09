"""Prewarming a game's main line: order (mistakes first), one per game, cancelled when another game opens or on
shutdown, refused for non-analysable games, 503 without engines, and the prewarm uses exactly the cache keys
`/factsheet` and `/positions/stream` read (rebuilding costs 0 engine calls)."""
from __future__ import annotations

import asyncio
import contextlib
import threading
import unittest
from unittest import mock

from tests.api_harness import (
    BASE_URL,
    CHESS960,
    FROM_POSITION,
    LONGER,
    SCHOLAR,
    client,
    fresh_settings,
    patch_engines,
    set_my_color,
)
from tests.engine_fakes import FakeEngines, until

import chess
from fastapi.testclient import TestClient  # noqa: E402

from chess_tutor import db  # noqa: E402
from chess_tutor.analysis import cache  # noqa: E402
from chess_tutor.analysis.engine_loop import BUDGETS  # noqa: E402
from chess_tutor.jobs import prewarm as prewarm_mod  # noqa: E402
from chess_tutor.api.analysis import _stream_analysis, build_node_factsheet  # noqa: E402
from chess_tutor.api.app import create_app  # noqa: E402
from chess_tutor.api.deps import budget_for, resolve_node  # noqa: E402
from chess_tutor.api.errors import ApiError  # noqa: E402
from chess_tutor.jobs.prewarm import PrewarmRunner, plan_order  # noqa: E402
from chess_tutor.gamedb import fetch_game_row  # noqa: E402
from chess_tutor.importers import import_pgn, plies_of  # noqa: E402


def add_judgement(game_id: str, ply: int, label: str, budget_key: str = BUDGETS["base"].key) -> None:
    with db.write() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO judgements (game_id, ply, engine_id, budget_key, label) VALUES (?,?,?,?,?)",
            (game_id, ply, "sf-test/T1", budget_key, label))


@contextlib.contextmanager
def record_plies():
    """Records, in order, the plies whose sheets the prewarm started building."""
    seen: list[int] = []
    real = prewarm_mod.build_factsheet_async

    async def recording(pool, board, mover, **kwargs):
        seen.append(kwargs["context"]["ply"])
        return await real(pool, board, mover, **kwargs)

    with mock.patch.object(prewarm_mod, "build_factsheet_async", recording):
        yield seen


class OrderTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.gid = import_pgn(SCHOLAR).id

    def order(self) -> list[int]:
        row = fetch_game_row(self.gid)
        judgements = db.query("SELECT ply, label, budget_key FROM judgements WHERE game_id=?", (self.gid,))
        return plan_order(row, plies_of(row), judgements)

    def test_viewer_mistakes_first_then_from_the_start(self) -> None:
        add_judgement(self.gid, 2, "blunder")      # black
        add_judgement(self.gid, 5, "inaccuracy")   # white
        add_judgement(self.gid, 3, "mistake")      # white
        add_judgement(self.gid, 4, "ok")
        set_my_color(self.gid, None)               # unknown means white (same as lib/mistakes.ts)
        self.assertEqual(self.order(), [3, 5, 1, 2, 4, 6, 7])
        set_my_color(self.gid, "black")
        self.assertEqual(self.order(), [2, 1, 3, 4, 5, 6, 7])

    def test_label_follows_the_budget_preference(self) -> None:
        add_judgement(self.gid, 3, "mistake", BUDGETS["chat"].key)
        add_judgement(self.gid, 3, "ok", BUDGETS["base"].key)       # base wins → not a mistake
        set_my_color(self.gid, "white")
        self.assertEqual(self.order(), [1, 2, 3, 4, 5, 6, 7])

    def test_from_position_game_counts_movers_from_its_start(self) -> None:
        gid = import_pgn(FROM_POSITION).id
        add_judgement(gid, 2, "blunder")
        set_my_color(gid, "black")
        row = fetch_game_row(gid)
        judgements = db.query("SELECT ply, label, budget_key FROM judgements WHERE game_id=?", (gid,))
        self.assertEqual(plan_order(row, plies_of(row), judgements)[0], 2)

    def test_empty_game_warms_the_start_position(self) -> None:
        self.assertEqual(plan_order({}, [], []), [0])


class RunnerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.engines = FakeEngines()
        self.runner = PrewarmRunner(self.engines)

    async def asyncTearDown(self) -> None:
        await self.runner.shutdown()
        self.assertEqual(cache.flights_in_progress(), 0)

    async def test_prewarm_writes_the_keys_the_review_screen_reads(self) -> None:
        for pgn in (LONGER, FROM_POSITION, SCHOLAR):
            gid = import_pgn(pgn).id
            handle = await self.runner.start(gid)
            await handle.task
            self.assertEqual((handle.state, handle.failed), ("done", 0))
            self.assertEqual(handle.done, handle.total)
            self.assertEqual(self.engines.chat.calls, [])
            warmed = len(self.engines.batch.calls)
            self.assertGreater(warmed, 0)

            row = fetch_game_row(gid)
            plies = plies_of(row)
            for ply in range(len(plies) + 1):
                node = await resolve_node(gid, ply, "")
                await build_node_factsheet(self.engines, node, budget_for("chat"))
                after = node.board_before.copy(stack=False)
                if node.played_move is not None:
                    after.push(node.played_move)
                if not after.is_game_over(claim_draw=False):
                    events = [e async for e in _stream_analysis(self.engines, after, budget_for("chat", 3),
                                                                chess.BLACK)]
                    self.assertEqual([e[0] for e in events], ["done"])
                    self.assertTrue(events[0][1]["cached"])
            self.assertEqual(self.engines.chat.calls, [], gid)    # fact sheets and streams all hit the cache
            self.assertEqual(len(self.engines.batch.calls), warmed)

            self.runner._current = None
            again = await self.runner.start(gid)
            await again.task
            self.assertEqual(len(self.engines.batch.calls), warmed)
            self.engines.batch.calls.clear()

    async def test_no_position_is_searched_twice(self) -> None:
        gid = import_pgn(LONGER).id
        handle = await self.runner.start(gid)
        await handle.task
        calls = self.engines.batch.calls
        self.assertEqual(len(calls), len(set(calls)))

    async def test_at_most_two_searches_at_a_time(self) -> None:
        gid = import_pgn(LONGER).id
        pool = self.engines.batch
        pool.gate.clear()
        handle = await self.runner.start(gid)
        await until(lambda: pool.running == 2, timeout=3.0)
        await asyncio.sleep(0.05)
        self.assertEqual(pool.running, 2)
        pool.gate.set()
        await handle.task
        self.assertEqual(pool.peak, 2)

    async def test_same_game_returns_the_running_prewarm(self) -> None:
        gid = import_pgn(LONGER).id
        self.engines.batch.gate.clear()
        a, b = await asyncio.gather(self.runner.start(gid), self.runner.start(gid))
        self.assertIs(a, b)
        self.assertIs(await self.runner.start(gid), a)
        self.engines.batch.gate.set()
        await a.task
        self.assertIs(await self.runner.start(gid), a)

    async def test_opening_another_game_cancels_the_previous_one(self) -> None:
        first = import_pgn(LONGER).id
        second = import_pgn(SCHOLAR).id
        pool = self.engines.batch
        pool.gate.clear()
        a = await self.runner.start(first)
        await until(lambda: pool.running == 2, timeout=3.0)
        b = await self.runner.start(second)
        self.assertIsNot(a, b)
        await asyncio.gather(a.task, return_exceptions=True)
        self.assertEqual(a.state, "cancelled")
        self.assertEqual(pool.cancelled, 2)
        pool.gate.set()
        await b.task
        self.assertEqual(b.state, "done")
        self.assertIs(self.runner.current, b)

    async def test_shutdown_cancels_the_search(self) -> None:
        gid = import_pgn(LONGER).id
        pool = self.engines.batch
        pool.gate.clear()
        handle = await self.runner.start(gid)
        await until(lambda: pool.running == 2, timeout=3.0)
        await self.runner.shutdown()
        self.assertEqual(handle.state, "cancelled")
        self.assertEqual(pool.cancelled, 2)
        self.assertEqual(pool.running, 0)

    async def test_quick_switch_a_b_a_leaves_no_queued_handle(self) -> None:
        """Switching fast A → B → A must not leave B stuck waiting for the previous one ('queued')."""
        game_a = import_pgn(LONGER).id
        game_b = import_pgn(SCHOLAR).id
        pool = self.engines.batch
        pool.gate.clear()
        a = await self.runner.start(game_a)
        await until(lambda: pool.running == 2, timeout=3.0)
        b = await self.runner.start(game_b)
        a2 = await self.runner.start(game_a)
        self.assertIsNot(a2, a)
        self.assertEqual((a.state, b.state), ("cancelled", "cancelled"))
        await asyncio.gather(a.task, b.task, return_exceptions=True)
        self.assertEqual((a.state, b.state), ("cancelled", "cancelled"))
        self.assertEqual(b.done, 0)
        pool.gate.set()
        await a2.task
        self.assertEqual(a2.state, "done")
        self.assertIs(self.runner.current, a2)

    async def test_new_prewarm_waits_for_every_earlier_task(self) -> None:
        """A → B → C: C waits for A (still finishing) as well as B. Only one prewarm runs at a time."""
        ids = [import_pgn(pgn).id for pgn in (LONGER, SCHOLAR, FROM_POSITION)]
        pool = self.engines.batch
        pool.gate.clear()
        a = await self.runner.start(ids[0])
        await until(lambda: pool.running == 2, timeout=3.0)
        b = await self.runner.start(ids[1])
        c = await self.runner.start(ids[2])
        await asyncio.gather(a.task, b.task, return_exceptions=True)
        self.assertTrue(a.task.done() and b.task.done())
        pool.gate.set()
        await c.task
        self.assertEqual(c.state, "done")

    async def test_shutdown_during_plan_never_starts_a_task(self) -> None:
        """If `shutdown()` finishes while `start()` reads the plan (in a thread), no task may be created afterwards."""
        gid = import_pgn(LONGER).id
        entered, release = threading.Event(), threading.Event()
        real = prewarm_mod._plan

        def slow_plan(*args):
            entered.set()
            release.wait(5)
            return real(*args)

        with mock.patch.object(prewarm_mod, "_plan", slow_plan):
            starting = asyncio.create_task(self.runner.start(gid))
            await until(entered.is_set, timeout=3.0)
            await self.runner.shutdown()
            release.set()
            with self.assertRaises(ApiError) as ctx:
                await starting
        self.assertEqual((ctx.exception.status, ctx.exception.code), (503, "shutting_down"))
        self.assertIsNone(self.runner.current)
        self.assertEqual(self.runner._tasks, set())
        self.assertEqual(self.engines.batch.calls, [])
        with self.assertRaises(ApiError):
            await self.runner.start(gid)

    async def test_prioritize_moves_waiting_plies_to_the_front(self) -> None:
        """Moves the user left go to the front. Later calls go further ahead; the rest keep their order."""
        self.runner = PrewarmRunner(self.engines, plan_workers=0)  # both workers take the front first
        gid = import_pgn(LONGER).id
        pool = self.engines.batch
        pool.gate.clear()
        handle = await self.runner.start(gid)
        await until(lambda: pool.running == 2, timeout=3.0)
        self.assertEqual(list(handle.pending), list(range(3, 13)))
        self.assertEqual(self.runner.prioritize(gid, [9]), [9])
        self.assertEqual(self.runner.prioritize(gid, [5]), [5])
        self.assertEqual(list(handle.pending), [5, 9, 3, 4, 6, 7, 8, 10, 11, 12])

        with record_plies() as seen:
            pool.gate.set()
            await handle.task
        self.assertEqual(seen, [5, 9, 3, 4, 6, 7, 8, 10, 11, 12])
        self.assertEqual((handle.state, handle.done), ("done", 12))

    async def test_prioritize_keeps_the_given_order(self) -> None:
        gid = import_pgn(LONGER).id
        pool = self.engines.batch
        pool.gate.clear()
        handle = await self.runner.start(gid)
        await until(lambda: pool.running == 2, timeout=3.0)
        self.assertEqual(self.runner.prioritize(gid, [7, 4]), [7, 4])
        self.assertEqual(list(handle.pending), [7, 4, 3, 5, 6, 8, 9, 10, 11, 12])
        self.assertEqual(list(handle.front), [7, 4])

    async def test_front_keeps_only_the_latest_and_returns_the_rest_to_the_plan(self) -> None:
        """The front holds up to `FRONT_MAX` (4); the overflow (left longest ago) returns to its plan slot."""
        self.assertEqual(prewarm_mod.FRONT_MAX, 4)
        gid = import_pgn(LONGER).id
        pool = self.engines.batch
        pool.gate.clear()
        handle = await self.runner.start(gid)
        await until(lambda: pool.running == 2, timeout=3.0)                     # 1 and 2 are running, 3..12 in the plan
        for ply in (9, 10, 11, 12):
            self.assertEqual(self.runner.prioritize(gid, [ply]), [ply])
        self.assertEqual(list(handle.front), [12, 11, 10, 9])
        self.assertEqual(self.runner.prioritize(gid, [3]), [3])    # 9 is pushed out, back to its plan slot (after 8)
        self.assertEqual(list(handle.pending), [3, 12, 11, 10, 4, 5, 6, 7, 8, 9])
        self.assertEqual(self.runner.prioritize(gid, [9]), [9])    # left again → front again; 10 is pushed out
        self.assertEqual(list(handle.pending), [9, 3, 12, 11, 4, 5, 6, 7, 8, 10])
        # Passing more than the cap at once puts only the first four at the front. The fifth stays in the plan.
        self.assertEqual(self.runner.prioritize(gid, [4, 5, 6, 7, 8]), [4, 5, 6, 7])
        self.assertEqual(list(handle.pending), [4, 5, 6, 7, 3, 8, 9, 10, 11, 12])
        self.assertEqual(sorted(handle.pending), list(range(3, 13)))

    def test_front_limit_and_plan_place_on_the_handle(self) -> None:
        """Handle only: same rule with another cap; a pushed-out ply returns to its slot in plan order."""
        handle = prewarm_mod.PrewarmHandle(game_id="g", total=6, order=(5, 2, 1, 3, 4, 6))
        self.assertEqual(handle.move_to_front([6], limit=2), [6])
        self.assertEqual(handle.move_to_front([1], limit=2), [1])
        self.assertEqual(handle.move_to_front([4], limit=2), [4])  # 6 is pushed out → last slot of the plan
        self.assertEqual(handle.pending, [4, 1, 5, 2, 3, 6])
        self.assertEqual(handle.move_to_front([2], limit=0), [])   # cap 0 means no front
        self.assertEqual(handle.pending, [5, 2, 1, 3, 4, 6])

    def test_plan_worker_takes_the_plan_first(self) -> None:
        handle = prewarm_mod.PrewarmHandle(game_id="g", total=5, order=(1, 2, 3, 4, 5))
        handle.move_to_front([5, 4])
        self.assertEqual(handle.take(plan_only=True), 1)           # a worker following the plan
        self.assertEqual(handle.take(), 5)                         # a worker that takes the front first
        self.assertEqual(handle.take(plan_only=True), 2)
        self.assertEqual(handle.take(plan_only=True), 3)
        self.assertEqual(handle.take(plan_only=True), 4)           # once the plan is empty it helps with the front
        self.assertIsNone(handle.take())

    async def test_one_plan_worker_and_one_front_worker(self) -> None:
        """Default (`PLAN_WORKERS` = 1): the plan (the viewer's mistakes) keeps going even as left moves pile up."""
        self.assertEqual(prewarm_mod.PLAN_WORKERS, 1)
        gid = import_pgn(LONGER).id
        pool = self.engines.batch
        pool.gate.clear()
        handle = await self.runner.start(gid)
        await until(lambda: pool.running == 2, timeout=3.0)
        for ply in (9, 10, 11, 12):
            self.runner.prioritize(gid, [ply])
        with record_plies() as seen:
            pool.gate.set()
            await handle.task
        # The front worker takes 12, 11, 10, 9 and the plan worker starts at 3, so 3 is measured before the front drains.
        self.assertLess(seen.index(3), seen.index(9))
        self.assertEqual([p for p in seen if p >= 9], [12, 11, 10, 9])
        self.assertEqual(sorted(seen), list(range(3, 13)))

    async def test_a_single_worker_still_takes_the_front_first(self) -> None:
        self.runner = PrewarmRunner(self.engines, workers=1, plan_workers=1)
        gid = import_pgn(LONGER).id
        pool = self.engines.batch
        pool.gate.clear()
        handle = await self.runner.start(gid)
        await until(lambda: pool.running == 1, timeout=3.0)
        self.runner.prioritize(gid, [6])
        with record_plies() as seen:
            pool.gate.set()
            await handle.task
        self.assertEqual(seen, [6, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12])

    async def test_a_cancelled_handle_that_is_still_current_is_left_alone(self) -> None:
        gid = import_pgn(LONGER).id
        pool = self.engines.batch
        pool.gate.clear()
        handle = await self.runner.start(gid)
        await until(lambda: pool.running == 2, timeout=3.0)
        await self.runner.shutdown()
        self.assertIs(self.runner.current, handle)                 # still the current handle, but
        self.assertEqual(handle.state, "cancelled")                # cancelled
        before = list(handle.pending)
        self.assertEqual(self.runner.prioritize(gid, [9]), [])
        self.assertEqual(list(handle.pending), before)

    async def test_prioritize_never_queues_a_ply_twice(self) -> None:
        gid = import_pgn(LONGER).id
        pool = self.engines.batch
        pool.gate.clear()
        handle = await self.runner.start(gid)
        await until(lambda: pool.running == 2, timeout=3.0)
        self.assertEqual(self.runner.prioritize(gid, [1, 2]), [])  # being measured → unchanged
        self.assertEqual(self.runner.prioritize(gid, [7, 7, 4]), [7, 4])
        self.assertEqual(self.runner.prioritize(gid, [4]), [4])     # a ply already waiting only moves
        self.assertEqual(self.runner.prioritize(gid, [0, 13, -1]), [])  # plies not in this game's plan
        self.assertEqual(list(handle.pending), [4, 7, 3, 5, 6, 8, 9, 10, 11, 12])
        pool.gate.set()
        await handle.task
        calls = pool.calls
        self.assertEqual(len(calls), len(set(calls)))
        self.assertEqual(handle.done, 12)
        self.assertEqual(self.runner.prioritize(gid, [5]), [])

    async def test_prioritize_is_only_for_this_games_running_prewarm(self) -> None:
        game_a = import_pgn(LONGER).id
        game_b = import_pgn(SCHOLAR).id
        self.assertEqual(self.runner.prioritize(game_a, [3]), [])  # no prewarm
        pool = self.engines.batch
        pool.gate.clear()
        a = await self.runner.start(game_a)
        await until(lambda: pool.running == 2, timeout=3.0)
        before = list(a.pending)
        self.assertEqual(self.runner.prioritize(game_b, [5]), [])  # another game
        self.assertEqual(list(a.pending), before)
        b = await self.runner.start(game_b)                        # A is cancelled, B waits for A to finish
        self.assertEqual(self.runner.prioritize(game_a, [5]), [])  # the cancelled A
        self.assertEqual(list(a.pending), before)
        self.assertEqual(b.state, "queued")
        self.assertEqual(self.runner.prioritize(game_b, [5]), [5])  # the waiting (`queued`) B accepts it
        self.assertEqual(list(b.pending), [5, 1, 2, 3, 4, 6, 7])
        pool.gate.set()
        await asyncio.gather(a.task, return_exceptions=True)
        await b.task
        self.assertEqual((b.state, b.done), ("done", 7))

    async def test_non_analyzable_and_missing_games_are_refused(self) -> None:
        gid = import_pgn(CHESS960).id
        with self.assertRaises(ApiError) as ctx:
            await self.runner.start(gid)
        self.assertEqual((ctx.exception.status, ctx.exception.code), (400, "not_analyzable"))
        with self.assertRaises(ApiError) as ctx:
            await self.runner.start("nope")
        self.assertEqual(ctx.exception.status, 404)
        self.assertIsNone(self.runner.current)

    async def test_one_failing_ply_does_not_stop_the_rest(self) -> None:
        gid = import_pgn(LONGER).id
        real = prewarm_mod.build_factsheet_async
        seen: list[int] = []

        async def flaky(pool, board, mover, **kwargs):
            seen.append(kwargs["context"]["ply"])
            if kwargs["context"]["ply"] == 3:
                raise RuntimeError("test")
            return await real(pool, board, mover, **kwargs)

        with mock.patch.object(prewarm_mod, "build_factsheet_async", flaky), \
                self.assertLogs(prewarm_mod.__name__, level="WARNING"):
            handle = await self.runner.start(gid)
            await handle.task
        self.assertEqual((handle.state, handle.failed, handle.done), ("done", 1, handle.total))
        self.assertEqual(sorted(seen), list(range(1, handle.total + 1)))


class RouteTest(unittest.TestCase):
    def test_route_starts_and_reports(self) -> None:
        settings = fresh_settings()
        gid = import_pgn(LONGER).id
        with client(settings) as c:
            r = c.post(f"/api/games/{gid}/prewarm")
            self.assertEqual(r.status_code, 200, r.text)
            body = r.json()
            self.assertEqual(set(body), {"game_id", "state", "done", "total"})
            self.assertEqual((body["game_id"], body["total"]), (gid, 12))
            bad = import_pgn(CHESS960).id
            r = c.post(f"/api/games/{bad}/prewarm")
            self.assertEqual((r.status_code, r.json()["code"]), (400, "not_analyzable"))
            self.assertEqual(c.post("/api/games/nope/prewarm").status_code, 404)

    def test_no_engines_is_503(self) -> None:
        settings = fresh_settings()
        gid = import_pgn(LONGER).id
        with client(settings, engines=None) as c:
            r = c.post(f"/api/games/{gid}/prewarm")
            self.assertEqual((r.status_code, r.json()["code"]), (503, "engine_unavailable"))

    def test_prewarm_is_cancelled_before_the_pools_close(self) -> None:
        settings = fresh_settings()
        gid = import_pgn(LONGER).id
        calls: list[str] = []
        engines = FakeEngines(calls)
        real = PrewarmRunner.shutdown

        async def recording(self_):
            calls.append("prewarm.shutdown")
            await real(self_)
            calls.append(f"prewarm.{self_.current.state}")

        with patch_engines(engines), mock.patch.object(PrewarmRunner, "shutdown", recording):
            with TestClient(create_app(settings), base_url=BASE_URL) as c:
                engines.batch.gate.clear()                  # shut down while a search is running
                self.assertEqual(c.post(f"/api/games/{gid}/prewarm").status_code, 200)
        self.assertEqual(calls, ["prewarm.shutdown", "prewarm.cancelled", "engines.close"])


if __name__ == "__main__":
    unittest.main()

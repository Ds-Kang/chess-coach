"""Fact sheets for moves left behind stop being built when the client disconnects (`/factsheet` is non-streaming, so
Starlette does not watch for it). The engine search stops too unless the live stream waits on it (single flight).
Neither the engine nor `data/tutor.db` is touched (temporary DB, fake pool).
"""
from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace

from tests.api_harness import FROM_POSITION, SCHOLAR, client, fresh_settings
from tests.engine_fakes import FakeEngines, drain, until

import chess

from chess_tutor.analysis import cache  # noqa: E402
from chess_tutor.analysis.engine_loop import BUDGETS  # noqa: E402
from chess_tutor.api.analysis import (  # noqa: E402
    CLIENT_GONE_STATUS,
    _stream_analysis,
    get_factsheet,
)
from chess_tutor.api.deps import resolve_node_sync  # noqa: E402
from chess_tutor.api.errors import ApiError  # noqa: E402
from chess_tutor.jobs.prewarm import PrewarmRunner  # noqa: E402
from chess_tutor.importers import import_pgn  # noqa: E402

PLY = 3                     # 2. Qh5: a fact sheet of four searches (base, after the played move, two threats)


class FakeRequest:
    """Imitates ASGI `receive`: body once, then blocks until `leave()`, then `http.disconnect` (as uvicorn does).

    Also has `app.state.tutor.prewarm` (default: none, like an app without an engine).
    """

    def __init__(self, prewarm=None) -> None:
        self.left = asyncio.Event()
        self.sent_body = False
        self.app = SimpleNamespace(state=SimpleNamespace(tutor=SimpleNamespace(prewarm=prewarm)))

    def leave(self) -> None:
        self.left.set()

    async def receive(self) -> dict:
        if not self.sent_body:
            self.sent_body = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await self.left.wait()
        return {"type": "http.disconnect"}


class CancelOnDisconnectTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.gid = import_pgn(SCHOLAR).id
        self.engines = FakeEngines()
        self.pool = self.engines.chat

    async def asyncTearDown(self) -> None:
        self.assertEqual(cache.flights_in_progress(), 0)

    def factsheet(self, request: FakeRequest):
        return asyncio.create_task(get_factsheet(request, self.gid, ply=PLY, line="", budget="chat",
                                                 engines=self.engines))

    async def test_disconnect_cancels_the_build_and_the_engine_search(self) -> None:
        self.pool.gate.clear()
        request = FakeRequest()
        route = self.factsheet(request)
        await until(lambda: self.pool.running == 1, timeout=3.0)
        request.leave()
        with self.assertRaises(ApiError) as caught:
            await route
        self.assertEqual(caught.exception.status, CLIENT_GONE_STATUS)
        await until(lambda: self.pool.cancelled == 1, timeout=3.0)
        self.assertEqual(self.pool.running, 0)
        self.assertEqual(len(self.pool.calls), 1)            # the after-move and threat searches never started
        # The cut search is not cached. The next request measures again.
        self.pool.gate.set()
        sheet = await self.factsheet(FakeRequest())
        self.assertIn("fact_lines", sheet)
        self.assertEqual(len(self.pool.calls), 5)

    async def test_search_keeps_running_while_the_stream_waits_on_it(self) -> None:
        node = resolve_node_sync(self.gid, PLY)
        self.pool.gate.clear()
        # The live stream is already measuring the same position and budget. The fact sheet's base search joins it.
        stream = _stream_analysis(self.engines, node.board_before, BUDGETS["chat"], chess.WHITE)
        stream_task = asyncio.create_task(drain(stream))
        await until(lambda: self.pool.running == 1, timeout=3.0)
        request = FakeRequest()
        route = self.factsheet(request)
        await asyncio.sleep(0.02)
        self.assertEqual(len(self.pool.calls), 1)
        request.leave()
        with self.assertRaises(ApiError):
            await route
        await asyncio.sleep(0.02)
        self.assertEqual(self.pool.cancelled, 0)             # the stream still waits, so the search keeps running
        self.pool.gate.set()
        events = await stream_task
        self.assertEqual(events[-1][0], "done")
        self.assertEqual((len(self.pool.calls), self.pool.cancelled), (1, 0))

    async def test_connected_client_gets_the_sheet(self) -> None:
        request = FakeRequest()
        sheet = await self.factsheet(request)
        self.assertIn("fact_lines", sheet)
        self.assertEqual(len(self.pool.calls), 4)
        self.assertEqual(self.pool.cancelled, 0)
        await asyncio.sleep(0)
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        self.assertEqual(others, [])

    async def test_handler_cancel_also_stops_the_search(self) -> None:
        """Even when the handler itself is cancelled (e.g. server shutdown), the search is not left running."""
        self.pool.gate.clear()
        route = self.factsheet(FakeRequest())
        await until(lambda: self.pool.running == 1, timeout=3.0)
        route.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await route
        await until(lambda: self.pool.cancelled == 1, timeout=3.0)

    async def test_build_error_still_reaches_the_client(self) -> None:
        self.pool.fail = RuntimeError("engine died")
        with self.assertRaises(RuntimeError):
            await self.factsheet(FakeRequest())


class HandToPrewarmTest(unittest.IsolatedAsyncioTestCase):
    """A mainline sheet cancelled because the client left goes to the front of this game's running prewarm."""

    def setUp(self) -> None:
        fresh_settings()
        self.gid = import_pgn(SCHOLAR).id
        self.engines = FakeEngines()
        self.chat = self.engines.chat
        self.batch = self.engines.batch
        self.runner = PrewarmRunner(self.engines)

    async def asyncTearDown(self) -> None:
        await self.runner.shutdown()
        self.chat.gate.set()
        await asyncio.sleep(0.02)
        self.assertEqual(cache.flights_in_progress(), 0)

    async def start_prewarm(self):
        self.batch.gate.clear()
        handle = await self.runner.start(self.gid)
        await until(lambda: self.batch.running == 2, timeout=3.0)
        self.assertEqual(list(handle.pending), [3, 4, 5, 6, 7])
        return handle

    async def leave_during(self, make_route, *, joins_prewarm: bool = False) -> None:
        """The client leaves after the chat search reached the engine (or joined a prewarm search) → 499."""
        self.chat.gate.clear()
        request = FakeRequest(self.runner)
        route = asyncio.create_task(make_route(request))
        if joins_prewarm:
            await asyncio.sleep(0.05)
            self.assertEqual(self.chat.running, 0)
        else:
            await until(lambda: self.chat.running == 1, timeout=3.0)
        request.leave()
        with self.assertRaises(ApiError) as caught:
            await route
        self.assertEqual(caught.exception.status, CLIENT_GONE_STATUS)
        await until(lambda: self.chat.running == 0, timeout=3.0)

    def factsheet(self, ply: int, line: str = "", budget: str = "chat"):
        return lambda request: get_factsheet(request, self.gid, ply=ply, line=line, budget=budget,
                                             engines=self.engines)

    async def test_cancelled_mainline_sheet_goes_to_the_front(self) -> None:
        handle = await self.start_prewarm()
        await self.leave_during(self.factsheet(6))
        self.assertEqual(list(handle.pending), [6, 3, 4, 5, 7])
        await self.leave_during(self.factsheet(4))
        self.assertEqual(list(handle.pending), [4, 6, 3, 5, 7])   # most recently left first, the rest in order
        await self.leave_during(self.factsheet(6))
        self.assertEqual(list(handle.pending), [6, 4, 3, 5, 7])   # left twice, listed once
        # A move the prewarm is measuring: the live request joins that search (single flight); leaving keeps the queue.
        await self.leave_during(self.factsheet(1), joins_prewarm=True)
        self.assertEqual(list(handle.pending), [6, 4, 3, 5, 7])
        self.assertEqual(self.batch.cancelled, 0)

        # Once the prewarm fills that move, coming back does not run the chat engine.
        self.batch.gate.set()
        await handle.task
        self.chat.gate.set()
        searched = len(self.chat.calls)
        sheet = await get_factsheet(FakeRequest(self.runner), self.gid, ply=6, line="", budget="chat",
                                    engines=self.engines)
        self.assertIn("fact_lines", sheet)
        self.assertEqual(len(self.chat.calls), searched)

    async def test_variation_and_other_budgets_are_ignored(self) -> None:
        handle = await self.start_prewarm()
        await self.leave_during(self.factsheet(4, line="d2d3"))           # variation
        await self.leave_during(self.factsheet(6, budget="base"))         # budget (key) other than the prewarm's
        self.assertEqual(list(handle.pending), [3, 4, 5, 6, 7])

    async def test_no_prewarm_or_another_games_prewarm_is_left_alone(self) -> None:
        await self.leave_during(self.factsheet(6))                        # no prewarm
        self.assertIsNone(self.runner.current)
        other = import_pgn(FROM_POSITION).id
        self.batch.gate.clear()
        handle = await self.runner.start(other)
        await until(lambda: self.batch.running == 2, timeout=3.0)
        before = list(handle.pending)
        await self.leave_during(self.factsheet(5))                        # another game's prewarm
        self.assertEqual(list(handle.pending), before)
        self.assertEqual(len(self.batch.calls), 2)


class RouteTest(unittest.TestCase):
    """Over the real ASGI path (TestClient's `receive`) a normal request still gets 200."""

    def test_factsheet_over_http(self) -> None:
        settings = fresh_settings()
        gid = import_pgn(SCHOLAR).id
        with client(settings) as c:
            r = c.get(f"/api/games/{gid}/factsheet", params={"ply": PLY})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIn("fact_lines", r.json())


if __name__ == "__main__":
    unittest.main()

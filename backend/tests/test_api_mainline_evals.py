"""`GET /games/{id}/mainline-evals`: per ply, the same value the live stream sends as `done` (pawn score or mate,
viewer's point of view, White if unknown); plies missing from the cache are skipped; no engine is called.
"""
from __future__ import annotations

import time
import unittest
from unittest import mock

from tests.api_harness import (
    CHESS960,
    FROM_POSITION,
    FROM_POSITION_FEN,
    LONGER,
    SCHOLAR,
    client,
    fresh_settings,
    set_my_color,
)
from tests.engine_fakes import ENGINE_ID, FakeEngines

import chess

from chess_tutor.analysis import cache  # noqa: E402
from chess_tutor.analysis.engine_loop import BUDGETS  # noqa: E402
from chess_tutor.analysis.gamefacts import game_facts  # noqa: E402
from chess_tutor.api.analysis import _stream_analysis  # noqa: E402
from chess_tutor.api.deps import budget_for  # noqa: E402
from chess_tutor.api.prewarm import mainline_points  # noqa: E402
from chess_tutor.jobs.prewarm import PrewarmRunner  # noqa: E402
from chess_tutor.gamedb import fetch_game_row  # noqa: E402
from chess_tutor.importers import import_pgn, plies_of, start_board_of  # noqa: E402

CHAT = BUDGETS["chat"]


def boards_of(game_id: str) -> list[chess.Board]:
    """Positions after plies 0..n."""
    row = fetch_game_row(game_id)
    board = start_board_of(row)
    out = [board.copy()]
    for item in plies_of(row):
        board.push_uci(item.uci)
        out.append(board.copy())
    return out


def store(board: chess.Board, *, cp_white: int | None = None, mate_white: int | None = None,
          budget=CHAT, engine_id: str = ENGINE_ID, rm_key: str = "") -> None:
    """Puts a one-line result in the cache (white's point of view, in the stored format)."""
    move = next(iter(board.legal_moves))
    line = {"rank": 1, "san": board.san(move), "uci": move.uci(), "cp_white": cp_white, "mate_white": mate_white,
            "pv_san": [board.san(move)], "pv_uci": [move.uci()]}
    analysis = cache.Analysis(pos_key=cache.pos_key(board), engine_id=engine_id, budget=budget.name,
                              budget_key=budget.key, depth=20, nodes=budget.nodes, time_ms=100, exact=True,
                              lines_white=[line], root_moves_key=rm_key)
    assert cache.put(analysis)


def points_of(game_id: str) -> dict[int, dict]:
    row = fetch_game_row(game_id)
    return {p["ply"]: p for p in mainline_points(row, plies_of(row), ENGINE_ID)}


class PointsTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.gid = import_pgn(LONGER).id
        self.boards = boards_of(self.gid)

    def test_viewer_pov_and_unknown_colour_is_white(self) -> None:
        store(self.boards[3], cp_white=150)
        store(self.boards[4], cp_white=-37)
        set_my_color(self.gid, "white")
        pts = points_of(self.gid)
        self.assertEqual(pts[3], {"ply": 3, "score": 1.5, "mate": None})
        self.assertEqual(pts[4], {"ply": 4, "score": -0.37, "mate": None})
        set_my_color(self.gid, "black")
        pts = points_of(self.gid)
        self.assertEqual((pts[3]["score"], pts[4]["score"]), (-1.5, 0.37))
        set_my_color(self.gid, None)                       # unknown → white (the colour the UI passes to the stream)
        self.assertEqual(points_of(self.gid)[3]["score"], 1.5)

    def test_mate_is_signed_for_the_viewer(self) -> None:
        store(self.boards[5], mate_white=3)
        store(self.boards[6], mate_white=-2)
        set_my_color(self.gid, "white")
        pts = points_of(self.gid)
        self.assertEqual(pts[5], {"ply": 5, "score": 10.0, "mate": 3})
        self.assertEqual(pts[6], {"ply": 6, "score": -10.0, "mate": -2})
        set_my_color(self.gid, "black")
        pts = points_of(self.gid)
        self.assertEqual(pts[5], {"ply": 5, "score": -10.0, "mate": -3})
        self.assertEqual(pts[6], {"ply": 6, "score": 10.0, "mate": 2})

    def test_partially_cached_game_returns_only_cached_plies(self) -> None:
        for ply in (0, 2, 7, 12):
            store(self.boards[ply], cp_white=ply)
        self.assertEqual(sorted(points_of(self.gid)), [0, 2, 7, 12])

    def test_other_budgets_engines_and_counterfactuals_are_not_used(self) -> None:
        store(self.boards[1], cp_white=10, budget=BUDGETS["threat"])        # threat probe key
        store(self.boards[2], cp_white=10, engine_id="sf-other/T1")         # another engine
        store(self.boards[3], cp_white=10, rm_key="e2e4")                   # counterfactual
        store(self.boards[4], cp_white=10, budget=BUDGETS["screen"])        # screening key
        self.assertEqual(points_of(self.gid), {})

    def test_game_pass_rows_are_shared_with_chat(self) -> None:
        """Base pass (`base`) results are shared with `chat`: with both present, the `chat` row wins."""
        store(self.boards[1], cp_white=10, budget=BUDGETS["base"])
        store(self.boards[2], cp_white=20, budget=BUDGETS["base"])
        store(self.boards[2], cp_white=30)
        set_my_color(self.gid, "white")
        pts = points_of(self.gid)
        self.assertEqual(sorted(pts), [1, 2])
        self.assertEqual((pts[1]["score"], pts[2]["score"]), (0.1, 0.3))

    def test_start_fen_game_counts_from_its_own_start(self) -> None:
        gid = import_pgn(FROM_POSITION).id
        boards = boards_of(gid)
        self.assertEqual(boards[0].fen(), FROM_POSITION_FEN)
        store(boards[0], cp_white=500)
        store(boards[2], cp_white=600)
        set_my_color(gid, "black")
        pts = points_of(gid)
        self.assertEqual(sorted(pts), [0, 2])
        self.assertEqual(pts[2]["score"], -6.0)


class StreamParityTest(unittest.IsolatedAsyncioTestCase):
    """After a prewarm, this route's points == what the UI's live stream sends as `done` at the same ply."""

    def setUp(self) -> None:
        fresh_settings()
        self.engines = FakeEngines()
        self.runner = PrewarmRunner(self.engines)

    async def asyncTearDown(self) -> None:
        await self.runner.shutdown()

    async def test_points_match_the_stream_after_a_prewarm(self) -> None:
        for pgn, color in ((LONGER, "black"), (SCHOLAR, None), (FROM_POSITION, "white")):
            gid = import_pgn(pgn).id
            set_my_color(gid, color)
            handle = await self.runner.start(gid)
            await handle.task
            self.assertEqual(handle.state, "done")
            calls = len(self.engines.chat.calls) + len(self.engines.batch.calls)
            pts = points_of(gid)
            viewer = chess.BLACK if color == "black" else chess.WHITE
            facts = game_facts(fetch_game_row(gid))
            for ply, board in enumerate(boards_of(gid)):
                terminal = facts.terminal_at(ply)
                if terminal is not None:
                    # Game over: the stream has no lines but the graph point is the game result (viewer's
                    # point of view, `mate` 0 on mate).
                    self.assertEqual(pts[ply], {"ply": ply, "score": terminal.score_for(viewer), "mate": terminal.mate},
                                     (gid, ply))
                    continue
                events = [e async for e in _stream_analysis(self.engines, board, budget_for("chat", 3), viewer)]
                self.assertEqual([e[0] for e in events], ["done"])
                top = events[0][1]["multipv"][0]
                self.assertEqual(pts[ply], {"ply": ply, "score": top["score"], "mate": top["mate"]}, (gid, ply))
            # The stream was all cache hits, so the keys this route reads are the stream's keys; neither calls the engine.
            self.assertEqual(len(self.engines.chat.calls) + len(self.engines.batch.calls), calls)


class RouteTest(unittest.TestCase):
    def test_route_shape_errors_and_prewarm_state(self) -> None:
        settings = fresh_settings()
        gid = import_pgn(LONGER).id
        other = import_pgn(SCHOLAR).id
        set_my_color(gid, "black")
        store(boards_of(gid)[4], cp_white=120)
        engines = FakeEngines()
        with client(settings, engines=engines) as c:
            r = c.get(f"/api/games/{gid}/mainline-evals")
            self.assertEqual(r.status_code, 200, r.text)
            body = r.json()
            self.assertEqual(body, {"game_id": gid, "color": "black", "budget": "chat", "total": 12,
                                    "points": [{"ply": 4, "score": -1.2, "mate": None}], "prewarm": None})

            self.assertEqual(c.post(f"/api/games/{gid}/prewarm").status_code, 200)
            deadline = time.monotonic() + 5
            while True:
                body = c.get(f"/api/games/{gid}/mainline-evals").json()
                if body["prewarm"]["state"] == "done" or time.monotonic() > deadline:
                    break
                time.sleep(0.02)
            self.assertEqual(body["prewarm"], {"game_id": gid, "state": "done", "done": 12, "total": 12})
            self.assertEqual([p["ply"] for p in body["points"]], list(range(13)))
            self.assertEqual(body["points"][4]["score"], -1.2)

            # Another game's prewarm state is not included.
            self.assertIsNone(c.get(f"/api/games/{other}/mainline-evals").json()["prewarm"])

            bad = import_pgn(CHESS960).id
            r = c.get(f"/api/games/{bad}/mainline-evals")
            self.assertEqual((r.status_code, r.json()["code"]), (400, "not_analyzable"))
            self.assertEqual(c.get("/api/games/nope/mainline-evals").status_code, 404)

    def test_no_engines_is_503(self) -> None:
        settings = fresh_settings()
        gid = import_pgn(LONGER).id
        with client(settings, engines=None) as c:
            r = c.get(f"/api/games/{gid}/mainline-evals")
            self.assertEqual((r.status_code, r.json()["code"]), (503, "engine_unavailable"))


class GetManyTest(unittest.TestCase):
    def test_get_many_equals_get_per_key(self) -> None:
        fresh_settings()
        gid = import_pgn(LONGER).id
        boards = boards_of(gid)
        store(boards[1], cp_white=33)
        store(boards[2], mate_white=-4)
        keys = [cache.pos_key(b) for b in boards]
        many = cache.get_many(keys + keys[:2], ENGINE_ID, CHAT.key, my_color=chess.BLACK, budget_name="chat")
        self.assertEqual(set(many), {keys[1], keys[2]})
        for key in (keys[1], keys[2]):
            one = cache.get(key, ENGINE_ID, CHAT.key, my_color=chess.BLACK, budget_name="chat")
            self.assertEqual(many[key].to_dict(), one.to_dict())
        self.assertEqual(cache.get_many([], ENGINE_ID, CHAT.key), {})

    def test_get_many_chunk_boundary(self) -> None:
        """With the chunk size cut to 2, keys straddling chunk boundaries (2nd, 4th) are neither lost nor duplicated."""
        fresh_settings()
        gid = import_pgn(LONGER).id
        boards = boards_of(gid)
        cached = (0, 1, 2, 3, 4, 7, 12)                          # 0,1 | 2,3 | 4,5 | 6,7 ... both sides of a boundary
        for ply in cached:
            store(boards[ply], cp_white=ply * 10)
        keys = [cache.pos_key(b) for b in boards]                # 13 → 7 chunks (the last holds 1)
        with mock.patch.object(cache, "GET_MANY_CHUNK", 2):
            many = cache.get_many(keys, ENGINE_ID, CHAT.key, budget_name="chat")
            row = fetch_game_row(gid)
            pts = mainline_points(row, plies_of(row), ENGINE_ID)
        self.assertEqual(set(many), {keys[p] for p in cached})
        for ply in cached:
            self.assertEqual(many[keys[ply]].best.cp, ply * 10)
        self.assertEqual([p["ply"] for p in pts], list(cached))


if __name__ == "__main__":
    unittest.main()

"""Snapshot corpus of API error messages and import-phase texts (error bodies, SSE `error` events, chat `status` notes,
imports' `phase_text`, jobs' `error`), frozen so they never change by a single byte (`tests/test_message_golden.py`).
Cases call the place that emits each text; `formats` calls the number-format functions directly. No engine or network.
`python -m tests.message_golden` shows changes; `--write` rewrites only for intended changes.
"""
from __future__ import annotations

import tests.api_harness as H  # noqa: I001  (sets the environment before chess_tutor is imported)

import argparse
import asyncio
import contextlib
import logging
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Awaitable, Callable
from unittest import mock

import chess
import httpx

from chess_tutor import db
from chess_tutor.analysis import cache
from chess_tutor.analysis.engine_loop import BUDGETS
from chess_tutor.api import analysis as analysis_api
from chess_tutor.api import chat as chat_api
from chess_tutor.api import deps
from chess_tutor.api import games as games_api
from chess_tutor.api import imports as imports_api
from chess_tutor.api import jobs as jobs_api
from chess_tutor.api import prewarm as prewarm_api
from chess_tutor.api import sse
from chess_tutor.api import style as style_api
from chess_tutor.api import style_deep as style_deep_api
from chess_tutor.api.errors import ApiError
from chess_tutor.events import EventRing
from chess_tutor.importers import chesscom_api, import_pgn, lichess_api, remote
from chess_tutor.jobs import imports as imports_jobs
from chess_tutor.jobs import runner as job_runner
from chess_tutor.jobs.prewarm import PrewarmRunner
from chess_tutor.locales import message
from chess_tutor.style import deep
from chess_tutor.style.extract import EXAMPLE_KINDS

from tests.core_strings import dump  # noqa: F401  (the golden test reads MG.dump)
from tests.engine_fakes import until
from tests.import_fakes import FakeChesscom, FakeLichess, SleepRecorder, chesscom_game, lichess_game

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "message_golden.json"

MAX_PGN = games_api.MAX_PGN_CHARS



def _raised(fn: Callable[[], Any]) -> dict:
    """The `ApiError` raised by `fn()` → `{status, body}`. If it does not raise, the corpus is wrong."""
    try:
        result = fn()
        if asyncio.iscoroutine(result):
            asyncio.run(result)
    except ApiError as exc:
        return {"status": exc.status, "body": exc.body()}
    raise AssertionError(f"ApiError가 나지 않았다: {fn}")


def _request(**state: Any) -> SimpleNamespace:
    """Fake request with just the shape `get_state(request)` reads. `tutor=None` means no app state."""
    if state.get("tutor", True) is None:
        return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    tutor = SimpleNamespace(engines=None, jobs=None, prewarm=None, style=None, style_deep=None, imports=None)
    for key, value in state.items():
        setattr(tutor, key, value)
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(tutor=tutor)))


def _response(r: httpx.Response) -> dict:
    return {"status": r.status_code, "body": r.json()}


PGN_BAD_WHITE = """[Event "Casual"]
[White "a"]
[Black "b"]
[Result "1-0"]

1. e4 e5 2. Qh6 Nc6 1-0
"""

PGN_BAD_BLACK = """[Event "Casual"]
[White "a"]
[Black "b"]
[Result "0-1"]

1. e4 e5 2. Nf3 Ke6 0-1
"""

PGN_UNFINISHED = """[Event "Casual"]
[White "a"]
[Black "b"]
[Result "*"]

1. e4 e5 *
"""

PGN_NO_MOVES = """[Event "Casual"]
[White "a"]
[Black "b"]
[Result "1-0"]

1-0
"""

PGN_BAD_FEN = """[Event "Casual"]
[SetUp "1"]
[FEN "not a position"]
[Result "1-0"]

1. e4 1-0
"""

# Unsupported variants (position does not fit a standard FEN / a name python-chess does not know)
PGN_CRAZYHOUSE = """[Event "Casual"]
[Variant "Crazyhouse"]
[Result "1-0"]

1. e4 d5 2. exd5 Qxd5 1-0
"""

PGN_UNKNOWN_VARIANT = """[Event "Casual"]
[Variant "Foo"]
[Result "1-0"]

1. e4 e5 1-0
"""


# 1. Error bodies: call the places that produce the texts directly

def _direct_errors() -> dict[str, dict]:
    H.fresh_settings()
    scholar = import_pgn(H.SCHOLAR).id
    chess960 = import_pgn(H.CHESS960).id
    row = deps.load_game_row(scholar)

    def bad_ply(uci: str) -> SimpleNamespace:
        return SimpleNamespace(uci=uci, clock_s=None, spent_s=None)

    class NoRows:
        async def fetch_row(self, _job_id: str) -> None:
            return None

    class Busy:
        def __init__(self, exc: Exception) -> None:
            self.exc = exc

        async def start(self, _tc: str, _games: int) -> None:
            raise self.exc

    closed = PrewarmRunner(H.FakeEngines())
    closed._closed = True

    cases: dict[str, Callable[[], Any]] = {
        # deps: state and resources
        "not_ready.state": lambda: deps.get_state(_request(tutor=None)),
        "not_ready.style": lambda: style_api.get_indexer(_request()),
        "engine_unavailable.engines": lambda: deps.get_engines(_request()),
        "engine_unavailable.prewarm": lambda: prewarm_api.get_prewarm(_request()),
        "jobs_unavailable": lambda: deps.get_jobs(_request()),
        "imports_unavailable": lambda: imports_api.get_imports(_request()),
        # deps: input
        "bad_budget.deps": lambda: deps.budget_for("nope"),
        "bad_fen.empty": lambda: deps.board_from_fen("  "),
        "bad_fen.none": lambda: deps.board_from_fen(None),
        "bad_fen.unreadable": lambda: deps.board_from_fen("not a fen"),
        "bad_fen.invalid": lambda: deps.board_from_fen("8/8/8/8/8/8/8/8 w - - 0 1"),
        "bad_color": lambda: deps.color_from_str("green"),
        "not_found.game": lambda: deps.load_game_row("pgn:nope"),
        "not_analyzable.node": lambda: deps.resolve_node_sync(chess960, 1),
        "bad_ply.high": lambda: deps.node_from_row(row, scholar, 99),
        "bad_ply.negative": lambda: deps.node_from_row(row, scholar, -1),
        "bad_line.mainline_unreadable": lambda: deps.node_from_row(
            row, scholar, 1, "e2e4", plies=[bad_ply("zzzz")]),
        "bad_line.mainline_illegal": lambda: deps.node_from_row(
            row, scholar, 2, plies=[bad_ply("e2e5"), bad_ply("e7e5")]),
        "bad_line.line_unreadable": lambda: deps.node_from_row(row, scholar, 0, "zzzz e2e4"),
        "bad_line.line_illegal": lambda: deps.node_from_row(row, scholar, 0, "e7e5 e2e4"),
        "bad_line.last_unreadable": lambda: deps.node_from_row(row, scholar, 0, "e2e4 zz"),
        "bad_line.last_illegal": lambda: deps.node_from_row(row, scholar, 0, "e2e4 e2e4"),
        # jobs
        "bad_budget.jobs": lambda: jobs_api.create_job(scholar, jobs_api.JobBody(budget="nope"), runner=None),
        "not_found.job": lambda: jobs_api._require_row(NoRows(), "job_nope"),
        "not_found.job_game": lambda: job_runner._load_game("pgn:nope"),
        "not_analyzable.job": lambda: job_runner._load_game(chess960),
        # imports
        "bad_platform": lambda: imports_api._platform("chess24"),
        "bad_platform.none": lambda: imports_api._platform(None),
        "bad_username.lichess": lambda: imports_api._username("lichess", "a"),
        "bad_username.chesscom": lambda: imports_api._username("chesscom", "ab"),
        "not_found.import": lambda: imports_api._require(imports_jobs.ImportRunner(), "imp_nope"),
        # chat
        "not_found.session": lambda: chat_api._load_session_sync("chat_nope"),
        "empty_message": lambda: chat_api.post_message("chat_nope", chat_api.MessageBody(text="   "),
                                                       engines=None, settings=None),
        # prewarm
        "shutting_down.prewarm": lambda: closed._refuse_if_closed(),
        # play style
        "bad_time_class.style": lambda: deps.time_class_from_str("classical"),
        "bad_time_class.style_none": lambda: deps.time_class_from_str(None),
        "bad_kind": lambda: style_api.style_examples(time_class="rapid", kind="nope", scope="all", limit=12),
        "bad_scope": lambda: style_api.style_examples(time_class="rapid", kind=EXAMPLE_KINDS[0],
                                                      scope="recent", limit=12),
        "bad_time_class.deep": lambda: deps.time_class_from_str("daily"),
        "bad_games": lambda: style_deep_api.deep_start(
            style_deep_api.DeepStart(time_class="rapid", games=7), _request()),
        "engine_unavailable.deep": lambda: style_deep_api.deep_start(
            style_deep_api.DeepStart(time_class="rapid", games=50), _request()),
        "deep_busy": lambda: style_deep_api.deep_start(
            style_deep_api.DeepStart(time_class="rapid", games=50),
            _request(style_deep=Busy(deep.DeepBusy("blitz")))),
        "shutting_down.deep": lambda: style_deep_api.deep_start(
            style_deep_api.DeepStart(time_class="rapid", games=50),
            _request(style_deep=Busy(deep.DeepClosed()))),
        # pasted PGN
        "pgn_too_large": lambda: games_api.import_pgn_route(games_api.ImportPgnBody(pgn="x" * (MAX_PGN + 1))),
        "pgn_invalid.empty": lambda: games_api.import_pgn_route(games_api.ImportPgnBody(pgn="   ")),
        "pgn_invalid.unfinished": lambda: games_api.import_pgn_route(games_api.ImportPgnBody(pgn=PGN_UNFINISHED)),
        "pgn_invalid.no_moves": lambda: games_api.import_pgn_route(games_api.ImportPgnBody(pgn=PGN_NO_MOVES)),
        "pgn_invalid.bad_white_move": lambda: games_api.import_pgn_route(
            games_api.ImportPgnBody(pgn=PGN_BAD_WHITE)),
        "pgn_invalid.bad_black_move": lambda: games_api.import_pgn_route(
            games_api.ImportPgnBody(pgn=PGN_BAD_BLACK)),
        "pgn_invalid.not_pgn": lambda: games_api.import_pgn_route(games_api.ImportPgnBody(pgn="hello world")),
        "pgn_invalid.bad_fen": lambda: games_api.import_pgn_route(games_api.ImportPgnBody(pgn=PGN_BAD_FEN)),
        "pgn_invalid.variant": lambda: games_api.import_pgn_route(games_api.ImportPgnBody(pgn=PGN_CRAZYHOUSE)),
        "pgn_invalid.variant_unknown": lambda: games_api.import_pgn_route(
            games_api.ImportPgnBody(pgn=PGN_UNKNOWN_VARIANT)),
    }
    out = {name: _raised(fn) for name, fn in cases.items()}
    out["client_gone"] = asyncio.run(_client_gone())
    return out


async def _client_gone() -> dict:
    async def receive() -> dict:
        return {"type": "http.disconnect"}

    try:
        await analysis_api._unless_client_leaves(SimpleNamespace(receive=receive), asyncio.sleep(30))
    except ApiError as exc:
        return {"status": exc.status, "body": exc.body()}
    raise AssertionError("client_gone이 나지 않았다")


# 2. HTTP: middleware, error handlers, routes

def _http_errors() -> dict[str, dict]:
    out: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as tmp:
        missing = Path(tmp) / "no-dist"
        with H.client(frontend_dist=missing) as c:
            out["http.bad_host"] = _response(c.get("/api/health", headers={"host": "evil.example:8000"}))
            out["http.cross_site"] = _response(c.post("/api/imports", json={},
                                                      headers={"sec-fetch-site": "cross-site"}))
            out["http.not_found_route"] = _response(c.get("/api/no-such-route"))
            out["http.method_not_allowed"] = _response(c.delete("/api/games/import/pgn"))
            out["http.validation_field"] = _response(c.post("/api/games/import/pgn", json={}))
            out["http.validation_body"] = _response(c.post("/api/games/import/pgn"))
            out["http.validation_query"] = _response(c.get("/api/positions/analysis"))
            out["http.api_error"] = _response(c.get("/api/games/pgn:nope"))
            out["http.pgn_invalid"] = _response(c.post("/api/games/import/pgn", json={"pgn": PGN_UNFINISHED}))
        with H.client(engines=None, frontend_dist=missing) as c:
            out["http.engine_unavailable"] = _response(
                c.get("/api/positions/analysis", params={"fen": chess.STARTING_FEN}))
        with H.client(frontend_dist=missing, raise_server_exceptions=False) as c, \
                mock.patch.object(games_api, "import_pgn_response", side_effect=RuntimeError("boom")):
            out["http.internal"] = _response(c.post("/api/games/import/pgn", json={"pgn": H.SCHOLAR}))
        dist = Path(tmp) / "dist"
        dist.mkdir()
        (dist / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
        with H.client(engines=None, mode="prod", frontend_dist=dist) as c:
            out["http.spa_api_not_found"] = _response(c.get("/api/no-such-route"))
    return out


# 3. SSE events and chat status

class _FailingPool:
    engine_id = "golden-fail/1"

    async def submit(self, _fn):
        raise RuntimeError("engine died")


async def _analysis_failed() -> dict[str, list]:
    H.fresh_settings()
    budget = BUDGETS["chat"]
    out: dict[str, list] = {}

    pool = _FailingPool()
    engines = SimpleNamespace(chat=pool)
    events = [list(e) async for e in analysis_api._stream_analysis(engines, chess.Board(), budget, chess.WHITE)]
    out["analysis_failed.stream"] = events[-1]

    joined_pool = _FailingPool()
    joined_pool.engine_id = "golden-fail/2"
    gate = asyncio.Event()

    async def search(flight: cache.Flight):
        flight.mark_started()
        await gate.wait()
        raise RuntimeError("search died")

    board = chess.Board()
    board.push_san("e4")
    flight = cache.open_flight(joined_pool, board, budget, "", search)
    agen = analysis_api._stream_analysis(SimpleNamespace(chat=joined_pool), board, budget, chess.BLACK)
    first = asyncio.ensure_future(agen.__anext__())
    await until(lambda: flight.waiters > 0)
    gate.set()
    out["analysis_failed.joined"] = list(await first)
    await agen.aclose()
    return out


async def _stream_failed() -> str:
    async def source():
        yield ("progress", {"n": 1})
        raise RuntimeError("source died")

    chunks = [chunk async for chunk in sse._guarded(source(), 15.0)]
    return chunks[-1]


async def _stream_gaps() -> dict[str, list]:
    ring = EventRing()
    ring.close()
    job = SimpleNamespace(ring=ring, snapshot=lambda: {}, state="done", done=0, total=0, elapsed_s=lambda: 0)
    first_job = await jobs_api._job_events(job, "99999").__anext__()
    handle = imports_jobs.ImportHandle(id="imp_x", platform="lichess", username="a", username_lc="a")
    handle.ring.close()
    first_import = await imports_api._import_events(handle, "99999").__anext__()
    return {"stream_gap.jobs": list(first_job[:2]), "stream_gap.imports": list(first_import[:2])}


def _chat_events() -> dict[str, Any]:
    out: dict[str, Any] = {}

    class Llm:
        provider, model = "golden", "golden-1"

    def broken_stream(*_a, **_k):
        raise RuntimeError("stream broke")

    patches = (
        mock.patch.object(chat_api, "build_node_factsheet", H.empty_factsheet),
        mock.patch.object(chat_api, "render_template_event", lambda *_a: {"text": "템플릿 답"}),
        mock.patch.object(chat_api, "verify", lambda *_a, **_k: {"ok": True}),
    )
    with contextlib.ExitStack() as stack:
        for patcher in patches:
            stack.enter_context(patcher)
        client = stack.enter_context(H.client())
        gid = client.post("/api/games/import/pgn", json={"pgn": H.SCHOLAR}).json()["game_id"]
        session = client.post("/api/chat/sessions", json={"game_id": gid, "ply": 3}).json()["session_id"]

        def ask(text: str) -> list[list]:
            r = client.post(f"/api/chat/sessions/{session}/messages", json={"text": text})
            assert r.status_code == 200, r.text
            return [list(event) for event in H.sse_json(r.text)]

        def pick(events: list[list], name: str) -> Any:
            return [data for event, data in events if event == name]

        with mock.patch.object(chat_api, "get_llm", side_effect=chat_api.LLMError("제공자 없음")):
            plain = ask("왜 나빠?")
            out["status.plain"] = pick(plain, "status")[0]["note"]
            out["llm_failed.provider"] = pick(plain, "error")
            out["status.illegal_batchim"] = pick(ask("Kf3 두면?"), "status")[0]["note"]
            out["status.illegal_vowel"] = pick(ask("Nd2 두면?"), "status")[0]["note"]
        with mock.patch.object(chat_api, "get_llm", return_value=Llm()), \
                mock.patch.object(chat_api, "astream_events", broken_stream):
            out["llm_failed.internal"] = pick(ask("왜 나빠?"), "error")
        with mock.patch.object(chat_api, "get_llm", return_value=Llm()), \
                mock.patch.object(chat_api, "astream_events", broken_stream):
            r = client.post(f"/api/chat/sessions/{session}/messages", json={"text": "   "})
            out["http.empty_message"] = _response(r)
    return out


def _events() -> dict[str, Any]:
    out: dict[str, Any] = {}
    out.update(asyncio.run(_analysis_failed()))
    out["stream_failed.wire"] = asyncio.run(_stream_failed())
    out.update(asyncio.run(_stream_gaps()))
    out.update(_chat_events())
    return out


# 4. Imports: run the runner to the end against fake servers

def _trace(handle: imports_jobs.ImportHandle) -> dict:
    events = []
    for event in H.ring_events(handle.ring):
        if event.name == "error":
            events.append(["error", event.data])
        else:
            events.append([event.name, event.data.get("phase"), event.data.get("phase_text")])
    snap = handle.snapshot()
    return {"state": handle.state, "phase_text": snap["phase_text"], "error": snap["error"], "events": events}


FIXED_NOW = 1_710_460_800      # 2024-03-15 00:00 UTC — the Chess.com month logic uses this time


async def _run_import(platform: str, username: str, transport: httpx.AsyncBaseTransport,
                      *, before: Callable[[imports_jobs.ImportRunner, imports_jobs.ImportHandle],
                                          Awaitable[None]] | None = None) -> dict:
    runner = imports_jobs.ImportRunner(transport=transport)
    try:
        handle = runner.start(platform, username)
        if before is not None:
            await before(runner, handle)
        await asyncio.gather(handle.task, return_exceptions=True)
        return _trace(handle)
    finally:
        await runner.shutdown()


def _lichess_games(n: int) -> list[dict]:
    return [lichess_game(f"g{i:07d}", created=1_700_000_000_000 + i * 60_000) for i in range(n)]


def _months() -> dict[str, list[dict]]:
    return {
        "2024-01": [chesscom_game("u1", end_time=1_704_200_000),
                    chesscom_game("u2", white="bob", black="alice", white_result="win",
                                  black_result="resigned", end_time=1_704_300_000)],
        "2024-02": [chesscom_game("u3", end_time=1_707_000_000)],
        "2024-03": [chesscom_game("u4", end_time=1_710_300_000)],
    }


async def _imports() -> dict[str, Any]:
    out: dict[str, Any] = {}

    async def run(name: str, platform: str, username: str, transport, **kw) -> None:
        H.fresh_settings()
        out[name] = await _run_import(platform, username, transport, **kw)

    sleeper = SleepRecorder()
    with mock.patch.object(imports_jobs, "PROGRESS_INTERVAL_S", 0), \
            mock.patch.object(imports_jobs, "clock", lambda: FIXED_NOW), \
            mock.patch.object(lichess_api, "sleep", sleeper), \
            mock.patch.object(chesscom_api, "sleep", sleeper):
        await run("lichess.done", "lichess", "alice", FakeLichess(_lichess_games(3)).transport())
        await run("lichess.user_not_found", "lichess", "nobody", FakeLichess([]).transport())
        await run("lichess.wait_then_done", "lichess", "alice",
                  FakeLichess(_lichess_games(1), statuses=[429]).transport())
        await run("lichess.rate_limited", "lichess", "alice",
                  FakeLichess(_lichess_games(1), statuses=[429, 429]).transport())
        await run("lichess.upstream", "lichess", "alice",
                  FakeLichess(_lichess_games(1), statuses=[500, 500, 500, 500]).transport())

        hold = asyncio.Event()
        reached = asyncio.Event()

        async def held(_request: httpx.Request) -> None:
            reached.set()
            await hold.wait()

        async def cancel_soon(runner: imports_jobs.ImportRunner, handle: imports_jobs.ImportHandle) -> None:
            await asyncio.wait_for(reached.wait(), 2)
            await runner.cancel(handle.id)

        await run("lichess.cancelled", "lichess", "alice",
                  FakeLichess(_lichess_games(1), hold=held).transport(), before=cancel_soon)
        hold.set()

        months = _months()
        await run("chesscom.done_with_missing_month", "chesscom", "alice",
                  FakeChesscom(months, script={"/pub/player/alice/games/2024/02": [404]}).transport())
        await run("chesscom.wait_then_done", "chesscom", "alice",
                  FakeChesscom(months, script={"/pub/player/alice/games/archives": [
                      httpx.Response(429, headers={"Retry-After": "7"}), 503]}).transport())
        await run("chesscom.user_not_found", "chesscom", "nobody", FakeChesscom(months).transport())
        await run("chesscom.rate_limited", "chesscom", "alice",
                  FakeChesscom(months, script={"/pub/player/alice/games/archives": [429] * 4}).transport())
        await run("chesscom.upstream", "chesscom", "alice",
                  FakeChesscom(months, script={"/pub/player/alice/games/archives": [403]}).transport())

        async def offline(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        await run("chesscom.network", "chesscom", "alice", httpx.MockTransport(offline))
        with mock.patch.object(chesscom_api, "parse_archives", side_effect=RuntimeError("bad archive list")):
            await run("chesscom.internal", "chesscom", "alice", FakeChesscom(months).transport())

        # An import started while an earlier import for the same site runs begins with a waiting message.
        H.fresh_settings()
        block = FakeChesscom(months, block={"/pub/player/alice/games/archives"})
        runner = imports_jobs.ImportRunner(transport=block.transport())
        try:
            first = runner.start("chesscom", "alice")
            await until(lambda: "/pub/player/alice/games/archives" in block.requests)
            second = runner.start("chesscom", "bob")
            out["start.waiting"] = second.snapshot()["phase_text"]
            out["start.chesscom"] = first.snapshot()["phase_text"]
            block.released.set()
            await asyncio.gather(first.task, second.task, return_exceptions=True)
        finally:
            await runner.shutdown()
        H.fresh_settings()
        runner = imports_jobs.ImportRunner(transport=FakeLichess([]).transport())
        try:
            out["start.lichess"] = runner.start("lichess", "alice").snapshot()["phase_text"]
        finally:
            await runner.shutdown()
    out["waits"] = sleeper.waits
    return out


def _fetch_errors() -> dict[str, dict]:
    out: dict[str, dict] = {"user_not_found": remote.NotFound("x").body()}
    for platform in ("lichess", "chesscom", "other"):
        out[f"rate_limited.{platform}"] = remote.rate_limited(platform).body()
        out[f"network.{platform}"] = remote.network_error(platform, OSError()).body()
        out[f"upstream.{platform}"] = remote.upstream_error(platform, 502).body()
    return out


# 5. Jobs

def _jobs() -> dict[str, Any]:
    H.fresh_settings()
    H.insert_job_row("job_running", "pgn:x", "running")
    H.insert_job_row("job_queued", "pgn:y", "queued")
    count = job_runner._orphaned_to_failed()
    errors = [r["error"] for r in db.query("SELECT error FROM jobs ORDER BY id")]
    return {"orphaned": {"count": count, "errors": errors}}


# 6. Number formats (text functions called directly)

STREAM_COUNTS = (0, 1, 7, 999, 1000, 1234, 99999, 1234567)
WAIT_SECONDS = (0, 0.4, 0.5, 1, 1.5, 2, 2.5, 4, 7, 8, 30, 59.4, 59.6, 60)
MONTHS = (("2024-01", 1, 3), ("2023-12", 12, 12), ("2026-10", 1, 1), ("2019-05", 87, 120))


def _formats() -> dict[str, Any]:
    """Renders the number-format keys through the active pack."""
    return {
        "waiting": message("import.phase.waiting"),
        "archives": message("import.phase.archives"),
        "finish": message("import.phase.finish"),
        "final": {state: message(key) for state, key in imports_jobs.FINAL_PHASE_KEYS.items()},
        "internal": message("error.internal.import"),
        "stream": {str(n): message("import.phase.stream", count=n) for n in STREAM_COUNTS},
        "wait": {repr(s): message("import.phase.wait", seconds=s) for s in WAIT_SECONDS},
        "month": {f"{m} {i}/{t}": message("import.phase.month", month=m, index=i, total=t) for m, i, t in MONTHS},
    }



def build() -> dict[str, dict]:
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)       # warning/exception logs from deliberate failures are not part of the corpus
    try:
        return {
            "errors": _direct_errors(),
            "http": _http_errors(),
            "events": _events(),
            "imports": asyncio.run(_imports()),
            "fetch_errors": _fetch_errors(),
            "jobs": _jobs(),
            "formats": _formats(),
        }
    finally:
        logging.disable(previous)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="API 오류·가져오기 단계 문구 스냅숏 다시 만들기(일부러 바꿀 때만)")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    new = dump(build())
    old = FIXTURE.read_text(encoding="utf-8") if FIXTURE.exists() else None
    if old == new:
        print("message golden: unchanged")
        return 0
    old_lines = set((old or "").splitlines())
    changed = [line for line in new.splitlines() if line not in old_lines]
    for line in changed:
        print("changed:", line[:160])
    if args.write:
        FIXTURE.write_text(new, encoding="utf-8", newline="\n")
    print(f"message golden: {len(changed)} changed line(s)" + ("" if args.write else " (dry run: --write to save)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

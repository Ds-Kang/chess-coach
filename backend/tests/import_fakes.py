"""Shared setup for username-import tests: fake Lichess and Chess.com servers (`httpx.MockTransport`) and game shapes.
No network: a request to any host other than the fixed ones fails the test. Import `tests.api_harness` first.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Awaitable, Callable

import httpx

import tests.api_harness  # noqa: F401  (sets the environment variables before chess_tutor loads)
from tests.api_harness import FROM_POSITION_FEN, FROM_POSITION_MOVES  # noqa: F401  (re-exported)

NO_ENV_USER = {"CHESS_TUTOR_USERNAME": ""}
"""For `mock.patch.dict(os.environ, …)`; cleared so the real username in `.env` does not leak in."""

CREATED = 1_700_000_000_000
"""Base Lichess `createdAt` value (milliseconds)."""

# Scholar's mate, white wins. Carries Lichess-style `[%clk h:mm:ss]` comments.
SCHOLAR_CLK = ("1. e4 { [%clk 0:05:00] } 1... e5 { [%clk 0:05:00] } 2. Qh5 { [%clk 0:04:58] } "
               "2... Nc6 { [%clk 0:04:55] } 3. Bc4 { [%clk 0:04:57] } 3... Nf6 { [%clk 0:04:50] } "
               "4. Qxf7# { [%clk 0:04:56] }")

# The same position three times (start, after 2...Ng8, after 4...Ng8) → draw by threefold repetition.
REPETITION = "1. Nf3 Nf6 2. Ng1 Ng8 3. Nf3 Nf6 4. Ng1 Ng8"


def _pgn(tags: list[tuple[str, str]], moves: str, result: str) -> str:
    head = "\n".join(f'[{k} "{v}"]' for k, v in tags)
    return f"{head}\n\n{moves} {result}\n"


def lichess_game(gid: str, *, white: str = "Alice", black: str = "Bob", status: str = "mate",
                 winner: str | None = "white", result: str = "1-0", speed: str = "blitz",
                 variant: str = "standard", created: int = CREATED, last: int | None = None,
                 clock: tuple[int, int] | None = (300, 3), days: int | None = None,
                 opening: tuple[str, str] | None = ("C23", "Bishop's Opening: Scholar's Mate"),
                 moves: str = SCHOLAR_CLK, fen: str | None = None, rated: bool = True) -> dict:
    """`GET /api/games/user/{name}?pgnInJson=true&clocks=true&opening=true` line."""
    raw: dict = {
        "id": gid, "rated": rated, "variant": variant, "speed": speed, "perf": speed,
        "createdAt": created, "lastMoveAt": last if last is not None else created + 300_000,
        "status": status,
        "players": {
            "white": {"user": {"name": white, "id": white.lower()}, "rating": 1500, "ratingDiff": 5},
            "black": {"user": {"name": black, "id": black.lower()}, "rating": 1480, "ratingDiff": -5},
        },
    }
    if winner:
        raw["winner"] = winner
    if opening:
        raw["opening"] = {"eco": opening[0], "name": opening[1], "ply": 7}
    if clock:
        raw["clock"] = {"initial": clock[0], "increment": clock[1], "totalTime": clock[0] + 40 * clock[1]}
    if days:
        raw["daysPerTurn"] = days
    variant_tag = {"standard": "Standard", "fromPosition": "From Position",
                   "chess960": "Chess960"}.get(variant, variant)
    tags = [("Event", f"Rated {speed} game"), ("Site", f"https://lichess.org/{gid}"),
            ("White", white), ("Black", black), ("Result", result),
            ("UTCDate", "2023.11.14"), ("UTCTime", "22:13:20"),
            ("WhiteElo", "1500"), ("BlackElo", "1480"), ("Variant", variant_tag),
            ("TimeControl", f"{clock[0]}+{clock[1]}" if clock else "-")]
    if opening:
        tags += [("ECO", opening[0]), ("Opening", opening[1])]
    if fen:
        tags += [("FEN", fen), ("SetUp", "1")]
    raw["pgn"] = _pgn(tags, moves, result)
    return raw


def ndjson(*games: dict) -> bytes:
    return b"".join(json.dumps(g).encode("utf-8") + b"\n" for g in games)


def chesscom_game(uuid: str, *, white: str = "alice", black: str = "bob", white_result: str = "win",
                  black_result: str = "checkmated", end_time: int = 1_704_100_000) -> dict:
    tags = [("Event", "Live Chess"), ("Site", "Chess.com"), ("White", white), ("Black", black),
            ("Result", "1-0" if white_result == "win" else "0-1" if black_result == "win" else "1/2-1/2"),
            ("ECO", "C23"), ("TimeControl", "600")]
    moves = ("1. e4 {[%clk 0:09:59]} 1... e5 {[%clk 0:09:58]} 2. Qh5 {[%clk 0:09:50]} "
             "2... Nc6 {[%clk 0:09:40]} 3. Bc4 {[%clk 0:09:45]} 3... Nf6 {[%clk 0:09:30]} "
             "4. Qxf7# {[%clk 0:09:44]}")
    return {
        "uuid": uuid, "url": f"https://www.chess.com/game/live/{uuid}",
        "pgn": _pgn(tags, moves, dict(tags)["Result"]),
        "time_control": "600", "end_time": end_time, "rated": True, "time_class": "rapid", "rules": "chess",
        "eco": "https://www.chess.com/openings/Bishops-Opening-Scholars-Mate",
        "white": {"username": white, "rating": 1200, "result": white_result},
        "black": {"username": black, "rating": 1180, "result": black_result},
    }


Hold = Callable[[httpx.Request], Awaitable[None]]


class FakeLichess:
    """Fake for `lichess.org/api/games/user/{name}` only. Gives games with `createdAt` >= `since`, oldest first."""

    def __init__(self, games: list[dict], *, users: tuple[str, ...] = ("alice",),
                 statuses: list[int] | None = None, hold: Hold | None = None) -> None:
        self.games = games
        self.users = {u.lower() for u in users}
        self.statuses = list(statuses or [])     # status codes returned first, one per request, in order
        self.hold = hold
        self.requests: list[httpx.Request] = []

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.scheme == "https" and request.url.host == "lichess.org", str(request.url)
        assert request.url.path.startswith("/api/games/user/"), str(request.url)
        if self.hold is not None:
            await self.hold(request)
        if self.statuses:
            status = self.statuses.pop(0)
            if status != 200:
                return httpx.Response(status, text="{}")
        name = request.url.path.rsplit("/", 1)[-1]
        if name.lower() not in self.users:
            return httpx.Response(404, text='{"error":"Not found"}')
        since = int(request.url.params.get("since", "0"))
        rows = sorted((g for g in self.games if g["createdAt"] >= since), key=lambda g: g["createdAt"])
        return httpx.Response(200, content=ndjson(*rows), headers={"content-type": "application/x-ndjson"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


_MONTH_PATH = re.compile(r"/pub/player/([a-z0-9_-]+)/games/(\d{4})/(\d{2})")


class FakeChesscom:
    """Fake that only knows `api.chess.com/pub/player/{name}/games/archives` and the monthly archives.

    `months`: `{"YYYY-MM": [games...]}`. `extra_archive_urls`: URLs added only to the list. `script`: `{path: [status or
    Response...]}` returned to the first requests for that path. `block`: paths that do not answer until `release`.
    """

    def __init__(self, months: dict[str, list[dict]], *, username: str = "alice",
                 extra_archive_urls: tuple[str, ...] = (),
                 script: dict[str, list] | None = None, block: set[str] | None = None) -> None:
        self.months = months
        self.username = username
        self.extra_archive_urls = extra_archive_urls
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.block = set(block or ())
        self.released = asyncio.Event()
        self.requests: list[str] = []

    def archive_url(self, month: str) -> str:
        year, mon = month.split("-")
        return f"https://api.chess.com/pub/player/{self.username}/games/{year}/{mon}"

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request.url.path)
        assert request.url.scheme == "https" and request.url.host == "api.chess.com", str(request.url)
        path = request.url.path
        queued = self.script.get(path)
        if queued:
            item = queued.pop(0)
            if isinstance(item, httpx.Response):
                return item
            if item != 200:
                return httpx.Response(item, text="{}")
        if path in self.block:
            await self.released.wait()
        if path == f"/pub/player/{self.username}/games/archives":
            urls = [self.archive_url(m) for m in sorted(self.months)] + list(self.extra_archive_urls)
            return httpx.Response(200, json={"archives": urls})
        match = _MONTH_PATH.fullmatch(path)
        if match and match.group(1) == self.username:
            month = f"{match.group(2)}-{match.group(3)}"
            if month in self.months:
                return httpx.Response(200, json={"games": self.months[month]})
        return httpx.Response(404, json={"code": 0, "message": "not found"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def month_requests(self) -> list[str]:
        out = []
        for path in self.requests:
            match = _MONTH_PATH.fullmatch(path)
            if match:
                out.append(f"{match.group(2)}-{match.group(3)}")
        return out


def chesscom_month_path(month: str) -> str:
    return f"/pub/player/alice/games/{month[:4]}/{month[5:]}"


async def forever(_request) -> None:
    """`hold` for a fake server: never answers within a test."""
    await asyncio.sleep(30)


def both_transport(lichess: FakeLichess, chesscom: FakeChesscom) -> httpx.MockTransport:
    async def handler(request: httpx.Request) -> httpx.Response:
        fake = lichess if request.url.host == "lichess.org" else chesscom
        return await fake.handler(request)

    return httpx.MockTransport(handler)


class SleepRecorder:
    """Stands in for `asyncio.sleep`. Records the seconds and returns at once."""

    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(float(seconds))
        await asyncio.sleep(0)

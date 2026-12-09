"""Fetch finished games by username from Lichess (`GET /api/games/user/{username}`, NDJSON, `sort=dateAsc`). Oldest
first means everything created up to the resume point is stored even after an interruption. The resume point (`since`,
an inclusive `createdAt`, not `lastMoveAt`) stops advancing at a game in progress. Unfinished games (`created`,
`started`, `aborted`, `noStart`) are not stored. A 429 waits a minute and retries once."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable, Iterable, Mapping

import chess
import chess.pgn
import httpx

from .model import Game, detect_my_color, result_from_tag
from .openings import node_family
from .pgn_paste import board_draw_reason
from .pgnio import insert_game, read_pgn
from .remote import NotFound, network_error, rate_limited, upstream_error

log = logging.getLogger(__name__)

PLATFORM = "lichess"
SOURCE = "lichess"

EXPORT_ROOT = "https://lichess.org/api/games/user/"
GAME_URL_ROOT = "https://lichess.org/"

RETRY_AFTER_429_S = 60.0
"""After a 429, wait this long and retry once (Lichess API guidance)."""

sleep = asyncio.sleep
"""Retry wait; tests swap it out."""

GAME_ID = re.compile(r"[A-Za-z0-9]{8}")
"""Lichess game ids are 8 characters; they go into a URL, so other shapes are rejected."""

SPEED_TO_TIME_CLASS = {
    "ultraBullet": "bullet",
    "bullet": "bullet",
    "blitz": "blitz",
    "rapid": "rapid",
    "classical": "classical",
    "correspondence": "daily",
}

ONGOING_STATUSES = frozenset({"created", "started"})
"""Games not finished yet; not inserted, and the resume point stops before such a game."""

UNFINISHED_STATUSES = ONGOING_STATUSES | {"aborted", "noStart"}
"""All games that are not inserted (`aborted` and `noStart` have nothing to review)."""

STATUS_TO_TERMINATION = {
    "mate": "checkmate",
    "resign": "resign",
    "outoftime": "timeout",
    "timeout": "abandon",          # Lichess `timeout` = the opponent left
    "stalemate": "draw_stalemate",
}
"""Only certain mappings; `draw` is decided from the final position (`_draw_reason`)."""


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _player_name(player: Mapping[str, Any]) -> str | None:
    """`players.white` to a username: "lichess AI level N" for a computer opponent, None if anonymous."""
    user = player.get("user") or {}
    name = str(user.get("name") or "").strip()
    if name:
        return name
    level = _int_or_none(player.get("aiLevel"))
    return f"lichess AI level {level}" if level is not None else None


def _header(headers: Mapping[str, str], key: str) -> str:
    value = (headers.get(key) or "").strip()
    return "" if value in ("?", "-") else value


def _time_control(raw: Mapping[str, Any], headers: Mapping[str, str]) -> str | None:
    """`"600+5"` (seconds+seconds). Correspondence uses the Chess.com daily form `"1/{days per move * 86400}"`."""
    clock = raw.get("clock") or {}
    initial = _int_or_none(clock.get("initial"))
    if initial is not None:
        return f"{initial}+{_int_or_none(clock.get('increment')) or 0}"
    days = _int_or_none(raw.get("daysPerTurn"))
    if days:
        return f"1/{days * 86400}"
    return _header(headers, "TimeControl") or None


def _result_tag(raw: Mapping[str, Any], headers: Mapping[str, str]) -> str | None:
    """`1-0`, `0-1` or `1/2-1/2`: the PGN `Result` first, else only certain cases from `winner` and `status`."""
    tag = _header(headers, "Result")
    if tag in ("1-0", "0-1", "1/2-1/2"):
        return tag
    winner = raw.get("winner")
    if winner == "white":
        return "1-0"
    if winner == "black":
        return "0-1"
    if raw.get("status") in ("draw", "stalemate"):
        return "1/2-1/2"
    return None


def _draw_reason(node_game: chess.pgn.Game) -> str | None:
    """The reason for `status: draw` from the final position; None if uncertain (it may be an agreement). Repetition
    needs the move history, so the end node's board is used."""
    try:
        board = node_game.end().board()
    except Exception:  # noqa: BLE001 - variant boards etc.; only the reason is unknown, the game is still inserted
        return None
    return board_draw_reason(board)


def parse_game(raw: Mapping[str, Any], me: Iterable[str] | str | None = None) -> Game | None:
    """One Lichess export game (`pgnInJson=true`) to `Game`; None if unfinished. Without `me` it reads
    `my_usernames()`; for games that are not mine, `result` is from White's view. Raises `ValueError` for a bad id."""
    status = str(raw.get("status") or "")
    if status in UNFINISHED_STATUSES:
        return None
    game_id = str(raw.get("id") or "")
    if not GAME_ID.fullmatch(game_id):
        raise ValueError(f"Not a Lichess game id: {game_id[:20]!r}")

    pgn = str(raw.get("pgn") or "")
    node_game = read_pgn(pgn)
    headers: Mapping[str, str] = node_game.headers if node_game is not None else {}

    players = raw.get("players") or {}
    white = players.get("white") or {}
    black = players.get("black") or {}
    white_name = _player_name(white) or _header(headers, "White") or None
    black_name = _player_name(black) or _header(headers, "Black") or None
    my_color = detect_my_color(white_name, black_name, me)

    tag = _result_tag(raw, headers)
    result = result_from_tag(tag, my_color or "white")

    termination = STATUS_TO_TERMINATION.get(status)
    if status == "outoftime" and tag == "1/2-1/2":
        termination = "draw_insufficient"      # flagged, but the opponent has no mating material
    elif status == "draw" and node_game is not None:
        termination = _draw_reason(node_game)

    # Only standard rules are analysed; "fromPosition" needs [FEN] in the PGN for `start_board_of`.
    variant = str(raw.get("variant") or "standard")
    if variant == "standard":
        analyzable = 1
    elif variant == "fromPosition":
        analyzable = 1 if _header(headers, "FEN") else 0
    else:
        analyzable = 0

    ply_count = 0
    if node_game is not None:
        ply_count = sum(1 for _ in node_game.mainline_moves())
    else:
        analyzable = 0
        log.warning("Loading without a PGN: lichess:%s", game_id)

    opening = raw.get("opening") or {}
    name = str(opening.get("name") or _header(headers, "Opening") or "").strip()
    ended_ms = _int_or_none(raw.get("lastMoveAt")) or _int_or_none(raw.get("createdAt"))

    return Game(
        id=f"{SOURCE}:{game_id}",
        source=SOURCE,
        source_id=game_id,
        url=f"{GAME_URL_ROOT}{game_id}",
        end_time=ended_ms // 1000 if ended_ms is not None else None,
        time_class=SPEED_TO_TIME_CLASS.get(str(raw.get("speed") or "")),
        time_control=_time_control(raw, headers),
        rated=1 if raw.get("rated") else 0,
        white_name=white_name,
        white_rating=_int_or_none(white.get("rating")),
        black_name=black_name,
        black_rating=_int_or_none(black.get("rating")),
        my_color=my_color,
        result=result,
        termination=termination,
        eco=str(opening.get("eco") or _header(headers, "ECO") or "").strip() or None,
        opening_family=name.split(":", 1)[0].strip() or node_family(node_game, eco=opening.get("eco")),
        opening_name=name,
        plies=ply_count,
        pgn=pgn,
        analyzable=analyzable,
    )


def ingest_line(line: str, me: Iterable[str] | str | None) -> tuple[str, int | None]:
    """Sync. Inserts one NDJSON line and returns `(outcome, createdAt ms)`; outcome is `inserted`, `skipped`,
    `unfinished` (not inserted), `ongoing` (the resume point stops here) or `failed` (unreadable)."""
    try:
        raw = json.loads(line)
    except ValueError:
        log.warning("Could not read a Lichess line as JSON: %.80r", line)
        return "failed", None
    if not isinstance(raw, dict):
        return "failed", None
    created_ms = _int_or_none(raw.get("createdAt"))
    status = str(raw.get("status") or "")
    if status in ONGOING_STATUSES:
        return "ongoing", created_ms
    try:
        game = parse_game(raw, me=me)
    except Exception:  # noqa: BLE001 - one odd game must not keep out the rest
        log.warning("Could not normalise the Lichess game: %s", raw.get("id"), exc_info=True)
        return "failed", created_ms
    if game is None:
        return "unfinished", created_ms
    return ("inserted" if insert_game(game) else "skipped"), created_ms


def export_url(username: str) -> str:
    """Takes a validated username only (`accounts.normalize_username`); host and path are fixed."""
    return f"{EXPORT_ROOT}{username}"


def export_params(since_ms: int | None) -> dict[str, str]:
    params = {"pgnInJson": "true", "clocks": "true", "opening": "true", "sort": "dateAsc"}
    if since_ms:
        params["since"] = str(int(since_ms))
    return params


def _check_status(response: httpx.Response) -> None:
    status = response.status_code
    if status == 200:
        return
    if status == 404:
        raise NotFound(detail=status)
    if status == 429:
        raise rate_limited(PLATFORM, detail=status)
    raise upstream_error(PLATFORM, status)


@asynccontextmanager
async def open_export(client: httpx.AsyncClient, username: str, *, since_ms: int | None = None,
                      on_wait: Callable[[float], None] | None = None) -> AsyncIterator[httpx.Response]:
    """Yields a status-checked (200) streaming response; leaving the block, even by cancellation, closes it. 404 raises
    `user_not_found`, a first 429 retries after 1 minute, other statuses raise `upstream`; transport errors, also
    inside the block, become `network`. `on_wait(seconds)` is called before the 429 wait."""
    url = export_url(username)
    params = export_params(since_ms)
    headers = {"Accept": "application/x-ndjson"}
    for attempt in range(2):
        try:
            async with client.stream("GET", url, params=params, headers=headers) as response:
                if response.status_code == 429 and attempt == 0:
                    log.info("Lichess 429 — once more after %d s", RETRY_AFTER_429_S)
                else:
                    _check_status(response)
                    yield response
                    return
        except httpx.TransportError as exc:
            raise network_error(PLATFORM, exc) from exc
        if on_wait is not None:
            on_wait(RETRY_AFTER_429_S)
        await sleep(RETRY_AFTER_429_S)


__all__ = [
    "PLATFORM", "SOURCE", "EXPORT_ROOT", "RETRY_AFTER_429_S",
    "SPEED_TO_TIME_CLASS", "ONGOING_STATUSES", "UNFINISHED_STATUSES", "STATUS_TO_TERMINATION",
    "parse_game", "ingest_line", "export_url", "export_params", "open_export",
]

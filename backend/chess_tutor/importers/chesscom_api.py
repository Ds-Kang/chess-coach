"""Fetch games by username from the Chess.com PubAPI: the archives list gives monthly URLs, each month is `{"games": [...]}`
in the local archive shape (`chesscom_local.parse_game` is reused). Only URLs of the exact month shape are followed.
A month over by `LATE_S` and fetched to the end goes into `months_done` and is never requested again; other months are
re-fetched, skipping games before `partial[month] - LATE_S`. A month URL that answered 410 goes into `gone` and is never
requested again, not even by a full re-fetch. Only 429/5xx retry; connection errors stop with `network`."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable

import httpx

from .chesscom_local import parse_game
from .pgnio import insert_game
from .remote import Gone, NotFound, network_error, rate_limited, upstream_error

log = logging.getLogger(__name__)

PLATFORM = "chesscom"

API_ROOT = "https://api.chess.com/pub/player/"

ARCHIVE_URL = re.compile(r"https://api\.chess\.com/pub/player/([A-Za-z0-9_-]{3,25})/games/(\d{4})/(\d{2})")
"""The only accepted shape of a month URL from the list."""

TRIES = 4
MAX_WAIT_S = 60

LATE_S = 24 * 3600
"""Generous delay (seconds) before a finished game shows up in the monthly archive; the margin for calling a month
"over" and for skipping already fetched games."""

sleep = asyncio.sleep
"""Retry wait; tests swap it out."""


def archives_url(username: str) -> str:
    """Takes a validated username only (`accounts.normalize_username`); Chess.com paths are lowercase."""
    return f"{API_ROOT}{username.lower()}/games/archives"


def month_of(url: str) -> tuple[str, str] | None:
    """One URL from the list to `(rebuilt request URL, "YYYY-MM")`; None for any other shape."""
    match = ARCHIVE_URL.fullmatch(str(url).strip())
    if match is None:
        return None
    name, year, month = match.groups()
    if not 1 <= int(month) <= 12:
        return None
    return f"{API_ROOT}{name.lower()}/games/{year}/{month}", f"{year}-{month}"


def parse_archives(body: bytes) -> list[str]:
    """`{"archives": [url, ...]}` to a list of URLs; raises `upstream` for any other shape."""
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise upstream_error(PLATFORM, "archives: not json") from exc
    archives = data.get("archives") if isinstance(data, dict) else None
    if not isinstance(archives, list):
        raise upstream_error(PLATFORM, "archives: no list")
    return [str(url) for url in archives]


def month_start(month: str) -> int:
    """Epoch seconds of 00:00 UTC on the 1st of "YYYY-MM"."""
    year, mon = int(month[:4]), int(month[5:7])
    return int(datetime(year, mon, 1, tzinfo=timezone.utc).timestamp())


def month_end(month: str) -> int:
    """Epoch seconds of 00:00 UTC on the 1st of the month after "YYYY-MM"."""
    year, mon = int(month[:4]), int(month[5:7])
    year, mon = (year + 1, 1) if mon == 12 else (year, mon + 1)
    return int(datetime(year, mon, 1, tzinfo=timezone.utc).timestamp())


def _epoch(now: datetime) -> float:
    return (now if now.tzinfo else now.replace(tzinfo=timezone.utc)).timestamp()


def month_is_final(month: str, now: datetime) -> bool:
    """Whether the month may be recorded as fully imported: true once `LATE_S` has passed after the month ended."""
    return _epoch(now) >= month_end(month) + LATE_S


def partial_after(partial: dict, month: str) -> int | None:
    """Cut-off for re-fetching a month that is not over yet: the time of the request that read the month to the end
    minus `LATE_S`. None without a record (read everything)."""
    seen = partial.get(month) if isinstance(partial, dict) else None
    if isinstance(seen, bool) or not isinstance(seen, int):
        return None
    return seen - LATE_S


def plan_months(urls: Iterable[str], months_done: Iterable[str], *, now: datetime,
                gone: Iterable[str] = ()) -> tuple[list[tuple[str, str]], int]:
    """Months to fetch `[(request URL, "YYYY-MM")]` (oldest first) and how many were skipped as already fetched; over
    months in `months_done` and every month in `gone` are skipped, other URL shapes are dropped."""
    done = set(months_done)
    retired = set(gone)
    plan: dict[str, str] = {}
    already = 0
    for raw in urls:
        parsed = month_of(raw)
        if parsed is None:
            log.warning("Skipping an unexpected archive URL: %.120r", raw)
            continue
        url, month = parsed
        if month in plan:
            continue
        if month in retired or (month in done and month_is_final(month, now)):
            already += 1
            continue
        plan[month] = url
    return [(plan[month], month) for month in sorted(plan)], already


def _retry_wait(response: httpx.Response, attempt: int) -> float:
    retry_after = (response.headers.get("Retry-After") or "").strip()
    if retry_after.isdigit():
        return float(min(MAX_WAIT_S, int(retry_after)))
    return float(2 ** (attempt + 1))


async def get_bytes(client: httpx.AsyncClient, url: str, *,
                    on_wait: Callable[[float], None] | None = None) -> bytes:
    """Fetches one URL under `api.chess.com/pub/`; 404 raises `NotFound`, 410 raises `Gone`, 429/5xx retry (`TRIES`
    attempts in total), other statuses raise `upstream`. `on_wait(seconds)` is called before each wait so the screen can show it."""
    if not url.startswith(API_ROOT):
        raise ValueError(f"URLs outside api.chess.com/pub are not called: {url}")
    for attempt in range(TRIES):
        try:
            response = await client.get(url)
        except httpx.TransportError as exc:
            raise network_error(PLATFORM, exc) from exc
        status = response.status_code
        if status == 200:
            return response.content
        if status == 404:
            raise NotFound(detail=url)
        if status == 410:
            raise Gone(PLATFORM, detail=url)
        if status == 429 or status >= 500:
            if attempt == TRIES - 1:
                raise rate_limited(PLATFORM, status) if status == 429 else upstream_error(PLATFORM, status)
            wait = _retry_wait(response, attempt)
            log.info("Chess.com %d — retrying in %.0f s (%d/%d)", status, wait, attempt + 1, TRIES - 1)
            if on_wait is not None:
                on_wait(wait)
            await sleep(wait)
            continue
        raise upstream_error(PLATFORM, status)
    raise upstream_error(PLATFORM)  # unreachable (the loop returns or raises); for the type checker


@dataclass
class MonthResult:
    inserted: int = 0
    skipped: int = 0
    failed: int = 0
    complete: bool = True
    """False if cancelled midway; the month is then not recorded as done."""


def _ended_at_or_before(raw: object, after: int) -> bool:
    """Whether the game's `end_time` (UTC epoch seconds) is at or before `after`. False if unknown, so it is read."""
    if not isinstance(raw, dict):
        return False
    try:
        return int(raw.get("end_time")) <= after
    except (TypeError, ValueError):
        return False


def ingest_month(body: bytes, me: Iterable[str] | str | None,
                 cancel: threading.Event | None = None, *, after: int | None = None) -> MonthResult:
    """Sync. Normalises and inserts each game of one month (one commit per game). With `after` (UTC epoch seconds),
    games ending at or before it are neither read nor counted; `cancel` stops before the next game; raises `upstream`
    if the body is not JSON."""
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise upstream_error(PLATFORM, "month: not json") from exc
    games = data.get("games") if isinstance(data, dict) else None
    if not isinstance(games, list):
        raise upstream_error(PLATFORM, "month: no games")

    result = MonthResult()
    for raw in games:
        if cancel is not None and cancel.is_set():
            result.complete = False
            break
        if after is not None and _ended_at_or_before(raw, after):
            continue
        try:
            game = parse_game(raw, me=me)
        except Exception:  # noqa: BLE001 - one odd game must not keep out the rest
            result.failed += 1
            log.warning("Could not normalise the Chess.com game: %s",
                        raw.get("uuid") if isinstance(raw, dict) else None, exc_info=True)
            continue
        if insert_game(game):
            result.inserted += 1
        else:
            result.skipped += 1
    return result


__all__ = [
    "PLATFORM", "API_ROOT", "ARCHIVE_URL", "TRIES", "MAX_WAIT_S", "LATE_S",
    "archives_url", "month_of", "parse_archives", "month_start", "month_end",
    "month_is_final", "partial_after", "plan_months",
    "get_bytes", "MonthResult", "ingest_month",
]

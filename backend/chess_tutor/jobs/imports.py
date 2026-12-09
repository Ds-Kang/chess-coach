"""Imports games by username (Lichess, Chess.com): one asyncio task per import, one at a time per platform.
HTTP runs on the loop, PGN parsing and DB writes on threads; `cancel()` sets a thread flag, then cancels the task.
`sync` starts new-games-only imports for saved accounts, with a cooldown. State is in memory: a restart forgets
import records, not the stored games or the resume points in `accounts`."""
from __future__ import annotations

import asyncio
import functools
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from ..events import EventRing
from ..importers import accounts, chesscom_api, lichess_api
from ..importers.model import my_usernames
from ..importers.remote import FetchError, Gone, NotFound, new_client
from ..locales import message

log = logging.getLogger(__name__)

LIVE_STATES = ("queued", "running")

PROGRESS_INTERVAL_S = 0.25
"""Minimum seconds between `progress` events; phase changes go out at once."""

CURSOR_EVERY = 100

CANCEL_WAIT_S = 10.0
SHUTDOWN_WAIT_S = 5.0
"""How long app shutdown waits for imports to clean up before it continues anyway."""

clock = time.time
"""Now (UTC epoch seconds); tests swap it."""

KEEP_FINISHED = 50

SYNC_COOLDOWN_S = 300
"""Seconds before an account is checked again, counted from the start (success or failure)."""

FINAL_PHASE_KEYS = {"done": "import.final.done", "cancelled": "import.final.cancelled",
                    "failed": "import.final.failed"}
"""Final state to phase message key; the locale pack renders it when a snapshot is built."""


class _AccountGone(Exception):
    """The account of an `auto` import was removed. Stop quietly (do not bring the account back)."""


@dataclass
class ImportHandle:
    id: str
    platform: str
    username: str                 # as entered
    username_lc: str
    state: str = "queued"
    phase: str = ""
    phase_key: str = ""           # phase message key (`import.phase.*`, `import.final.*`); text via `phase_text`
    phase_params: dict = field(default_factory=dict)
    done: int = 0
    total: int | None = None
    inserted: int = 0
    skipped: int = 0
    failed: int = 0
    started_at: int | None = None
    finished_at: int | None = None
    error: dict | None = None
    full: bool = False            # "re-import from scratch": ignores the fetched range and the resume point
    auto: bool = False            # started by the automatic check (`sync`); the screen shows only a summary line
    ring: EventRing = field(default_factory=EventRing)
    task: asyncio.Task | None = None
    cancel_flag: threading.Event = field(default_factory=threading.Event)
    _last_progress: float = 0.0

    def set_phase_text(self, key: str, **params: Any) -> None:
        self.phase_key = key
        self.phase_params = params

    @property
    def phase_text(self) -> str:
        """The phase message rendered by the current locale pack."""
        return message(self.phase_key, **self.phase_params) if self.phase_key else ""

    def snapshot(self) -> dict:
        """The contract's `ImportSnapshot`: the body of `GET /api/imports/{id}` and of every SSE event except errors."""
        return {
            "import_id": self.id, "platform": self.platform, "username": self.username,
            "state": self.state, "phase": self.phase, "phase_text": self.phase_text,
            "done": self.done, "total": self.total,
            "inserted": self.inserted, "skipped": self.skipped, "failed": self.failed,
            "started_at": self.started_at, "finished_at": self.finished_at,
            "error": dict(self.error) if self.error else None, "full": self.full, "auto": self.auto,
        }

    @property
    def live(self) -> bool:
        return self.state in LIVE_STATES


class ImportRunner:
    """Import registry and executor; the lifespan creates one. `transport` is for tests (`httpx.MockTransport`)."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.transport = transport
        self.cooldown_s: float = SYNC_COOLDOWN_S
        self._imports: dict[str, ImportHandle] = {}
        self._locks: dict[str, asyncio.Lock] = {p: asyncio.Lock() for p in accounts.PLATFORMS}
        # (platform, lowercase username) -> last import start (UTC s), manual ones included.
        self._checked: dict[tuple[str, str], int] = {}
        # Same key -> (state, games inserted) of the last finished import.
        self._outcomes: dict[tuple[str, str], tuple[str, int]] = {}

    def get(self, import_id: str) -> ImportHandle | None:
        return self._imports.get(import_id)

    def live_for(self, platform: str, username: str) -> ImportHandle | None:
        lc = username.lower()
        return next((h for h in self._imports.values()
                     if h.platform == platform and h.username_lc == lc and h.live), None)

    def all(self) -> list[ImportHandle]:
        return list(self._imports.values())

    def start(self, platform: str, username: str, *, full: bool = False, auto: bool = False) -> ImportHandle:
        """Starts an import, or returns the running one for the same account (`full` is then ignored).
        `auto=True` is for `sync` only; a manual request joining a running `auto` import makes it manual.
        No await before registration, so call it on the event loop."""
        if platform not in accounts.PLATFORMS:
            raise ValueError(f"Unknown platform: {platform!r}")
        name = accounts.normalize_username(platform, username)
        if name is None:
            raise ValueError(f"Not a username shape: {username!r}")
        existing = self.live_for(platform, name)
        if existing is not None:
            if existing.auto and not auto:
                existing.auto = False
                self._progress(existing, force=True)
            return existing

        handle = ImportHandle(id=f"imp_{uuid.uuid4().hex[:12]}", platform=platform,
                              username=name, username_lc=name.lower(), full=bool(full), auto=bool(auto))
        self._checked[(platform, handle.username_lc)] = int(clock())
        handle.phase = "stream" if platform == "lichess" else "archives"
        if self._locks[platform].locked():
            handle.set_phase_text("import.phase.waiting")
        elif platform == "lichess":
            handle.set_phase_text("import.phase.stream", count=0)
        else:
            handle.set_phase_text("import.phase.archives")
        self._prune()
        self._imports[handle.id] = handle
        handle.task = asyncio.create_task(self._run(handle), name=f"import:{platform}:{handle.username_lc}")
        return handle

    def last_outcome(self, platform: str, username: str,
                     last_import_at: int | None = None) -> tuple[str | None, int | None]:
        """`(state, games inserted)` of the last finished check. After a restart: `("done", None)` if
        `last_import_at` exists, else `(None, None)`."""
        known = self._outcomes.get((platform, username.lower()))
        if known is not None:
            return known
        return ("done", None) if last_import_at is not None else (None, None)

    def last_checked(self, platform: str, username: str, last_import_at: int | None = None) -> int | None:
        """Last check time (UTC s): the later of the in-memory start time and the DB's `last_import_at`; None if
        neither exists."""
        values = [v for v in (self._checked.get((platform, username.lower())), last_import_at)
                  if isinstance(v, int) and not isinstance(v, bool)]
        return max(values) if values else None

    async def sync(self, *, force: bool = False) -> list[dict]:
        """`POST /api/accounts/sync`: per saved account, starts a new-games-only import or says why not (`reason` is
        None, "running" or "cooldown"; `force` skips the cooldown). No await after reading the account list."""
        rows = await asyncio.to_thread(accounts.sync_targets)
        now = int(clock())
        out: list[dict] = []
        for row in rows:
            platform, username = row["platform"], row["username"]
            if platform not in accounts.PLATFORMS or accounts.normalize_username(platform, username) is None:
                continue                                   # only with a hand-edited DB
            entry = {"platform": platform, "username": username}
            live = self.live_for(platform, username)
            last = self.last_checked(platform, username, row["last_import_at"])
            if live is not None:
                entry.update(state=live.state, import_id=live.id, reason="running")
            elif not force and last is not None and now - last < self.cooldown_s:
                entry.update(state="skipped", import_id=None, reason="cooldown")
            else:
                handle = self.start(platform, username, auto=True)
                last = self.last_checked(platform, username, row["last_import_at"])
                entry.update(state=handle.state, import_id=handle.id, reason=None)
            entry["last_checked_at"] = last
            entry["last_state"], entry["last_new"] = self.last_outcome(platform, username, row["last_import_at"])
            out.append(entry)
        return out

    def _prune(self) -> None:
        finished = [h for h in self._imports.values() if not h.live]
        for handle in finished[:max(0, len(finished) - KEEP_FINISHED + 1)]:
            self._imports.pop(handle.id, None)

    async def cancel(self, import_id: str) -> str | None:
        """Cancels, waits until it ends (at most `CANCEL_WAIT_S`) and returns the state; None for an unknown id."""
        handle = self.get(import_id)
        if handle is None:
            return None
        handle.cancel_flag.set()
        task = handle.task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=CANCEL_WAIT_S)
        return handle.state

    async def shutdown(self, timeout: float = SHUTDOWN_WAIT_S) -> None:
        """Lifespan shutdown: cancels every running import and waits at most `timeout`."""
        tasks = []
        for handle in self._imports.values():
            handle.cancel_flag.set()
            if handle.task is not None and not handle.task.done():
                handle.task.cancel()
                tasks.append(handle.task)
        if not tasks:
            return
        _done, pending = await asyncio.wait(tasks, timeout=timeout)
        if pending:
            log.warning("%d imports were not cleaned up within %.0f s. Continuing the shutdown.", len(pending), timeout)

    def _progress(self, handle: ImportHandle, *, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - handle._last_progress < PROGRESS_INTERVAL_S:
            return
        handle._last_progress = now
        handle.ring.publish("progress", handle.snapshot())

    async def _run(self, handle: ImportHandle) -> None:
        lock = self._locks[handle.platform]
        try:
            async with lock:
                if handle.auto and not await asyncio.to_thread(
                        accounts.account_exists, handle.platform, handle.username):
                    raise _AccountGone()
                handle.state = "running"
                handle.started_at = int(clock())     # the end of the fetched range, taken before requesting
                async with new_client(self.transport) as client:
                    if handle.platform == "lichess":
                        fetched_from, gap = await self._run_lichess(handle, client), None
                    else:
                        fetched_from, gap = await self._run_chesscom(handle, client)
                handle.phase = "finish"
                handle.set_phase_text("import.phase.finish")
                self._progress(handle, force=True)
                # If a month could not be fetched, the range stops at that month.
                until = handle.started_at if gap is None else min(handle.started_at, gap)
                await asyncio.to_thread(functools.partial(
                    accounts.finish_import, handle.platform, handle.username,
                    fetched_until=until, fetched_from=fetched_from))
            handle.state = "done"
        except asyncio.CancelledError:
            handle.state = "cancelled"
            raise
        except _AccountGone:
            log.info("Account was removed; not checking: %s/%s", handle.platform, handle.username)
            handle.state = "cancelled"
        except FetchError as exc:
            log.info("Import stopped %s/%s: %s (%s)", handle.platform, handle.username, exc.code, exc.detail)
            handle.state = "failed"
            handle.error = exc.body()
        except Exception:  # noqa: BLE001 - whatever breaks, the stream must signal its end
            log.exception("Import failed: %s/%s", handle.platform, handle.username)
            handle.state = "failed"
            handle.error = {"code": "internal", "message": message("error.internal.import")}
        finally:
            # No await here, so even another cancel cannot stop `error`, `done` and `close()` from going out.
            handle.finished_at = int(clock())
            if handle.state in FINAL_PHASE_KEYS:
                handle.set_phase_text(FINAL_PHASE_KEYS[handle.state])
            self._outcomes[(handle.platform, handle.username_lc)] = (handle.state, handle.inserted)
            if handle.error is not None:
                handle.ring.publish("error", dict(handle.error))
            handle.ring.publish("done", handle.snapshot())
            handle.ring.close()

    def _on_wait(self, handle: ImportHandle) -> Callable[[float], None]:
        """Reports waits after 429 or 5xx so the screen does not look frozen."""
        def on_wait(seconds: float) -> None:
            handle.set_phase_text("import.phase.wait", seconds=seconds)
            self._progress(handle, force=True)

        return on_wait

    async def _add_account(self, handle: ImportHandle) -> frozenset[str]:
        """Adds the account (re-marking old games) and computes `me` once. An `auto` import only checks that the
        account still exists."""
        def _sync() -> frozenset[str]:
            if handle.auto:
                if not accounts.account_exists(handle.platform, handle.username):
                    raise _AccountGone()
            else:
                accounts.add_account(handle.platform, handle.username)
            return my_usernames()

        return await asyncio.to_thread(_sync)

    async def _run_lichess(self, handle: ImportHandle, client: httpx.AsyncClient) -> int | None:
        """The start of the fetched history (the first game's `createdAt`, seconds); None unless fetched from the
        start."""
        handle.phase = "stream"
        handle.set_phase_text("import.phase.stream", count=0)
        self._progress(handle, force=True)
        cursor = await asyncio.to_thread(accounts.load_cursor, "lichess", handle.username)
        prior = cursor.get("since_ms") if isinstance(cursor.get("since_ms"), int) else None
        since = None if handle.full else prior

        newest = since            # latest createdAt among processed games (ms)
        first_created = None      # createdAt of the first game when fetching from the start (the history start)
        frozen = False            # after an ongoing game, the resume point no longer advances
        saved = prior
        account_ready = False
        unsaved = 0

        def point() -> int | None:
            # A from-scratch import that stops never moves the point behind the old one.
            if newest is None or prior is None:
                return newest if newest is not None else prior
            return max(newest, prior)

        try:
            async with lichess_api.open_export(client, handle.username, since_ms=since,
                                               on_wait=self._on_wait(handle)) as response:
                me = await self._add_account(handle)
                account_ready = True
                handle.set_phase_text("import.phase.stream", count=0)
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    outcome, created_ms = await asyncio.to_thread(lichess_api.ingest_line, line, me)
                    handle.done += 1
                    if outcome == "inserted":
                        handle.inserted += 1
                    elif outcome == "skipped":
                        handle.skipped += 1
                    elif outcome == "failed":
                        handle.failed += 1
                    if outcome == "ongoing":
                        frozen = True
                    elif created_ms is not None and not frozen:
                        newest = created_ms if newest is None else max(newest, created_ms)
                    if since is None and first_created is None and created_ms is not None:
                        first_created = created_ms
                    unsaved += 1
                    if unsaved >= CURSOR_EVERY and point() != saved:
                        value = point()
                        await asyncio.to_thread(accounts.save_cursor, "lichess", handle.username,
                                                {"since_ms": value})
                        saved, unsaved = value, 0
                    handle.set_phase_text("import.phase.stream", count=handle.done)
                    self._progress(handle)
        finally:
            final_point = point()
            if account_ready and final_point is not None and final_point != saved:
                # Even on cancel or failure keep the point of the games stored so far; the shield lets the write finish.
                try:
                    await asyncio.shield(asyncio.to_thread(
                        accounts.save_cursor, "lichess", handle.username, {"since_ms": final_point}))
                except Exception:  # noqa: BLE001
                    log.warning("Could not write the Lichess resume point: %s", handle.username, exc_info=True)
        handle.set_phase_text("import.phase.stream", count=handle.done)
        return first_created // 1000 if first_created is not None else None

    async def _run_chesscom(self, handle: ImportHandle,
                            client: httpx.AsyncClient) -> tuple[int | None, int | None]:
        """`(start of the fetched history, gap)` in UTC seconds. The start is the 1st of the earliest listed month.
        The gap is the 1st of the earliest month not fully fetched (404 etc.), which lowers the fetched range."""
        handle.phase = "archives"
        handle.set_phase_text("import.phase.archives")
        self._progress(handle, force=True)
        body = await chesscom_api.get_bytes(client, chesscom_api.archives_url(handle.username),
                                            on_wait=self._on_wait(handle))
        urls = chesscom_api.parse_archives(body)
        me = await self._add_account(handle)

        cursor = await asyncio.to_thread(accounts.load_cursor, "chesscom", handle.username)
        months_done = {str(m) for m in (cursor.get("months_done") or []) if isinstance(m, str)}
        gone = {str(m) for m in (cursor.get("gone") or []) if isinstance(m, str)}
        raw_partial = cursor.get("partial") if isinstance(cursor.get("partial"), dict) else {}
        # month -> request time (UTC s) of its last full read; games that ended up to a day before it are skipped.
        partial = {str(m): v for m, v in raw_partial.items()
                   if isinstance(v, int) and not isinstance(v, bool) and m not in months_done and m not in gone}
        now = datetime.fromtimestamp(clock(), timezone.utc)
        # From scratch: fetch finished months again and filter nothing. The records are only widened.
        plan, already = chesscom_api.plan_months(urls, set() if handle.full else months_done, now=now, gone=gone)
        log.info("Chess.com %s: %d months to fetch, %d already fetched", handle.username, len(plan), already)
        listed = sorted(m[1] for m in (chesscom_api.month_of(u) for u in urls) if m is not None)
        fetched_from = chesscom_api.month_start(listed[0]) if listed else None
        missed: list[str] = []

        async def save_cursor() -> None:
            state: dict[str, Any] = {"months_done": sorted(months_done)}
            if partial:
                state["partial"] = dict(sorted(partial.items()))
            if gone:
                state["gone"] = sorted(gone)
            await asyncio.shield(asyncio.to_thread(accounts.save_cursor, "chesscom", handle.username, state))

        handle.phase = "months"
        handle.total = len(plan)
        handle.done = 0
        for index, (url, month) in enumerate(plan, start=1):
            handle.set_phase_text("import.phase.month", month=month, index=index, total=len(plan))
            self._progress(handle, force=index == 1)
            requested_at = int(clock())                    # games that ended a day or more before this are all in it
            try:
                payload = await chesscom_api.get_bytes(client, url, on_wait=self._on_wait(handle))
            except NotFound:
                # Retried next time: in neither months_done nor partial, and the fetched range stops before it.
                log.warning("No Chess.com month archive (404). Skipping it this time: %s", month)
                missed.append(month)
                handle.done = index
                continue
            except Gone:
                # Chess.com asks that a 410 URL is never requested again: counted as fetched, recorded in `gone`.
                log.warning("Chess.com month archive is gone (410). It will not be requested again: %s", month)
                gone.add(month)
                partial.pop(month, None)
                await save_cursor()
                handle.done = index
                continue
            handle.set_phase_text("import.phase.month", month=month, index=index, total=len(plan))  # undo "waiting"
            after = None if handle.full else chesscom_api.partial_after(partial, month)
            result = await asyncio.to_thread(functools.partial(
                chesscom_api.ingest_month, payload, me, handle.cancel_flag, after=after))
            handle.inserted += result.inserted
            handle.skipped += result.skipped
            handle.failed += result.failed
            if result.complete:
                if chesscom_api.month_is_final(month, now):
                    months_done.add(month)
                    partial.pop(month, None)
                else:
                    partial[month] = max(requested_at, partial.get(month, 0))
                await save_cursor()
            else:
                missed.append(month)
            handle.done = index
            self._progress(handle)
        gap = chesscom_api.month_start(min(missed)) if missed else None
        return fetched_from, gap


__all__ = ["ImportRunner", "ImportHandle", "LIVE_STATES", "SYNC_COOLDOWN_S"]

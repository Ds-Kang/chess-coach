"""Import-by-username routes (contract section 2 "Imports"): accounts list/sync/delete, imports start/get/cancel/events.
Usernames are checked against the contract's regex before any request (`bad_username` 400) because they go into the URL
path. Import state lives only in memory (`jobs/imports.py`), so old ids are 404 after a restart. The stream follows the
job stream (`api/jobs.py`): a request outside the 512-event buffer re-syncs with `error{code:"stream_gap"}`, `snapshot`."""
from __future__ import annotations

from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel

from ..importers import accounts
from ..jobs.imports import ImportHandle, ImportRunner
from .deps import db_run, state_part
from .errors import ApiError, bad_request, not_found
from .sse import ring_stream, sse_response

router = APIRouter(tags=["imports"])


class ImportBody(BaseModel):
    # Defaults so a missing field gets our error (400) instead of 422.
    platform: str = ""
    username: str = ""
    # True: ignore the periods already fetched and re-import from the start; default: new games only.
    full: bool = False


def get_imports(request: Request) -> ImportRunner:
    # The lifespan always creates it, so the 503 is unreachable.
    return state_part(request, "imports",
                      lambda: ApiError("imports_unavailable", "error.imports_unavailable", status=503))


def _platform(value: str | None) -> str:
    platform = accounts.normalize_platform(value)
    if platform is None:
        raise bad_request("bad_platform", "error.bad_platform", detail=value)
    return platform


_BAD_USERNAME_KEYS = {"chesscom": "error.bad_username.chesscom", "lichess": "error.bad_username.lichess"}
"""Platform -> message key for the username shape (as `accounts.USERNAME_PATTERNS`)."""


def _username(platform: str, value: str | None) -> str:
    name = accounts.normalize_username(platform, value)
    if name is None:
        raise bad_request("bad_username", _BAD_USERNAME_KEYS[platform])
    return name


def _require(runner: ImportRunner, import_id: str) -> ImportHandle:
    handle = runner.get(import_id)
    if handle is None:
        raise not_found("error.not_found.import", detail=import_id)
    return handle


@router.get("/accounts")
async def list_accounts() -> dict:
    return {"accounts": await db_run(accounts.list_accounts)}


class SyncBody(BaseModel):
    # True: the Settings page's "Sync now" — skip the cooldown (a running import is still reused).
    force: bool = False


@router.post("/accounts/sync")
async def sync_accounts(body: SyncBody | None = None, runner=Depends(get_imports)) -> dict:
    """Automatic check: a new-games-only import for each saved account, skipping cooldowns and running ones; the real
    rate limit is the server's cooldown (`jobs/imports.py`)."""
    return {"accounts": await runner.sync(force=bool(body and body.force))}


@router.delete("/accounts/{platform}/{username}")
async def delete_account(platform: str, username: str, runner=Depends(get_imports)) -> dict:
    """Forget an account. Games and `my_color` stay. A running import for that account is stopped first."""
    platform = _platform(platform)
    name = _username(platform, username)
    live = runner.live_for(platform, name)
    if live is not None:
        await runner.cancel(live.id)
    return {"removed": await db_run(accounts.remove_account, platform, name)}


@router.post("/imports")
async def create_import(body: ImportBody, runner=Depends(get_imports)) -> dict:
    """Start an import. If one for the same (platform, lowercase username) is running, return its id."""
    platform = _platform(body.platform)
    name = _username(platform, body.username)
    handle = runner.start(platform, name, full=body.full)
    return {"import_id": handle.id, "state": handle.state}


@router.get("/imports/{import_id}")
async def get_import(import_id: str, runner=Depends(get_imports)) -> dict:
    return _require(runner, import_id).snapshot()


@router.post("/imports/{import_id}/cancel")
async def cancel_import(import_id: str, runner=Depends(get_imports)) -> dict:
    """Cancels the task: running requests and streams close at once; games stored so far stay."""
    _require(runner, import_id)
    return {"state": await runner.cancel(import_id)}


def _import_events(handle: ImportHandle, last_event_id: str | None) -> AsyncIterator[Any]:
    """Replay then live over the import's ring (`sse.ring_stream`); a late `done` is the final snapshot."""
    return ring_stream(handle.ring, last_event_id, snapshot=handle.snapshot, final_done=handle.snapshot)


@router.get("/imports/{import_id}/events")
async def import_events(
    import_id: str,
    last_event_id: str | None = Query(None),
    header_last_event_id: str | None = Header(None, alias="Last-Event-ID"),
    runner=Depends(get_imports),
):
    handle = _require(runner, import_id)
    return sse_response(_import_events(handle, header_last_event_id or last_event_id))


__all__ = ["router", "get_imports"]

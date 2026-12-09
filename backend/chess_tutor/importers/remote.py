"""Shared parts for the platforms that fetch games by username (Lichess, Chess.com): UA, errors, HTTP client. Our own
UA is sent (the default is blocked: Chess.com 403, Lichess 404), one request at a time per platform (`jobs/imports.py`
enforces it), fixed hosts only, no redirects. `FetchError.body()` is the SSE `error` event data."""
from __future__ import annotations

from typing import Any

import httpx

from .. import __version__
from ..locales import message
from .accounts import PLATFORM_NAMES

USER_AGENT = f"chess-coach/{__version__} (local desktop app; +https://github.com/Ds-Kang/chess-coach)"
"""Both platforms block default UAs (python-httpx etc.). The Chess.com PubAPI asks for contact information in it, so
the developer can be reached before a block."""

TIMEOUT = httpx.Timeout(30.0, connect=15.0, read=60.0)
"""Connect 15 s, read 60 s. Gaps between games in the Lichess stream are about 1 s at most, so 60 s means the
connection is gone."""


class FetchError(Exception):
    """Why an import stopped: `code`, plus the `key` and `params` of the screen message (`locales.message_keys`)."""

    def __init__(self, code: str, key: str, *, params: dict[str, Any] | None = None, detail: Any = None) -> None:
        super().__init__(code, key)
        self.code = code
        self.key = key
        self.params = dict(params) if params else {}
        self.detail = detail

    @property
    def message(self) -> str:
        return message(self.key, **self.params)

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"

    def body(self) -> dict:
        """`{code, message}`, the shape of `api.errors.error_body` (detail goes to the log only)."""
        return {"code": self.code, "message": self.message}


class NotFound(FetchError):
    """404: `user_not_found` for the archive list; for a single month only that month is skipped."""

    def __init__(self, detail: Any = None) -> None:
        super().__init__("user_not_found", "error.user_not_found", detail=detail)


class Gone(FetchError):
    """410: the URL is retired and must never be requested again (Chess.com PubAPI). Shown as `upstream`."""

    def __init__(self, platform: str, detail: Any = None) -> None:
        super().__init__("upstream", "error.upstream", params={"site": _name(platform)}, detail=detail)


def _name(platform: str) -> str:
    return PLATFORM_NAMES.get(platform, platform)


def rate_limited(platform: str, detail: Any = None) -> FetchError:
    return FetchError("rate_limited", "error.rate_limited", params={"site": _name(platform)}, detail=detail)


def network_error(platform: str, exc: BaseException | None = None) -> FetchError:
    return FetchError("network", "error.network", params={"site": _name(platform)},
                      detail=type(exc).__name__ if exc is not None else None)


def upstream_error(platform: str, status: int | None = None) -> FetchError:
    return FetchError("upstream", "error.upstream", params={"site": _name(platform)}, detail=status)


def new_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """One client per import. Tests pass an `httpx.MockTransport` as `transport`."""
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT,
        follow_redirects=False,
        transport=transport,
    )


__all__ = [
    "USER_AGENT", "TIMEOUT",
    "FetchError", "NotFound", "Gone",
    "rate_limited", "network_error", "upstream_error", "new_client",
]

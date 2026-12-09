"""One error shape for every failure, built only by `error_body()`.

    {"code": "bad_fen", "message": "<one sentence from the active locale pack>", "detail": ...}

`message` (the contract's field name, whatever the locale) is shown to the user as is by the frontend's
`ApiError.messageKo` (`lib/api/http.ts`). SSE `event: error` data has the same shape (contract section 3).

Callers pass an error code, a message key (`error.<code>[.<variant>]`, `locales.message_keys`) and params; the active
locale pack writes the sentence when the body is built. `detail` carries only a short cause (never a stack trace);
the full exception goes to the server log.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..locales import message

log = logging.getLogger(__name__)


def error_body(code: str, key: str, detail: Any = None, *, params: dict[str, Any] | None = None,
               locale: str | None = None) -> dict:
    """The error body of contract section 3 (SSE `event: error` carries it as is). `message` is rendered from `key`
    and `params` by the pack of `locale`, or of the current locale when None (the chat stream passes its fixed one)."""
    body: dict[str, Any] = {"code": code, "message": message(key, locale, **(params or {}))}
    if detail is not None:
        body["detail"] = detail
    return body


class ApiError(Exception):
    """The only error type routes raise: status code, message key and params. The sentence is rendered when the body
    is built."""

    def __init__(self, code: str, key: str, *, params: dict[str, Any] | None = None, status: int = 400,
                 detail: Any = None) -> None:
        super().__init__(code, key)
        self.code = code
        self.key = key
        self.params = dict(params) if params else {}
        self.status = status
        self.detail = detail

    @property
    def message(self) -> str:
        """The sentence shown to the user (current locale pack)."""
        return message(self.key, **self.params)

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"

    def body(self) -> dict:
        return error_body(self.code, self.key, self.detail, params=self.params)

    def response(self) -> JSONResponse:
        return JSONResponse(self.body(), status_code=self.status)


def not_found(key: str, *, code: str = "not_found", params: dict[str, Any] | None = None,
              detail: Any = None) -> ApiError:
    return ApiError(code, key, params=params, status=404, detail=detail)


def bad_request(code: str, key: str, *, params: dict[str, Any] | None = None, detail: Any = None) -> ApiError:
    return ApiError(code, key, params=params, status=400, detail=detail)


def unavailable(code: str, key: str, *, params: dict[str, Any] | None = None, detail: Any = None) -> ApiError:
    return ApiError(code, key, params=params, status=503, detail=detail)


def _detail(detail: Any, detail_key: str | None) -> Any:
    """The value for `detail`. With `detail_key`, that message (`detail.*`) rendered by the current pack."""
    return message(detail_key) if detail_key is not None else detail


def bad_fen(detail: Any = None, *, detail_key: str | None = None) -> ApiError:
    return bad_request("bad_fen", "error.bad_fen", detail=_detail(detail, detail_key))


def bad_budget(name: str) -> ApiError:
    return bad_request("bad_budget", "error.bad_budget", params={"name": name}, detail=name)


def engine_unavailable(detail: Any = None, *, detail_key: str | None = None) -> ApiError:
    return unavailable("engine_unavailable", "error.engine_unavailable", detail=_detail(detail, detail_key))


def not_analyzable(detail: Any = None) -> ApiError:
    """`games.analyzable=0` (Chess960, variants, unreadable moves): viewable but never sent to the engine."""
    return bad_request("not_analyzable", "error.not_analyzable", detail=detail)


def install_error_handlers(app: FastAPI) -> None:
    """Install the error handlers on the app (called once by `create_app()`)."""

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        if exc.status >= 500:
            log.warning("API error %s: %s", exc.code, exc.message)
        return exc.response()

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # pydantic's English messages are not shown to the user. Only the field names go into detail.
        fields = []
        for err in exc.errors():
            loc = [str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path")]
            fields.append(".".join(loc) or message("detail.body_field"))
        return JSONResponse(
            error_body("bad_request", "error.bad_request", {"fields": fields}),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code == 404 else f"http_{exc.status_code}"
        key = "error.not_found.http" if exc.status_code == 404 else "error.http"
        return JSONResponse(error_body(code, key, exc.detail), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(_request: Request, exc: Exception) -> JSONResponse:
        log.exception("Unhandled exception")
        return JSONResponse(
            error_body("internal", "error.internal", type(exc).__name__),
            status_code=500,
        )


__all__ = [
    "ApiError", "error_body", "install_error_handlers",
    "not_found", "bad_request", "unavailable",
    "bad_fen", "bad_budget", "engine_unavailable", "not_analyzable",
]

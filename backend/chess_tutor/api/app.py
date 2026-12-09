"""FastAPI app assembly. Run `python -m uvicorn chess_tutor.api.app:app --app-dir backend --port 8000
--timeout-graceful-shutdown 3`, never `--reload` (orphans the engines); without the timeout Ctrl+C hangs on open SSE.
No `GZipMiddleware` (it swallows the SSE stream). Engines failing to start does not stop the app: lists and judgements
work without them and only the analysis routes return 503."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Iterable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.staticfiles import NotModifiedResponse

from .. import __version__, app_settings, db
from ..analysis.engine_loop import Engines
from ..importers.openings import fill_opening_families
from ..jobs import ImportRunner, JobRunner
from ..jobs.prewarm import PrewarmRunner
from ..jobs.rejudge import (rejudge_allowed_draw, rejudge_best_set, rejudge_book, rejudge_claimed_draw,
                            rejudge_legacy)
from ..settings import Settings, get_settings
from ..style.deep import DeepRunner
from ..style.indexer import StyleIndexer
from . import analysis as analysis_routes
from . import chat as chat_routes
from . import games as games_routes
from . import imports as imports_routes
from . import settings as settings_routes
from . import jobs as jobs_routes
from . import prewarm as prewarm_routes
from . import style as style_routes
from . import style_deep as style_deep_routes
from .deps import AppState
from .errors import error_body, install_error_handlers

log = logging.getLogger(__name__)

API_PREFIX = "/api"
ALLOW_ORIGINS_ENV = "CHESS_TUTOR_ALLOW_ORIGINS"

ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
"""Accepted `Host` names, port ignored. Blocks DNS rebinding: the browser treats the attack page as same-origin, but the
`Host` is still the attacker's domain."""

SECURITY_HEADERS = (
    (b"x-frame-options", b"DENY"),
    (b"content-security-policy", b"frame-ancestors 'none'"),
    (b"x-content-type-options", b"nosniff"),
)
"""Added to every response so other sites cannot frame this app (clickjacking)."""

STARTUP_REJUDGES = (
    (rejudge_legacy, "Could not rejudge old judgements"),
    (rejudge_best_set, "Could not rejudge with the best-set rule"),
    (rejudge_book, "Could not rejudge with the opening-theory rule"),
    (rejudge_claimed_draw, "Could not rejudge last moves ending in a claimed draw"),
    (rejudge_allowed_draw, "Could not rejudge moves that allowed a claimed draw"),
    (fill_opening_families, "Could not fill in the opening of stored games"),
)
"""Run in order at startup. None uses the engine; all are idempotent (the draw ones and the opening fill skip via a
`meta` marker)."""


def _host_name(raw: str) -> str:
    """`Host` header value -> just the name (lowercase, port and IPv6 brackets removed)."""
    value = raw.strip().lower()
    if value.startswith("["):
        return value[1:].split("]", 1)[0]
    return value.rsplit(":", 1)[0] if ":" in value else value


class LocalOnlyMiddleware:
    """Raw ASGI middleware (no authentication, so this is the gatekeeper): rejects a foreign `Host` (400) and cross-site
    `/api/*` requests (403) and adds `SECURITY_HEADERS`. Not `BaseHTTPMiddleware`, which can hold up SSE."""

    def __init__(self, app, *, allow_origins: Iterable[str] = ()) -> None:
        self.app = app
        # Origins opened for CORS (`CHESS_TUTOR_ALLOW_ORIGINS`) are accepted even when cross-site.
        self.allow_origins = frozenset(allow_origins)

    def _reject(self, scope, headers: Headers) -> tuple[int, dict] | None:
        host = headers.get("host", "")
        if _host_name(host) not in ALLOWED_HOSTS:
            return 400, error_body("bad_host", "error.bad_host", host)
        path = scope.get("path", "")
        if path == API_PREFIX or path.startswith(API_PREFIX + "/"):
            site = headers.get("sec-fetch-site", "").strip().lower()
            if site == "cross-site" and headers.get("origin") not in self.allow_origins:
                return 403, error_body("cross_site", "error.cross_site")
        return None

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                raw = list(message.get("headers") or [])
                present = {name.lower() for name, _ in raw}
                raw.extend(item for item in SECURITY_HEADERS if item[0] not in present)
                message = {**message, "headers": raw}
            await send(message)

        rejected = self._reject(scope, Headers(scope=scope))
        if rejected is not None:
            status, body = rejected
            await JSONResponse(body, status_code=status)(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)


def _make_lifespan(settings: Settings):
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state = AppState(settings=settings, started_at=time.time())
        app.state.tutor = state

        # DB first (the cache needs the schema); this creates the loop thread's connection for shutdown to close.
        db.init_db()
        # Before the engines, so the first screen shows the new labels; a failure does not stop the server.
        for rejudge, failure in STARTUP_REJUDGES:
            try:
                await asyncio.to_thread(rejudge)
            except Exception:  # noqa: BLE001
                log.warning(failure, exc_info=True)

        # Read once; a change applies on the next start.
        try:
            state.engine_requested = await asyncio.to_thread(app_settings.engine_path)
        except Exception:  # noqa: BLE001 - an unreadable choice means the bundled engine
            log.warning("Could not read the engine choice. Using the bundled engine.", exc_info=True)
            state.engine_requested = None
        try:
            state.engines = await asyncio.to_thread(
                Engines.start,
                chat_size=settings.chat_pool,
                batch_size=settings.batch_pool,
                hash_mb=settings.hash_mb,
                engine_path=state.engine_requested,
            )
            log.info("Engines ready: %s (chat %d + batch %d)",
                     state.engines.engine_id, settings.chat_pool, settings.batch_pool)
        except Exception:  # noqa: BLE001 - lists and judgements must work without engines
            log.exception("Could not start the engines. Analysis routes return 503.")
            state.engines = None

        if state.engines is not None:
            try:
                await asyncio.to_thread(games_routes.record_engine_name, state.engines.engine_id,
                                        getattr(state.engines, "name", None))
            except Exception:  # noqa: BLE001 - the name only labels judgements; the app works without it
                log.warning("Could not record the engine name", exc_info=True)
            state.jobs = JobRunner(state.engines)
            state.prewarm = PrewarmRunner(state.engines)
            state.style_deep = DeepRunner(state.engines)
        state.style = StyleIndexer()
        # Clean up 'running' jobs left by the last run, even without engines.
        await JobRunner.recover()
        # Imports need no engines.
        state.imports = ImportRunner()

        try:
            yield
        finally:
            # Stop imports first; the wait is capped so an open HTTP stream cannot hold the process.
            if state.imports is not None:
                try:
                    await state.imports.shutdown()
                except Exception:  # noqa: BLE001
                    log.warning("Import cleanup failed", exc_info=True)
            # Dev experiments (own engines and subprocesses) first: once jobs and engines are closed, they cannot be cleaned up.
            if getattr(app.state, "dev_mounted", False):
                _shutdown_dev_experiments()
            # Cancel prewarm before the pools close, so the cancel reaches the engine `stop`.
            if state.prewarm is not None:
                try:
                    await state.prewarm.shutdown()
                except Exception:  # noqa: BLE001
                    log.warning("Prewarm cleanup failed", exc_info=True)
            # Deep analysis uses the batch pool: cancel it before the pool closes; it waits for the game being written.
            if state.style_deep is not None:
                try:
                    await state.style_deep.shutdown()
                except Exception:  # noqa: BLE001
                    log.warning("Playstyle deep-analysis cleanup failed", exc_info=True)
            # The indexer stops before the DB closes; it waits for the running chunk (at most one game).
            if state.style is not None:
                try:
                    await state.style.shutdown()
                except Exception:  # noqa: BLE001
                    log.warning("Playstyle indexer cleanup failed", exc_info=True)
            if state.jobs is not None:
                try:
                    await state.jobs.shutdown()
                except Exception:  # noqa: BLE001
                    log.warning("Job cleanup failed", exc_info=True)
            if state.engines is not None:
                await asyncio.to_thread(state.engines.close)
            # Close this thread's connection to tidy the WAL.
            db.close()
            log.info("Shutdown complete")

    return lifespan


def _shutdown_dev_experiments() -> None:
    from ..dev import experiments as dev_experiments

    try:
        dev_experiments.shutdown_all()
    except Exception:  # noqa: BLE001
        log.warning("Dev experiment cleanup failed", exc_info=True)


IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"
"""`Cache-Control` of the frontend files. Without one the browser guesses a freshness from `Last-Modified` and keeps
showing an old icon or an old `index.html` after an upgrade."""


class HashedAssets(StaticFiles):
    """`/assets`: Vite puts a content hash in every file name there, so a cached copy is never stale."""

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["cache-control"] = IMMUTABLE
        return response


def _revalidated_file(path, request: Request) -> Response:
    """A dist root file that the browser must revalidate on every use; a matching ETag gets 304."""
    response = FileResponse(path, stat_result=os.stat(path), headers={"cache-control": REVALIDATE})
    if_none_match = request.headers.get("if-none-match")
    if if_none_match:
        tags = [tag.strip().removeprefix("W/") for tag in if_none_match.split(",")]
        if response.headers["etag"] in tags or "*" in tags:
            return NotModifiedResponse(response.headers)
    return response


def _mount_frontend(app: FastAPI, settings: Settings) -> None:
    """Serve `frontend/dist` from the same origin. GETs outside `/api` and `/assets` get index.html."""
    dist = settings.frontend_dist
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", HashedAssets(directory=str(assets)), name="assets")

    index = settings.frontend_index
    root = dist.resolve()
    # Never touch the file system with the request path: pick from the files scanned at start. On Windows a
    # `\\host\share\x` path (%5C%5C in a URL) is absolute and would go out over SMB, leaking the NTLM hash.
    files = {path.relative_to(root).as_posix(): path for path in root.rglob("*") if path.is_file()}

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str, request: Request):
        if full_path.startswith("api/") or full_path == "api":
            # An unknown API path must not fall through to index.html (the frontend would parse HTML as JSON).
            return JSONResponse(error_body("not_found", "error.not_found.route", full_path),
                                status_code=404)
        return _revalidated_file(files.get(full_path, index), request)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    app = FastAPI(
        title="Chess Coach",
        version=__version__,
        description="Chess fundamentals coach: answers only from engine-verified facts.",
        lifespan=_make_lifespan(settings),
        docs_url="/docs" if settings.dev else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.dev else None,
    )
    install_error_handlers(app)

    origins = [o.strip() for o in (os.environ.get(ALLOW_ORIGINS_ENV) or "").split(",") if o.strip()]
    if origins:
        from fastapi.middleware.cors import CORSMiddleware
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["*"],
            expose_headers=["Last-Event-ID"],
        )

    app.include_router(games_routes.router, prefix=API_PREFIX)
    app.include_router(analysis_routes.router, prefix=API_PREFIX)
    app.include_router(jobs_routes.router, prefix=API_PREFIX)
    app.include_router(prewarm_routes.router, prefix=API_PREFIX)
    app.include_router(chat_routes.router, prefix=API_PREFIX)
    app.include_router(imports_routes.router, prefix=API_PREFIX)
    app.include_router(settings_routes.router, prefix=API_PREFIX)
    app.include_router(style_routes.router, prefix=API_PREFIX)
    app.include_router(style_deep_routes.router, prefix=API_PREFIX)

    if settings.dev:
        _install_dev(app)

    if settings.has_frontend_build and not settings.is_dev:
        _mount_frontend(app, settings)
    else:
        @app.get("/", include_in_schema=False)
        async def root() -> dict:
            return {"name": "Chess Coach", "mode": settings.mode,
                    "api": API_PREFIX, "dev": settings.dev}

    # Added last = outermost: rejected requests never reach the CORS or performance middleware.
    app.add_middleware(LocalOnlyMiddleware, allow_origins=origins)
    return app


def _install_dev(app: FastAPI) -> None:
    """Mount the developer router (`/api/dev`) and the performance middleware."""
    from ..dev import perf
    from .dev import router as dev_router

    app.include_router(dev_router, prefix=f"{API_PREFIX}/dev")
    app.state.dev_mounted = True
    log.info("Mounted the developer router: %s/dev", API_PREFIX)
    try:
        perf.install(app)
        log.info("Installed the performance middleware.")
    except Exception:  # noqa: BLE001
        log.warning("Performance middleware install failed", exc_info=True)


# uvicorn loads it as `chess_tutor.api.app:app`.
app = create_app(get_settings())


__all__ = ["create_app", "app", "API_PREFIX", "ALLOWED_HOSTS", "LocalOnlyMiddleware"]

"""Request timing: raw ASGI middleware, ring buffer and per-route aggregates. Raw ASGI, not `BaseHTTPMiddleware`,
because SSE endpoints must send their first event at once (only `send` is wrapped). TTFB and total are recorded
separately (an SSE route has TTFB 20 ms / total 120 s). Percentiles are linear-interpolated; tail quantiles are
withheld for small samples (p95 needs n>=20, p99 n>=100, `TAIL_MIN_N`) because they would just be the max."""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import uuid
from collections import Counter, deque
from typing import Any

from ..stats import TAIL_MIN_N, tail_percentile
from ..stats import describe_linear as describe
from ..stats import percentile_linear as percentile
from . import sim as sim_module

RING_MAX = 5000
# Samples kept per route (percentiles need the values).
ROUTE_SAMPLES = 2000

_BODY_SNIFF = b"text/event-stream"


# Percentile helpers come from `chess_tutor.stats`; re-exported for `experiments` and tests.


def _ms(x: float | None) -> float | None:
    return None if x is None else round(x, 2)


# A path segment that looks like an id; a fallback when no route template is available.
_ID_SEGMENT = re.compile(
    r"^(?:\d+|[0-9a-fA-F]{8,}|[0-9a-zA-Z_.:-]{20,}|chesscom:.+|pgn:.+)$"
)


def _normalize_path(path: str) -> str:
    """`/api/games/chesscom:ab12/judgements` → `/api/games/{id}/judgements`."""
    parts = []
    for seg in path.split("/"):
        parts.append("{id}" if seg and _ID_SEGMENT.match(seg) else seg)
    return "/".join(parts) or "/"


def _remount(template: str, path: str) -> str:
    """Puts back the prefix a nested `include_router(prefix=...)` cut off the relative `path_format` (the leading
    segments of the real path, as many as the segment counts differ)."""
    if ":path}" in template:          # leave the wildcard (SPA fallback) alone
        return template
    t_parts = [p for p in template.split("/") if p]
    p_parts = [p for p in path.split("/") if p]
    extra = len(p_parts) - len(t_parts)
    if extra <= 0:
        return template
    return "/" + "/".join(p_parts[:extra]) + template


def route_template(scope: dict) -> str:
    """The route template (`/api/games/{game_id}`) when available, else the normalized path. FastAPI puts the route in
    the scope only after the downstream returns; 404/405 match no route."""
    route = scope.get("route")
    path = scope.get("path") or "/"
    for attr in ("path_format", "path"):
        value = getattr(route, attr, None)
        if isinstance(value, str) and value:
            return _remount(value, path)
    return _normalize_path(path)


def route_key(scope: dict) -> str:
    return f"{scope.get('method', '?')} {route_template(scope)}"


class RouteStat:
    """Running totals for one route; only the latest ROUTE_SAMPLES samples are kept."""

    __slots__ = ("route", "n", "errors", "streaming", "bytes_total", "last_at",
                 "totals", "ttfbs", "statuses", "max_total", "max_ttfb")

    def __init__(self, route: str) -> None:
        self.route = route
        self.n = 0
        self.errors = 0
        self.streaming = 0
        self.bytes_total = 0
        self.last_at = 0.0
        self.max_total = 0.0
        self.max_ttfb = 0.0
        self.totals: deque[float] = deque(maxlen=ROUTE_SAMPLES)
        self.ttfbs: deque[float] = deque(maxlen=ROUTE_SAMPLES)
        self.statuses: Counter = Counter()

    def add(self, sample: dict) -> None:
        self.n += 1
        status = int(sample.get("status") or 0)
        self.statuses[status] += 1
        if status >= 500 or sample.get("error"):
            self.errors += 1
        if sample.get("streaming"):
            self.streaming += 1
        self.bytes_total += int(sample.get("bytes") or 0)
        self.last_at = float(sample.get("at") or 0.0)
        total = float(sample.get("total_ms") or 0.0)
        ttfb = float(sample.get("ttfb_ms") or 0.0)
        self.totals.append(total)
        self.ttfbs.append(ttfb)
        self.max_total = max(self.max_total, total)
        self.max_ttfb = max(self.max_ttfb, ttfb)

    def to_dict(self) -> dict:
        totals = list(self.totals)
        ttfbs = list(self.ttfbs)
        return {
            "route": self.route,
            "n": self.n,
            # p50/p95/p99/max are based on total; p95/p99 are null for few samples (TAIL_MIN_N).
            "p50": _ms(percentile(totals, 0.50)),
            "p95": _ms(tail_percentile(totals, 0.95)),
            "p99": _ms(tail_percentile(totals, 0.99)),
            "max": round(self.max_total, 2),
            "errors": self.errors,
            # Extra fields: for a streaming route, total alone says nothing.
            "ttfb_p50": _ms(percentile(ttfbs, 0.50)),
            "ttfb_p95": _ms(tail_percentile(ttfbs, 0.95)),
            "ttfb_p99": _ms(tail_percentile(ttfbs, 0.99)),
            "ttfb_max": round(self.max_ttfb, 2),
            "streaming": self.streaming,
            "bytes_total": self.bytes_total,
            "statuses": dict(sorted(self.statuses.items())),
            "last_at": self.last_at,
            "samples": len(totals),
        }


class PerfRecorder:
    """Ring buffer + per-route aggregation, shared by the middleware and /api/dev/perf. One lock: records can come from
    several threads."""

    def __init__(self, *, ring_max: int = RING_MAX) -> None:
        self._lock = threading.Lock()
        self._recent: deque[dict] = deque(maxlen=ring_max)
        self._routes: dict[str, RouteStat] = {}
        self._seq = 0
        self.started_at = time.time()

    def record(self, sample: dict) -> dict:
        with self._lock:
            self._seq += 1
            sample["seq"] = self._seq
            self._recent.append(sample)
            stat = self._routes.get(sample["route"])
            if stat is None:
                stat = self._routes[sample["route"]] = RouteStat(sample["route"])
            stat.add(sample)
        return sample

    def snapshot(self, *, limit: int = 100, route: str | None = None,
                 min_total_ms: float | None = None) -> dict:
        """`{routes:[{route,n,p50,p95,p99,max,errors}], recent:[...], totals, filtered?}`, newest `recent` first.

        `totals` always covers the whole recorder. With a filter, `filtered` counts what matches it: `routes`,
        `requests` and `errors` follow `route` only (they are per-route aggregates), `recent` counts the matching
        ring-buffer rows before `limit`."""
        with self._lock:
            all_routes = [stat.to_dict() for stat in self._routes.values()]
            recent = list(self._recent)
            seq = self._seq
            buffer_max = self._recent.maxlen
            started = self.started_at
        buffered = len(recent)
        routes = all_routes
        if route:
            routes = [r for r in routes if route in r["route"]]
            recent = [s for s in recent if route in s["route"]]
        if min_total_ms is not None:
            recent = [s for s in recent if (s.get("total_ms") or 0) >= min_total_ms]
        matched = len(recent)
        routes.sort(key=lambda r: (r["n"], r["route"]), reverse=True)
        # limit=0 means "aggregates only"; `x[-0:]` would be the whole list.
        recent = [] if int(limit) <= 0 else recent[-int(limit):]
        recent.reverse()
        snapshot = {
            "routes": routes,
            "recent": recent,
            "totals": {
                "requests": seq,
                "buffered": buffered,
                "buffer_max": buffer_max,
                "routes": len(all_routes),
                "errors": sum(r["errors"] for r in all_routes),
                "since": started,
                "uptime_s": round(time.time() - started, 1),
            },
            "percentile_method": ("linear interpolation (same as numpy's default). p95 only when n≥20, p99 only when n≥100 — "
                                  "otherwise null. A different definition from scripts/bench's p95"),
        }
        if route or min_total_ms is not None:
            snapshot["filtered"] = {
                "route": route or None,
                "min_total_ms": min_total_ms,
                "routes": len(routes),
                "requests": sum(r["n"] for r in routes),
                "errors": sum(r["errors"] for r in routes),
                "recent": matched,
            }
        return snapshot


RECORDER = PerfRecorder()


def _header(scope: dict, name: bytes) -> bytes | None:
    for key, value in scope.get("headers") or ():
        if key.lower() == name:
            return value
    return None


def _json_body(payload: dict) -> bytes:
    # ensure_ascii=False on every response.
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


class PerfMiddleware:
    """Raw ASGI middleware. Starlette's `add_middleware` calls `cls(app=app, ...)`, so the parameter must be `app`."""

    def __init__(self, app) -> None:
        self.app = app
        self.recorder = RECORDER
        self.api_prefix = "/api"
        self.sim = sim_module

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        started_ns = time.perf_counter_ns()
        started_at = time.time()
        path: str = scope.get("path") or "/"
        method: str = scope.get("method") or "?"
        is_api = path.startswith(self.api_prefix)

        raw_id = _header(scope, b"x-request-id")
        request_id = (raw_id.decode("latin-1", "replace")[:64] if raw_id
                      else uuid.uuid4().hex[:16])

        sim_on = bool(self.sim.active())
        extra_headers: list[tuple[bytes, bytes]] = [
            (b"x-request-id", request_id.encode("latin-1", "replace")),
        ]
        if sim_on:
            extra_headers.append((b"x-dev-sim", b"1"))

        state: dict[str, Any] = {
            "status": 0, "ttfb_ns": None, "chunks": 0, "bytes": 0,
            "streaming": False, "content_type": "", "sent": False,
        }

        async def send_wrapper(message) -> None:
            kind = message.get("type")
            if kind == "http.response.start":
                # The simulated delay goes in just before the headers, so the browser-visible TTFB grows.
                if is_api:
                    delay = self.sim.latency_seconds(path)
                    if delay > 0:
                        await asyncio.sleep(delay)
                state["status"] = int(message.get("status") or 0)
                state["ttfb_ns"] = time.perf_counter_ns() - started_ns
                headers = [h for h in (message.get("headers") or [])]
                for key, value in headers:
                    if key.lower() == b"content-type":
                        state["content_type"] = value.decode("latin-1", "replace")
                        if _BODY_SNIFF in value.lower():
                            state["streaming"] = True
                dur_ms = state["ttfb_ns"] / 1_000_000
                headers.append((b"server-timing", f"app;dur={dur_ms:.1f}".encode("latin-1")))
                headers.extend(extra_headers)
                message = dict(message)
                message["headers"] = headers
                state["sent"] = True
            elif kind == "http.response.body":
                body = message.get("body") or b""
                state["bytes"] += len(body)
                state["chunks"] += 1
                if message.get("more_body"):
                    state["streaming"] = True
            await send(message)

        error: str | None = None
        try:
            injected = self.sim.pick_error(path) if is_api else None
            if injected is not None:
                await self._send_injected(injected, send_wrapper)
            else:
                await self.app(scope, receive, send_wrapper)
        except Exception as exc:  # noqa: BLE001 - record it and re-raise
            error = f"{type(exc).__name__}: {exc}"
            if not state["sent"]:
                state["status"] = 500
                state["ttfb_ns"] = time.perf_counter_ns() - started_ns
            raise
        finally:
            total_ns = time.perf_counter_ns() - started_ns
            ttfb_ns = state["ttfb_ns"] if state["ttfb_ns"] is not None else total_ns
            self.recorder.record({
                "request_id": request_id,
                "method": method,
                "path": path,
                # Read the route only after the downstream returns, when the template is set.
                "route": route_key(scope),
                "status": state["status"],
                "ttfb_ms": round(ttfb_ns / 1_000_000, 2),
                "total_ms": round(total_ns / 1_000_000, 2),
                "streaming": bool(state["streaming"]),
                "chunks": state["chunks"],
                "bytes": state["bytes"],
                "content_type": state["content_type"],
                "sim": sim_on,
                "error": error,
                "at": started_at,
            })

    async def _send_injected(self, injected: dict, send_wrapper) -> None:
        """A simulator-made error response; the app is not called."""
        body = _json_body({
            "code": injected.get("code", "dev_sim_error"),
            "message": injected.get("message", "개발 시뮬레이터가 주입한 오류입니다."),
            "detail": injected.get("detail"),
        })
        await send_wrapper({
            "type": "http.response.start",
            "status": int(injected.get("status", 503)),
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("latin-1")),
                (b"cache-control", b"no-store"),
                (b"x-dev-sim-injected", b"1"),
            ],
        })
        await send_wrapper({"type": "http.response.body", "body": body, "more_body": False})


def install(app) -> bool:
    """Attaches the middleware once. Call it inside `create_app()`: `add_middleware` raises after startup."""
    state = getattr(app, "state", None)
    if getattr(state, "perf_installed", False):
        return False
    app.add_middleware(PerfMiddleware)
    try:
        state.perf_installed = True
    except Exception:  # noqa: BLE001 - without state, the middleware is still attached
        pass
    return True


__all__ = [
    "PerfMiddleware", "PerfRecorder", "RECORDER", "RouteStat",
    "percentile", "tail_percentile", "TAIL_MIN_N", "describe", "route_key", "route_template",
    "install",
    "RING_MAX", "ROUTE_SAMPLES",
]

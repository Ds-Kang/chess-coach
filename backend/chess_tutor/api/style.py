"""Playstyle report (contract section 2 "Playstyle"): `/api/style/status`, `/report`, `/examples`. No engine, no LLM:
it aggregates the `style_features` rows the indexer computed ahead (`style/indexer.py`) and starts it on missing rows;
while it runs `indexing` is set and the screen must say the numbers may change. Report cache: one report per time
class (~0.2 s to build), keyed by `(time_class, STYLE_FEATURES_VERSION, store.snapshot())`; `indexing` is fresh per request."""
from __future__ import annotations

import asyncio
import threading

from fastapi import APIRouter, Query, Request

from ..style import aggregate, store
from ..style.extract import EXAMPLE_KINDS, STYLE_FEATURES_VERSION
from ..style.indexer import StyleIndexer
from .deps import state_part, time_class_from_str
from .errors import ApiError, bad_request

router = APIRouter(tags=["style"])

EXAMPLES_DEFAULT = 12
EXAMPLES_MAX = 48
SCOPES = ("latest", "all")


def get_indexer(request: Request) -> StyleIndexer:
    # Only an app that skipped the lifespan has none, so the 503 is unreachable.
    return state_part(request, "style", lambda: ApiError("not_ready", "error.not_ready", status=503))


@router.get("/style/status")
async def style_status(request: Request, time_class: str | None = Query(None)) -> dict:
    """The index status does not depend on the time class; a sent `time_class` is still validated."""
    if time_class is not None:
        time_class_from_str(time_class)
    return await get_indexer(request).status(start=True)


class ReportCache:
    """The last report per time class (module docstring); used from threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, tuple[tuple, dict]] = {}
        self.hits = 0

    def get(self, time_class: str) -> dict:
        """Sync. The stored report if the key matches, else a new one; the returned dict is shared, do not modify it."""
        key = (time_class, STYLE_FEATURES_VERSION, *store.snapshot())
        with self._lock:
            cached = self._items.get(time_class)
            if cached is not None and cached[0] == key:
                self.hits += 1
                return cached[1]
        report = aggregate.build_report(store.load_records(), time_class)
        with self._lock:
            self._items[time_class] = (key, report)
        return report

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


report_cache = ReportCache()
"""One per process; tests empty it with `report_cache.clear()`."""


def _report(time_class: str, indexing: dict) -> dict:
    """The cached report plus this request's `indexing`. While indexing is unfinished `partial` is true and `changes` is
    emptied, so half-filled data cannot claim "new bad habits"."""
    report = report_cache.get(time_class)
    partial = indexing["done"] < indexing["total"]
    out = {**report, "indexing": indexing, "partial": partial}
    if partial:
        out["changes"] = []
    return out


@router.get("/style/report")
async def style_report(request: Request, time_class: str | None = Query(None)) -> dict:
    tc = time_class_from_str(time_class)
    indexing = await get_indexer(request).status(start=True)
    return await asyncio.to_thread(_report, tc, indexing)


@router.get("/style/examples")
async def style_examples(time_class: str | None = Query(None), kind: str | None = Query(None),
                         scope: str = Query("all"), limit: int = Query(EXAMPLES_DEFAULT)) -> list[dict]:
    # A wrong sent value is reported before a missing one (`?kind=zzz` -> bad_kind); both wrong: time class first.
    if time_class is not None:
        time_class_from_str(time_class)
    if kind is not None and kind not in EXAMPLE_KINDS:
        raise bad_request("bad_kind", "error.bad_kind", detail=kind)
    if scope not in SCOPES:
        raise bad_request("bad_scope", "error.bad_scope", detail=scope)
    tc = time_class_from_str(time_class)
    if kind is None:
        raise bad_request("bad_kind", "error.bad_kind")
    count = max(1, min(int(limit), EXAMPLES_MAX))
    records = await asyncio.to_thread(store.load_records, tc)
    return aggregate.example_rows(records, tc, kind, scope=scope, limit=count)


__all__ = ["router", "get_indexer", "report_cache", "ReportCache", "EXAMPLES_DEFAULT", "EXAMPLES_MAX"]

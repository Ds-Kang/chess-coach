"""Developer API (contract section 2, "Developer"); `app.py` mounts `router` under `/api/dev` only with
`CHESS_TUTOR_DEV=1`. The LLM is called only by `POST /llm/probe` and the `llm_ttft` experiment, both needing
`confirm: true` (`/health` only builds the object). Error bodies are built directly in the contract's
`{code, message, detail}` shape, since `HTTPException` would wrap them in `{"detail": ...}`."""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, AsyncIterator

import chess
from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..analysis.engine_loop import BUDGETS, Budget, find_engine
from ..config import private_root
from ..dev import experiments as exp
from ..dev import sim as sim_module
from ..dev.factsheet_lint import lint_factsheet
from ..dev.perf import RECORDER
from ..settings import get_settings
from .sse import SSE_HEADERS

router = APIRouter(tags=["dev"])

REPO = Path(__file__).resolve().parents[3]
BENCH_DOCS = REPO / "docs" / "bench"
# Raw outputs holding the owner's game FENs stay outside the public tree (private/bench, gitignored).
PRIVATE_ROOT = private_root()
PRIVATE_BENCH = PRIVATE_ROOT / "bench"
RUNS_DIR = REPO / "data" / "dev" / "bench_runs"
STARTED_AT = time.time()

_SAFE_ARTIFACT = exp._SAFE_NAME  # ASCII letters, digits and `._-` only


def _error(status: int, code: str, message: str, detail: Any = None) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content={"code": code, "message": message, "detail": detail})


def _jsonable(value: Any) -> Any:
    """Round-trip once so values containing Paths or dataclasses serialise as JSON."""
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _looks_like_engines(obj: Any) -> bool:
    return obj is not None and hasattr(obj, "chat") and hasattr(obj, "loop") and hasattr(obj, "exe")


def resolve_engines(request: Request) -> Any | None:
    """`app.state.tutor.engines`, else `app.state.engines` (tests mount the router on a bare app)."""
    state = request.app.state
    for candidate in (getattr(getattr(state, "tutor", None), "engines", None), getattr(state, "engines", None)):
        if _looks_like_engines(candidate):
            return candidate
    return None


def _pool_stats(engines: Any) -> list[dict]:
    out = []
    for name in ("chat", "batch"):
        pool = getattr(engines, name, None)
        if pool is None:
            continue
        try:
            stats = pool.stats()
        except Exception as exc:  # noqa: BLE001
            out.append({"name": name, "error": str(exc)})
            continue
        out.append(_jsonable(stats.__dict__ if hasattr(stats, "__dict__") else stats))
    return out


def _pool_pids(engines: Any) -> list[int]:
    pids: list[int] = []
    for name in ("chat", "batch"):
        pool = getattr(engines, name, None)
        getter = getattr(pool, "pids", None)
        if callable(getter):
            try:
                pids.extend(getter())
            except Exception:  # noqa: BLE001
                pass
    return pids


def _sse(seq: int, event: str, data: Any) -> bytes:
    # Not `api.sse.format_event`: the JSON bytes differ (separators include spaces); only the headers are shared.
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"id: {seq}\nevent: {event}\ndata: {payload}\n\n".encode("utf-8")


def _last_event_id(raw: str | None) -> int | None:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


async def _experiment_stream(job: exp.DevJob, last_id: int | None) -> AsyncIterator[bytes]:
    queue = job.subscribe()
    seen = last_id if last_id is not None else 0
    try:
        replay, gap = job.replay(last_id)
        if gap:
            earliest = replay[0][0] if replay else job.to_dict()["events"]
            yield _sse(max(0, earliest - 2), "error", {
                "code": "stream_gap",
                "message": "Events from the disconnected gap were pushed out of the buffer. Resending from the current state.",
            })
            yield _sse(max(0, earliest - 1), "snapshot", job.snapshot())
        for seq, event, data in replay:
            if seq <= seen:
                continue
            seen = seq
            yield _sse(seq, event, data)

        if job.finished():
            # Already finished: drain the queue and close (no reason to wait 15 s).
            while not queue.empty():
                seq, event, data = queue.get_nowait()
                if seq > seen:
                    seen = seq
                    yield _sse(seq, event, data)
            return

        while True:
            try:
                seq, event, data = await asyncio.wait_for(queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                yield b": hb\n\n"
                if job.finished():
                    return
                continue
            if seq <= seen:
                continue
            seen = seq
            yield _sse(seq, event, data)
            if event == "done":
                return
    finally:
        job.unsubscribe(queue)


def _count_stockfish() -> dict:
    """Number of running stockfish processes. `tasklist` output is cp949: read bytes and decode with errors="replace"
    (contract section 0)."""
    if sys.platform == "win32":
        try:
            proc = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                                  capture_output=True, timeout=10)
        except Exception as exc:  # noqa: BLE001
            return {"stockfish": None, "method": "tasklist", "error": str(exc)}
        text = (proc.stdout or b"").decode("utf-8", errors="replace")
        n = sum(1 for line in text.splitlines() if "stockfish" in line.lower())
        return {"stockfish": n, "method": "tasklist"}
    try:
        proc = subprocess.run(["ps", "-eo", "comm"], capture_output=True, timeout=10)
    except Exception as exc:  # noqa: BLE001
        return {"stockfish": None, "method": "ps", "error": str(exc)}
    text = (proc.stdout or b"").decode("utf-8", errors="replace")
    return {"stockfish": sum(1 for line in text.splitlines() if "stockfish" in line.lower()),
            "method": "ps"}


def _llm_identity() -> dict:
    """Builds the LLM object and reads its name; makes no call (contract section 0)."""
    try:
        from ..llm import get_llm
        llm = get_llm()
    except Exception as exc:  # noqa: BLE001 - health must work without provider settings
        return {"provider": None, "model": None, "repr": None,
                "called": False, "error": str(exc),
                "note": "Could not build the provider object. Check LLM_PROVIDER/LLM_MODEL in .env."}
    return {
        "provider": getattr(llm, "provider", None),
        "model": getattr(llm, "model", None),
        "repr": repr(llm),
        "called": False,
        "note": "Only the repr was read. No call was made.",
    }


def _runner_stats(request: Request) -> dict:
    runner = getattr(getattr(request.app.state, "tutor", None), "jobs", None)
    if runner is None:
        return {"available": False}
    return {"available": True, "type": type(runner).__name__}


def _db_stats() -> dict:
    try:
        from .. import db
        return _jsonable(db.stats())
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "note": "Could not read DB stats."}


# The /dev page calls health every 5 s; `tasklist` and per-table COUNT(*) are too costly for that, so those two are
# cached for 15 s.
_SLOW_TTL_S = 15.0
_slow_cache: dict[str, tuple[float, Any]] = {}


async def _slow(key: str, fn: Any, fresh: bool) -> Any:
    now = time.monotonic()
    hit = _slow_cache.get(key)
    if not fresh and hit is not None and now - hit[0] < _SLOW_TTL_S:
        return hit[1]
    value = await asyncio.to_thread(fn)
    _slow_cache[key] = (now, value)
    return value


@router.get("/health")
async def health(request: Request,
                 fresh: bool = Query(False, description="true recounts DB stats and process counts without the cache")) -> Any:
    settings = get_settings()
    engines = resolve_engines(request)

    engine_info: dict
    if engines is None:
        engine_info = {"available": False,
                       "note": "No engine resources in app.state. The lifespan has not finished yet, or the name differs."}
        try:
            engine_info["exe"] = str(find_engine())
        except Exception as exc:  # noqa: BLE001
            engine_info["exe_error"] = str(exc)
    else:
        engine_info = {
            "available": True,
            "engine_id": getattr(engines, "engine_id", None),
            "exe": str(getattr(engines, "exe", "")),
            "pools": _pool_stats(engines),
            "pids": _pool_pids(engines),
        }

    db_stats, procs = await asyncio.gather(
        _slow("db", _db_stats, fresh),
        _slow("procs", _count_stockfish, fresh),
    )
    perf = RECORDER.snapshot(limit=0)

    payload = {
        "ok": True,
        "mode": settings.mode,
        "dev": settings.dev,
        "uptime_s": round(time.time() - STARTED_AT, 1),
        "settings": settings.to_dict(),
        "engine": engine_info,
        "llm": await asyncio.to_thread(_llm_identity),     # in a thread: it reads .env
        "db": db_stats,
        "procs": procs,
        "slow_cache_s": _SLOW_TTL_S,
        "perf": perf["totals"],
        "sim": sim_module.state(),
        "jobs": {
            "dev_active": len(exp.JOBS.active()),
            "kinds": list(exp.EXPERIMENT_KINDS),
            "runner": _runner_stats(request),
        },
        "python": sys.version.split()[0],
    }
    return JSONResponse(content=_jsonable(payload))


@router.get("/perf")
async def perf(limit: int = Query(100, ge=0, le=5000),
               route: str | None = Query(None, description="substring match on the route string"),
               min_total_ms: float | None = Query(None, ge=0)) -> Any:
    """`{routes:[{route,n,p50,p95,p99,max,errors}], recent:[...]}`; streaming responses also record `ttfb_*`."""
    return JSONResponse(content=_jsonable(
        RECORDER.snapshot(limit=limit, route=route, min_total_ms=min_total_ms)))


def _strip_rows(value: Any, *, max_items: int = 12, depth: int = 0) -> Any:
    """Fold long arrays into a count + sample (skipped with `include_rows=true`)."""
    if depth > 8:
        return value
    if isinstance(value, dict):
        return {k: _strip_rows(v, max_items=max_items, depth=depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        if len(value) > max_items:
            return {
                "_rows_omitted": len(value),
                "_sample": [_strip_rows(x, max_items=max_items, depth=depth + 1) for x in value[:3]],
                "_note": "Use include_rows=true to get everything.",
            }
        return [_strip_rows(x, max_items=max_items, depth=depth + 1) for x in value]
    return value


def _shown(path: Path) -> str:
    """Path shown on screen: relative to the repo, or `private/...` when the private folder is outside the repo."""
    for base, prefix in ((REPO, ""), (PRIVATE_ROOT, "private/")):
        try:
            return prefix + str(path.relative_to(base)).replace("\\", "/")
        except ValueError:
            continue
    return path.name


def _artifact_files() -> list[dict]:
    out: list[dict] = []
    for base, source in ((BENCH_DOCS, "docs"), (PRIVATE_BENCH, "private"), (RUNS_DIR, "run")):
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.json")):
            stat = path.stat()
            out.append({
                "name": path.stem,
                "source": source,
                "path": _shown(path),
                "size_bytes": stat.st_size,
                "modified": stat.st_mtime,
            })
    return out


def _find_artifact(name: str) -> Path | None:
    # When a name exists twice, private wins.
    for base in (PRIVATE_BENCH, BENCH_DOCS, RUNS_DIR):
        candidate = base / f"{name}.json"
        if candidate.exists():
            return candidate
    return None


@router.get("/bench/artifacts")
async def bench_artifacts(name: str | None = Query(None),
                          include_rows: bool = Query(False),
                          max_items: int = Query(12, ge=1, le=500)) -> Any:
    """Viewer for bench artifacts (`docs/bench`, `private/bench`, `data/dev/bench_runs`); rows are folded by default."""
    files = _artifact_files()
    if name is None:
        return {"artifacts": files, "include_rows": include_rows,
                "note": "Open one with name=<name>. Long arrays are folded by default."}
    if not _SAFE_ARTIFACT.match(name):
        return _error(400, "bad_artifact_name", "Artifact names may only contain letters, digits and `._-`.")
    path = _find_artifact(name)
    if path is None:
        return _error(404, "artifact_not_found",
                      f"Artifact not found: {name}",
                      {"available": [f["name"] for f in files]})
    try:
        with path.open(encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        return _error(500, "artifact_unreadable", f"Could not read the artifact: {exc}")
    body = raw if include_rows else _strip_rows(raw, max_items=max_items)
    stat = path.stat()
    return JSONResponse(content=_jsonable({
        "name": name,
        "path": _shown(path),
        "size_bytes": stat.st_size,
        "modified": stat.st_mtime,
        "include_rows": include_rows,
        "data": body,
    }))


class ExperimentRequest(BaseModel):
    kind: str
    params: dict = Field(default_factory=dict)
    budget_s: float = Field(description="the maximum seconds this experiment may run. Required.")


@router.get("/experiments")
async def experiments_list() -> dict:
    return {
        "jobs": exp.JOBS.list(),
        "kinds": list(exp.EXPERIMENT_KINDS),
        "bench_scripts": sorted(exp.bench_scripts()),
    }


@router.post("/experiments")
async def experiments_create(body: ExperimentRequest, request: Request) -> Any:
    try:
        job = exp.submit_experiment(body.kind, body.params, body.budget_s,
                                    engines=resolve_engines(request))
    except exp.ExperimentRefused as err:
        return _error(428, "confirm_required", str(err))
    except exp.ExperimentError as err:
        return _error(400, "bad_experiment", str(err))
    return {"job_id": job.id, "kind": job.kind, "state": job.state,
            "budget_s": job.budget_s, "estimate": job.estimate,
            "events_url": f"/api/dev/experiments/{job.id}/events"}


@router.post("/experiments/{job_id}/cancel")
async def experiments_cancel(job_id: str) -> Any:
    try:
        state = await exp.JOBS.cancel(job_id)
    except KeyError:
        return _error(404, "job_not_found", f"Experiment not found: {job_id}")
    return {"job_id": job_id, "state": state}


@router.get("/experiments/{job_id}/events")
async def experiments_events(job_id: str,
                             last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
                             last_id: int | None = Query(None, alias="last_event_id")) -> Any:
    job = exp.JOBS.get(job_id)
    if job is None:
        return _error(404, "job_not_found", f"Experiment not found: {job_id}")
    resume = _last_event_id(last_event_id)
    if resume is None:
        resume = last_id
    return StreamingResponse(_experiment_stream(job, resume),
                             media_type="text/event-stream", headers=dict(SSE_HEADERS))


class EngineSearchRequest(BaseModel):
    fen: str
    threads: int = Field(1, ge=1, le=32)
    hash_mb: int = Field(256, ge=1, le=8192)
    nodes: int | None = Field(800_000, ge=1, description="with depth only (nodes omitted), no default is applied")
    depth: int | None = Field(None, ge=1, le=60)
    time_s: float = Field(15.0, gt=0, le=120)
    multipv: int = Field(3, ge=1, le=10)
    isolated: bool = Field(False, description="start one new engine instead of the app pool and run without the cache")


def _named_budget(budget: Budget) -> Budget | None:
    """The named budget (`BUDGETS`) whose nodes, depth, time_s and multipv all match, else None."""
    shape = (budget.nodes, budget.depth, budget.time_s, budget.multipv)
    for named in BUDGETS.values():
        if (named.nodes, named.depth, named.time_s, named.multipv) == shape:
            return named
    return None


@router.post("/engine/search")
async def engine_search(body: EngineSearchRequest, request: Request) -> Any:
    """Engine lab: a one-off search for A/B comparisons. The cache is used only when the shape exactly matches a named
    budget (`Budget.key` cannot hold the whole shape, so arbitrary budgets could overwrite the app's results); a
    temporary engine's results are never stored."""
    engines = resolve_engines(request)
    if engines is None:
        return _error(503, "engine_unavailable", "The engines are not ready yet.")
    try:
        board = chess.Board(body.fen)
    except Exception as exc:  # noqa: BLE001
        return _error(400, "bad_fen", f"Could not read the FEN: {exc}")
    # With depth given and nodes omitted, don't add the default 800k: it would make depth mode a "whichever ends
    # first" budget that silently runs like base.
    nodes = None if body.depth is not None and "nodes" not in body.model_fields_set else body.nodes
    try:
        budget = Budget(name="devlab", nodes=nodes, depth=body.depth,
                        time_s=body.time_s, multipv=body.multipv)
        budget.limit  # noqa: B018 - build_limit() validates it
    except Exception as exc:  # noqa: BLE001
        return _error(400, "bad_budget", f"Invalid budget: {exc}")

    app_pool = getattr(engines, "chat", None)
    same_shape = (not body.isolated
                  and body.threads == getattr(app_pool, "threads", None)
                  and body.hash_mb == getattr(app_pool, "hash_mb", None))
    named = _named_budget(budget)

    from ..analysis.cache import analyse_cached  # lazy import: keeps router loading light

    started = time.perf_counter()
    if same_shape:
        analysis = await analyse_cached(app_pool, board, named or budget, board.turn,
                                        use_cache=named is not None, store=named is not None)
        used = "app:chat"
    else:
        pool = None
        try:
            pool = await exp._open_pool(engines, f"devlab-{int(started * 1000) % 100000}",
                                        1, body.threads, body.hash_mb)
            analysis = await analyse_cached(pool, board, budget, board.turn,
                                            use_cache=False, store=False)
        finally:
            await exp._close_pool(pool)
        used = "temporary"
    elapsed = time.perf_counter() - started

    payload = analysis.to_dict()
    payload.update({
        "elapsed_s": round(elapsed, 3),
        "pool": used,
        "threads": body.threads,
        "hash_mb": body.hash_mb,
        "isolated": body.isolated or not same_shape,
        "time_capped": bool(getattr(analysis, "time_capped", False)),
        "named_budget": named.name if named else None,
        "cache_note": (
            f"Ran on the app pool + cache (same shape as budget {named.name})." if same_shape and named
            else "Ran on the app pool. The shape differs from every named budget, so the cache was neither read nor written." if same_shape
            else "Ran on a temporary engine. The result was not stored in the cache."
        ),
    })
    return JSONResponse(content=_jsonable(payload))


class LlmProbeRequest(BaseModel):
    # Unknown fields get a 422: silently dropping them would send the default question and burn quota.
    model_config = ConfigDict(extra="forbid")

    confirm: bool = Field(False, description="refused unless true")
    provider: str | None = None
    model: str | None = None
    system: str | None = None
    user: str | None = None
    temperature: float | None = None
    max_tokens: int | None = Field(None, ge=1, le=4096)
    budget_s: float = Field(90.0, gt=0, le=600)


@router.post("/llm/probe")
async def llm_probe(body: LlmProbeRequest) -> Any:
    """`{ttft_ms, total_ms, chunks, text}`. Refused without `confirm: true`; one of the only two paths that send a
    request to the LLM (contract section 0)."""
    try:
        result = await exp.llm_probe(
            confirm=body.confirm is True,
            provider=body.provider, model=body.model,
            system=body.system, user=body.user,
            temperature=body.temperature, max_tokens=body.max_tokens,
            budget_s=body.budget_s,
        )
    except exp.ExperimentRefused as err:
        return _error(428, "confirm_required", str(err))
    except Exception as exc:  # noqa: BLE001
        return _error(502, "llm_failed", f"The LLM call failed: {exc}")
    return JSONResponse(content=_jsonable(result))


@router.get("/factsheet")
async def dev_factsheet(request: Request,
                        fen: str = Query(..., description="position to analyse (dev only, so it takes a FEN)"),
                        budget: str = Query("chat"),
                        played: str | None = Query(None, description="played move as SAN or UCI"),
                        counterfactual: str | None = Query(None, description="move to play instead, SAN/UCI"),
                        with_threats: bool = Query(True)) -> Any:
    """Fact sheet + lint result. FENs are not used outside `/dev` (contract section 0)."""
    engines = resolve_engines(request)
    if engines is None:
        return _error(503, "engine_unavailable", "The engines are not ready yet.")
    if budget not in BUDGETS:
        return _error(400, "bad_budget", f"Unknown budget: {budget}",
                      {"available": list(BUDGETS)})
    try:
        board = chess.Board(fen)
    except Exception as exc:  # noqa: BLE001
        return _error(400, "bad_fen", f"Could not read the FEN: {exc}")

    def _parse(raw: str | None) -> chess.Move | None:
        if not raw:
            return None
        try:
            return board.parse_san(raw)
        except Exception:  # noqa: BLE001
            try:
                move = chess.Move.from_uci(raw)
            except Exception:  # noqa: BLE001
                return None
            return move if move in board.legal_moves else None

    played_move = _parse(played)
    if played and played_move is None:
        return _error(400, "bad_move", f"Not a legal move in this position: {played}")
    cf_move = _parse(counterfactual)
    if counterfactual and cf_move is None:
        return _error(400, "bad_move", f"Not a legal move in this position: {counterfactual}")

    from ..analysis.factsheet import build_factsheet_async

    started = time.perf_counter()
    try:
        sheet = await build_factsheet_async(
            engines.chat, board, board.turn,
            played_move=played_move,
            budget=BUDGETS[budget],
            with_threats=with_threats,
            counterfactual_move=cf_move,
        )
    except Exception as exc:  # noqa: BLE001
        return _error(500, "factsheet_failed", f"Could not build the fact sheet: {exc}")
    elapsed = time.perf_counter() - started

    return JSONResponse(content=_jsonable({
        "factsheet": sheet,
        "lint": lint_factsheet(sheet),
        "seconds": round(elapsed, 3),
        "budget": budget,
    }))


class SimRequest(BaseModel):
    latency_ms: int | None = Field(None, ge=0, le=60_000)
    error_rate: float | None = Field(None, ge=0.0, le=1.0)
    error_status: int | None = Field(None, ge=500, le=599)
    seed: int | None = None
    fake_llm: bool | dict | None = None


@router.post("/sim")
async def sim_set(body: SimRequest) -> Any:
    patch = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k == "seed"}
    state = sim_module.update(**patch)
    return JSONResponse(content=_jsonable({
        "sim": state,
        "fake_llm_estimate": sim_module.fake_llm_estimate(),
        "last_prompt": sim_module.last_prompt(),
        "applied": patch,
    }))


__all__ = ["router", "resolve_engines"]

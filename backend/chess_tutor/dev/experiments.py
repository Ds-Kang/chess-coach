"""Developer experiments (`POST /api/dev/experiments {kind, params, budget_s}`): `engine_profile`, `pool_shape`,
`hash_isolation`, `drop_method`, `bench_script`, `llm_ttft` (refused without `confirm: true`). `budget_s` is required;
on budget or cancel an experiment returns partial results. They run on a small runner of their own, in temporary pools
(never the app pools, fixed at Threads=1); `devjobs`, `temp_pools`, `subproc`, `llm_ttft`, `errors` are re-exported."""
from __future__ import annotations

import asyncio
import json
import math
import os
import random
import re
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable

import chess
import chess.engine

from ..analysis.cache import Analysis, analyse_cached, build_analysis
from ..analysis.engine_loop import KILL_GRACE_S, Budget, EngineHung, EnginePool
from ..analysis.severity import THRESHOLDS, label_for
from ..config import private_root
# Re-exported from sibling modules (`api/dev.py`, `app.py` and tests use `experiments.X`).
from .devjobs import JOBS, DevJob, _db_job_insert, _db_job_update, _now
from .errors import ExperimentError, ExperimentRefused
from .llm_ttft import LLM_TTFT_REFERENCE, LLM_TTFT_SECONDS, llm_probe
from .perf import describe
from .subproc import _kill_tree_sync, _pump_lines, _terminate
from .temp_pools import (
    _PROCS,
    _REG_LOCK,
    _TEMP_POOLS,
    SHUTDOWN_WAIT_S,
    _close_pool,
    _open_pool,
    shutdown_all,
)

REPO = Path(__file__).resolve().parents[3]
PRIVATE_ROOT = private_root()   # real-game FENs and URLs; gitignored
CANDIDATES = PRIVATE_ROOT / "eval" / "testset_candidates.json"
BENCH_DIR = REPO / "scripts" / "bench"
BENCH_DOCS = REPO / "docs" / "bench"
PRIVATE_BENCH = PRIVATE_ROOT / "bench"
RUNS_DIR = REPO / "data" / "dev" / "bench_runs"

EXPERIMENT_KINDS = (
    "engine_profile", "pool_shape", "hash_isolation",
    "drop_method", "bench_script", "llm_ttft",
)

# --- Measured constants (docs/bench) ---
SEARCH_SECONDS = 0.78          # T1, 800k nodes, MultiPV 3
DEPTH16_SECONDS = 0.18         # T1 depth 16, MultiPV 1, median
T8_DEPTH16_SECONDS = 0.26      # T8 depth 16, median
POOL_SPEEDUP = {1: 1.0, 2: 1.8, 4: 2.4, 6: 2.6, 8: 2.7}   # interpolated from 4 engines = 2.4x
ENGINE_SPAWN_SECONDS = 0.6     # popen_uci + configure, one engine

# --- Engine size caps ---
# One engine is about 400 MB (Hash 256 MB + NNUE); over a cap we refuse up front instead of clamping silently.
MAX_POOL_SIZE = 8              # same as the pool_shape default maximum
MAX_THREADS = 16
MAX_HASH_MB = 1024             # per engine
MAX_TOTAL_HASH_MB = 4096       # total hash one experiment holds at once
MAX_PROFILES = 8               # number of engine_profile settings


# --- Position set ---

def _load_candidates() -> list[dict]:
    if not CANDIDATES.exists():
        return []
    try:
        with CANDIDATES.open(encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception:  # noqa: BLE001
        return []
    return raw if isinstance(raw, list) else []


def load_positions(params: dict, *, default_n: int = 12) -> list[dict]:
    """The positions an experiment runs on: a fixed-seed draw from `private/eval/testset_candidates.json` (same params,
    same set), or `params["fens"]` (no played-move info, so drop experiments cannot use it)."""
    n = int(params.get("positions") or default_n)
    raw_fens = params.get("fens")
    out: list[dict] = []
    if raw_fens:
        for fen in list(raw_fens)[:max(1, n)]:
            try:
                chess.Board(str(fen))
            except Exception as exc:  # noqa: BLE001
                raise ExperimentError(f"Could not read the FEN: {fen} ({exc})") from exc
            out.append({"fen": str(fen), "played_san": None, "best_san": None,
                        "stored_drop": None, "source": "params"})
        return out

    entries = _load_candidates()
    if not entries:
        raise ExperimentError(
            "No position set. Without private/eval/testset_candidates.json, pass params.fens."
        )
    rng = random.Random(int(params.get("seed") or 20260922))
    pool = list(entries)
    rng.shuffle(pool)
    for entry in pool:
        if len(out) >= max(1, n):
            break
        fen = entry.get("fen")
        if not fen:
            continue
        try:
            chess.Board(fen)
        except Exception:  # noqa: BLE001 - skip a bad FEN in the candidates file
            continue
        out.append({
            "fen": fen,
            "played_san": entry.get("played"),
            "best_san": entry.get("best"),
            "stored_drop": entry.get("drop"),
            "stored_label": entry.get("label"),
            "ply": entry.get("ply"),
            "url": entry.get("url"),
            "opening": entry.get("opening"),
            "source": "candidates",
        })
    if not out:
        raise ExperimentError("No usable position found.")
    return out


def _board_and_move(entry: dict) -> tuple[chess.Board, chess.Move | None]:
    board = chess.Board(entry["fen"])
    move = None
    san = entry.get("played_san")
    if san:
        try:
            move = board.parse_san(san)
        except Exception:  # noqa: BLE001 - an unreadable played move drops the position from drop experiments
            move = None
    return board, move


# --- Budget parsing ---

def budget_from(params: dict, *, name: str = "dev", nodes: int | None = 800_000,
                depth: int | None = None, time_s: float = 15.0, multipv: int = 3) -> Budget:
    """Build a `Budget` from params; touching `.limit` once makes `build_limit()` validate it."""
    raw_nodes = params.get("nodes", nodes)
    raw_depth = params.get("depth", depth)
    budget = Budget(
        name=str(params.get("budget_name") or name),
        nodes=int(raw_nodes) if raw_nodes else None,
        depth=int(raw_depth) if raw_depth else None,
        time_s=float(params.get("time_s") or time_s),
        multipv=max(1, int(params.get("multipv") or multipv)),
    )
    try:
        budget.limit  # noqa: B018 - build_limit() validates here
    except Exception as exc:  # noqa: BLE001
        raise ExperimentError(f"Invalid budget: {exc}") from exc
    return budget


def _mpv(budget: Budget, multipv: int) -> Budget:
    """The same budget with only MultiPV changed."""
    return Budget(name=budget.name, nodes=budget.nodes, depth=budget.depth,
                  time_s=budget.time_s, multipv=multipv)


# --- Search ---

async def _search(pool: EnginePool, board: chess.Board, budget: Budget, my_color: bool,
                  *, root_moves: Iterable[chess.Move] | None = None) -> tuple[Analysis, float]:
    """One search with the cache off: experiments measure, so no cache hits may mix in."""
    started = time.perf_counter()
    analysis = await analyse_cached(pool, board, budget, my_color,
                                    root_moves=root_moves, use_cache=False, store=False)
    return analysis, time.perf_counter() - started


async def _search_no_game(pool: EnginePool, board: chess.Board, budget: Budget,
                          my_color: bool) -> tuple[Analysis, float]:
    """Search without `game=`, for `hash_isolation` only: the one place that breaks the "game=object() on every
    analyse()" rule on purpose (no `ucinewgame`, so the hash accumulates). `EngineHandle.analyse()` pins
    `game=object()`, so the same watchdog is armed by hand: a hung engine is killed after `budget.wait_s`."""
    async def analyse_watched(handle):
        was_killed = handle.killed
        watchdog = handle._arm(budget.wait_s)
        try:
            return await asyncio.wait_for(handle.protocol.analyse(
                board, budget.limit, multipv=budget.multipv, game=None),
                timeout=budget.wait_s + KILL_GRACE_S)
        except (asyncio.TimeoutError, chess.engine.EngineTerminatedError):
            if was_killed or not handle.killed:
                raise
            raise EngineHung(f"The engine did not answer within {budget.wait_s:g} s (pid={handle.pid}).") from None
        finally:
            watchdog.cancel()

    started = time.perf_counter()
    infos = await pool.submit(analyse_watched)
    elapsed = time.perf_counter() - started
    return build_analysis(infos, board, budget, pool.engine_id, my_color,
                          elapsed_s=elapsed), elapsed


# --- Experiment 1 — engine_profile ---

DEFAULT_PROFILES = [
    {"name": "T1/n800k/mpv3", "threads": 1, "nodes": 800_000, "time_s": 15.0, "multipv": 3},
    {"name": "T1/n800k/mpv1", "threads": 1, "nodes": 800_000, "time_s": 15.0, "multipv": 1},
    {"name": "T1/d16/mpv3", "threads": 1, "depth": 16, "time_s": 15.0, "multipv": 3},
    {"name": "T8/n800k/mpv3", "threads": 8, "nodes": 800_000, "time_s": 15.0, "multipv": 3},
]


def _profile_configs(params: dict) -> list[dict]:
    raw = params.get("configs") or DEFAULT_PROFILES
    out = []
    for index, cfg in enumerate(raw):
        threads = max(1, int(cfg.get("threads") or 1))
        hash_mb = max(1, int(cfg.get("hash_mb") or params.get("hash_mb") or 256))
        budget = budget_from(cfg, name=f"profile{index}",
                             nodes=cfg.get("nodes", 800_000 if not cfg.get("depth") else None),
                             depth=cfg.get("depth"),
                             time_s=float(cfg.get("time_s") or 15.0),
                             multipv=int(cfg.get("multipv") or 3))
        out.append({
            "name": cfg.get("name") or f"T{threads}/{budget.key}",
            "threads": threads, "hash_mb": hash_mb, "budget": budget,
        })
    if not out:
        raise ExperimentError("No settings to compare.")
    return out


async def _run_engine_profile(job: DevJob, engines: Any) -> dict:
    positions = load_positions(job.params, default_n=8)
    configs = _profile_configs(job.params)
    job.total = len(positions) * len(configs)
    job.progress(done=0, label="preparing engine profile")

    arms: list[dict] = []
    baseline_best: list[str | None] = []
    stopped = None
    for cfg_index, cfg in enumerate(configs):
        budget: Budget = cfg["budget"]
        per = SEARCH_SECONDS if budget.nodes else (
            T8_DEPTH16_SECONDS if cfg["threads"] > 1 else DEPTH16_SECONDS)
        if not job.afford(per * len(positions) + ENGINE_SPAWN_SECONDS):
            stopped = job.should_stop() or "budget"
            break
        pool = None
        seconds: list[float] = []
        nodes: list[float] = []
        depths: list[float] = []
        bests: list[str | None] = []
        try:
            pool = await _open_pool(engines, f"dev-profile-{job.id}-{cfg_index}", 1,
                                    cfg["threads"], cfg["hash_mb"])
            for pos_index, entry in enumerate(positions):
                stopped = job.should_stop()
                if stopped:
                    break
                board = chess.Board(entry["fen"])
                analysis, elapsed = await _search(pool, board, budget, board.turn)
                seconds.append(elapsed)
                if analysis.nodes:
                    nodes.append(float(analysis.nodes))
                if analysis.depth:
                    depths.append(float(analysis.depth))
                best = analysis.best
                bests.append(best.san if best else None)
                job.progress(done=job.done + 1,
                             label=f"{cfg['name']} · position {pos_index + 1}/{len(positions)}")
        finally:
            await _close_pool(pool)

        total_s = sum(seconds)
        arm = {
            "name": cfg["name"],
            "threads": cfg["threads"],
            "hash_mb": cfg["hash_mb"],
            "budget_key": budget.key,
            "n": len(seconds),
            "seconds": describe(seconds, digits=3),
            "seconds_total": round(total_s, 2),
            "nodes": describe(nodes, digits=0),
            "depth": describe(depths, digits=1),
            "nps": int(sum(nodes) / total_s) if nodes and total_s > 0 else None,
            "best_san": bests,
        }
        if cfg_index == 0:
            baseline_best = bests
            arm["best_agree"] = 1.0
        else:
            pairs = [(a, b) for a, b in zip(baseline_best, bests) if a and b]
            arm["best_agree"] = round(sum(a == b for a, b in pairs) / len(pairs), 3) if pairs else None
        arms.append(arm)
        if stopped:
            break

    return {
        "kind": "engine_profile",
        "positions": len(positions),
        "arms": arms,
        "stopped": stopped,
        "baseline": arms[0]["name"] if arms else None,
        "note": (
            "best_agree is the share of positions where the best move matches the first setting. Compare the nodes "
            "median with the bench measurement that T8 uses 8.8× the nodes of T1 to reach the same depth."
        ),
    }


# --- Experiment 2 — pool_shape ---

async def _run_pool_shape(job: DevJob, engines: Any) -> dict:
    positions = load_positions(job.params, default_n=12)
    sizes = [int(s) for s in (job.params.get("sizes") or [1, 2, 4, 6, 8]) if int(s) > 0]
    threads = max(1, int(job.params.get("threads") or 1))
    # Eight engines use 8 × hash_mb of memory, so the default is lowered to 128.
    hash_mb = max(1, int(job.params.get("hash_mb") or 128))
    budget = budget_from(job.params, name="poolshape", nodes=800_000, time_s=15.0, multipv=3)

    job.total = len(sizes) * len(positions)
    job.progress(done=0, label="preparing pool size comparison")

    arms: list[dict] = []
    stopped = None
    baseline_rate: float | None = None
    for size in sizes:
        expect = len(positions) * SEARCH_SECONDS / max(1, size) + ENGINE_SPAWN_SECONDS * size
        if not job.afford(expect):
            stopped = job.should_stop() or "budget"
            break
        pool = None
        results: list = []
        wall = 0.0
        try:
            pool = await _open_pool(engines, f"dev-pool-{job.id}-{size}", size, threads, hash_mb)
            job.progress(label=f"pool of {size} · {len(positions)} positions")
            boards = [chess.Board(entry["fen"]) for entry in positions]
            started = time.perf_counter()
            results = await asyncio.gather(
                *[_search(pool, board, budget, board.turn) for board in boards],
                return_exceptions=True,
            )
            wall = time.perf_counter() - started
        finally:
            await _close_pool(pool)

        ok = [r for r in results if not isinstance(r, BaseException)]
        failed = len(results) - len(ok)
        seconds = [elapsed for _, elapsed in ok]
        rate = len(ok) / wall if wall > 0 else None
        if size == sizes[0]:
            baseline_rate = rate
        arms.append({
            "size": size,
            "threads": threads,
            "hash_mb": hash_mb,
            "n": len(ok),
            "failed": failed,
            "wall_s": round(wall, 2),
            "pos_per_s": round(rate, 3) if rate else None,
            "speedup": round(rate / baseline_rate, 2) if rate and baseline_rate else None,
            "per_search_s": describe(seconds, digits=3),
            "memory_mb_estimate": size * hash_mb,
        })
        job.done += len(positions)
        job.progress(label=f"pool of {size} done · {rate:.2f} pos/s" if rate else f"pool of {size} done")
        stopped = job.should_stop()
        if stopped:
            break

    return {
        "kind": "pool_shape",
        "positions": len(positions),
        "budget_key": budget.key,
        "arms": arms,
        "stopped": stopped,
        "note": (
            "Compare the speedup column with contract section 0's '4 batch engines are 2.4× serial'. "
            "With the app pools (chat 2 + batch 4) running at the same time, cores are shared and numbers come out low."
        ),
    }


# --- Experiment 3 — hash_isolation ---

async def _drop_for(pool: EnginePool, entry: dict, budget: Budget, *,
                    isolated: bool) -> dict | None:
    """The drop of one position: a baseline search and one after the played move."""
    board, move = _board_and_move(entry)
    if move is None:
        return None
    my_color = board.turn
    run = _search if isolated else _search_no_game
    base, base_s = await run(pool, board, budget, my_color)
    score_before = base.score
    after_board = board.copy(stack=False)
    after_board.push(move)
    after, after_s = await run(pool, after_board, _mpv(budget, 1), my_color)
    score_after = after.score
    if score_before is None or score_after is None:
        return None
    drop = round(score_before - score_after, 2)
    return {
        "fen": entry["fen"],
        "played": entry.get("played_san"),
        "score_before": round(score_before, 2),
        "score_after": round(score_after, 2),
        "drop": drop,
        "label": label_for(drop),
        "best_san": base.best.san if base.best else None,
        "seconds": round(base_s + after_s, 3),
        "exact": bool(base.exact and after.exact),
    }


async def _run_hash_isolation(job: DevJob, engines: Any) -> dict:
    positions = [e for e in load_positions(job.params, default_n=12) if e.get("played_san")]
    if not positions:
        raise ExperimentError("Positions with a played move are needed (use the candidate file).")
    budget = budget_from(job.params, name="hashiso", nodes=800_000, time_s=15.0, multipv=3)
    hash_mb = max(1, int(job.params.get("hash_mb") or 256))

    job.total = len(positions) * 2
    arms: dict[str, list[dict]] = {"isolated": [], "accumulated": []}
    stopped = None

    for arm_name, isolated in (("isolated", True), ("accumulated", False)):
        pool = None
        try:
            # A new engine per arm; reusing one would keep the previous arm's hash.
            pool = await _open_pool(engines, f"dev-hash-{job.id}-{arm_name}", 1, 1, hash_mb)
            for index, entry in enumerate(positions):
                stopped = job.should_stop()
                if stopped:
                    break
                if not job.afford(SEARCH_SECONDS * 2):
                    stopped = "budget"
                    break
                row = await _drop_for(pool, entry, budget, isolated=isolated)
                if row is not None:
                    arms[arm_name].append(row)
                job.progress(done=job.done + 1,
                             label=f"{'hash isolated' if isolated else 'hash accumulated'} "
                                   f"{index + 1}/{len(positions)}")
        finally:
            await _close_pool(pool)
        if stopped:
            break

    by_fen = {row["fen"]: row for row in arms["isolated"]}
    diffs: list[float] = []
    abs_diffs: list[float] = []
    flips: list[dict] = []
    threshold_cross = 0
    stored_diffs: list[float] = []
    pairs: list[dict] = []
    for row in arms["accumulated"]:
        iso = by_fen.get(row["fen"])
        if iso is None:
            continue
        diff = row["drop"] - iso["drop"]
        diffs.append(diff)
        abs_diffs.append(abs(diff))
        if iso["label"] != row["label"]:
            flips.append({"fen": row["fen"], "isolated": iso["label"], "accumulated": row["label"],
                          "drop_isolated": iso["drop"], "drop_accumulated": row["drop"]})
        lowest = THRESHOLDS[-1][0]
        if (iso["drop"] >= lowest) != (row["drop"] >= lowest):
            threshold_cross += 1
        entry = next((e for e in positions if e["fen"] == row["fen"]), None)
        if entry is not None and entry.get("stored_drop") is not None:
            stored_diffs.append(abs(iso["drop"] - float(entry["stored_drop"])))
        pairs.append({"fen": row["fen"], "played": row["played"],
                      "isolated": iso["drop"], "accumulated": row["drop"],
                      "diff": round(diff, 4)})

    n = len(diffs)
    return {
        "kind": "hash_isolation",
        "positions": len(positions),
        "budget_key": budget.key,
        "compared": n,
        "diff_abs": describe(abs_diffs, digits=4),
        "diff_signed_mean": round(sum(diffs) / n, 4) if n else None,
        "threshold_crossings": threshold_cross,
        "threshold_crossing_ratio": round(threshold_cross / n, 4) if n else None,
        "label_flips": flips,
        "stored_drop_abs_diff": describe(stored_diffs, digits=4),
        "pairs": pairs,
        "arms": {k: len(v) for k, v in arms.items()},
        "stopped": stopped,
        "reference": (
            "Reference measurement (win-chance scale, threshold 0.1): with hash isolation, 24 of 318 candidates "
            "(7.5%) no longer crossed the 0.1 threshold. "
            "|diff| median 0.023 · p95 0.085 · max 0.279."
        ),
        "note": (
            "The accumulated arm deliberately passes no game=. Never do that anywhere except this experiment."
        ),
    }


# --- Experiment 4 — drop_method ---

async def _run_drop_method(job: DevJob, engines: Any) -> dict:
    positions = [e for e in load_positions(job.params, default_n=12) if e.get("played_san")]
    if not positions:
        raise ExperimentError("Positions with a played move are needed (use the candidate file).")
    budget = budget_from(job.params, name="dropmethod", nodes=800_000, time_s=15.0, multipv=3)
    hash_mb = max(1, int(job.params.get("hash_mb") or 256))
    size = max(1, int(job.params.get("pool") or 3))

    job.total = len(positions)
    rows: list[dict] = []
    stopped = None
    pool = None
    try:
        pool = await _open_pool(engines, f"dev-drop-{job.id}", size, 1, hash_mb)
        for index, entry in enumerate(positions):
            stopped = job.should_stop()
            if stopped:
                break
            if not job.afford(SEARCH_SECONDS * 3 / size):
                stopped = "budget"
                break
            board, move = _board_and_move(entry)
            if move is None:
                job.progress(done=job.done + 1, label=f"{index + 1}: played move unreadable, skipped")
                continue
            my_color = board.turn
            after_board = board.copy(stack=False)
            after_board.push(move)
            (base, _), (a_res, _), (b_res, _) = await asyncio.gather(
                _search(pool, board, budget, my_color),
                _search(pool, board, _mpv(budget, 1), my_color, root_moves=[move]),
                _search(pool, after_board, _mpv(budget, 1), my_color),
            )
            best_score = base.score
            score_a = a_res.score
            score_b = b_res.score
            if best_score is None or score_a is None or score_b is None:
                job.progress(done=job.done + 1, label=f"{index + 1}: no evaluation")
                continue
            drop_a = round(best_score - score_a, 2)
            drop_b = round(best_score - score_b, 2)
            rows.append({
                "fen": entry["fen"],
                "played": entry.get("played_san"),
                "best_san": base.best.san if base.best else None,
                "score_before": round(best_score, 2),
                "drop_root_moves": drop_a,
                "drop_next_pos": drop_b,
                "diff": round(drop_b - drop_a, 2),
                "label_root_moves": label_for(drop_a),
                "label_next_pos": label_for(drop_b),
                "stored_drop": entry.get("stored_drop"),
            })
            job.progress(done=job.done + 1,
                         label=f"{index + 1}/{len(positions)} · |diff| {abs(drop_b - drop_a):.2f}")
    finally:
        await _close_pool(pool)

    diffs = [r["diff"] for r in rows]
    abs_diffs = [abs(d) for d in diffs]
    flips = [r for r in rows if r["label_root_moves"] != r["label_next_pos"]]
    n = len(rows)
    return {
        "kind": "drop_method",
        "positions": len(positions),
        "budget_key": budget.key,
        "measured": n,
        "drop_root_moves": describe([r["drop_root_moves"] for r in rows], digits=4),
        "drop_next_pos": describe([r["drop_next_pos"] for r in rows], digits=4),
        "diff_abs": describe(abs_diffs, digits=4),
        "diff_signed_mean": round(sum(diffs) / n, 4) if n else None,
        "label_flips": len(flips),
        "label_flip_ratio": round(len(flips) / n, 4) if n else None,
        "flips": flips,
        "rows": rows,
        "stopped": stopped,
        "reference": (
            "Reference measurement (318 positions, win-chance scale): drop median A 0.249 / B 0.245, "
            "|B−A| median 0.011 · p95 0.059 · max 0.100, "
            "signed mean −0.0009 (no bias), 27 judgements changed (8.5%)."
        ),
        "note": "A = root_moves (same position), B = next position MultiPV 1. The contract uses B.",
    }


# --- Experiment 5 — bench_script (subprocess) ---

_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class BenchArg:
    """The values one bench script argument accepts."""

    kind: str                      # "int" | "float" | "text"
    lo: float = 0
    hi: float = 0
    many: bool = False             # nargs="*" (e.g. --threads 1 8)
    pattern: str = ""              # a text value must fully match this regex


@dataclass(frozen=True)
class BenchSpec:
    """One bench script that may run from /dev. `args`: allowed arguments (others are refused). `accepts_out`: a
    script without `--out` would overwrite the `docs/bench/` baselines, so it is not run. `calls_llm`: runs only with
    `params.confirm: true`."""

    args: dict[str, BenchArg] = field(default_factory=dict)
    accepts_out: bool = True
    calls_llm: bool = False


# Per-script allowlist: unlisted scripts are neither listed nor run. Path-taking arguments (`h14_engine_build --extra`
# runs any exe, UNC included) are left out on purpose: that would be remote code execution.
BENCH_SPECS: dict[str, BenchSpec] = {
    "h14_engine_build": BenchSpec(args={
        "--threads": BenchArg("int", 1, MAX_THREADS, many=True),
        "--repeat": BenchArg("int", 1, 10),
        "--depth": BenchArg("int", 1, 30),
        "--hash": BenchArg("int", 1, MAX_HASH_MB),
        "--timeout": BenchArg("float", 1, 1800),
    }),
    "ipc_overhead": BenchSpec(),
    "tagger_cost": BenchSpec(),
    "llm_smoke": BenchSpec(calls_llm=True, args={
        "--provider": BenchArg("text", pattern=r"[a-z_]{1,32}"),
        "--model": BenchArg("text", pattern=r"[A-Za-z0-9._:/-]{1,100}"),
    }),
}


def bench_scripts() -> dict[str, Path]:
    """The `scripts/bench/*.py` that may run from /dev; scripts missing from `BENCH_SPECS` are not even listed."""
    if not BENCH_DIR.is_dir():
        return {}
    return {p.stem: p for p in sorted(BENCH_DIR.glob("*.py")) if p.stem in BENCH_SPECS}


def _check_arg_value(key: str, arg: BenchArg, text: str) -> str:
    if arg.kind in ("int", "float"):
        try:
            number: float = int(text) if arg.kind == "int" else float(text)
        except ValueError as exc:
            raise ExperimentError(f"{key} must be {'an integer' if arg.kind == 'int' else 'a number'}: {text!r}") from exc
        if not math.isfinite(number) or not arg.lo <= number <= arg.hi:
            raise ExperimentError(f"{key} must be between {arg.lo:g} and {arg.hi:g}: {text!r}")
        return str(number)
    # A value starting with `-` would be read as an option by the script's argparse, whatever the format.
    if text.startswith("-") or not re.fullmatch(arg.pattern, text):
        raise ExperimentError(f"{key} is not in an allowed format: {text!r}")
    return text


def _validate_args(name: str, raw: Any) -> list[str]:
    """Check `params.args` against `BENCH_SPECS[name]` and return the normalized list. Unknown, out-of-range and
    repeated arguments are refused (passing them through would let `--extra <any exe>` run); `--out` is refused too,
    the server picks the output path."""
    spec = BENCH_SPECS.get(name)
    if spec is None:
        raise ExperimentError(f"Bench script not on the allow-list: {name!r}")
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise ExperimentError("params.args must be an array of strings. E.g. [\"--limit\", \"5\"]")
    tokens = [str(t) for t in raw]
    out: list[str] = []
    seen: set[str] = set()
    i = 0
    while i < len(tokens):
        key, eq, inline = tokens[i].partition("=")
        i += 1
        if key == "--out":
            raise ExperimentError("--out cannot be given. The server decides the output path (data/dev/bench_runs/).")
        arg = spec.args.get(key)
        if arg is None:
            allowed = ", ".join(sorted(spec.args)) or "none"
            raise ExperimentError(f"Argument not allowed for {name}: {key!r}. Allowed: {allowed}")
        if key in seen:
            raise ExperimentError(f"The same argument was given twice: {key}")
        seen.add(key)
        values = [inline] if eq else []
        while not eq and i < len(tokens) and not tokens[i].startswith("--") and (arg.many or not values):
            values.append(tokens[i])
            i += 1
        if not values:
            raise ExperimentError(f"{key} has no value.")
        out.append(key)
        out.extend(_check_arg_value(key, arg, v) for v in values)
    return out


def _summarize_artifact(path: Path) -> dict:
    if not path.exists():
        return {"exists": False}
    info: dict = {"exists": True, "size_bytes": path.stat().st_size,
                  "path": str(path.relative_to(REPO))}
    try:
        with path.open(encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        info["parse_error"] = str(exc)
        return info
    if isinstance(raw, dict):
        info["top_keys"] = list(raw)[:20]
    else:
        info["top_keys"] = f"list[{len(raw)}]" if isinstance(raw, list) else type(raw).__name__
    return info


async def _run_bench_script(job: DevJob, engines: Any) -> dict:
    scripts = bench_scripts()
    name = str(job.params.get("script") or "").strip()
    if name not in scripts:
        raise ExperimentError(
            f"Unknown bench script: {name!r}. Available: {', '.join(sorted(scripts)) or 'none'}"
        )
    run_id = str(job.params.get("run_id") or f"{name}-{job.id}")
    if not _SAFE_NAME.match(run_id):
        raise ExperimentError("run_id may only contain letters, digits and `._-`.")
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RUNS_DIR / f"{run_id}.json"
    meta_path = RUNS_DIR / f"{run_id}.run.json"

    cmd = [sys.executable, str(scripts[name]), *_validate_args(name, job.params.get("args")),
           "--out", str(out_path)]
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"          # UTF-8 at every entry point
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"    # buffered lines would defeat streaming

    job.total = 0
    job.progress(label=f"{name} started")
    job.log(" ".join(cmd), kind="cmd")

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    started = time.perf_counter()
    # On POSIX, start a new session so killpg can kill the children (engines) in one go.
    spawn_extra = {} if sys.platform == "win32" else {"start_new_session": True}
    proc = await asyncio.to_thread(
        subprocess.Popen, cmd,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        cwd=str(REPO), env=env, **spawn_extra,
    )
    with _REG_LOCK:
        _PROCS.add(proc)
    reader = threading.Thread(target=_pump_lines, args=(proc, loop, queue),
                              name=f"bench-{run_id}", daemon=True)
    reader.start()

    lines: list[str] = []
    tail: deque[str] = deque(maxlen=80)
    stopped = None
    read_error = None
    try:
        while True:
            reason = job.should_stop()
            if reason:
                stopped = reason
                break
            try:
                item = await asyncio.wait_for(queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            if item is None:
                break
            if isinstance(item, tuple):
                read_error = item[1]
                continue
            text = item.decode("utf-8", errors="replace").rstrip("\r\n")
            lines.append(text)
            tail.append(text)
            job.done = len(lines)
            job.log(text, n=len(lines))
            if len(lines) % 20 == 0:
                job.progress(label=f"{name} · {len(lines)} lines")

        kill_note = None
        if stopped:
            kill_note = await _terminate(proc)
        returncode = await asyncio.to_thread(proc.wait)
    finally:
        # A cancelled task (app exit) skips the path above; kill a live script as a tree.
        if proc.poll() is None:
            _kill_tree_sync(proc, timeout=SHUTDOWN_WAIT_S)
        with _REG_LOCK:
            _PROCS.discard(proc)
    try:
        if proc.stdout is not None:
            proc.stdout.close()
    except Exception:  # noqa: BLE001
        pass
    elapsed = time.perf_counter() - started

    result = {
        "kind": "bench_script",
        "script": name,
        "run_id": run_id,
        "cmd": cmd,
        "returncode": returncode,
        "lines": len(lines),
        "tail": list(tail),
        "seconds": round(elapsed, 2),
        "out_path": str(out_path.relative_to(REPO)),
        "artifact": _summarize_artifact(out_path),
        "stopped": stopped,
        "kill": kill_note,
        "read_error": read_error,
    }
    try:
        meta_path.write_text(
            json.dumps({k: v for k, v in result.items() if k != "tail"},
                       ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001
        pass
    return result


# --- Experiment 6 — llm_ttft (one call, confirm required) ---

async def _run_llm_ttft(job: DevJob, engines: Any) -> dict:
    params = job.params
    job.total = 1
    job.progress(done=0, label="measuring LLM first token (1 call)")

    def on_chunk(chunk: str, index: int) -> None:
        if index == 1:
            job.progress(done=1, label="first token arrived")
        if index <= 40:
            job.log(chunk, kind="delta", n=index)

    result = await llm_probe(
        confirm=params.get("confirm", False),
        provider=params.get("provider"),
        model=params.get("model"),
        system=params.get("system"),
        user=params.get("user") or params.get("prompt"),
        temperature=params.get("temperature"),
        max_tokens=params.get("max_tokens"),
        budget_s=job.budget_s,
        on_chunk=on_chunk,
    )
    result["kind"] = "llm_ttft"
    result["stopped"] = "budget" if result.get("budget_hit") else None
    return result


# --- Expected duration (estimate) ---

def _artifact_seconds(name: str) -> tuple[float | None, str]:
    """The total duration from a previous run record, else (None, reason). Runs write `{run_id}.run.json` with
    `run_id` defaulting to `{name}-{job id}`; the newest completed one wins (stopped or failed runs are skipped)."""
    runs: list[Path] = []
    if _SAFE_NAME.match(name) and RUNS_DIR.is_dir():
        runs = sorted((p for p in RUNS_DIR.glob("*.run.json")
                       if p.name == f"{name}.run.json" or p.name.startswith(f"{name}-")),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    for path in (*runs, PRIVATE_BENCH / f"{name}.json", BENCH_DOCS / f"{name}.json"):
        if not path.exists():
            continue
        try:
            with path.open(encoding="utf-8") as fh:
                raw = json.load(fh)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(raw, dict):
            continue
        if path in runs and (raw.get("stopped") or raw.get("returncode") != 0):
            continue
        for key in ("seconds", "elapsed_s", "total_seconds", "wall_s"):
            value = raw.get(key)
            if isinstance(value, (int, float)):
                # The private folder may be outside the repo (CHESS_TUTOR_PRIVATE_DIR).
                where = (f"private/{path.relative_to(PRIVATE_ROOT).as_posix()}"
                         if path.is_relative_to(PRIVATE_ROOT) else path.relative_to(REPO).as_posix())
                return float(value), f"{key} from the previous run record {where}"
    return None, "no previous run record"


def estimate(kind: str, params: dict | None = None, budget_s: float | None = None) -> dict:
    """The estimate given before an experiment starts; `basis` states the measured basis."""
    params = dict(params or {})
    warnings: list[str] = []
    searches = 0
    seconds: float | None = None
    basis = "no record"

    if kind == "engine_profile":
        n = int(params.get("positions") or 8)
        configs = params.get("configs") or DEFAULT_PROFILES
        searches = n * len(configs)
        per = []
        for cfg in configs:
            if cfg.get("depth"):
                per.append(T8_DEPTH16_SECONDS if int(cfg.get("threads") or 1) > 1 else DEPTH16_SECONDS)
            else:
                per.append(SEARCH_SECONDS)
        seconds = sum(p * n for p in per) + ENGINE_SPAWN_SECONDS * len(configs)
        basis = (f"one search {SEARCH_SECONDS} s (1278 searches) · depth16 T1 {DEPTH16_SECONDS} s / "
                 f"T8 {T8_DEPTH16_SECONDS} s (318 positions) · engine start {ENGINE_SPAWN_SECONDS} s")
        if any(int(c.get("threads") or 1) > 1 for c in configs):
            warnings.append("A Threads>1 setting is present. Cores are shared with the app's 6 engines, so numbers come out low.")

    elif kind == "pool_shape":
        n = int(params.get("positions") or 12)
        sizes = [int(s) for s in (params.get("sizes") or [1, 2, 4, 6, 8])]
        searches = n * len(sizes)
        seconds = sum(n * SEARCH_SECONDS / max(1.0, POOL_SPEEDUP.get(s, min(s, 2.7)))
                      + ENGINE_SPAWN_SECONDS * s for s in sizes)
        basis = (f"one search {SEARCH_SECONDS} s · interpolated from pool of 4 = 2.4× serial (contract section 0, measured) · "
                 f"engine start {ENGINE_SPAWN_SECONDS} s each")
        hash_mb = int(params.get("hash_mb") or 128)
        if max(sizes) * hash_mb > 2048:
            warnings.append(f"Takes up to {max(sizes) * hash_mb} MB of engine hash at once.")

    elif kind == "hash_isolation":
        n = int(params.get("positions") or 12)
        searches = n * 4          # 2 arms × (baseline + after the played move)
        seconds = searches * SEARCH_SECONDS + ENGINE_SPAWN_SECONDS * 2
        basis = f"one search {SEARCH_SECONDS} s × 4 per position (2 arms × 2 searches), measured"

    elif kind == "drop_method":
        n = int(params.get("positions") or 12)
        size = max(1, int(params.get("pool") or 3))
        searches = n * 3
        seconds = searches * SEARCH_SECONDS / min(3, size) + ENGINE_SPAWN_SECONDS * size
        basis = f"one search {SEARCH_SECONDS} s × 3 per position (base, root_moves, next position)"

    elif kind == "bench_script":
        name = str(params.get("script") or "")
        seconds, basis = _artifact_seconds(name)
        if seconds is None:
            warnings.append("No previous run record, so no duration estimate. Give a generous budget_s and watch the progress.")
        spec = BENCH_SPECS.get(name)
        if spec is not None and spec.calls_llm:
            if params.get("confirm") is not True:
                warnings.append("This script calls the LLM. Refused without params.confirm: true.")
            warnings.append("Calls the coach provider (Settings page, else .env, unless --provider names one). "
                            "A cloud provider bills the API key per token.")

    elif kind == "llm_ttft":
        searches = 0
        seconds = LLM_TTFT_SECONDS * 2
        basis = f"{LLM_TTFT_REFERENCE}; the full answer about twice the first token"
        if params.get("confirm") is not True:
            warnings.append("Refused without confirm: true. The LLM is called only when the user asks.")
        warnings.append("Calls the coach provider (Settings page, else .env, unless params name one). "
                        "A cloud provider bills the API key per token.")

    else:
        raise ExperimentError(f"Unknown experiment: {kind!r}. Available: {', '.join(EXPERIMENT_KINDS)}")

    fits = None if seconds is None or budget_s is None else seconds <= float(budget_s)
    if fits is False:
        warnings.append(f"Estimated {seconds:.0f} s > budget {float(budget_s):.0f} s. Only partial results will come out.")
    return {
        "kind": kind,
        "searches": searches,
        "seconds": round(seconds, 1) if seconds is not None else None,
        "budget_s": budget_s,
        "fits_budget": fits,
        "basis": basis,
        "warnings": warnings,
    }


# --- Runner ---

RUNNERS: dict[str, Callable[[DevJob, Any], Awaitable[dict]]] = {
    "engine_profile": _run_engine_profile,
    "pool_shape": _run_pool_shape,
    "hash_isolation": _run_hash_isolation,
    "drop_method": _run_drop_method,
    "bench_script": _run_bench_script,
    "llm_ttft": _run_llm_ttft,
}

NEEDS_ENGINES = ("engine_profile", "pool_shape", "hash_isolation", "drop_method")


def validate(kind: str, params: dict | None, budget_s: float | None) -> float:
    """Checks to run before starting; returns the normalized `budget_s`."""
    if kind not in RUNNERS:
        raise ExperimentError(f"Unknown experiment: {kind!r}. Available: {', '.join(EXPERIMENT_KINDS)}")
    if budget_s is None:
        raise ExperimentError("budget_s is required. Decide how many seconds the experiment may run.")
    try:
        value = float(budget_s)
    except (TypeError, ValueError) as exc:
        raise ExperimentError("budget_s must be a number.") from exc
    if value <= 0:
        raise ExperimentError("budget_s must be greater than 0.")
    if value > 3600:
        raise ExperimentError("budget_s cannot exceed 3600 s (1 hour).")
    params = dict(params or {})
    if kind == "llm_ttft" and params.get("confirm") is not True:
        raise ExperimentRefused(
            "LLM experiments need confirm: true. (This app calls the LLM only when the user asks.)"
        )
    if kind == "bench_script":
        name = str(params.get("script") or "")
        if name not in bench_scripts():
            raise ExperimentError(
                f"Unknown bench script: {name!r}. "
                f"Available: {', '.join(sorted(bench_scripts())) or 'none'}"
            )
        spec = BENCH_SPECS[name]
        if not spec.accepts_out:
            raise ExperimentError(f"{name} takes no --out and would overwrite the docs/bench / private/bench baselines. It cannot run from /dev.")
        _validate_args(name, params.get("args"))
        # Bench scripts that call the LLM pass the same confirm gate.
        if spec.calls_llm and params.get("confirm") is not True:
            raise ExperimentRefused(
                f"{name} calls the LLM (billed per token on a cloud provider). params.confirm: true is required."
            )
    if kind in NEEDS_ENGINES:
        _check_engine_params(kind, params)
    return value


def _check_int(value: Any, lo: int, hi: int, label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ExperimentError(f"{label} must be an integer: {value!r}") from exc
    if not lo <= number <= hi:
        raise ExperimentError(f"{label} must be between {lo} and {hi}: {number}")
    return number


def _check_engine_params(kind: str, params: dict) -> None:
    """Size caps for experiments that start engines; over a cap, refuse up front."""
    hash_mb = _check_int(params.get("hash_mb") or (128 if kind == "pool_shape" else 256),
                         1, MAX_HASH_MB, "hash_mb")
    if kind == "pool_shape":
        sizes = params.get("sizes") or [1, 2, 4, 6, 8]
        if not isinstance(sizes, list) or not 1 <= len(sizes) <= MAX_POOL_SIZE:
            raise ExperimentError(f"sizes must be an array of 1 to {MAX_POOL_SIZE} items.")
        biggest = max(_check_int(s, 1, MAX_POOL_SIZE, "sizes") for s in sizes)
        _check_int(params.get("threads") or 1, 1, MAX_THREADS, "threads")
        if biggest * hash_mb > MAX_TOTAL_HASH_MB:
            raise ExperimentError(
                f"Pool of {biggest} × Hash {hash_mb} MB = {biggest * hash_mb} MB exceeds the cap of {MAX_TOTAL_HASH_MB} MB."
            )
    elif kind == "engine_profile":
        configs = params.get("configs") or DEFAULT_PROFILES
        if not isinstance(configs, list) or not 1 <= len(configs) <= MAX_PROFILES:
            raise ExperimentError(f"configs must be an array of 1 to {MAX_PROFILES} items.")
        for index, cfg in enumerate(configs):
            if not isinstance(cfg, dict):
                raise ExperimentError(f"configs[{index}] must be an object.")
            _check_int(cfg.get("threads") or 1, 1, MAX_THREADS, f"configs[{index}].threads")
            _check_int(cfg.get("hash_mb") or hash_mb, 1, MAX_HASH_MB, f"configs[{index}].hash_mb")
    elif kind == "drop_method":
        size = _check_int(params.get("pool") or 3, 1, MAX_POOL_SIZE, "pool")
        if size * hash_mb > MAX_TOTAL_HASH_MB:
            raise ExperimentError(
                f"Pool of {size} × Hash {hash_mb} MB = {size * hash_mb} MB exceeds the cap of {MAX_TOTAL_HASH_MB} MB."
            )


async def _drive(job: DevJob, engines: Any) -> None:
    """The life of one job. No exception escapes, so the task cannot die silently."""
    job.state = "running"
    job.started_at = _now()
    job.deadline = time.monotonic() + job.budget_s
    job.cancel_event  # create it here, on the runner loop
    job.emit("snapshot", job.snapshot())
    await _db_job_insert(job)
    await _db_job_update(job)
    try:
        runner = RUNNERS[job.kind]
        result = await runner(job, engines)
        stopped = result.get("stopped") if isinstance(result, dict) else None
        job.result = result
        job.state = "cancelled" if stopped == "cancelled" else "done"
    except ExperimentRefused as exc:
        job.state = "failed"
        job.error = str(exc)
        job.emit("error", {"code": "dev_experiment_refused", "message": str(exc)})
    except ExperimentError as exc:
        job.state = "failed"
        job.error = str(exc)
        job.emit("error", {"code": "dev_experiment_invalid", "message": str(exc)})
    except asyncio.CancelledError:
        job.state = "cancelled"
        job.error = "cancelled"
        job.emit("error", {"code": "cancelled", "message": "The experiment was cancelled."})
    except Exception as exc:  # noqa: BLE001 - a failure is a result too; report it on the stream
        job.state = "failed"
        job.error = f"{type(exc).__name__}: {exc}"
        job.emit("error", {"code": "dev_experiment_failed",
                           "message": f"The experiment failed: {job.error}"})
    finally:
        job.finished_at = _now()
        job.emit("done", {
            "state": job.state,
            "done": job.done,
            "total": job.total,
            "elapsed_s": round(job.elapsed_s, 2),
            "result": job.result,
            "error": job.error,
        })
        await _db_job_update(job)


def submit_experiment(kind: str, params: dict | None, budget_s: float | None, *,
                      engines: Any = None) -> DevJob:
    """Start an experiment as a job (`DevJob`)."""
    value = validate(kind, params, budget_s)
    params = dict(params or {})
    if kind in NEEDS_ENGINES and engines is None:
        raise ExperimentError("The engines are not ready yet. Wait for the server to start.")
    job = JOBS.create(kind, params, value, estimate=estimate(kind, params, value))
    job.emit("snapshot", job.snapshot())
    job._task = asyncio.create_task(_drive(job, engines), name=f"dev-exp-{job.id}")
    return job


__all__ = [
    "EXPERIMENT_KINDS",
    "DevJob", "JOBS",
    "ExperimentError", "ExperimentRefused",
    "submit_experiment", "validate", "estimate", "llm_probe", "shutdown_all",
    "bench_scripts", "BENCH_SPECS", "BENCH_DIR",
    "LLM_TTFT_SECONDS",
]

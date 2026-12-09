"""Share of one fact sheet spent in the engine vs the Python tagger: cold (engine searches), warm (cache hits) and pure
`build_factsheet()` repeated. Runs on a temporary DB, and stops if cold is not 10× warm (cold hit the cache).
Input: FENs from a private file (private/bench/h1_threads_depth.json, no longer built in the repo; pass `--src`).
Output: docs/bench/tagger_cost.json (no FENs; `--out`)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

import chess

from _benchkit import backend_on_path, utf8_stdout

utf8_stdout()

REPO = Path(__file__).resolve().parents[2]
backend_on_path()

from chess_tutor.analysis import cache as cache_mod  # noqa: E402
from chess_tutor.analysis.engine_loop import BUDGETS, find_engine, standalone_pool  # noqa: E402
from chess_tutor.analysis.factsheet import build_factsheet, build_factsheet_async  # noqa: E402
from chess_tutor.config import private_root  # noqa: E402
from chess_tutor.db import close as close_db, init_db  # noqa: E402
from chess_tutor.settings import get_settings, reset_settings  # noqa: E402

# The FENs come from real games, so the source lives in private/; docs/bench/ is the fallback.
SRC = next((p for p in (private_root() / "bench" / "h1_threads_depth.json",
                        REPO / "docs" / "bench" / "h1_threads_depth.json") if p.exists()),
           private_root() / "bench" / "h1_threads_depth.json")
OUT = REPO / "docs" / "bench" / "tagger_cost.json"
COLD_NOTE = "picks are new positions 3 plies past the source FENs — to avoid cache hits"
N_POS = 15
PURE_REPEAT = 30
# Cold must be at least this many times warm to be a real measurement (measured: about 490x).
MIN_COLD_OVER_WARM = 10


def med(xs):
    return round(statistics.median(xs), 4) if xs else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=SRC, help="FEN source (shaped like h1_threads_depth.json)")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    if not args.src.exists():
        sys.exit(f"No FEN source: {args.src} (pass one with --src)")

    # Isolate the cache from the user DB; reset_settings() because get_settings() holds its first value.
    tmp_dir = Path(tempfile.mkdtemp(prefix="tagger_cost-"))
    os.environ["CHESS_TUTOR_DB"] = str(tmp_dir / "bench.db")
    reset_settings()
    try:
        run(args.out, args.src)
    finally:
        close_db()
        # Windows cannot delete the file while the engine loop thread holds a connection, so ignore errors.
        shutil.rmtree(tmp_dir, ignore_errors=True)


def run(out_path: Path, src: Path = SRC) -> None:
    rows = json.loads(src.read_text(encoding="utf-8"))["results"]["A_t8_depth_time"]["rows"]
    # The source FENs are probably cached, so push 3 random plies to reach uncached positions (else "cold" is a hit).
    import random
    rng = random.Random(20260922)
    picks = []
    for r in rows:
        b = chess.Board(r["fen"])
        for _ in range(3):
            ms = list(b.legal_moves)
            if not ms:
                break
            b.push(rng.choice(ms))
        if b.legal_moves.count() >= 2 and not b.is_game_over():
            picks.append(b)
        if len(picks) >= N_POS:
            break

    settings = get_settings()
    if settings.db_path.resolve() == (REPO / "data" / "tutor.db").resolve():
        raise SystemExit("Tried to run on the user's DB (data/tutor.db). Not isolated in a temporary DB.")
    out = {"n_positions": len(picks), "budget": "chat", "note": COLD_NOTE, "results": {}}
    # Closes the pool before the loop (loop.stop() alone orphans engines), including after a partial start.
    with standalone_pool("bench", 4, exe=find_engine(), hash_mb=settings.hash_mb) as (loop, pool):
        init_db()  # connections are thread-local

        # cold: engine search included
        cold = []
        sheets = []
        for b in picks:
            played = next(iter(b.legal_moves))
            t0 = time.perf_counter()
            loop.run(build_factsheet_async(pool, b, b.turn, played_move=played), timeout=180)
            cold.append(time.perf_counter() - t0)
            sheets.append((b, played))
        out["results"]["cold_with_engine"] = {"median_s": med(cold), "total_s": round(sum(cold), 2)}
        print(f"  cold (with engine)   median {med(cold)}s   sum {sum(cold):.1f}s", flush=True)

        # warm: same positions again, searches hit the cache
        warm = []
        for b, played in sheets:
            t0 = time.perf_counter()
            loop.run(build_factsheet_async(pool, b, b.turn, played_move=played), timeout=180)
            warm.append(time.perf_counter() - t0)
        out["results"]["warm_cache_hit"] = {"median_s": med(warm), "total_s": round(sum(warm), 2)}
        print(f"  warm (cache hit)     median {med(warm)}s   sum {sum(warm):.1f}s", flush=True)
        if not cold or not warm or statistics.median(cold) < MIN_COLD_OVER_WARM * statistics.median(warm):
            raise SystemExit(
                f"cold median {med(cold)}s is not even {MIN_COLD_OVER_WARM}× warm {med(warm)}s — "
                "cold hit the cache. Not recording."
            )

        # pure assembly: the cold stage cached the Analyses, so read them back for build_factsheet()
        pure = []
        for b, played in sheets:
            base = loop.run(cache_mod.analyse_cached(pool, b, BUDGETS["chat"], b.turn), timeout=60)
            after = b.copy(stack=False)
            after.push(played)
            ap = loop.run(cache_mod.analyse_cached(pool, after, BUDGETS["chat"], b.turn), timeout=60)
            t0 = time.perf_counter()
            for _ in range(PURE_REPEAT):
                build_factsheet(board_before=b, my_color=b.turn, base=base,
                                played_move=played, after_played=ap)
            pure.append((time.perf_counter() - t0) / PURE_REPEAT)
        out["results"]["pure_factsheet"] = {"median_s": med(pure), "repeat": PURE_REPEAT}
        print(f"  pure assembly (tagger) median {med(pure)}s  (mean of {PURE_REPEAT})", flush=True)

        c, p = med(cold), med(pure)
        if c and p:
            out["verdict"] = {
                "tagger_pct_of_cold": round(100 * p / c, 2),
                "engine_pct_of_cold": round(100 * (c - p) / c, 2),
            }
            print(f"\n  one fact sheet: tagger {100*p/c:.2f}%  /  engine+IPC {100*(c-p)/c:.2f}%")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Recorded: {out_path}")


if __name__ == "__main__":
    main()

"""ipc_overhead.py — measures the cost of Python calling native Stockfish over UCI.

Question: is calling Stockfish from a Python backend inefficient?
Hypothesis: Python takes no part in the search. The overhead is **per call, not per node**, and with larger node
            budgets it vanishes as a ratio.

Method: start the engine process once (the same conditions as the repo's engine pool) and analyse the same positions
        several times, changing only the node budget. Wall time minus the search time the engine reports itself
        (info time) is the IPC + Python cost.

        As a control, the case with `ucinewgame + isready` before each search (search isolation; Stockfish clears
        its hash on `ucinewgame`) is measured too, to see whether that cost is mixed into the IPC cost.

Input: the first 12 FENs of a private FEN file (default private/bench/h1_threads_depth.json, docs/bench/ if missing;
       pass `--src` for another). The script that built it is no longer in the repo.
Output: docs/bench/ipc_overhead.json (no FENs; change with `--out`)
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import chess
import chess.engine

from _benchkit import backend_on_path, first_stockfish, simple_engine, utf8_stdout

utf8_stdout()

REPO = Path(__file__).resolve().parents[2]
backend_on_path()
from chess_tutor.config import private_root  # noqa: E402

# The FEN source holds FENs of real games, so it lives in private/; docs/bench/ is checked too.
SRC = next((p for p in (private_root() / "bench" / "h1_threads_depth.json",
                        REPO / "docs" / "bench" / "h1_threads_depth.json") if p.exists()),
           private_root() / "bench" / "h1_threads_depth.json")
OUT = REPO / "docs" / "bench" / "ipc_overhead.json"

BUDGETS = [50_000, 150_000, 400_000, 800_000]
N_POS = 12


def find_engine() -> Path:
    return first_stockfish("No stockfish*.exe found under tools/.")


def measure(engine, fens, nodes, isolate):
    """isolate=True: a new `game` per position, so python-chess sends `ucinewgame` (+ `isready`) before each search."""
    rows = []
    for fen in fens:
        board = chess.Board(fen)
        t0 = time.perf_counter()
        info = engine.analyse(
            board,
            chess.engine.Limit(nodes=nodes, time=30.0),
            game=object() if isolate else None,
        )
        wall = time.perf_counter() - t0
        eng_ms = info.get("time")  # search time the engine reports (float seconds)
        eng_s = float(eng_ms) if eng_ms is not None else None
        rows.append(
            {
                "wall_s": round(wall, 4),
                "engine_s": round(eng_s, 4) if eng_s is not None else None,
                "overhead_s": round(wall - eng_s, 4) if eng_s is not None else None,
                "nodes": info.get("nodes"),
                "nps": info.get("nps"),
            }
        )
    return rows


def summarise(rows, nodes, isolate):
    walls = [r["wall_s"] for r in rows]
    ohs = [r["overhead_s"] for r in rows if r["overhead_s"] is not None]
    npss = [r["nps"] for r in rows if r["nps"]]
    med_wall = statistics.median(walls)
    med_oh = statistics.median(ohs) if ohs else None
    return {
        "nodes": nodes,
        "isolate": isolate,
        "n": len(rows),
        "wall_median_s": round(med_wall, 4),
        "engine_median_s": round(statistics.median([r["engine_s"] for r in rows if r["engine_s"] is not None]), 4),
        "overhead_median_s": round(med_oh, 4) if med_oh is not None else None,
        "overhead_pct": round(100 * med_oh / med_wall, 1) if med_oh is not None else None,
        "nps_median": int(statistics.median(npss)) if npss else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=SRC, help="FEN source (shaped like h1_threads_depth.json)")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    if not args.src.exists():
        sys.exit(f"No FEN source: {args.src} (pass one with --src)")
    fens = [r["fen"] for r in json.loads(args.src.read_text(encoding="utf-8"))["results"]["A_t8_depth_time"]["rows"]][:N_POS]
    exe = find_engine()
    out = {"engine": exe.name, "n_positions": N_POS, "budgets": BUDGETS, "results": []}

    with simple_engine(exe, threads=1, hash_mb=256) as engine:
        # warm-up — keeps the NNUE load and first allocation out of the measurement
        measure(engine, fens[:2], 50_000, False)
        for isolate in (False, True):
            for nodes in BUDGETS:
                rows = measure(engine, fens, nodes, isolate)
                s = summarise(rows, nodes, isolate)
                out["results"].append(s)
                tag = "isolated" if isolate else "shared"
                print(
                    f"  {tag} nodes={nodes:>7}  wall {s['wall_median_s']:.4f}s"
                    f"  engine {s['engine_median_s']:.4f}s"
                    f"  overhead {s['overhead_median_s']:.4f}s ({s['overhead_pct']}%)"
                    f"  nps {s['nps_median']:,}",
                    flush=True,
                )

    # process start cost (paid once by the engine pool)
    t0 = time.perf_counter()
    e2 = chess.engine.SimpleEngine.popen_uci(str(exe))
    boot = time.perf_counter() - t0
    e2.quit()
    out["process_boot_s"] = round(boot, 3)
    print(f"\n  process start (one-off): {boot:.3f}s")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Recorded: {args.out}")


if __name__ == "__main__":
    main()

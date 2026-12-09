"""`python -m chess_tutor.dev.invariants --db <copy>` — see the package docstring and `docs/INVARIANTS.md`."""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import warnings
from pathlib import Path

from . import MAX_EXAMPLES, Result, load_all
from .corpus import Corpus, Refused, Snapshot, allowed_private_path


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m chess_tutor.dev.invariants",
                                     description="Check corpus invariants on a copy of the DB (read-only, no engine).")
    parser.add_argument("--db", required=True, type=Path, help="a COPY of the DB (data/tutor.db is refused)")
    parser.add_argument("--sample", type=int, default=None,
                        help="build fact sheets for a seeded sample of N judged plies instead of all of them")
    parser.add_argument("--seed", type=int, default=86)
    parser.add_argument("--only", default="", help="comma-separated invariant keys, e.g. G1,S2")
    parser.add_argument("--json", type=Path, default=None, help="write the full report (counts, examples) as JSON")
    parser.add_argument("--private-out", type=Path, default=None,
                        help="write game ids of every violation here (under private/, the app data folder or TEMP only)")
    return parser.parse_args(argv)


def run(args: argparse.Namespace, out=sys.stdout) -> int:
    if args.private_out is not None and not allowed_private_path(args.private_out):
        print("--private-out must be under the repo's private/ folder, the user-private app data folder or the "
              "user's TEMP folder.", file=sys.stderr)
        return 2
    # Cache misses are expected (they are counted as skipped); the routes log each one as a warning. Keep stdout clean.
    logging.getLogger("chess_tutor").setLevel(logging.ERROR)
    warnings.filterwarnings("ignore", message=".*httpx.*")
    invariants = load_all()
    if args.only:
        keys = {k.strip().upper() for k in args.only.split(",") if k.strip()}
        invariants = [inv for inv in invariants if inv.key in keys]
    try:
        snapshot = Snapshot(args.db)
    except (Refused, FileNotFoundError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    started = time.perf_counter()
    results: list[tuple] = []
    crashes: dict[str, str] = {}
    with snapshot:
        corpus = Corpus(sample=args.sample, seed=args.seed)
        load_s = time.perf_counter() - started
        for inv in invariants:
            t0 = time.perf_counter()
            try:
                result = inv.fn(corpus)
            except Exception as exc:  # noqa: BLE001 - one broken invariant must not hide the others
                # Only the exception type is printed: its message can hold a FEN or an id. The message goes to
                # --private-out.
                result = Result(details={"crashed": type(exc).__name__})
                crashes[inv.key] = f"{type(exc).__name__}: {exc}"
            results.append((inv, result, time.perf_counter() - t0))
        rows = sum(len(group) for g in corpus.games for group in g.groups.values())
        summary = {"games": len(corpus.games), "rows": rows, "skipped_games": corpus.broken,
                   "sheet_sample": args.sample}
    total_s = time.perf_counter() - started
    if summary["games"] == 0:
        print("warning: no analysed games in this DB (no judgement rows) — nothing game-level was checked.",
              file=sys.stderr)

    print(f"corpus: {summary['games']} analysed games, {summary['rows']} judgement rows"
          f"{'' if args.sample is None else f', fact sheets for a sample of {args.sample} plies'}", file=out)
    print(f"{'key':4} {'invariant':32} {'block':5} {'checked':>8} {'viol.':>6} {'skipped':>8} {'sec':>6}", file=out)
    failed_blocking = False
    for inv, result, seconds in results:
        crashed = result.details.get("crashed")
        nviol = len(result.violations)
        if inv.blocking and (nviol or crashed):
            failed_blocking = True
        print(f"{inv.key:4} {inv.name:32} {'yes' if inv.blocking else '':5} {result.checked:8d} "
              f"{('ERR' if crashed else nviol):>6} {result.skipped:8d} {seconds:6.1f}", file=out)
    print(f"load {load_s:.1f}s, total {total_s:.1f}s", file=out)
    for inv, result, _seconds in results:
        if not result.violations and "crashed" not in result.details:
            continue
        print(f"\n{inv.key} {inv.name}: {len(result.violations)} violation(s)", file=out)
        if "crashed" in result.details:
            print(f"  crashed: {result.details['crashed']} (message in --private-out)", file=out)
        for v in result.violations[:MAX_EXAMPLES]:
            fields = ", ".join(f"{k}={val}" for k, val in v.public.items())
            print(f"  - {fields}{f' [{v.note}]' if v.note else ''}", file=out)

    if args.json is not None:
        report = {"summary": {**summary, "seconds": round(total_s, 1)}, "invariants": [
            {"key": inv.key, "name": inv.name, "group": inv.group, "blocking": inv.blocking,
             "rationale": inv.rationale, "checked": r.checked, "violations": len(r.violations), "skipped": r.skipped,
             "seconds": round(s, 2), "details": r.details,
             "examples": [{**v.public, "note": v.note} for v in r.violations[:20]]}
            for inv, r, s in results]}
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if args.private_out is not None:
        private = [{"key": inv.key, "game_id": v.game_id, **v.public, "note": v.note}
                   for inv, r, _s in results for v in r.violations]
        private += [{"key": key, "crashed": message} for key, message in crashes.items()]
        args.private_out.parent.mkdir(parents=True, exist_ok=True)
        args.private_out.write_text(json.dumps(private, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 1 if failed_blocking else 0


def main(argv: list[str] | None = None) -> int:
    return run(_parse(argv))


if __name__ == "__main__":
    sys.exit(main())

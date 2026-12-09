"""Rebuild `shared/openings/book_index.tsv`. No network.

After editing the TSVs (`a.tsv`–`e.tsv`) or switching to a new commit of lichess `chess-openings`, run this once and
commit the index along with them. If the index does not match the TSVs, the app parses the TSVs directly (about 0.7 s,
warning log) — never wrong, only slower.

    python scripts/openings/build_book_index.py           # rebuild
    python scripts/openings/build_book_index.py --check   # only check whether the current index matches the TSVs (0 if so)
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))
from chess_tutor.analysis import book  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Rebuild shared/openings/book_index.tsv from the TSV files.")
    parser.add_argument("--check", action="store_true", help="only check that the index matches the TSV files")
    args = parser.parse_args()

    directory = REPO / "shared" / "openings"
    digest = book.source_digest(directory)
    if digest is None:
        print(f"no TSV files in {directory}", file=sys.stderr)
        return 1
    rows = book.read_rows(directory)
    started = time.perf_counter()
    positions, max_ply = book.build_book(rows)
    built_ms = (time.perf_counter() - started) * 1000
    index_path = directory / book.INDEX_FILE
    if args.check:
        ok = book.read_index(index_path, digest) == (positions, max_ply)
        print("index matches the TSV files" if ok else "index is stale: run without --check")
        return 0 if ok else 1
    book.write_index(index_path, positions, max_ply, digest)
    print(f"{index_path.relative_to(REPO)}: {len(rows)} lines, {len(positions)} positions, "
          f"max {max_ply} plies (parsing the TSV took {built_ms:.0f} ms)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Fails when a build folder holds anything personal, before it is zipped for a release.

    python packaging/leak_check.py dist/chess-tutor

What the app writes (`data/`, the DB, `app_settings.json`, `secrets.json`, the window's `webview/` storage), the
`private/` folder, a `.env` with more than the locale line `build_exe.py` writes, and PGN files other than the samples
in `docs/samples/` must never ship. Exit status 1 lists every finding.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "docs" / "samples"

ENV_LINE = re.compile(r"CHESS_TUTOR_LOCALE=[A-Za-z-]+")
"""The only line the root `.env` may have (`build_exe.write_locale_env`)."""
FORBIDDEN_DIRS = {"data", "private"}
FORBIDDEN_ROOT_DIRS = {"webview"}
"""`webview/` is the window's storage when the data root is the exe folder; `_internal/webview/` is pywebview itself."""
FORBIDDEN_FILES = {"secrets.json", "app_settings.json"}
DB_SUFFIXES = (".db", ".db-wal", ".db-shm", ".db-journal", ".sqlite", ".sqlite3")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sample_digests(samples: Path = SAMPLES) -> set[str]:
    return {_digest(p) for p in samples.glob("*.pgn")} if samples.is_dir() else set()


def _env_ok(path: Path) -> bool:
    lines = [line.strip() for line in path.read_text(encoding="utf-8", errors="replace").splitlines()]
    return all(ENV_LINE.fullmatch(line) for line in lines if line)


def findings(dist: Path, samples: Path = SAMPLES) -> list[str]:
    """Every leak in `dist`, as paths relative to it with the reason."""
    allowed_pgn = sample_digests(samples)
    out: list[str] = []
    for path in sorted(dist.rglob("*")):
        rel = path.relative_to(dist)
        name = path.name.lower()
        if path.is_dir():
            if name in FORBIDDEN_DIRS or (len(rel.parts) == 1 and name in FORBIDDEN_ROOT_DIRS):
                out.append(f"{rel.as_posix()}/: app data or private folder")
            continue
        if name == ".env" or name.startswith(".env."):
            if rel != Path(".env"):
                out.append(f"{rel.as_posix()}: env file outside the root")
            elif not _env_ok(path):
                out.append(f"{rel.as_posix()}: holds more than the CHESS_TUTOR_LOCALE line")
        elif name in FORBIDDEN_FILES:
            out.append(f"{rel.as_posix()}: settings or secrets file")
        elif name.endswith(DB_SUFFIXES):
            out.append(f"{rel.as_posix()}: database file")
        elif name.endswith(".pgn") and _digest(path) not in allowed_pgn:
            out.append(f"{rel.as_posix()}: PGN that is not a shipped sample")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dist", type=Path, help="the build folder, e.g. dist/chess-tutor")
    args = ap.parse_args(argv)
    if not args.dist.is_dir():
        print(f"{args.dist} is not a folder.", file=sys.stderr)
        return 1
    found = findings(args.dist)
    for line in found:
        print(f"leak: {line}", file=sys.stderr)
    if found:
        return 1
    print(f"No personal files in {args.dist}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

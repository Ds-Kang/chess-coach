"""Downloads the Stockfish build pinned in `packaging/stockfish.json` into `tools/stockfish/` and checks its SHA-256.

    python packaging/fetch_stockfish.py                     # the Windows binary, with its src/ and Copying.txt
    python packaging/fetch_stockfish.py --source-dir out    # also the source tarball of the same tag, into out/
    python packaging/fetch_stockfish.py --replace           # replace an existing tools/stockfish/

The official zip unpacks to `stockfish/` (the binary, `Copying.txt` and the full `src/` of the tag), so the binary
lands at `tools/stockfish/stockfish/stockfish-windows-x86-64-universal.exe`, the path the app looks for first.
A file whose hash differs from the lock stops the script before anything is unpacked.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LOCK = REPO / "packaging" / "stockfish.json"
TARGET = REPO / "tools" / "stockfish"
EXPECTED = ("stockfish/stockfish-windows-x86-64-universal.exe", "stockfish/Copying.txt", "stockfish/src/Makefile")
"""Paths under the target the unpacked zip must have: the binary the app looks for, its licence and its source."""


def load_lock(path: Path = LOCK) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(path: Path, expected: str) -> None:
    actual = sha256(path)
    if actual != expected.lower():
        sys.exit(f"{path.name}: SHA-256 {actual} does not match the lock ({expected}).")


def download(url: str, dest: Path) -> None:
    print(f"  {url}", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "chess-coach-build"})
    with urllib.request.urlopen(request, timeout=120) as response, dest.open("wb") as out:
        shutil.copyfileobj(response, out)


def unpack(archive: Path, target: Path) -> None:
    """Unpacks the zip into `target`, refusing members that would land outside it."""
    root = target.resolve()
    with zipfile.ZipFile(archive) as zf:
        for name in zf.namelist():
            dest = (root / name).resolve()
            if dest != root and root not in dest.parents:
                sys.exit(f"{archive.name}: member {name!r} points outside {target}.")
        zf.extractall(root)
    missing = [p for p in EXPECTED if not (root / p).is_file()]
    if missing:
        sys.exit(f"{archive.name} does not contain {', '.join(missing)}.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source-dir", type=Path, help="also download the source tarball of the tag into this folder")
    ap.add_argument("--replace", action="store_true", help="replace an existing tools/stockfish/")
    args = ap.parse_args(argv)

    lock = load_lock()
    print(f"Stockfish {lock['version']} ({lock['tag']})")
    if TARGET.exists() and any(TARGET.iterdir()):
        if not args.replace:
            sys.exit(f"{TARGET.relative_to(REPO)} is not empty. Pass --replace to replace it.")
        shutil.rmtree(TARGET)

    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / Path(lock["binary"]["url"]).name
        download(lock["binary"]["url"], archive)
        verify(archive, lock["binary"]["sha256"])
        TARGET.mkdir(parents=True, exist_ok=True)
        unpack(archive, TARGET)
    print(f"  -> {(TARGET / EXPECTED[0]).relative_to(REPO)}")

    if args.source_dir:
        args.source_dir.mkdir(parents=True, exist_ok=True)
        dest = args.source_dir / lock["source"]["file"]
        download(lock["source"]["url"], dest)
        verify(dest, lock["source"]["sha256"])
        print(f"  -> {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

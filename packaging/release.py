"""Release steps that `.github/workflows/release.yml` runs; see CONTRIBUTING.md, "Releasing".

    python packaging/release.py version [--tag v0.1.0]   # print the app version; with --tag, fail unless they match
    python packaging/release.py notes --out notes.md      # release notes: the CHANGELOG section + release_notes.md
    python packaging/release.py zip --out assets          # zip dist/chess-tutor/ and write SHA256SUMS.txt

The version comes from `backend/chess_tutor/__init__.py` (`__version__`), read as text so nothing of the app is imported.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VERSION_FILE = REPO / "backend" / "chess_tutor" / "__init__.py"
CHANGELOG = REPO / "CHANGELOG.md"
NOTES_TEMPLATE = REPO / "packaging" / "release_notes.md"
STOCKFISH_LOCK = REPO / "packaging" / "stockfish.json"
DIST = REPO / "dist" / "chess-tutor"
SUMS = "SHA256SUMS.txt"

VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
_ASSIGN = re.compile(r'^__version__ = "([^"]*)"$', re.MULTILINE)


def read_version(path: Path = VERSION_FILE) -> str:
    match = _ASSIGN.search(path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"{path} has no `__version__ = \"X.Y.Z\"` line")
    version = match.group(1)
    if not VERSION.fullmatch(version):
        raise ValueError(f"version {version!r} is not X.Y.Z")
    return version


def check_tag(tag: str, version: str) -> None:
    """A release tag is `v` + the app version, so the exe never reports another version than its release."""
    if tag != f"v{version}":
        raise ValueError(f"tag {tag!r} does not match the app version {version!r} (expected 'v{version}')")


def artifact_name(version: str) -> str:
    return f"chess-tutor-{version}-windows-x64"


def changelog_section(text: str, version: str) -> str:
    """The body under `## <version>` up to the next `## ` heading."""
    match = re.search(rf"^## {re.escape(version)}[ \t]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    body = match.group(1).strip() if match else ""
    if not body:
        raise ValueError(f"CHANGELOG.md has no `## {version}` section")
    return body


def release_notes(version: str, changelog: str, template: str, stockfish: dict) -> str:
    return template.format(
        version=version,
        changes=changelog_section(changelog, version),
        zip=f"{artifact_name(version)}.zip",
        sums=SUMS,
        stockfish_version=stockfish["version"],
        stockfish_tag=stockfish["tag"],
        stockfish_source=stockfish["source"]["file"],
        stockfish_source_url=stockfish["source"]["url"],
    ).strip() + "\n"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_zip(dist: Path, out_dir: Path, version: str) -> Path:
    """Zips `dist` under one top folder `chess-tutor-<version>/`, so unpacking never scatters files."""
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{artifact_name(version)}.zip"
    top = f"chess-tutor-{version}"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(dist.rglob("*")):
            if path.is_file():
                zf.write(path, f"{top}/{path.relative_to(dist).as_posix()}")
    return target


def write_sums(out_dir: Path) -> Path:
    """`sha256sum -c` format, for every other file in `out_dir`."""
    files = sorted(p for p in out_dir.iterdir() if p.is_file() and p.name != SUMS)
    sums = out_dir / SUMS
    sums.write_text("".join(f"{sha256(p)}  {p.name}\n" for p in files), encoding="utf-8", newline="\n")
    return sums


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("version")
    v.add_argument("--tag", default="", help="the pushed tag; empty for a dry run")
    n = sub.add_parser("notes")
    n.add_argument("--out", type=Path, required=True)
    z = sub.add_parser("zip")
    z.add_argument("--dist", type=Path, default=DIST)
    z.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    try:
        version = read_version()
        if args.cmd == "version":
            if args.tag:
                check_tag(args.tag, version)
            print(version)
        elif args.cmd == "notes":
            notes = release_notes(version, CHANGELOG.read_text(encoding="utf-8"),
                                  NOTES_TEMPLATE.read_text(encoding="utf-8"),
                                  json.loads(STOCKFISH_LOCK.read_text(encoding="utf-8")))
            args.out.write_text(notes, encoding="utf-8", newline="\n")
            print(f"{args.out}")
        else:
            if not (args.dist / "chess-tutor.exe").is_file():
                raise ValueError(f"{args.dist} has no chess-tutor.exe; build it first")
            target = make_zip(args.dist, args.out, version)
            sums = write_sums(args.out)
            print(f"{target.name}: {target.stat().st_size / 1e6:.1f} MB")
            print(sums.read_text(encoding="utf-8"), end="")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

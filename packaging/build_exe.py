"""Builds the exe: runs PyInstaller + places the assets next to the exe.

    python packaging/build_exe.py                    # use the frontend as is if already built
    python packaging/build_exe.py --npm              # start with npm run build
    python packaging/build_exe.py --clean            # start by deleting build/ and dist/
    python packaging/build_exe.py --npm --locale ko  # a Korean exe (default: en)

Result: dist/chess-tutor/chess-tutor.exe

Placement rule: when frozen, `config._repo_root()` treats the exe folder as the root. So the assets go in **the same
relative paths** as in the repo — then settings.py and engine_loop.py need no changes.

    dist/chess-tutor/
      chess-tutor.exe
      LICENSE, THIRD_PARTY_NOTICES.txt
      _internal/                (the Python runtime PyInstaller adds)
      frontend/dist/             (SPA)
      tools/stockfish/           (engine binary)
      shared/openings/           (opening theory data, CC0 — analysis/book.py)
      .env                       (CHESS_TUTOR_LOCALE, the same language as the UI)
      data/                      (created at runtime)

Language: `--locale` picks both halves. The UI's language is fixed when the frontend is built (`VITE_LOCALE`), so
`--npm` builds it with that pack and a dist built for another language stops the build; the server text follows the
`.env` written next to the exe (`config.load_env` reads it; a real environment variable still wins).
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SPEC = REPO / "packaging" / "chess-tutor.spec"
OUT = REPO / "dist" / "chess-tutor"
LOCALES = ("en", "ko")
"""The packs that exist on both sides (`frontend/src/i18n/<tag>/`, `backend/chess_tutor/locales/<tag>/`); the first is
the default."""


def run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> None:
    print(f"$ {' '.join(cmd)}  (cwd={cwd})", flush=True)
    r = subprocess.run(cmd, cwd=str(cwd), env=env)
    if r.returncode != 0:
        sys.exit(f"failed: {' '.join(cmd)} (exit {r.returncode})")


def find_engine_dir() -> Path:
    # rglob order is up to the file system. Sort so the same engine is picked every time.
    exe = next((p for p in sorted((REPO / "tools").rglob("stockfish*.exe")) if p.is_file()), None)
    if exe is None:
        sys.exit("No stockfish*.exe found under tools/. Put the engine there first.")
    return exe.parent


def newest_frontend_source() -> tuple[float, Path]:
    """The most recently changed input of dist. A dist older than this is a stale UI."""
    fe = REPO / "frontend"
    inputs = [*(fe / "src").rglob("*"), *(REPO / "shared").rglob("*"),
              fe / "index.html", fe / "package.json", fe / "vite.config.ts"]
    files = [p for p in inputs if p.is_file()]
    newest = max(files, key=lambda p: p.stat().st_mtime)
    return newest.stat().st_mtime, newest


def built_locale(index_html: Path) -> str | None:
    """The language a frontend build carries: `localePack()` writes the pack's tag into `<html lang>`."""
    match = re.search(r'<html lang="([^"]*)"', index_html.read_text(encoding="utf-8"))
    return match.group(1) if match else None


def write_locale_env(out: Path, locale: str) -> None:
    (out / ".env").write_text(f"CHESS_TUTOR_LOCALE={locale}\n", encoding="utf-8")
    print(f"  .env: CHESS_TUTOR_LOCALE={locale}")


def copy_tree(src: Path, dst: Path, label: str) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst)
    n = sum(1 for _ in dst.rglob("*") if _.is_file())
    mb = sum(f.stat().st_size for f in dst.rglob("*") if f.is_file()) / 1e6
    print(f"  {label}: {n} files, {mb:.1f}MB -> {dst.relative_to(REPO)}")


def notice_files(repo: Path) -> list[Path]:
    """The licence and the third-party notices; a GPL binary must carry the licence text, so a missing one stops."""
    files = [repo / "LICENSE", repo / "packaging" / "THIRD_PARTY_NOTICES.txt"]
    for f in files:
        if not f.is_file():
            sys.exit(f"{f.relative_to(repo)} is missing. The exe must ship with it.")
    return files


def place_notices(repo: Path, out: Path) -> None:
    for src in notice_files(repo):
        shutil.copy2(src, out / src.name)
        print(f"  {src.name} -> {(out / src.name).relative_to(repo)}")
    engine = out / "tools" / "stockfish"
    if not any(engine.glob("Copying*")) and not any(engine.glob("LICENSE*")):
        print(f"  warning: no licence file in {engine.relative_to(repo)}; Stockfish is GPL-3.0, ship its Copying.txt")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--npm", action="store_true", help="start with npm run build")
    ap.add_argument("--clean", action="store_true", help="start by deleting build/ and dist/")
    ap.add_argument("--locale", choices=LOCALES, default=LOCALES[0], help="language of the UI and the server text")
    args = ap.parse_args()

    if args.clean:
        for d in (REPO / "build", REPO / "dist"):
            if d.exists():
                print(f"deleted: {d.relative_to(REPO)}")
                shutil.rmtree(d)

    if args.npm:
        npm = shutil.which("npm") or shutil.which("npm.cmd")
        if not npm:
            sys.exit("npm not found.")
        run([npm, "run", "build"], cwd=REPO / "frontend", env={**os.environ, "VITE_LOCALE": args.locale})

    fe = REPO / "frontend" / "dist"
    if not (fe / "index.html").is_file():
        sys.exit("frontend/dist/index.html is missing. Pass --npm or build first.")
    # Checking only that dist exists can ship a stale UI in the exe, so stop if dist is older than the sources.
    src_mtime, src_newest = newest_frontend_source()
    if (fe / "index.html").stat().st_mtime < src_mtime:
        sys.exit(f"frontend/dist is older than the sources ({src_newest.relative_to(REPO)} is newer). "
                 "Pass --npm or build first.")
    built = built_locale(fe / "index.html")
    if built != args.locale:
        sys.exit(f"frontend/dist is a {built!r} build, not {args.locale!r}. Pass --npm (it builds with --locale).")

    notice_files(REPO)

    print("\n== PyInstaller ==", flush=True)
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", str(REPO / "dist"),
         "--workpath", str(REPO / "build"), str(SPEC)], cwd=REPO)

    if not (OUT / "chess-tutor.exe").is_file():
        sys.exit(f"The exe was not built: {OUT}")

    print("\n== Placing assets ==", flush=True)
    copy_tree(fe, OUT / "frontend" / "dist", "frontend")
    copy_tree(find_engine_dir(), OUT / "tools" / "stockfish", "stockfish")
    copy_tree(REPO / "shared" / "openings", OUT / "shared" / "openings", "openings")
    write_locale_env(OUT, args.locale)
    place_notices(REPO, OUT)

    total = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) / 1e6
    print(f"\nDone: {(OUT / 'chess-tutor.exe').relative_to(REPO)}  (whole folder {total:.0f}MB)")
    print("Run: dist\\chess-tutor\\chess-tutor.exe")
    return 0


if __name__ == "__main__":
    sys.exit(main())

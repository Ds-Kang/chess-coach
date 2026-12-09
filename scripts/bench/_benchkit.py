"""Setup shared by the scripts/bench scripts; not runnable (absent from `BENCH_SPECS`, hence the leading `_`).

Importing changes nothing: scripts call `utf8_stdout()`, `backend_on_path()`, `first_stockfish()` or `simple_engine()`.
Cached positions make "cold" runs cache hits; isolating with `ucinewgame` + `Clear Hash` adds about 20 ms per search.
"""
from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    import chess.engine

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"


def utf8_stdout() -> None:
    """stdout as UTF-8 so Korean survives the Windows console's cp949."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def backend_on_path() -> None:
    """Puts `<repo>/backend` first on `sys.path`."""
    sys.path.insert(0, str(BACKEND))


def first_stockfish(missing_msg: str) -> Path:
    """The first stockfish*.exe under tools/ in rglob order (unsorted, so it may differ from `find_engine()`); else exits with `missing_msg`."""
    for p in (REPO / "tools").rglob("stockfish*.exe"):
        return p
    sys.exit(missing_msg)


@contextmanager
def simple_engine(exe: Path | str, *, threads: int, hash_mb: int) -> Iterator[chess.engine.SimpleEngine]:
    """Yields one configured SimpleEngine and quits it on exit; configure is inside the try, so no process is left behind."""
    import chess.engine  # local, so scripts without an engine do not import python-chess

    engine = chess.engine.SimpleEngine.popen_uci(str(exe))
    try:
        engine.configure({"Threads": threads, "Hash": hash_mb})
        yield engine
    finally:
        engine.quit()


__all__ = ["utf8_stdout", "backend_on_path", "first_stockfish", "simple_engine"]

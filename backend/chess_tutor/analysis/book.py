"""Opening (book) lookup from lichess `chess-openings` TSVs (CC0, `shared/openings`) plus a pre-parsed index.
Position key = first 4 FEN fields, so transpositions share a key. A move is a book move when the game started from
the standard position, both boards are in the book and the board after is within `max_ply`; empty without data."""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from pathlib import Path
from typing import Sequence

import chess

from .. import config

log = logging.getLogger(__name__)

DATA_FILES = ("a.tsv", "b.tsv", "c.tsv", "d.tsv", "e.tsv")

INDEX_FILE = "book_index.tsv"

INDEX_VERSION = "1"

Named = tuple[str, str]


def data_dir() -> Path:
    """`<repo root>/shared/openings`; the exe build copies it under the exe folder."""
    return config.REPO_ROOT / "shared" / "openings"


def book_key(board: chess.Board) -> str:
    return " ".join(board.fen().split(" ")[:4])


STANDARD_START_KEY = book_key(chess.Board())


class Book:
    """`positions` maps position key → `(eco, name)` (None only for the start position).

    `digest` versions the book (index sha256, `"tsv:" + TSV sha256`, or `""`); `rejudge_book` marks rows with it.
    """

    def __init__(self, positions: dict[str, Named | None], max_ply: int, *,
                 lines: int = 0, load_ms: float = 0.0, source: str = "", digest: str = "") -> None:
        self.positions = positions
        self.max_ply = max_ply
        self.lines = lines
        self.load_ms = load_ms
        self.source = source
        self.digest = digest
        self._eco_families: dict[str, str] | None = None

    def eco_family(self, eco: str | None) -> str:
        """The family all named positions of ECO code `eco` share; "" when they differ or none has the code."""
        if self._eco_families is None:
            families: dict[str, str] = {}
            for named in self.positions.values():
                if named is not None and named[0]:
                    family = family_of(named[1])
                    families[named[0]] = family if families.get(named[0], family) == family else ""
            self._eco_families = families
        return self._eco_families.get((eco or "").strip().upper(), "")

    def __contains__(self, board: chess.Board) -> bool:
        return book_key(board) in self.positions

    def info(self, board: chess.Board) -> dict | None:
        """`{eco, name}`, or None when the position is not in the book or unnamed (the start position)."""
        named = self.positions.get(book_key(board))
        if named is None:
            return None
        return {"eco": named[0], "name": named[1]}


# TSV parsing

def _san_tokens(pgn: str) -> list[str]:
    return [tok for tok in pgn.split() if not tok.endswith(".")]


def read_rows(directory: Path) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for name in DATA_FILES:
        path = directory / name
        if not path.is_file():
            continue
        with path.open(encoding="utf-8") as handle:
            for number, raw in enumerate(handle):
                if number == 0 or not raw.strip():
                    continue
                parts = raw.rstrip("\r\n").split("\t")
                if len(parts) != 3:
                    continue
                rows.append((parts[0].strip(), parts[1].strip(), parts[2].strip()))
    return rows


def source_digest(directory: Path) -> str | None:
    """sha256 of the TSVs with LF-normalised line endings (git `core.autocrlf` must not invalidate the index)."""
    digest = hashlib.sha256()
    found = False
    for name in DATA_FILES:
        path = directory / name
        if not path.is_file():
            continue
        found = True
        digest.update(name.encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest() if found else None


def build_book(rows: Sequence[tuple[str, str, str]]) -> tuple[dict[str, int | None], int]:
    """Rows → (position key → row index giving its name, plies of the longest line); a bad move ends that line."""
    exact: dict[str, int] = {}       # key → line ending there; longer name wins, then the earlier row
    paths: list[list[str]] = []
    prefix: dict[tuple[str, ...], tuple[str, chess.Board]] = {(): (STANDARD_START_KEY, chess.Board())}
    max_ply = 0
    for order, (eco, name, pgn) in enumerate(rows):
        tokens = _san_tokens(pgn)
        keys: list[str] = []
        board: chess.Board | None = None
        for i in range(1, len(tokens) + 1):
            head = tuple(tokens[:i])
            hit = prefix.get(head)
            if hit is None:
                if board is None:
                    board = prefix[head[:-1]][1].copy(stack=False)
                try:
                    board.push_san(tokens[i - 1])
                except ValueError:
                    log.warning("Could not read a move in the opening data: %s %s (%s)", eco, name, tokens[i - 1])
                    break
                hit = (book_key(board), board.copy(stack=False))
                prefix[head] = hit
            else:
                board = None
            keys.append(hit[0])
        if not keys:
            continue
        paths.append(keys)
        max_ply = max(max_ply, len(keys))
        if len(keys) == len(tokens):
            current = exact.get(keys[-1])
            if current is None or len(name) > len(rows[current][1]):
                exact[keys[-1]] = order

    # An intermediate position takes the name of the deepest named ancestor among the lines through it.
    positions: dict[str, int | None] = {STANDARD_START_KEY: None}
    inherited: dict[str, tuple[int, int]] = {}
    for keys in paths:
        ancestor: tuple[int, int] | None = None
        for depth, key in enumerate(keys, start=1):
            if key in exact:
                ancestor = (depth, exact[key])
                positions[key] = exact[key]
                continue
            positions.setdefault(key, None)
            if ancestor is not None:
                current = inherited.get(key)
                if current is None or ancestor[0] > current[0]:
                    inherited[key] = ancestor
    for key, (_, order) in inherited.items():
        if positions.get(key) is None:
            positions[key] = order
    return positions, max_ply


# Index

def write_index(path: Path, positions: dict[str, int | None], max_ply: int, digest: str) -> None:
    """UTF-8, LF: a header line, `@source_sha256`, `@max_ply`, then `key<tab>row-or-"-"` sorted by key."""
    out = [f"# book_index {INDEX_VERSION}: generated by scripts/openings/build_book_index.py from "
           f"{', '.join(DATA_FILES)}. Do not edit by hand.",
           f"@source_sha256\t{digest}", f"@max_ply\t{max_ply}"]
    for key in sorted(positions):
        order = positions[key]
        out.append(f"{key}\t{'-' if order is None else order}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")


def read_index(path: Path, digest: str | None) -> tuple[dict[str, int | None], int] | None:
    """None when the index is missing, another version, built from other TSVs (`digest`), or broken."""
    if digest is None or not path.is_file():
        return None
    meta: dict[str, str] = {}
    positions: dict[str, int | None] = {}
    try:
        with path.open(encoding="utf-8") as handle:
            if not handle.readline().startswith(f"# book_index {INDEX_VERSION}:"):
                return None
            for raw in handle:
                key, _, value = raw.rstrip("\r\n").partition("\t")
                if key.startswith("@"):
                    meta[key[1:]] = value
                elif key:
                    positions[key] = None if value == "-" else int(value)
        if meta.get("source_sha256") != digest:
            return None
        return positions, int(meta["max_ply"])
    except (OSError, ValueError, KeyError):
        log.warning("The opening index is broken: %s", path, exc_info=True)
        return None


def load_book(directory: Path) -> Book:
    started = time.perf_counter()
    rows = read_rows(directory)
    digest = source_digest(directory)
    loaded = read_index(directory / INDEX_FILE, digest)
    source = "index"
    version = ""
    if loaded is not None:
        version = hashlib.sha256((directory / INDEX_FILE).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    if loaded is None:
        source = "tsv"
        if rows:
            log.warning("The opening index (%s) is missing or does not match the TSVs. Parsing the TSVs directly (slow). "
                        "Rebuild it with scripts/openings/build_book_index.py.", directory / INDEX_FILE)
        loaded = build_book(rows)
        version = f"tsv:{digest}" if digest else ""
    orders, max_ply = loaded
    names: dict[int, Named] = {}
    positions: dict[str, Named | None] = {}
    for key, order in orders.items():
        if order is None or not 0 <= order < len(rows):
            positions[key] = None
            continue
        if order not in names:
            names[order] = (rows[order][0], rows[order][1])
        positions[key] = names[order]
    load_ms = (time.perf_counter() - started) * 1000
    if not rows:
        log.warning("No opening data (%s). Judging without theory marks.", directory)
    else:
        log.info("Read %d lines of opening data, %d positions in %.0f ms (%s).", len(rows), len(positions), load_ms, source)
    return Book(positions, max_ply, lines=len(rows), load_ms=load_ms, source=source, digest=version)


# Lookup

_lock = threading.Lock()
_book: Book | None = None


def get_book() -> Book:
    """The one book, loaded once per process even under concurrent callers."""
    global _book
    if _book is not None:
        return _book
    with _lock:
        if _book is None:
            try:
                _book = load_book(data_dir())
            except Exception:  # noqa: BLE001 - judging must work without a book
                log.exception("Could not read the opening data: %s", data_dir())
                _book = Book({STANDARD_START_KEY: None}, 0)
    return _book


def set_book_for_tests(book: Book | None) -> None:
    global _book
    with _lock:
        _book = book


def is_standard_board(board: chess.Board) -> bool:
    return book_key(board) == STANDARD_START_KEY and board.fullmove_number == 1


def starts_standard(board: chess.Board) -> bool:
    """Looks at the stack root; a board without a stack is its own root."""
    return is_standard_board(board.root())


def book_move(board_before: chess.Board, board_after: chess.Board, *, standard_start: bool) -> dict | None:
    """`{eco, name}` when the move is a book move, else None.

    `standard_start`: `is_standard_board` of the start board (stackless boards), else `starts_standard`.
    """
    if not standard_start:
        return None
    book = get_book()
    if board_after.ply() > book.max_ply:
        return None
    if board_before not in book or board_after not in book:
        return None
    return book.info(board_after) or {"eco": None, "name": None}


def game_book(boards: Sequence[chess.Board], *, standard_start: bool) -> list[dict | None]:
    """Book info per move (index = ply − 1) from n+1 replayed boards."""
    return [book_move(before, after, standard_start=standard_start)
            for before, after in zip(boards, boards[1:])]


def book_run(books: Sequence[dict | None]) -> list[dict | None]:
    """`game_book` up to the first move that is not a book move; every move after it is None, also where the game
    reaches a book position again by another move order."""
    out = list(books)
    for index, info in enumerate(out):
        if info is None:
            return out[:index] + [None] * (len(out) - index)
    return out


def family_of(name: str | None) -> str:
    """The family of a lichess opening name, the part before the first colon: `Sicilian Defense: Najdorf Variation`
    gives `Sicilian Defense`."""
    return (name or "").split(":", 1)[0].strip()


def game_family(boards: Sequence[chess.Board], *, standard_start: bool) -> str:
    """The family of the deepest named book position the game reaches (`game_book`, so another move order counts);
    "" when it reaches none."""
    for info in reversed(game_book(boards[:get_book().max_ply + 1], standard_start=standard_start)):
        if info is not None and info.get("name"):
            return family_of(info["name"])
    return ""


__all__ = [
    "Book", "DATA_FILES", "INDEX_FILE", "STANDARD_START_KEY", "book_key", "book_move", "book_run",
    "build_book", "data_dir", "family_of", "game_book", "game_family", "get_book", "is_standard_board", "load_book",
    "read_index", "read_rows", "set_book_for_tests", "source_digest", "starts_standard", "write_index",
]

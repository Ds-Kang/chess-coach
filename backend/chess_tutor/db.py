"""One SQLite file (`data/tutor.db`) on stdlib `sqlite3` with hand-written queries; sync API, thread-local connections.
WAL; writes use `BEGIN IMMEDIATE` so `busy_timeout` (5 s) applies instead of `SQLITE_BUSY` on a late lock upgrade;
`synchronous=NORMAL` because imports commit per game and FULL would mean thousands of fsyncs.
"""
from __future__ import annotations

import sqlite3
import threading
import weakref
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

from .settings import get_settings

DDL = """
CREATE TABLE IF NOT EXISTS games (
  id TEXT PRIMARY KEY, source TEXT NOT NULL, source_id TEXT NOT NULL, url TEXT,
  end_time INTEGER, time_class TEXT, time_control TEXT, rated INTEGER,
  white_name TEXT, white_rating INTEGER, black_name TEXT, black_rating INTEGER,
  my_color TEXT, result TEXT, termination TEXT,
  eco TEXT, opening_family TEXT, opening_name TEXT,
  plies INTEGER, pgn TEXT, analyzable INTEGER DEFAULT 1,
  UNIQUE(source, source_id));
CREATE INDEX IF NOT EXISTS games_end_time ON games(end_time DESC);
CREATE INDEX IF NOT EXISTS games_filter ON games(time_class, opening_family, my_color);

CREATE TABLE IF NOT EXISTS evals (
  pos_key TEXT NOT NULL, engine_id TEXT NOT NULL, budget_key TEXT NOT NULL,
  root_moves_key TEXT NOT NULL DEFAULT '',
  depth INTEGER, seldepth INTEGER, nodes INTEGER, time_ms INTEGER,
  exact INTEGER NOT NULL DEFAULT 1,
  multipv_json TEXT NOT NULL, created_at INTEGER NOT NULL,
  PRIMARY KEY (pos_key, engine_id, budget_key, root_moves_key));

CREATE TABLE IF NOT EXISTS judgements (
  game_id TEXT NOT NULL, ply INTEGER NOT NULL, engine_id TEXT NOT NULL, budget_key TEXT NOT NULL,
  -- `drop` is an SQLite reserved word: always double-quote it, also when reading (SELECT "drop" FROM judgements).
  -- Scores are in pawns, from the mover's view. wc_before/wc_after hold win chances in rows from older DBs
  -- (NULL in new rows).
  -- Older DBs lack score_*/mate_*; `_migrate` (ADDED_COLUMNS) adds them.
  wc_before REAL, wc_after REAL, "drop" REAL, label TEXT,
  near_threshold INTEGER, best_san TEXT, played_san TEXT, played_rank INTEGER,
  ok_moves_json TEXT,
  score_before REAL, score_after REAL, mate_before INTEGER, mate_after INTEGER,
  PRIMARY KEY (game_id, ply, engine_id, budget_key));

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, target TEXT, params_json TEXT,
  state TEXT NOT NULL, done INTEGER DEFAULT 0, total INTEGER DEFAULT 0,
  created_at INTEGER, started_at INTEGER, finished_at INTEGER, error TEXT);

CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, game_id TEXT, ply INTEGER, line_json TEXT, created_at INTEGER);

CREATE TABLE IF NOT EXISTS messages (
  id TEXT PRIMARY KEY, session_id TEXT NOT NULL, role TEXT NOT NULL,
  content TEXT, template TEXT, verification_json TEXT,
  provider TEXT, model TEXT, ttft_ms INTEGER, total_ms INTEGER, chunks INTEGER,
  created_at INTEGER);
CREATE INDEX IF NOT EXISTS messages_session ON messages(session_id, created_at);

-- Accounts imported by username (importers/accounts.py). fetched_from/fetched_until: the fetched period (UTC epoch
-- seconds); `_migrate` adds them to older DBs.
CREATE TABLE IF NOT EXISTS accounts (
  platform TEXT NOT NULL, username TEXT NOT NULL, username_lc TEXT NOT NULL,
  added_at INTEGER, last_import_at INTEGER, cursor_json TEXT,
  fetched_from INTEGER, fetched_until INTEGER,
  PRIMARY KEY (platform, username_lc));

-- The UCI `id name` each engine id ran with (written at startup), so the engine of older judgements can be named.
CREATE TABLE IF NOT EXISTS engine_names (engine_id TEXT PRIMARY KEY, name TEXT, seen_at INTEGER);

-- Games whose judgements by other engines the user chose to keep while `engine_id` runs: no re-judge offer for them.
CREATE TABLE IF NOT EXISTS rejudge_declined (
  game_id TEXT NOT NULL, engine_id TEXT NOT NULL, declined_at INTEGER,
  PRIMARY KEY (game_id, engine_id));

-- Markers of one-time startup work (key → value), e.g. which book index the opening rejudge finished with.
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER);

-- Opening-book plies of a game (comma-joined, `analysis/book.py`) for the list's accuracy, filled when a fully judged
-- game is first read. A game's moves never change, so a row is valid while `digest` is the loaded book's digest.
CREATE TABLE IF NOT EXISTS book_plies (game_id TEXT PRIMARY KEY, digest TEXT NOT NULL, plies TEXT NOT NULL);

-- Playstyle features (`style/`): one row per game, recomputed when `version` differs from `STYLE_FEATURES_VERSION`.
CREATE TABLE IF NOT EXISTS style_features (
  game_id TEXT PRIMARY KEY, version INTEGER NOT NULL, computed_at INTEGER, features_json TEXT NOT NULL);

-- Playstyle deep analysis (`style/deep.py`): one row per move of mine. `drop` needs double quotes.
-- motif_*: a motif name, an abstention reason (no_material, material_unexplained, not_the_difference,
-- also_won_by_played) or NULL (not measured).
CREATE TABLE IF NOT EXISTS style_deep (
  game_id TEXT NOT NULL, ply INTEGER NOT NULL, budget_key TEXT NOT NULL, version INTEGER NOT NULL,
  label TEXT, "drop" REAL, motif_refutation TEXT, motif_missed TEXT, subtype TEXT,
  phase TEXT, clock_state TEXT, detail_json TEXT,
  PRIMARY KEY (game_id, ply, budget_key));
-- Games the deep analysis finished (written in the same transaction as their rows). A game whose row has the current
-- version is not measured again.
CREATE TABLE IF NOT EXISTS style_deep_games (
  game_id TEXT NOT NULL, budget_key TEXT NOT NULL, version INTEGER NOT NULL, engine_id TEXT,
  computed_at INTEGER, moves INTEGER, failed INTEGER, my_color TEXT,
  PRIMARY KEY (game_id, budget_key));
-- Cache keys of the positions the deep analysis measures in one game (newline-joined), so the estimate before a run
-- counts only uncached positions (rebuilding the keys from the scores takes about 1.8 s for 200 games). The keys
-- depend only on my colour and the plan rules: not used when `my_color` differs from the game or `plan_version` from
-- `deep.PLAN_VERSION`.
CREATE TABLE IF NOT EXISTS style_deep_keys (
  game_id TEXT PRIMARY KEY, my_color TEXT, pos_keys TEXT NOT NULL, computed_at INTEGER, plan_version INTEGER);
"""

# Columns added later (`CREATE TABLE IF NOT EXISTS` does not add columns to an existing table).
ADDED_COLUMNS = {
    "accounts": (("fetched_from", "INTEGER"), ("fetched_until", "INTEGER")),
    "judgements": (("score_before", "REAL"), ("score_after", "REAL"),
                   ("mate_before", "INTEGER"), ("mate_after", "INTEGER")),
    "style_deep_games": (("my_color", "TEXT"),),
    # NULL (older rows) counts as stale and is rebuilt.
    "style_deep_keys": (("plan_version", "INTEGER"),),
}

# Fixed order for the stats.
TABLES = ("games", "evals", "judgements", "jobs", "sessions", "messages", "accounts", "engine_names",
          "rejudge_declined", "meta", "book_plies", "style_features", "style_deep", "style_deep_games", "style_deep_keys")

_local = threading.local()

# Dev tools only: connections to a path marked with `track_path` are opened with `check_same_thread=False` and
# weakly registered so `close_path` can close them from any thread (Windows could not delete the corpus checker's
# snapshot otherwise). The app's connections are unaffected.
_tracked: set[Path] = set()
_opened: "weakref.WeakSet[_Connection]" = weakref.WeakSet()
_opened_lock = threading.Lock()


class _Connection(sqlite3.Connection):
    """Supports weak references and a path mark (`sqlite3.Connection` itself cannot be weakly referenced)."""

    db_path: Path | None = None


def db_path() -> Path:
    return get_settings().db_path


def connect() -> sqlite3.Connection:
    """This thread's connection, with PRAGMAs set; reopened if the configured DB path changes (tests)."""
    path = db_path()
    conn: sqlite3.Connection | None = getattr(_local, "conn", None)
    if conn is not None and getattr(_local, "path", None) == path and not _closed_elsewhere(conn):
        return conn
    if conn is not None:
        close()

    path.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: Python opens no transactions of its own; we issue BEGIN ourselves.
    with _opened_lock:
        tracked = path in _tracked
    if tracked:
        conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None, check_same_thread=False,
                               factory=_Connection)
        conn.db_path = path
        with _opened_lock:
            _opened.add(conn)
    else:
        conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    _local.conn = conn
    _local.path = path
    _local.depth = 0
    return conn


def close() -> None:
    """Close this thread's connection (thread end, test cleanup)."""
    conn: sqlite3.Connection | None = getattr(_local, "conn", None)
    if conn is None:
        return
    if isinstance(conn, _Connection):
        with _opened_lock:
            _opened.discard(conn)
    try:
        conn.close()
    except sqlite3.Error:
        pass
    _local.conn = None
    _local.path = None
    _local.depth = 0


def _closed_elsewhere(conn: sqlite3.Connection) -> bool:
    """Whether `close_path` closed this connection from another thread (only marked-path connections can be)."""
    if not isinstance(conn, _Connection):
        return False
    with _opened_lock:
        return conn not in _opened


def track_path(path: Path) -> None:
    """Dev tools only: register connections opened to this path so `close_path` can close them."""
    with _opened_lock:
        _tracked.add(Path(path))


def close_path(path: Path) -> int:
    """Dev tools only: close the connections to a `track_path` path in every thread, remove the mark, return the count.
    Call it only after querying threads are done: closing a connection another thread uses can crash the interpreter."""
    target = Path(path)
    with _opened_lock:
        _tracked.discard(target)
        victims = [conn for conn in list(_opened) if conn.db_path == target]
        for conn in victims:
            _opened.discard(conn)
    for conn in victims:
        try:
            conn.close()
        except sqlite3.Error:
            pass
    return len(victims)


def init_db() -> None:
    """Run the DDL and add the later columns. Idempotent."""
    conn = connect()
    conn.executescript(DDL)
    _migrate(conn)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _migrate(conn: sqlite3.Connection) -> None:
    """Add the columns an older DB lacks (no write lock if none are missing); each thread re-checks under the lock.
    A first `accounts.fetched_*` is filled by `_backfill_fetched_range`."""
    missing = {table: [col for col in cols if col[0] not in _columns(conn, table)]
               for table, cols in ADDED_COLUMNS.items()}
    if not any(missing.values()):
        return
    with write() as tx:
        for table, cols in ADDED_COLUMNS.items():
            have = _columns(tx, table)
            added = [name for name, _type in cols if name not in have]
            for name, sql_type in cols:
                if name in added:
                    tx.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")
            if table == "accounts" and "fetched_until" in added:
                _backfill_fetched_range(tx)


def _backfill_fetched_range(conn: sqlite3.Connection) -> None:
    """Fill the fetched range for accounts imported before ranges existed (`last_import_at` set): end = `last_import_at`
    (written only after a full import), start = the earliest `end_time` of their games (NULL without games)."""
    conn.execute(
        "UPDATE accounts SET fetched_until = last_import_at, "
        "fetched_from = (SELECT MIN(g.end_time) FROM games g WHERE g.source = accounts.platform "
        " AND (lower(trim(g.white_name)) = accounts.username_lc "
        "      OR lower(trim(g.black_name)) = accounts.username_lc)) "
        "WHERE last_import_at IS NOT NULL AND fetched_until IS NULL")


@contextmanager
def write() -> Iterator[sqlite3.Connection]:
    """A write transaction: `BEGIN IMMEDIATE` ... COMMIT, or ROLLBACK on an exception. Nested use joins the outer
    transaction (SQLite has no nested ones)."""
    conn = connect()
    depth = getattr(_local, "depth", 0)
    if depth:
        _local.depth = depth + 1
        try:
            yield conn
        finally:
            _local.depth = depth
        return

    conn.execute("BEGIN IMMEDIATE")
    _local.depth = 1
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        _local.depth = 0


def query(sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> list[dict]:
    """SELECT results as a list of dicts, ready for JSON."""
    return [dict(row) for row in connect().execute(sql, params).fetchall()]


def query_one(sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> dict | None:
    row = connect().execute(sql, params).fetchone()
    return dict(row) if row is not None else None


def scalar(sql: str, params: Sequence[Any] | dict[str, Any] = (), default: Any = None) -> Any:
    """First column of the first row (e.g. COUNT(*)), or `default` without a row."""
    row = connect().execute(sql, params).fetchone()
    return default if row is None else row[0]


def meta_get(key: str) -> str | None:
    return scalar("SELECT value FROM meta WHERE key = ?", (key,))


def meta_set(key: str, value: str) -> None:
    with write() as conn:
        conn.execute("INSERT INTO meta (key, value, updated_at) VALUES (?, ?, strftime('%s','now')) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                     (key, value))


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def stats() -> dict:
    """Summary for the dev page (`/api/dev/health`): rows per table, file and WAL sizes, PRAGMA state."""
    conn = connect()
    path = db_path()

    names = [r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()]
    ordered = [t for t in TABLES if t in names] + [t for t in names if t not in TABLES]

    tables: dict[str, int] = {}
    for name in ordered:
        # Names come from sqlite_master (no injection path).
        tables[name] = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]

    page_size = conn.execute("PRAGMA page_size").fetchone()[0]
    page_count = conn.execute("PRAGMA page_count").fetchone()[0]
    return {
        "path": str(path),
        "exists": path.exists(),
        "tables": tables,
        "size_bytes": _size(path),
        "wal_bytes": _size(Path(f"{path}-wal")),
        "shm_bytes": _size(Path(f"{path}-shm")),
        "journal_mode": conn.execute("PRAGMA journal_mode").fetchone()[0],
        "synchronous": conn.execute("PRAGMA synchronous").fetchone()[0],
        "busy_timeout_ms": conn.execute("PRAGMA busy_timeout").fetchone()[0],
        "foreign_keys": bool(conn.execute("PRAGMA foreign_keys").fetchone()[0]),
        "page_size": page_size,
        "page_count": page_count,
        "sqlite_version": sqlite3.sqlite_version,
    }

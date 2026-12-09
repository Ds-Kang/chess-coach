"""Reads and writes `style_features(game_id, version, computed_at, features_json)`. Synchronous.

All my finished, analysable games are computed; `aggregate.eligible` picks the report scope. A row is stale when its
version or `my_color` differs from the game's. A failing game gets an error row so it is not retried until a bump.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Iterable, Sequence

from .. import db
from .extract import STYLE_FEATURES_VERSION, extract_game

log = logging.getLogger(__name__)

TARGET_SQL = "g.my_color IS NOT NULL AND g.analyzable = 1 AND g.result IS NOT NULL"
"""Games whose features are computed."""

CURRENT_SQL = ("s.version = ? AND json_extract(s.features_json, '$.my_color') IS g.my_color")
"""The row is at the current version and its colour matches."""

_generation = 0
"""Writes by this process to `style_features`; changes the report cache key when rows are rewritten within the same
second."""
_generation_lock = threading.Lock()


def _bump() -> None:
    global _generation
    with _generation_lock:
        _generation += 1


def snapshot() -> tuple[str, int, int, int]:
    """DB part of the report cache key: `(DB path, rows at the current version, max computed_at, write count)`."""
    row = db.query_one(
        f"SELECT COUNT(*) AS n, MAX(s.computed_at) AS t FROM games g JOIN style_features s ON s.game_id = g.id "
        f"WHERE {TARGET_SQL} AND {CURRENT_SQL}", (STYLE_FEATURES_VERSION,))
    return str(db.db_path()), int(row["n"] or 0), int(row["t"] or 0), _generation


INSERT_SQL = ("INSERT OR REPLACE INTO style_features (game_id, version, computed_at, features_json) "
              "VALUES (?, ?, ?, ?)")


def counts() -> dict:
    """`{total, done}`: target games and those computed at the current version."""
    row = db.query_one(
        f"SELECT COUNT(*) AS total, "
        f"SUM(CASE WHEN s.game_id IS NOT NULL AND {CURRENT_SQL} THEN 1 ELSE 0 END) AS done "
        f"FROM games g LEFT JOIN style_features s ON s.game_id = g.id WHERE {TARGET_SQL}",
        (STYLE_FEATURES_VERSION,))
    return {"total": int(row["total"] or 0), "done": int(row["done"] or 0)}


def missing_ids(limit: int | None = None) -> list[str]:
    """Target games with missing or stale features, newest first."""
    sql = (f"SELECT g.id FROM games g LEFT JOIN style_features s ON s.game_id = g.id "
           f"WHERE {TARGET_SQL} AND (s.game_id IS NULL OR NOT ({CURRENT_SQL})) "
           f"ORDER BY g.end_time DESC, g.id")
    params: list = [STYLE_FEATURES_VERSION]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    return [row["id"] for row in db.query(sql, params)]


def compute(row: dict) -> dict:
    """One game row to the features to store; on failure an error row."""
    try:
        return extract_game(row)
    except Exception as exc:  # noqa: BLE001 - one broken game must not stop the whole index
        log.warning("Could not compute playstyle features: %s", row.get("id"), exc_info=True)
        return {"version": STYLE_FEATURES_VERSION, "my_color": row.get("my_color"),
                "error": type(exc).__name__}


def compute_json(row: dict) -> str:
    """`compute` as JSON; runs in the worker process too, so no DB access."""
    return json.dumps(compute(row), ensure_ascii=False, separators=(",", ":"))


def fetch_rows(ids: Sequence[str]) -> list[dict]:
    """Game rows in `ids` that are still targets."""
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    return db.query(f"SELECT * FROM games g WHERE g.id IN ({marks}) AND {TARGET_SQL}", list(ids))


def write_computed(items: Sequence[tuple[str, str]]) -> int:
    """Writes `(game_id, features_json)` pairs in one transaction. Returns the rows written."""
    if not items:
        return 0
    now = int(time.time())
    with db.write() as conn:
        conn.executemany(INSERT_SQL, [(gid, STYLE_FEATURES_VERSION, now, text) for gid, text in items])
    _bump()
    return len(items)


def index_games(ids: Sequence[str], stop: threading.Event | None = None) -> int:
    """Computes `ids` on this thread and writes them in one transaction. Once `stop` is set it writes what was
    computed so far."""
    out = []
    for row in fetch_rows(ids):
        if stop is not None and stop.is_set():
            break
        out.append((row["id"], compute_json(row)))
    return write_computed(out)


def load_records(time_class: str | None = None) -> list[dict]:
    """Target games computed at the current version, as `aggregate` takes them."""
    sql = (f"SELECT g.id, g.end_time, g.time_class, g.rated, s.features_json FROM games g "
           f"JOIN style_features s ON s.game_id = g.id WHERE {TARGET_SQL} AND {CURRENT_SQL}")
    params: list = [STYLE_FEATURES_VERSION]
    if time_class is not None:
        sql += " AND g.time_class = ?"
        params.append(time_class)
    return [{"game_id": r["id"], "end_time": r["end_time"], "time_class": r["time_class"], "rated": r["rated"],
             "features": json.loads(r["features_json"])} for r in db.query(sql, params)]


def write_features(items: Iterable[tuple[str, dict]]) -> None:
    now = int(time.time())
    rows = [(gid, int(f.get("version", STYLE_FEATURES_VERSION)), now,
             json.dumps(f, ensure_ascii=False, separators=(",", ":"))) for gid, f in items]
    with db.write() as conn:
        conn.executemany(INSERT_SQL, rows)
    _bump()


__all__ = ["TARGET_SQL", "counts", "missing_ids", "compute", "compute_json", "snapshot", "fetch_rows", "write_computed",
           "index_games", "load_records",
           "write_features"]

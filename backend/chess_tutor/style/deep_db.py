"""Storage of the playstyle deep analysis (`style_deep`, `style_deep_games`, `style_deep_keys`). All sync; the job and
the planning live in `deep.py`."""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from typing import Any, Sequence

from .. import db
from . import store
from .extract import STYLE_FEATURES_VERSION

log = logging.getLogger(__name__)


STYLE_DEEP_VERSION = 5
"""Row version. Bump when classification rules change: stale games leave the report until re-measured (engine results
are cached). Do not bump for rules that change almost no rows."""


ROW_SQL = ('INSERT OR REPLACE INTO style_deep (game_id, ply, budget_key, version, label, "drop", motif_refutation, '
           "motif_missed, subtype, phase, clock_state, detail_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)")
GAME_SQL = ("INSERT OR REPLACE INTO style_deep_games (game_id, budget_key, version, engine_id, computed_at, moves, failed, "
            "my_color) VALUES (?,?,?,?,?,?,?,?)")


def write_game(game_id: str, rows: Sequence[dict], engine_id: str, budget_key: str, my_color: str | None) -> None:
    """One game's rows + completion mark in **one transaction**; the game's old rows are deleted first."""
    failed = sum(1 for r in rows if r["label"] is None)
    with db.write() as conn:
        conn.execute("DELETE FROM style_deep WHERE game_id=? AND budget_key=?", (game_id, budget_key))
        conn.executemany(ROW_SQL, [
            (game_id, r["ply"], budget_key, STYLE_DEEP_VERSION, r["label"], r["drop"], r["motif_refutation"],
             r["motif_missed"], r["subtype"], r["phase"], r["clock_state"],
             json.dumps(r["detail"], ensure_ascii=False, separators=(",", ":")))
            for r in rows])
        conn.execute(GAME_SQL, (game_id, budget_key, STYLE_DEEP_VERSION, engine_id, int(time.time()),
                                len(rows), failed, my_color))


CURRENT_GAME_SQL = "m.version = ? AND m.budget_key = ? AND m.my_color IS g.my_color"
"""Measured at the current version and budget with the game's current `my_color` (else my moves changed)."""


def done_ids(ids: Sequence[str], budget_key: str) -> set[str]:
    """Games in `ids` measured **completely** at the current version (any failed move excludes it)."""
    return {r["game_id"] for r in _in_chunks(
        "SELECT m.game_id FROM style_deep_games m JOIN games g ON g.id = m.game_id "
        f"WHERE {CURRENT_GAME_SQL} AND m.failed = 0 AND m.game_id IN ({{marks}})",
        [STYLE_DEEP_VERSION, budget_key], ids)}


CANDIDATES_SQL = (
    "SELECT g.id AS game_id, g.end_time, json_extract(s.features_json, '$.plies') AS plies "
    "FROM games g JOIN style_features s ON s.game_id = g.id "
    f"WHERE {store.TARGET_SQL} AND {store.CURRENT_SQL} AND COALESCE(g.rated, 0) != 0 AND g.time_class = ? "
    "AND json_extract(s.features_json, '$.error') IS NULL AND json_extract(s.features_json, '$.standard') = 1 "
    "AND json_extract(s.features_json, '$.result') IN ('win', 'draw', 'loss') "
    "AND json_type(s.features_json, '$.sides') IS NOT NULL "
    "ORDER BY COALESCE(g.end_time, 0) DESC, g.id DESC")
"""SQL twin of `aggregate.eligible` + `class_games` (a test checks the same games and order). Avoids reading feature
JSON in Python, which held the GIL and delayed `/api/games`."""


def candidates(time_class: str) -> list[dict]:
    """**Sync**. `{game_id, end_time, plies}` of games in the report's scope, **newest first**. Games not yet in the
    playstyle index are left out."""
    rows = db.query(CANDIDATES_SQL, (STYLE_FEATURES_VERSION, time_class))
    return [{"game_id": r["game_id"], "end_time": r["end_time"], "plies": int(r["plies"] or 0)} for r in rows]


KEY_SEP = "\n"


PLAN_VERSION = 2
"""Version of the positions `plan_game` picks. Bump when that rule changes; keys of another version count as stale."""


def store_key_rows(rows: Sequence[tuple[str, str | None, Sequence[str]]]) -> int:
    """**Sync**. Stores `(game_id, my_color, keys)` at the current `PLAN_VERSION`. Returns the number stored, 0 on
    failure."""
    if not rows:
        return 0
    now = int(time.time())
    try:
        with db.write() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO style_deep_keys (game_id, my_color, pos_keys, computed_at, plan_version) "
                "VALUES (?,?,?,?,?)",
                [(gid, color, KEY_SEP.join(dict.fromkeys(keys)), now, PLAN_VERSION) for gid, color, keys in rows])
        return len(rows)
    except sqlite3.Error as exc:
        log.warning("Could not store deep-analysis position keys (only the estimate gets less accurate): %s", exc)
        return 0


def _in_chunks(sql: str, params: Sequence[Any], ids: Sequence[str]) -> list[dict]:
    """Runs `sql` with `ids` filled into `{marks}` 500 at a time and merges the rows."""
    out: list[dict] = []
    for start in range(0, len(ids), 500):
        chunk = list(ids[start:start + 500])
        out.extend(db.query(sql.format(marks=",".join("?" * len(chunk))), [*params, *chunk]))
    return out


def load_keys(ids: Sequence[str]) -> dict[str, list[str]]:
    """**Sync**. Games in `ids` with usable stored keys → position keys. A different colour or plan version counts as
    missing."""
    rows = _in_chunks("SELECT k.game_id, k.pos_keys FROM style_deep_keys k JOIN games g ON g.id = k.game_id "
                      "WHERE k.my_color IS g.my_color AND k.plan_version IS ? AND k.game_id IN ({marks})",
                      [PLAN_VERSION], ids)
    return {r["game_id"]: (r["pos_keys"].split(KEY_SEP) if r["pos_keys"] else []) for r in rows}


def measured_ids(ids: Sequence[str], budget_key: str) -> set[str]:
    """**Sync**. Games in `ids` fully measured at least once with this budget (any version; my colour must match)."""
    return {r["game_id"] for r in _in_chunks(
        "SELECT m.game_id FROM style_deep_games m JOIN games g ON g.id = m.game_id "
        "WHERE m.budget_key = ? AND m.my_color IS g.my_color AND m.game_id IN ({marks})", [budget_key], ids)}


def load_games(time_class: str, budget_key: str) -> list[dict]:
    """**Sync**. All games of this time class measured at the current version, in the shape `deep_aggregate.build`
    takes. Several runs are merged."""
    params = [STYLE_DEEP_VERSION, budget_key, time_class]
    where = (f"{CURRENT_GAME_SQL} AND g.time_class = ? AND g.rated = 1 AND {store.TARGET_SQL}")
    games = {r["game_id"]: {"game_id": r["game_id"], "end_time": r["end_time"], "rows": []} for r in db.query(
        f"SELECT m.game_id, g.end_time FROM style_deep_games m JOIN games g ON g.id = m.game_id WHERE {where}",
        params)}
    if not games:
        return []
    for r in db.query(
            'SELECT d.game_id, d.ply, d.label, d."drop" AS drop_, d.motif_refutation, d.motif_missed, d.subtype, '
            "d.phase, d.clock_state, d.detail_json FROM style_deep d "
            "JOIN style_deep_games m ON m.game_id = d.game_id AND m.budget_key = d.budget_key "
            f"JOIN games g ON g.id = d.game_id WHERE {where} AND d.version = ?",
            [*params, STYLE_DEEP_VERSION]):
        game = games.get(r["game_id"])
        if game is None:
            continue
        try:
            detail = json.loads(r["detail_json"]) if r["detail_json"] else {}
        except ValueError:
            detail = {}
        game["rows"].append({"ply": r["ply"], "label": r["label"], "drop": r["drop_"],
                             "motif_refutation": r["motif_refutation"], "motif_missed": r["motif_missed"],
                             "subtype": r["subtype"], "phase": r["phase"], "clock_state": r["clock_state"],
                             "detail": detail})
    return list(games.values())


def fetch_rows(ids: Sequence[str]) -> dict[str, dict]:
    return {row["id"]: row for row in _in_chunks("SELECT * FROM games WHERE id IN ({marks})", [], ids)}


__all__ = ["STYLE_DEEP_VERSION", "PLAN_VERSION", "KEY_SEP", "CURRENT_GAME_SQL", "CANDIDATES_SQL", "write_game",
           "done_ids", "candidates", "store_key_rows", "load_keys", "measured_ids", "load_games", "fetch_rows"]

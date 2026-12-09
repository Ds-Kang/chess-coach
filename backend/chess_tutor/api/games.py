"""Game list, details, judgements and PGN import (contract section 2 "Games").
Keyset cursor, no `OFFSET`, so pages stay stable when an import inserts games: sort `(end_time DESC, id DESC)`, cursor =
an opaque string of those two values, a NULL `end_time` counts as 0. `judgements.drop` is an SQLite keyword: quote it
in SQL (the dict key stays `drop`)."""
from __future__ import annotations

import base64
import binascii
import logging
from collections import Counter
from typing import Any, Callable, Hashable, Iterable

import chess
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from .. import db
from ..analysis.accuracy import game_accuracy
from ..analysis.book import book_run, game_book, get_book, is_standard_board
from ..analysis.chessutil import replay_plies
from ..analysis.engine_loop import BUDGETS
from ..analysis import cache
from ..analysis.gamefacts import game_facts
from ..analysis.severity import best_set_sans, decided_state, in_best_set
from ..importers import (RESULTS, PgnError, game_detail, game_summary, import_pgn_response, plies_of,
                         start_board_of)
from .deps import db_run, get_state, load_game_row
from .errors import ApiError, bad_request, engine_unavailable

log = logging.getLogger(__name__)

router = APIRouter(tags=["games"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

MAX_EPOCH_S = 253_402_300_799
"""Upper bound for `since`, `until` and cursor times (9999-12-31); larger values overflow SQLite's 64-bit integer."""

MAX_PGN_CHARS = 1_000_000
"""Cap on a pasted PGN (a long game with clock comments is tens of KB; only the first game is imported)."""

# Preference when judgements exist for several budgets: the base pass is the most reliable.
BUDGET_PREFERENCE = (BUDGETS["base"].key, BUDGETS["chat"].key, BUDGETS["screen"].key)


def budget_rank(budget_key: str | None) -> int:
    """Position in `BUDGET_PREFERENCE` (lower is preferred); unknown budgets go last."""
    try:
        return BUDGET_PREFERENCE.index(budget_key or "")
    except ValueError:
        return len(BUDGET_PREFERENCE)


def preferred_rows(rows: Iterable[dict], key: Callable[[dict], Hashable],
                   engine_id: str | None = None) -> dict[Hashable, dict]:
    """One judgement row per `key(row)`. Rows of the running engine (`engine_id`) come first, so a re-judged ply shows
    only the new judgement and one not yet re-judged keeps its old one. Among other engines, the one with the most rows
    in that game wins (old engines never alternate ply by ply), then the best-ranked `budget_key`; the first wins a
    tie. Rows without `engine_id` count as one engine."""
    rows = list(rows)
    weight = Counter((row.get("game_id"), row.get("engine_id")) for row in rows)

    def rank(row: dict) -> tuple:
        engine = row.get("engine_id")
        return (engine != engine_id, -weight[(row.get("game_id"), engine)], engine or "",
                budget_rank(row.get("budget_key")))

    best: dict[Hashable, dict] = {}
    for row in rows:
        k = key(row)
        current = best.get(k)
        if current is None or rank(row) < rank(current):
            best[k] = row
    return best


def running_engine_id(request: Request) -> str | None:
    """The engine id judgements are read for: the running engine's, None without engines."""
    engines = get_state(request).engines
    if engines is None:
        return None
    return engines.engine_id or None


def _engine_names(engine_ids: Iterable[str]) -> dict[str, str]:
    """Sync. The recorded UCI name per engine id (`engine_names`); ids never recorded are left out."""
    ids = sorted(set(engine_ids))
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    return {r["engine_id"]: r["name"] for r in db.query(
        f"SELECT engine_id, name FROM engine_names WHERE engine_id IN ({marks}) AND name IS NOT NULL", ids)}


def record_engine_name(engine_id: str, name: str | None) -> None:
    """Sync. Remembers the UCI name of a running engine id (`engine_names`); a missing name is not recorded."""
    if not engine_id or not name:
        return
    with db.write() as conn:
        conn.execute("INSERT INTO engine_names (engine_id, name, seen_at) VALUES (?, ?, strftime('%s','now')) "
                     "ON CONFLICT(engine_id) DO UPDATE SET name = excluded.name, seen_at = excluded.seen_at",
                     (engine_id, name))


def judge_engine(game_id: str, shown: dict[int, dict], running: dict | None, *, can_rejudge: bool) -> dict:
    """Sync. `GameDetail.judge_engine` from the rows `/judgements` shows (`shown`, per ply). `judged_by` is the other
    engine with the most shown plies when any shown ply is not the running engine's, else the running engine; null
    without judgements. `differs` asks for a re-judge offer; `declined` = the user kept these for the running engine."""
    running_id = running["engine_id"] if running else None
    per_engine = Counter(row["engine_id"] for row in shown.values())
    others = {engine: n for engine, n in per_engine.items() if engine != running_id}
    other_plies = sum(others.values()) if running_id else 0
    judged_id = (min(others, key=lambda e: (-others[e], e)) if others
                 else running_id if per_engine else None)
    names = _engine_names([judged_id] if judged_id else [])
    judged_by = None
    if judged_id is not None:
        name = running.get("name") if running and judged_id == running_id else None
        judged_by = {"engine_id": judged_id, "name": name or names.get(judged_id)}
    declined = bool(running_id and other_plies and db.scalar(
        "SELECT 1 FROM rejudge_declined WHERE game_id=? AND engine_id=?", (game_id, running_id)))
    return {"judged_by": judged_by, "running": running, "other_plies": other_plies, "differs": other_plies > 0,
            "can_rejudge": can_rejudge, "declined": declined}


def encode_cursor(end_time: int | None, game_id: str) -> str:
    raw = f"{int(end_time or 0)}|{game_id}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[int, str] | None:
    """An unreadable cursor (or a time outside 0..`MAX_EPOCH_S`) is ignored: back to the first page, not an error."""
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        head, _, tail = raw.partition("|")
        end_time = int(head)
        if not 0 <= end_time <= MAX_EPOCH_S:
            raise ValueError("The cursor time is out of range")
        return end_time, tail
    except (ValueError, binascii.Error, UnicodeDecodeError):
        log.debug("Could not read the cursor. Going to the first page: %r", cursor)
        return None


def _analysis_rows(game_ids: list[str]) -> dict[str, dict]:
    """Sync. Per game `{state, done, total, job_id}`. `done` counts DISTINCT plies with a judgement (rows are per ply,
    engine and budget, so counting them gives done > total after an engine change). `job_id` is the live (queued or
    running) job, for reattaching to its stream; a dead job with partial progress reports `running` ("continue")."""
    if not game_ids:
        return {}
    marks = ",".join("?" for _ in game_ids)

    totals = {r["id"]: (r["plies"] or 0) for r in db.query(
        f"SELECT id, plies FROM games WHERE id IN ({marks})", game_ids)}
    done = {r["game_id"]: r["n"] for r in db.query(
        f"SELECT game_id, COUNT(DISTINCT ply) AS n FROM judgements WHERE game_id IN ({marks}) "
        "GROUP BY game_id",
        game_ids)}
    jobs: dict[str, dict] = {}
    for row in db.query(
        f"SELECT id, target, state, created_at FROM jobs WHERE target IN ({marks}) "
        "ORDER BY created_at ASC, rowid ASC", game_ids,
    ):
        jobs[row["target"]] = row              # the most recent job overwrites earlier ones

    out: dict[str, dict] = {}
    for game_id in game_ids:
        total = totals.get(game_id, 0)
        n = done.get(game_id, 0)
        job = jobs.get(game_id) or {}
        job_state = job.get("state")
        job_id = job.get("id") if job_state in ("queued", "running") else None
        if job_state in ("queued", "running"):
            state = job_state
        elif total and n >= total:
            state = "done"
        elif job_state == "failed" and n == 0:
            state = "failed"
        elif n > 0:
            state = "running"
        else:
            state = "none"
        out[game_id] = {"state": state, "done": n, "total": total, "job_id": job_id}
    return out


MISTAKE_LABELS = ("blunder", "mistake", "inaccuracy")
"""The judgements the review screen's mistake navigation steps through (the prewarm warms them first)."""


def first_mover_is_white(row: dict) -> bool:
    """Whether White made move 1 (only a `[FEN]` game needs its header read)."""
    pgn = row.get("pgn") or ""
    if "[FEN " not in pgn:
        return True
    return start_board_of(row).turn == chess.WHITE


def mover_is_white(ply: int, white_first: bool) -> bool:
    """Whether White made ply `ply` (1-based) of a game whose first move was White's (`white_first`) or not."""
    return (ply % 2 == 1) == white_first


def viewer_of(row: dict) -> bool:
    """The viewer's colour: `games.my_color`, White if unknown (as the screen's `selectMyColor`)."""
    return chess.BLACK if row.get("my_color") == "black" else chess.WHITE


def _book_plies_cached(games: list[dict]) -> dict[str, set[int]]:
    """Sync. The book plies of each game (`_book_plies`), from `book_plies` when its digest is the loaded book's;
    misses are replayed once and stored, so a list page replays a game only the first time it shows it."""
    if not games:
        return {}
    digest = get_book().digest
    marks = ",".join("?" for _ in games)
    out = {r["game_id"]: {int(p) for p in r["plies"].split(",") if p} for r in db.query(
        f"SELECT game_id, plies FROM book_plies WHERE digest=? AND game_id IN ({marks})",
        [digest, *(g["id"] for g in games)])}
    fresh: dict[str, list[dict | None]] = {}
    for game in games:
        if game["id"] in out:
            continue
        fresh[game["id"]] = _book_plies(game)
        out[game["id"]] = {i + 1 for i, info in enumerate(fresh[game["id"]]) if info is not None}
    _remember_book_plies(fresh, digest)
    return out


def _remember_book_plies(books: dict[str, list[dict | None]], digest: str) -> None:
    """Sync. Stores `_book_plies` results (game id → per-ply book info) in `book_plies` under `digest`."""
    if not books:
        return
    rows = [(game_id, digest, ",".join(str(i + 1) for i, info in enumerate(per_ply) if info is not None))
            for game_id, per_ply in books.items()]
    with db.write() as conn:
        conn.executemany("INSERT OR REPLACE INTO book_plies (game_id, digest, plies) VALUES (?,?,?)", rows)


def _accuracies(rows: list[dict], progress: dict[str, dict],
                engine_id: str | None = None) -> dict[str, dict[str, float | None]]:
    """Sync. `{white, black}` accuracy (`analysis/accuracy.py`) per game whose every ply has a judgement; the row per
    ply uses `get_judgements`' preference (`preferred_rows`), so the list matches the review screen."""
    full = {r["id"]: r for r in rows
            if r.get("analyzable", 1) and (r.get("plies") or 0) > 0
            and progress.get(r["id"], {}).get("done", 0) >= (r.get("plies") or 0)}
    if not full:
        return {}
    marks = ",".join("?" for _ in full)
    best = preferred_rows(
        db.query("SELECT game_id, ply, label, score_before, score_after, mate_before, mate_after, played_rank, "
                 f"engine_id, budget_key FROM judgements WHERE game_id IN ({marks})", list(full)),
        key=lambda row: (row["game_id"], row["ply"]), engine_id=engine_id)
    per_game: dict[str, list[dict]] = {}
    for (game_id, _ply), row in best.items():
        per_game.setdefault(game_id, []).append(row)
    books = _book_plies_cached(list(full.values()))
    return {game_id: game_accuracy(per_game.get(game_id, []), white_first=first_mover_is_white(row),
                                   book_plies=books.get(game_id, ()))
            for game_id, row in full.items()}


# `result` filter values are `importers.RESULTS`, compared with the stored value as is.

_JUDGED_PLIES = "(SELECT COUNT(DISTINCT j.ply) FROM judgements j WHERE j.game_id = games.id)"
ANALYSIS_SQL = {
    "done": f"(COALESCE(plies, 0) > 0 AND {_JUDGED_PLIES} >= plies)",
    "partial": f"({_JUDGED_PLIES} > 0 AND {_JUDGED_PLIES} < COALESCE(plies, 0))",
    "none": f"({_JUDGED_PLIES} = 0)",
}
"""`analysis` filter values, comparing judged plies with `games.plies`: done = every ply judged, partial = some,
none = none. Running jobs are ignored."""


def _filters(time_class: str | None, opening: str | None, color: str | None,
             since: int | None, until: int | None, q: str | None,
             result: str | None = None, analysis: str | None = None) -> tuple[str, list[Any]]:
    """Unknown `result` and `analysis` values are ignored, so a hand-edited URL does not produce an empty list."""
    where = ["1=1"]
    params: list[Any] = []
    if result in RESULTS:
        where.append("result = ?")
        params.append(result)
    if analysis in ANALYSIS_SQL:
        where.append(ANALYSIS_SQL[analysis])
    if time_class:
        where.append("time_class = ?")
        params.append(time_class)
    if opening:
        where.append("opening_family = ?")
        params.append(opening)
    if color:
        where.append("my_color = ?")
        params.append(color)
    if since is not None:
        where.append("COALESCE(end_time, 0) >= ?")
        params.append(int(since))
    if until is not None:
        where.append("COALESCE(end_time, 0) <= ?")
        params.append(int(until))
    if q:
        needle = f"%{q.strip()}%"
        where.append("(opening_name LIKE ? OR opening_family LIKE ? OR eco LIKE ? "
                     "OR white_name LIKE ? OR black_name LIKE ?)")
        params.extend([needle] * 5)
    return " AND ".join(where), params


def _list_games_sync(cursor: str | None, limit: int, time_class: str | None, opening: str | None,
                     color: str | None, since: int | None, until: int | None,
                     q: str | None, result: str | None = None, analysis: str | None = None,
                     engine_id: str | None = None) -> dict:
    clause, params = _filters(time_class, opening, color, since, until, q, result, analysis)
    total = db.scalar(f"SELECT COUNT(*) FROM games WHERE {clause}", params, default=0)

    page_params = list(params)
    keyset = ""
    decoded = decode_cursor(cursor)
    if decoded is not None:
        end_time, game_id = decoded
        keyset = (" AND (COALESCE(end_time, 0) < ? "
                  "OR (COALESCE(end_time, 0) = ? AND id < ?))")
        page_params.extend([end_time, end_time, game_id])

    rows = db.query(
        f"SELECT * FROM games WHERE {clause}{keyset} "
        "ORDER BY COALESCE(end_time, 0) DESC, id DESC LIMIT ?",
        page_params + [limit + 1],
    )
    has_more = len(rows) > limit
    rows = rows[:limit]

    progress = _analysis_rows([r["id"] for r in rows])
    accuracy = _accuracies(rows, progress, engine_id)
    items = []
    for r in rows:
        item = game_summary(r, analysis=progress.get(r["id"]))
        # None until every ply has a judgement.
        item["analysis"]["accuracy"] = accuracy.get(r["id"])
        items.append(item)
    next_cursor = encode_cursor(rows[-1].get("end_time"), rows[-1]["id"]) if (rows and has_more) else None
    return {"items": items, "next_cursor": next_cursor, "total_estimate": int(total or 0)}


@router.get("/games/facets")
async def get_facets() -> dict:
    """Counts per value for the filter chips. Declared before `/games/{game_id}`, or that route catches it."""
    def _sync() -> dict:
        def counts(column: str) -> dict[str, int]:
            rows = db.query(
                f"SELECT COALESCE({column}, '') AS k, COUNT(*) AS n FROM games "
                f"GROUP BY COALESCE({column}, '') ORDER BY n DESC")
            return {r["k"]: r["n"] for r in rows}

        return {
            "time_class": counts("time_class"),
            "opening_family": counts("opening_family"),
            "color": counts("my_color"),
            "result": counts("result"),
            "analysis": {key: int(db.scalar(f"SELECT COUNT(*) FROM games WHERE {sql}", default=0) or 0)
                         for key, sql in ANALYSIS_SQL.items()},
        }

    return await db_run(_sync)


@router.get("/games")
async def list_games(
    cursor: str | None = Query(None),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    time_class: str | None = Query(None),
    opening: str | None = Query(None),
    color: str | None = Query(None),
    result: str | None = Query(None, description="win|loss|draw"),
    analysis: str | None = Query(None, description="done|partial|none"),
    since: int | None = Query(None, ge=0, le=MAX_EPOCH_S, description="epoch seconds"),
    until: int | None = Query(None, ge=0, le=MAX_EPOCH_S, description="epoch seconds"),
    q: str | None = Query(None),
    *,
    request: Request,
) -> dict:
    """One page of the game list, without `pgn` or `tcn` (contract section 2)."""
    return await db_run(_list_games_sync, cursor, limit, time_class, opening, color, since, until, q,
                        result, analysis, running_engine_id(request))


@router.get("/games/{game_id}")
async def get_game(game_id: str, request: Request) -> dict:
    """All plies at once, so stepping through moves needs no round trip (contract section 1). `start_fen` is the position
    before move 1 (a `[FEN]` game does not start from the standard one). `facts` is `gamefacts.GameFacts.to_dict` (null
    for non-standard chess); the screen reads it instead of inferring finished positions. `judge_engine` says which
    engine judged the shown judgements and whether to offer a re-judge."""
    state = get_state(request)
    engines = state.engines
    # `fallback`: a custom engine was chosen at startup but the bundled one runs in its place (`Engines.start`).
    running = ({"engine_id": engines.engine_id, "name": getattr(engines, "name", None),
                "fallback": state.engine_requested is not None and not getattr(engines, "custom", False)}
               if engines is not None and engines.engine_id else None)
    running_id = running["engine_id"] if running else None

    def _sync() -> dict:
        row = load_game_row(game_id)
        progress = _analysis_rows([game_id]).get(game_id)
        plies = plies_of(row)
        start = start_board_of(row)
        detail = game_detail(row, plies, analysis=progress)
        detail["start_fen"] = start.fen()
        detail["facts"] = None
        rows = db.query("SELECT ply, engine_id, budget_key, score_before FROM judgements WHERE game_id=?",
                        (game_id,))
        analyzable = bool(row.get("analyzable", 1))
        if analyzable:
            facts = game_facts(row, plies, start)
            detail["facts"] = facts.to_dict(claimer_before=_claimer_before(rows, facts.n, running_id)
                                            if facts.draw_cap_ply is not None else None)
        shown = preferred_rows(rows, key=lambda r: r["ply"], engine_id=running_id)
        detail["judge_engine"] = judge_engine(game_id, shown, running,
                                              can_rejudge=analyzable and state.jobs is not None)
        return detail

    return await db_run(_sync)


@router.post("/games/{game_id}/judge-engine/decline")
async def decline_rejudge(game_id: str, request: Request) -> dict:
    """Keep the judgements of other engines: `judge_engine.declined` is true for this game while the running engine
    runs. Nothing is deleted or re-judged. 503 `engine_unavailable` without engines."""
    engine_id = running_engine_id(request)
    if engine_id is None:
        raise engine_unavailable(detail_key="detail.no_engine_pool")

    def _sync() -> dict:
        load_game_row(game_id)                      # 404 if missing
        with db.write() as conn:
            conn.execute("INSERT OR REPLACE INTO rejudge_declined (game_id, engine_id, declined_at) "
                         "VALUES (?, ?, strftime('%s','now'))", (game_id, engine_id))
        return {"game_id": game_id, "engine_id": engine_id, "declined": True}

    return await db_run(_sync)


@router.get("/games/{game_id}/judgements")
async def get_judgements(game_id: str, request: Request) -> list[dict]:
    """`{ply, drop, label, near_threshold, score_before, score_after, mate_before, mate_after, played_rank, best_san,
    book, in_best_set}[]`, empty if the base pass has not run; pawns, mover's view. `book` (`{eco, name}` or null) is
    decided on read, not stored, and marks only the run of book moves from the start (`book_run`): a later move back
    in the book keeps its book judgement but no `book`. `in_best_set` (`best_set_flags`) is decided on read too.
    `played_rank` is the MultiPV rank in the judging search (null outside the searched lines). One row per ply
    (`preferred_rows`): the running engine's where it judged the ply, else another engine's."""
    engine_id = running_engine_id(request)

    def _sync() -> list[dict]:
        game = load_game_row(game_id)              # 404 if missing
        rows = db.query(
            'SELECT ply, "drop", label, near_threshold, score_before, score_after, mate_before, '
            "mate_after, played_rank, best_san, played_san, engine_id, budget_key FROM judgements WHERE game_id=? "
            "ORDER BY ply ASC",
            (game_id,),
        )
        best = preferred_rows(rows, key=lambda row: row["ply"], engine_id=engine_id)
        books = _book_plies(game) if best else []
        in_set = best_set_flags(game, list(best.values())) if best else {}
        if len(best) >= (game.get("plies") or 0) > 0:
            # Replayed anyway: a fully judged game's list row then needs no replay of its own.
            _remember_book_plies({game_id: books}, get_book().digest)
        shown = book_run(books)
        return [
            {"ply": r["ply"], "drop": r["drop"], "label": r["label"],
             "near_threshold": bool(r["near_threshold"]),
             "score_before": r["score_before"], "score_after": r["score_after"],
             "mate_before": r["mate_before"], "mate_after": r["mate_after"],
             "played_rank": r["played_rank"], "best_san": r["best_san"],
             "book": shown[r["ply"] - 1] if 1 <= r["ply"] <= len(shown) else None,
             "in_best_set": in_set.get(r["ply"], False)}
            for r in sorted(best.values(), key=lambda r: r["ply"])
        ]

    return await db_run(_sync)


def best_set_flags(game: dict, rows: list[dict]) -> dict[int, bool]:
    """ply → whether the stored judgement is in the best-move set, by `severity.in_best_set` as the fact sheet decides
    it: the draw rules' plies never are; a decent move outside rank 1 with a drop of 0.2 or more joins when the judging
    search's MultiPV puts it in the set (read from the cache; without that row it stays out)."""
    try:
        facts = game_facts(game)
    except Exception:  # noqa: BLE001 - broken moves: no replay, no MultiPV look-up
        log.warning("Could not replay the game for the best-move set: %s", game.get("id"), exc_info=True)
        facts = None
    out: dict[int, bool] = {}
    for row in rows:
        ply, label = row["ply"], row["label"]
        before, after = row["score_before"], row["score_after"]
        if label is None or before is None or after is None:
            out[ply] = False
            continue
        rules = facts.judge_rules(ply) if facts is not None and 1 <= ply <= facts.n else {}
        if (rules.get("draw_rule") and not rules.get("claim_forced")) or (
                rules.get("allowed_draw") and float(after) == 0.0 and row["mate_after"] is None):
            out[ply] = False                 # judged against the draw, without the set
            continue
        args = dict(label=label, decided=decided_state(float(before), float(after)), played_rank=row["played_rank"],
                    played_san=row["played_san"], mate_before=row["mate_before"], mate_after=row["mate_after"])
        flag = in_best_set(float(row["drop"] or 0.0), **args)
        if not flag and label == "ok" and (row["played_rank"] or 0) > 1 and facts is not None and ply <= facts.n:
            board = facts.boards[ply - 1]
            found = cache.get(cache.pos_key(board), row["engine_id"], row["budget_key"], "", my_color=board.turn)
            if found is not None:
                flag = in_best_set(float(row["drop"] or 0.0), **args, best_set=best_set_sans(found.multipv))
        out[ply] = flag
    return out


def _book_plies(game: dict) -> list[dict | None]:
    """Book info for each of the game's first plies (up to the book's max ply); index = ply - 1."""
    try:
        start = start_board_of(game)
        if not is_standard_board(start):
            return []
        boards, _ = replay_plies(plies_of(game)[:get_book().max_ply], start)
    except Exception:  # noqa: BLE001 - book marks are extra; the judgement list is still returned
        log.warning("Could not decide book moves: %s", game.get("id"), exc_info=True)
        return []
    return game_book(boards, standard_start=True)


def _claimer_before(rows: list[dict], ply: int, engine_id: str | None) -> float | None:
    """The before-move score (mover's view) of the move that claimed the draw: that ply's row as `/judgements` shows
    it (chosen among all the game's `rows`); None without one or when it has no score."""
    best = preferred_rows(rows, key=lambda row: row["ply"], engine_id=engine_id).get(ply)
    return None if best is None or best["score_before"] is None else float(best["score_before"])


class ImportPgnBody(BaseModel):
    pgn: str = Field(min_length=1)


@router.post("/games/import/pgn")
async def import_pgn_route(body: ImportPgnBody) -> dict:
    """One pasted PGN game (finished games only). `PgnError` carries a message key; any other `ValueError` becomes
    `error.pgn_invalid.empty` rather than leaking a raw English sentence."""
    if len(body.pgn) > MAX_PGN_CHARS:
        raise ApiError("pgn_too_large", "error.pgn_too_large", params={"max_kb": MAX_PGN_CHARS // 1000},
                       status=413, detail=len(body.pgn))
    try:
        return await db_run(import_pgn_response, body.pgn)
    except PgnError as exc:
        raise bad_request("pgn_invalid", exc.key, params=exc.params) from exc
    except ValueError as exc:
        log.warning("Unexpected error in PGN paste.", exc_info=True)
        raise bad_request("pgn_invalid", "error.pgn_invalid.empty") from exc


__all__ = ["router", "encode_cursor", "decode_cursor"]

"""Rejudges stored judgements at startup (`api/app.py` lifespan) without the engine: legacy win-chance rows, the
best-set rule, opening theory and the plies of a draw-rule ending (the claim and the draw caps). Every pass is idempotent; `meta` markers skip the
book, claimed-draw and allowed-draw passes once done, and a bumped `*_VERSION` or a changed book index reruns them.
Positions missing from the `evals` cache fall back to the stored score."""
from __future__ import annotations

import json
import logging
import math
import time
from typing import Any

import chess

from .. import db
from ..analysis import cache
from ..analysis.book import get_book, game_book, is_standard_board
from ..analysis.chessutil import replay_plies
from ..analysis.gamefacts import MOVER, binds_allowed_draw_cap, capped_value, game_facts
from ..analysis.severity import THRESHOLDS, Judgement, judge, pawns_from_cp_mate
from ..gamedb import fetch_game_row
from ..importers import plies_of, start_board_of
from .runner import JUDGEMENT_SQL, _judgement_row, unjudged_row, verdict_row

log = logging.getLogger(__name__)

LEGACY_WC_SCALE = 0.00368208
"""Slope k of the old win-chance curve `wc = 2/(1+exp(-k·cp)) - 1`; used only to invert it."""

LEGACY_MATE_WC = 0.99
"""|wc| at or above this was a mate on the old scale (cp ±1000 gives only 0.951)."""

PENDING_SQL = (
    "SELECT game_id, ply, engine_id, budget_key, wc_before, wc_after, label, best_san, played_san, "
    "played_rank, ok_moves_json FROM judgements "
    "WHERE score_before IS NULL AND score_after IS NULL "
    "AND (wc_before IS NOT NULL OR wc_after IS NOT NULL) ORDER BY game_id, ply"
)


LABEL_UPDATE_SQL = ('UPDATE judgements SET label = ?, near_threshold = ? '
                    'WHERE game_id = ? AND ply = ? AND engine_id = ? AND budget_key = ?')

SCORE_UPDATE_SQL = ('UPDATE judgements SET score_after = ?, mate_after = ?, "drop" = ?, label = ?, '
                    'near_threshold = ?, ok_moves_json = ? '
                    'WHERE game_id = ? AND ply = ? AND engine_id = ? AND budget_key = ?')
"""`drop` is a reserved word and needs quotes."""


def _ok_moves(row: dict) -> list[str]:
    """The stored acceptable alternatives (`ok_moves_json`); `[]` if missing or unreadable."""
    try:
        return json.loads(row["ok_moves_json"] or "[]")
    except (TypeError, ValueError):
        return []


def _by_game(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for row in rows:
        out.setdefault(row["game_id"], []).append(row)
    return out


def _row_key(row: dict) -> tuple:
    return (row["game_id"], row["ply"], row["engine_id"], row["budget_key"])


def _draw_update(row: dict, verdict: Judgement) -> tuple | None:
    """`SCORE_UPDATE_SQL` parameters for a rejudged last-two-plies row, or None when nothing changed."""
    new = (round(verdict.score_after, 2), None, round(verdict.drop, 2), verdict.label,
           1 if verdict.near_threshold else 0, json.dumps(verdict.ok_moves, ensure_ascii=False))
    old = (row["score_after"], row["mate_after"], row["drop"], row["label"], row["near_threshold"],
           row["ok_moves_json"])
    return None if new == old else (*new, *_row_key(row))


def _label_update(row: dict, verdict: Judgement) -> tuple | None:
    """`LABEL_UPDATE_SQL` parameters for a rejudged row, or None when label and near-threshold flag are unchanged."""
    near = 1 if verdict.near_threshold else 0
    if verdict.label == row["label"] and near == row["near_threshold"]:
        return None
    return (verdict.label, near, *_row_key(row))


def legacy_wc_to_score(wc: float | None) -> tuple[float | None, int | None]:
    """Old win chance (mover's view) to `(score in pawns, None)`. Former mates become +-10.0 (mate distance unknown)."""
    if wc is None:
        return None, None
    if abs(wc) >= LEGACY_MATE_WC:
        return pawns_from_cp_mate(None, 1 if wc > 0 else -1), None
    cp = -math.log(2 / (wc + 1) - 1) / LEGACY_WC_SCALE
    return pawns_from_cp_mate(int(round(cp)), None), None


def _fallback_row(row: dict, before: tuple[float | None, int | None] | None,
                  after: tuple[float | None, int | None] | None) -> tuple:
    """A ply without cache: judges from the score inverted from the old wc. Old ok_moves etc. stay as they are."""
    score_before, mate_before = before if before is not None else legacy_wc_to_score(row["wc_before"])
    score_after, mate_after = after if after is not None else legacy_wc_to_score(row["wc_after"])
    if score_before is None or score_after is None:
        return unjudged_row(_row_key(row), score_before, score_after, mate_before, mate_after, row["played_san"])
    verdict = judge(score_before, score_after, mate_before=mate_before, mate_after=mate_after,
                    ok_moves=_ok_moves(row), best_san=row["best_san"], played_san=row["played_san"],
                    played_rank=row["played_rank"])
    return verdict_row(_row_key(row), verdict)


DRAW_FINAL_SQL = ("NOT EXISTS (SELECT 1 FROM games g WHERE g.id = judgements.game_id AND g.result = 'draw' "
                  "AND judgements.ply IN (g.plies, g.plies - 1))")
"""Leaves the last two plies of drawn games to `rejudge_claimed_draw` / `rejudge_allowed_draw`: re-ranking them by
MultiPV or theory would turn "the move that drew by repetition" back into `ok` (the engine lacks the move history).
The last two moves of unclaimed draws (agreement etc.) are skipped too; accepted. A draw cap that starts earlier (forced
moves before the claim) is left out per game by `_draw_plies`."""


def _draw_plies(game_id: str, cache_: dict[str, set[int]]) -> set[int]:
    """Plies from the first draw cap to the end of a game ended by a draw rule (`GameFacts.caps`); empty otherwise."""
    if game_id not in cache_:
        out: set[int] = set()
        game = fetch_game_row(game_id)
        if game is not None and game.get("result") == "draw":
            try:
                facts = game_facts(game)
            except Exception:  # noqa: BLE001 - broken moves: nothing to leave out
                facts = None
            if facts is not None and facts.caps:
                out = set(range(max(1, min(start for _side, start in facts.caps)), facts.n + 1))
        cache_[game_id] = out
    return cache_[game_id]

BEST_SET_PENDING_SQL = (
    "SELECT game_id, ply, engine_id, budget_key, score_before, score_after, mate_before, mate_after, label, "
    "near_threshold, best_san, played_san, played_rank, ok_moves_json FROM judgements "
    "WHERE played_rank = 1 AND score_before IS NOT NULL AND score_after IS NOT NULL "
    "AND (label IN ('inaccuracy', 'mistake', 'blunder') OR near_threshold = 1) AND " + DRAW_FINAL_SQL
)


def rejudge_best_set() -> dict[str, int]:
    """Sync. Re-judges stored rows of MultiPV-1 moves with the best-set rule (`severity.in_best_set`); returns
    `{"rows", "changed"}`. No engine or cache."""
    db.init_db()
    pending = db.query(BEST_SET_PENDING_SQL)
    summary = {"rows": len(pending), "changed": 0}
    if not pending:
        return summary
    draws: dict[str, set[int]] = {}
    with db.write() as conn:
        for row in pending:
            if int(row["ply"]) in _draw_plies(row["game_id"], draws):
                continue
            verdict = judge(float(row["score_before"]), float(row["score_after"]),
                            mate_before=row["mate_before"], mate_after=row["mate_after"],
                            best_san=row["best_san"], played_san=row["played_san"], played_rank=row["played_rank"])
            update = _label_update(row, verdict)
            if update is None:
                continue
            conn.execute(LABEL_UPDATE_SQL, update)
            summary["changed"] += 1
    log.info("Fixed MultiPV-1 judgements with the best-set rule: targets %d · changed %d",
             summary["rows"], summary["changed"])
    return summary


def _cached(board: chess.Board, engine_id: str, budget_key: str) -> cache.Analysis | None:
    analysis = cache.get(cache.pos_key(board), engine_id, budget_key, "", my_color=chess.WHITE)
    if analysis is None or not analysis.lines_white:
        return None
    return analysis


def _measured(analysis: cache.Analysis | None, mover: bool) -> tuple[float | None, int | None] | None:
    if analysis is None:
        return None
    pov = analysis.for_color(mover)
    best = pov.best
    return (pov.score, best.mate if best is not None else None)


def _rows_for_game(game_id: str, rows: list[dict]) -> tuple[list[tuple], int]:
    """`(rebuilt rows, number of rows built from the cache alone)`."""
    game = fetch_game_row(game_id)
    facts = None
    standard_start = False
    if game is not None:
        try:
            start = start_board_of(game)
            standard_start = is_standard_board(start)
            facts = game_facts(game, plies_of(game), start)
        except Exception:  # noqa: BLE001 - broken moves: rejudge from the old wc only
            log.warning("Rejudge: could not replay the score: %s", game_id, exc_info=True)
            facts = None
    out: list[tuple] = []
    exact = 0
    for row in rows:
        ply = int(row["ply"])
        if facts is not None and 1 <= ply <= facts.n:
            board_before, move, board_after = facts.boards[ply - 1], facts.moves[ply - 1], facts.boards[ply]
            before = _cached(board_before, row["engine_id"], row["budget_key"])
            # Finished positions (mate, stalemate, claimed draw) have no search; the game facts give the result.
            terminal = facts.is_terminal(ply)
            after = None if terminal else _cached(board_after, row["engine_id"], row["budget_key"])
            if before is not None and (after is not None or terminal):
                out.append(_judgement_row(game_id=game_id, ply=ply, engine_id=row["engine_id"],
                                          budget_key=row["budget_key"], board_before=board_before,
                                          move=move, board_after=board_after, before=before, after=after,
                                          standard_start=standard_start, **facts.judge_rules(ply)))
                exact += 1
                continue
            mover = board_before.turn
            out.append(_fallback_row(row, _measured(before, mover), _measured(after, mover)))
            continue
        out.append(_fallback_row(row, None, None))
    return out, exact


BOOK_PENDING_SQL = (
    "SELECT game_id, ply, engine_id, budget_key, score_before, score_after, mate_before, mate_after, label, "
    "near_threshold, best_san, played_san, played_rank, ok_moves_json FROM judgements "
    "WHERE ply <= ? AND score_before IS NOT NULL AND score_after IS NOT NULL "
    "AND (label = 'inaccuracy' OR (label = 'ok' AND near_threshold = 1 AND \"drop\" < ?)) "
    "AND " + DRAW_FINAL_SQL + " ORDER BY game_id, ply"
)
"""Rows the book rule can change: inaccuracies, and `ok` rows near the 0.5 threshold (drop < 0.5).
`drop` is a reserved word and needs quotes."""


BOOK_REJUDGE_KEY = "rejudge_book"
"""Key in the `meta` table. The value is `book_rejudge_marker()`."""

BOOK_REJUDGE_VERSION = "1"
"""Bump when the book rule (`severity.judge(book=)`, `book.book_move`) changes, so stored rows are rechecked."""


def book_rejudge_marker(book) -> str:
    """Marker that the rejudge finished with this book: `"<rule version>:<book version>"`."""
    return f"{BOOK_REJUDGE_VERSION}:{book.digest}"


def rejudge_book() -> dict[str, Any]:
    """Sync. Applies the opening theory rule to stored judgements; returns `{"games", "rows", "book", "changed",
    "skipped"}`. `rows` are examined, `book` the book moves among them, `changed` the rows whose label or
    `near_threshold` changed; `skipped` means the marker for this book already exists."""
    db.init_db()
    book = get_book()
    summary: dict[str, Any] = {"games": 0, "rows": 0, "book": 0, "changed": 0, "skipped": False}
    if book.max_ply <= 0 or not book.digest:
        return summary                  # no opening data: no book moves, and no marker either
    marker = book_rejudge_marker(book)
    if db.meta_get(BOOK_REJUDGE_KEY) == marker:
        summary["skipped"] = True
        return summary
    pending = db.query(BOOK_PENDING_SQL, (book.max_ply, THRESHOLDS[-1][0]))
    if not pending:
        db.meta_set(BOOK_REJUDGE_KEY, marker)
        return summary
    for game_id, rows in _by_game(pending).items():
        summary["games"] += 1
        summary["rows"] += len(rows)
        game = fetch_game_row(game_id)
        if game is None:
            continue
        try:
            start = start_board_of(game)
            if not is_standard_board(start):
                continue
            last = max(int(row["ply"]) for row in rows)
            boards, _ = replay_plies(plies_of(game)[:last], start)
        except Exception:  # noqa: BLE001 - skip games with broken moves
            log.warning("Opening rejudge: could not replay the score: %s", game_id, exc_info=True)
            continue
        books = game_book(boards, standard_start=True)
        updates = []
        for row in rows:
            ply = int(row["ply"])
            info = books[ply - 1] if 1 <= ply <= len(books) else None
            if info is None:
                continue
            summary["book"] += 1
            verdict = judge(float(row["score_before"]), float(row["score_after"]),
                            mate_before=row["mate_before"], mate_after=row["mate_after"], ok_moves=_ok_moves(row),
                            best_san=row["best_san"], played_san=row["played_san"],
                            played_rank=row["played_rank"], book=info)
            update = _label_update(row, verdict)
            if update is not None:
                updates.append(update)
        if updates:
            with db.write() as conn:
                conn.executemany(LABEL_UPDATE_SQL, updates)
            summary["changed"] += len(updates)
    db.meta_set(BOOK_REJUDGE_KEY, marker)
    log.info("Fixed opening-theory judgements: games %d · targets %d · theory moves %d · changed %d",
             summary["games"], summary["rows"], summary["book"], summary["changed"])
    return summary


CLAIMED_DRAW_KEY = "rejudge_claimed_draw"
"""Key in the `meta` table. The value is `CLAIMED_DRAW_VERSION`."""

CLAIMED_DRAW_VERSION = "1"
"""Bump when the claimed-draw rule (`severity.judge(draw_rule=)`, `chessutil.claimed_draw_rule`) changes."""

CLAIMED_DRAW_ROWS_SQL = (
    "SELECT j.game_id, j.ply, j.engine_id, j.budget_key, j.score_before, j.score_after, j.mate_before, "
    "j.mate_after, j.\"drop\", j.label, j.near_threshold, j.best_san, j.played_san, j.played_rank, j.ok_moves_json "
    "FROM judgements j JOIN games g ON g.id = j.game_id "
    "WHERE g.result = 'draw' AND j.ply = g.plies AND j.score_before IS NOT NULL ORDER BY j.game_id"
)
"""Last-ply rows (with scores) of drawn games. Whether the draw was claimed is checked per game by replaying it."""


def rejudge_claimed_draw() -> dict[str, Any]:
    """Sync. Rejudges the last move of games ending in a claimed draw; returns `{"games", "rows", "claimed", "changed",
    "skipped"}`. Needed because python-chess ends games only at fivefold/75 moves, so the engine measured that
    position as a normal one. Calls `judge(score_before, 0.0, draw_rule=)`, no engine."""
    db.init_db()
    summary: dict[str, Any] = {"games": 0, "rows": 0, "claimed": 0, "changed": 0, "skipped": False}
    if db.meta_get(CLAIMED_DRAW_KEY) == CLAIMED_DRAW_VERSION:
        summary["skipped"] = True
        return summary
    for game_id, rows in _by_game(db.query(CLAIMED_DRAW_ROWS_SQL)).items():
        summary["games"] += 1
        summary["rows"] += len(rows)
        game = fetch_game_row(game_id)
        if game is None:
            continue
        try:
            facts = game_facts(game)
        except Exception:  # noqa: BLE001 - skip games with broken moves
            log.warning("Claimed-draw rejudge: could not replay the score: %s", game_id, exc_info=True)
            continue
        # A forced last move is not judged by the claimed-draw rule (`rejudge_allowed_draw` judges it).
        rule = facts.draw_rule if facts.claimed else None
        if rule is None:
            continue
        updates = []
        for row in rows:
            summary["claimed"] += 1
            verdict = judge(float(row["score_before"]), 0.0, mate_before=row["mate_before"], ok_moves=_ok_moves(row),
                            best_san=row["best_san"], played_san=row["played_san"],
                            played_rank=row["played_rank"], draw_rule=rule)
            update = _draw_update(row, verdict)
            if update is not None:
                updates.append(update)
        if updates:
            with db.write() as conn:
                conn.executemany(SCORE_UPDATE_SQL, updates)
            summary["changed"] += len(updates)
    db.meta_set(CLAIMED_DRAW_KEY, CLAIMED_DRAW_VERSION)
    log.info("Rejudged last moves ending in a claimed draw: games %d · rows %d · claimed draws %d · changed %d",
             summary["games"], summary["rows"], summary["claimed"], summary["changed"])
    return summary


ALLOWED_DRAW_KEY = "rejudge_allowed_draw"
"""Key in the `meta` table. The value is `ALLOWED_DRAW_VERSION`."""

ALLOWED_DRAW_VERSION = "2"
"""Bump when the rule for the draw caps (`gamefacts.GameFacts.caps` / `judge_rules`, `severity.judge(allowed_draw=)`)
changes."""

ALLOWED_DRAW_ROWS_SQL = (
    "SELECT j.game_id, j.ply, j.engine_id, j.budget_key, j.score_before, j.score_after, j.mate_before, "
    "j.mate_after, j.\"drop\", j.label, j.near_threshold, j.best_san, j.played_san, j.played_rank, j.ok_moves_json, "
    "n.score_before AS next_before "
    "FROM judgements j JOIN games g ON g.id = j.game_id "
    "LEFT JOIN judgements n ON n.game_id = j.game_id AND n.ply = j.ply + 1 AND n.engine_id = j.engine_id "
    "AND n.budget_key = j.budget_key "
    "WHERE g.result = 'draw' AND j.ply >= 1 AND j.score_before IS NOT NULL AND j.score_after IS NOT NULL "
    "ORDER BY j.game_id, j.ply"
)
"""Rows (with scores) of drawn games, plus the before-move score (`next_before`) of the next ply's row with the same
engine and budget. Which plies a draw cap covers is decided per game from the game facts."""

DRAW_CAP_UPDATE_SQL = ('UPDATE judgements SET score_before = ?, mate_before = ?, score_after = ?, mate_after = ?, '
                       '"drop" = ?, label = ?, near_threshold = ?, ok_moves_json = ? '
                       'WHERE game_id = ? AND ply = ? AND engine_id = ? AND budget_key = ?')


def _draw_cap_verdict(row: dict, rules: dict, last: bool) -> tuple[Judgement, bool]:
    """`(verdict, capped)` of one row under the game facts' draw caps, from its stored scores (older rows hold engine
    values; capping twice changes nothing). `capped`: the mover's own cap changed the after-move value."""
    before, mate_before = float(row["score_before"]), row["mate_before"]
    if rules["cap_before"]:
        before, mate_before = capped_value(before, mate_before, rules["cap_before"])
    common = dict(mate_before=mate_before, ok_moves=_ok_moves(row), best_san=row["best_san"],
                  played_san=row["played_san"], played_rank=row["played_rank"])
    if last:
        rule = None if rules["claim_forced"] else rules["draw_rule"]
        return judge(before, 0.0, mate_after=None if rule else row["mate_after"], draw_rule=rule, **common), False
    after, mate_after = float(row["score_after"]), row["mate_after"]
    # The engine's value after the move: a stored 0.0 may already be capped, so the next ply's before-move score
    # (an engine value in older rows) stands in for it.
    raw = after if after != 0.0 or row["next_before"] is None else -float(row["next_before"])
    sides = set(rules["cap_after"])
    capped = bool(rules["allowed_draw"]) and MOVER in sides and binds_allowed_draw_cap(raw)
    if sides:
        after, mate_after = capped_value(raw if capped else after, mate_after, sides)
    return judge(before, after, mate_after=mate_after, allowed_draw=rules["allowed_draw"] if capped else None,
                 **common), capped


def rejudge_allowed_draw() -> dict[str, Any]:
    """Sync. Rejudges the plies of a draw-rule ending under the draw caps (`GameFacts.judge_rules`): the move that
    allowed the draw (the side's last move with another legal choice) and every move after it, from the stored scores.
    Returns `{"games", "rows", "capped", "changed", "skipped", "seconds"}`; `capped` rows had an after-move engine value
    above 0 at a cap's first ply. No engine or cache."""
    t0 = time.perf_counter()
    db.init_db()
    summary: dict[str, Any] = {"games": 0, "rows": 0, "capped": 0, "changed": 0, "skipped": False, "seconds": 0.0}
    if db.meta_get(ALLOWED_DRAW_KEY) == ALLOWED_DRAW_VERSION:
        summary["skipped"] = True
        return summary
    for game_id, rows in _by_game(db.query(ALLOWED_DRAW_ROWS_SQL)).items():
        game = fetch_game_row(game_id)
        if game is None:
            continue
        try:
            facts = game_facts(game)
        except Exception:  # noqa: BLE001 - skip games with broken moves
            log.warning("Allowed-draw rejudge: could not replay the score: %s", game_id, exc_info=True)
            continue
        if not facts.caps:
            continue
        first = max(1, min(start for _side, start in facts.caps))
        # A claim by choice (ply n) is `rejudge_claimed_draw`'s.
        rows = [row for row in rows if first <= int(row["ply"]) <= facts.n
                and (int(row["ply"]) < facts.n or not facts.claimed)]
        summary["games"] += 1
        summary["rows"] += len(rows)
        updates = []
        for row in rows:
            ply = int(row["ply"])
            rules = facts.judge_rules(ply)
            verdict, capped = _draw_cap_verdict(row, rules, ply == facts.n)
            if (ply < facts.n and not capped and not rules["cap_before"]
                    and set(rules["cap_after"]) <= {MOVER}):
                continue                    # the cap does not bind: the engine's judgement stands
            summary["capped"] += capped
            new = (round(verdict.score_before, 2), verdict.mate_before, round(verdict.score_after, 2),
                   verdict.mate_after, round(verdict.drop, 2), verdict.label, 1 if verdict.near_threshold else 0,
                   json.dumps(verdict.ok_moves, ensure_ascii=False))
            old = (row["score_before"], row["mate_before"], row["score_after"], row["mate_after"], row["drop"],
                   row["label"], row["near_threshold"], row["ok_moves_json"])
            if new != old:
                updates.append((*new, *_row_key(row)))
        if updates:
            with db.write() as conn:
                conn.executemany(DRAW_CAP_UPDATE_SQL, updates)
            summary["changed"] += len(updates)
    db.meta_set(ALLOWED_DRAW_KEY, ALLOWED_DRAW_VERSION)
    summary["seconds"] = round(time.perf_counter() - t0, 3)
    log.info("Rejudged moves under the draw caps: games %d · rows %d · capped %d · changed %d (%.3f s)",
             summary["games"], summary["rows"], summary["capped"], summary["changed"], summary["seconds"])
    return summary


def rejudge_legacy() -> dict[str, Any]:
    """Sync. Turns old win-chance judgements into score judgements; returns `{"games", "rows", "from_cache",
    "changed"}`. Rows are rebuilt from the `evals` cache where possible, else from the inverted wc (about 1 cp off).
    One game per transaction. Cheap without targets, so it runs at every startup."""
    db.init_db()               # `db._migrate` (ADDED_COLUMNS) adds the score columns
    pending = db.query(PENDING_SQL)
    summary = {"games": 0, "rows": 0, "from_cache": 0, "changed": 0}
    if not pending:
        return summary
    for game_id, rows in _by_game(pending).items():
        new_rows, exact = _rows_for_game(game_id, rows)
        old_labels = {(r["ply"], r["engine_id"], r["budget_key"]): r["label"] for r in rows}
        with db.write() as conn:
            for new in new_rows:
                # INSERT OR REPLACE drops the old wc columns, so the row is not picked up again.
                conn.execute(JUDGEMENT_SQL, new)
        summary["games"] += 1
        summary["rows"] += len(new_rows)
        summary["from_cache"] += exact
        summary["changed"] += sum(1 for new in new_rows
                                  if old_labels.get((new[1], new[2], new[3])) != new[9])
    log.info("Rejudged old win-chance judgements as scores: games %d · rows %d (cache %d) · labels changed %d",
             summary["games"], summary["rows"], summary["from_cache"], summary["changed"])
    return summary


__all__ = ["rejudge_legacy", "rejudge_best_set", "rejudge_book", "rejudge_claimed_draw", "rejudge_allowed_draw",
           "legacy_wc_to_score",
           "LEGACY_WC_SCALE"]

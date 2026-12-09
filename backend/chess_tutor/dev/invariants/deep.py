"""Playstyle deep rows (`style_deep`) against the report built from them (`/style/deep/report`)."""
from __future__ import annotations

from collections import Counter

from ... import db
from ...analysis.severity import BAD_LABELS as ERROR_LABELS
from . import Result, invariant
from .corpus import Corpus


def _current_rows(time_class: str, version: int, budget_key: str) -> tuple[set[str], list[dict]]:
    """Games the report should count and their rows, by a plain query (current version marker, same owner colour,
    rated, finished, analysable, this time class)."""
    games = {r["game_id"] for r in db.query(
        "SELECT m.game_id FROM style_deep_games m JOIN games g ON g.id = m.game_id "
        "WHERE m.version = ? AND m.budget_key = ? AND m.my_color IS g.my_color AND g.time_class = ? AND g.rated = 1 "
        "AND g.my_color IS NOT NULL AND g.analyzable = 1 AND g.result IS NOT NULL", (version, budget_key, time_class))}
    rows = [r for r in db.query("SELECT game_id, label, version FROM style_deep WHERE budget_key = ?", (budget_key,))
            if r["game_id"] in games]
    return games, rows


def _time_classes(budget_key: str) -> list[str]:
    return [r["time_class"] for r in db.query(
        "SELECT DISTINCT g.time_class FROM style_deep_games m JOIN games g ON g.id = m.game_id "
        "WHERE m.budget_key = ? AND g.time_class IS NOT NULL ORDER BY 1", (budget_key,))]


@invariant("D1", "deep_rows_current_or_excluded",
           "A deep row counts in the report only at the current STYLE_DEEP_VERSION: a game marked current has only "
           "current rows (as many as its marker says), and stale games are left out of the report.",
           blocking=True, group="deep")
def deep_rows_current_or_excluded(corpus: Corpus) -> Result:
    from ...style import deep

    res = Result()
    version, budget_key = deep.STYLE_DEEP_VERSION, deep.budget().key
    rows_by_game: dict[str, Counter] = {}
    for r in db.query("SELECT game_id, version FROM style_deep WHERE budget_key = ?", (budget_key,)):
        rows_by_game.setdefault(r["game_id"], Counter())[r["version"]] += 1
    for marker in db.query("SELECT game_id, version, moves FROM style_deep_games WHERE budget_key = ?", (budget_key,)):
        versions = rows_by_game.get(marker["game_id"], Counter())
        if marker["version"] != version:
            res.count("stale games")
            res.count("stale rows", sum(versions.values()))
            continue
        ok = set(versions) <= {version} and sum(versions.values()) == (marker["moves"] or 0)
        res.check(ok, marker["game_id"], "current marker with stale or missing rows", ply=0, side="me",
                  rows=sum(versions.values()), marker_moves=marker["moves"])
    for tc in _time_classes(budget_key):
        report = deep.load_games(tc, budget_key)
        reported = {g["game_id"] for g in report}
        games, _rows = _current_rows(tc, version, budget_key)
        res.check(reported == games, None, f"report games ({tc})", ply=0, side="-", report=len(reported),
                  current=len(games))
    return res


@invariant("D2", "deep_aggregates_sum_rows",
           "The deep report's counts (games, judged moves, unjudged, failed, errors and each label) equal the sums of "
           "the current rows, counted here with a plain query.",
           blocking=True, group="deep")
def deep_aggregates_sum_rows(corpus: Corpus) -> Result:
    from ...api.style_deep import _report
    from ...style import deep

    res = Result()
    version, budget_key = deep.STYLE_DEEP_VERSION, deep.budget().key
    for tc in _time_classes(budget_key):
        report = _report(tc)
        games, rows = _current_rows(tc, version, budget_key)
        if not games:
            res.check(not report.get("available"), None, f"empty report ({tc})", ply=0, side="-")
            continue
        labels = Counter(r["label"] for r in rows)
        want = {
            "games": len(games),
            "moves": sum(n for label, n in labels.items() if label not in (None, "unjudged")),
            "unjudged": labels.get("unjudged", 0),
            "failed": labels.get(None, 0),
            "errors": sum(labels.get(lab, 0) for lab in ERROR_LABELS),
        }
        got = {key: report.get(key) for key in want}
        for lab in ERROR_LABELS:
            want[f"label:{lab}"] = labels.get(lab, 0)
            got[f"label:{lab}"] = ((report.get("labels") or {}).get(lab) or {}).get("k")
        for key in want:
            res.check(want[key] == got[key], None, f"{tc} {key}", ply=0, side="-", report=got[key], rows=want[key])
    return res


__all__: list[str] = []

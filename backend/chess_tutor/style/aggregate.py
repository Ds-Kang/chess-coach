"""Feature list → playstyle report; pure functions (no DB, engine or clock). A record is `{game_id, end_time, time_class,
rated, features}` (`extract.extract_game`). Scope: my rated, finished, standard-start games in live time classes (bullet,
blitz, rapid), never mixed across classes. Verdicts compare me with the opponents of the same games (thresholds in `rules`).
Habit and subtype details are descriptive; they are not used for verdicts (correlation, not cause)."""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Sequence

from . import rules
from .extract import PHASES, SUBTYPE_KINDS, SUBTYPES
from .stats import diff_z, mean_diff_ci, median, median_ci, paired_z, ratio_ci, relative, two_prop_z, wilson

RESULTS_SCORE = {"win": 1.0, "draw": 0.5, "loss": 0.0}

BAD, GOOD, NEUTRAL = "bad", "good", "neutral"

METRICS: tuple[tuple[str, str, str, str], ...] = (
    ("timeout_loss", "time", "share", BAD),
    ("time_trouble", "time", "share", BAD),
    ("score_in_tt", "time", "score", GOOD),
    ("score_in_tt_not_behind", "time", "score", GOOD),
    ("opening_clock_share", "time", "share", NEUTRAL),
    ("seconds_by_phase", "time", "seconds", NEUTRAL),
    ("hang_episodes", "tactics", "per100", BAD),
    ("material_loss", "tactics", "per100", BAD),
    ("missed_capture", "tactics", "per100", BAD),
    ("missed_mate1", "tactics", "share", BAD),
    ("allowed_mate1", "tactics", "per100", BAD),
    ("conversion", "conversion", "share", GOOD),
    ("comeback", "conversion", "share", GOOD),
    ("conversion_leaks", "conversion", "count", NEUTRAL),
    ("castled", "habits", "share", GOOD),
    ("kingside_pawn_push_after_castle", "habits", "share", BAD),
    ("uncastled_open_center", "habits", "share", BAD),
)
"""(key, family, unit, direction). Bad-habit metrics are a weakness when mine is higher, good ones a strength, neutral ones
descriptive. The order is the response order and the last highlight tie-breaker."""

METRIC_KEYS = tuple(m[0] for m in METRICS)
_SPEC = {m[0]: m for m in METRICS}

EXAMPLE_KIND = {
    "hang_episodes": "hang", "material_loss": "material_loss", "missed_capture": "missed_capture",
    "missed_mate1": "missed_mate1", "allowed_mate1": "allowed_mate1",
    "kingside_pawn_push_after_castle": "kingside_pawn_push", "uncastled_open_center": "uncastled_open_center",
}
"""Metric → example event kind (`extract.EVENT_KINDS`); subtype examples (`extract.SUBTYPE_KINDS`) come from
`detail.subtypes`."""

SUBTYPE_FIELD = {"hang_episodes": "hang_subtypes", "material_loss": "material_loss_subtypes"}
"""Metric → feature field holding the subtype counts."""

UNAVOIDABLE = {"hang_episodes": "hang_unavoidable", "material_loss": "material_loss_unavoidable",
               "allowed_mate1": "allowed_mate1_forced"}
"""Metric → feature field counting unavoidable moves; only reported as `detail.unavoidable`."""

PERIOD_KEYS = ("timeout_loss", "time_trouble", "score_in_tt", "opening_clock_share", "hang_episodes",
               "material_loss", "missed_capture", "missed_mate1", "allowed_mate1", "conversion", "comeback",
               "castled")
"""Metrics carried in every period window (those whose value is a single number)."""

CHANGE_KEYS = ("timeout_loss", "time_trouble", "hang_episodes", "material_loss", "missed_capture",
               "missed_mate1", "allowed_mate1", "conversion", "castled")
"""Metrics tested for change: those that passed a placebo test (more tests mean more chance findings)."""

HIGHLIGHT_THEMES = {
    "score_in_tt": "tt_score", "score_in_tt_not_behind": "tt_score",
    "hang_episodes": "material", "material_loss": "material",
    "castled": "castle", "uncastled_open_center": "castle",
}
"""Metric groups whose highlights carry only one card (the same fact is not told twice): both scores after time trouble,
both moves that gave up a piece, both about castling. The two habits are not in `PERIOD_KEYS`/`CHANGE_KEYS`: they did
not pass the change rule's placebo test."""


# Scope

def eligible(record: dict) -> bool:
    """Whether the game goes into the report: rated only (an unrated pool can fake improvement), live time classes only
    (daily clocks refill every move), no failed rows."""
    features = record.get("features") or {}
    return (bool(record.get("rated"))
            and record.get("time_class") in rules.TIME_CLASSES
            and not features.get("error")
            and bool(features.get("standard"))
            and features.get("result") in RESULTS_SCORE
            and "sides" in features)


def class_games(records: Iterable[dict], time_class: str) -> list[dict]:
    """Report games of one time class, by end time (ties by game_id: deterministic)."""
    games = [r for r in records if r.get("time_class") == time_class and eligible(r)]
    games.sort(key=lambda r: (r.get("end_time") or 0, r.get("game_id") or ""))
    return games


def available_classes(records: Iterable[dict]) -> list[dict]:
    counts = Counter(r["time_class"] for r in records if eligible(r))
    return [{"time_class": tc, "games": counts.get(tc, 0), "available": counts.get(tc, 0) >= rules.MIN_GAMES}
            for tc in rules.TIME_CLASSES]


# Values one side saw in one game

def _score(features: dict, side: str) -> float:
    mine = RESULTS_SCORE[features["result"]]
    return mine if side == "me" else 1.0 - mine


def _expected(features: dict) -> float | None:
    """My expected score 1 / (1 + 10^((opponent − me)/400)). None without ratings."""
    me, opp = features.get("my_rating"), features.get("opp_rating")
    if me is None or opp is None:
        return None
    return 1.0 / (1.0 + 10 ** ((opp - me) / 400))


def _residual(features: dict, side: str) -> float | None:
    """This side's score − its rating-expected score. None without ratings."""
    expected = _expected(features)
    if expected is None:
        return None
    return _score(features, side) - (expected if side == "me" else 1.0 - expected)


def _lost_on_time(features: dict, side: str) -> bool:
    lost = "loss" if side == "me" else "win"
    return features["result"] == lost and features.get("termination") == "timeout"


def _ahead(features: dict, side: str) -> bool:
    """Whether this side held +3 or more for 3 plies."""
    return features.get("lead_index" if side == "me" else "deficit_index") is not None


def _behind(features: dict, side: str) -> bool:
    return features.get("deficit_index" if side == "me" else "lead_index") is not None


# Metric computation (one side, one set of games)

def _share(k: float, n: int) -> dict:
    w = wilson(k, n)
    if w is None:
        return {"value": None, "ci": None, "k": k, "n": n}
    return {"value": w[0], "ci": [w[1], w[2]], "k": k, "n": n}


def _rate(games: Sequence[dict], side: str, counter: str) -> dict:
    xs = [g["features"]["sides"][side][counter] for g in games]
    ms = [g["features"]["sides"][side]["moves"] for g in games]
    est = ratio_ci(xs, ms)
    events, moves = sum(xs), sum(ms)
    if est is None:
        return {"value": None, "ci": None, "k": events, "n": moves, "se": None}
    r, lo, hi, se = est
    return {"value": r * 100, "ci": [lo * 100, hi * 100], "k": events, "n": moves, "se": se * 100}


def _subtypes(games: Sequence[dict], side: str, field: str) -> dict:
    """`{k, share, ci}` per subtype and the total `n`; the interval only when n ≥ `rules.SUBTYPE_MIN_N`."""
    counts = {sub: 0 for sub in SUBTYPES}
    for g in games:
        for sub, k in (g["features"]["sides"][side].get(field) or {}).items():
            counts[sub] = counts.get(sub, 0) + k
    total = sum(counts.values())
    out: dict[str, Any] = {"n": total}
    for sub in SUBTYPES:
        w = wilson(counts[sub], total)
        out[sub] = {"k": counts[sub], "share": w[0] if w else None,
                    "ci": [w[1], w[2]] if w and total >= rules.SUBTYPE_MIN_N else None}
    return out


def _group_diff(flagged: Sequence[float], other: Sequence[float]) -> dict:
    """Means of flagged vs unflagged games and their difference (Welch interval), only when both have at least
    `HABIT_MIN_N`."""
    est = mean_diff_ci(flagged, other) if min(len(flagged), len(other)) >= rules.HABIT_MIN_N else None
    return {
        "flagged": {"n": len(flagged), "mean": sum(flagged) / len(flagged) if flagged else None},
        "unflagged": {"n": len(other), "mean": sum(other) / len(other) if other else None},
        "diff": est[0] if est else None,
        "ci": [est[1], est[2]] if est else None,
    }


def _habit(games: Sequence[dict], side: str, field: str) -> tuple[list[dict], list[dict]]:
    """Splits the games where the habit could be measured into (flagged, unflagged)."""
    flagged, other = [], []
    for g in games:
        value = g["features"]["sides"][side].get(field)
        if value is not None:
            (flagged if value["flag"] else other).append(g)
    return flagged, other


def side_metric(key: str, games: Sequence[dict], side: str) -> dict:
    """One metric for one side (`me`/`opp`). `{value, ci, k, n, ...}` (k = numerator, n = denominator)."""
    if key == "timeout_loss":
        return _share(sum(_lost_on_time(g["features"], side) for g in games), len(games))
    if key == "time_trouble":
        clocked = [g for g in games if g["features"].get("base") and g["features"]["sides"][side]["clock_moves"]]
        return _share(sum(g["features"]["sides"][side]["tt"] is not None for g in clocked), len(clocked))
    if key in ("score_in_tt", "score_in_tt_not_behind"):
        chosen = []
        for g in games:
            tt = g["features"]["sides"][side]["tt"]
            if tt is None or (key == "score_in_tt_not_behind" and tt["balance"] < 0):
                continue
            chosen.append(_score(g["features"], side))
        return _share(sum(chosen), len(chosen))
    if key == "opening_clock_share":
        values = [g["features"]["sides"][side]["opening_clock_share"] for g in games]
        values = [v for v in values if v is not None]
        est = median_ci(values)
        if est is None:
            return {"value": None, "ci": None, "k": None, "n": 0}
        return {"value": est[0], "ci": [est[1], est[2]], "k": None, "n": len(values)}
    if key == "seconds_by_phase":
        pooled = {phase: [] for phase in PHASES}
        for g in games:
            for phase in PHASES:
                pooled[phase].extend(g["features"]["sides"][side]["seconds"][phase])
        return {"value": {phase: median(v) for phase, v in pooled.items()}, "ci": None, "k": None,
                "n": sum(len(v) for v in pooled.values())}
    if key in ("hang_episodes", "material_loss", "allowed_mate1"):
        counter = "hang" if key == "hang_episodes" else key
        out = _rate(games, side, counter)
        # Unavoidable ones (every legal move gives the same result) are counted, not put in the rate.
        extra = UNAVOIDABLE[key]
        out["detail"] = {"unavoidable": sum(g["features"]["sides"][side].get(extra, 0) for g in games)}
        if key in SUBTYPE_FIELD:
            out["detail"]["subtypes"] = _subtypes(games, side, SUBTYPE_FIELD[key])
        return out
    if key == "missed_capture":
        out = _rate(games, side, key)
        # Games already at +5 or more: counted, not put in the rate.
        out["detail"] = {"decided": sum(g["features"]["sides"][side].get("missed_capture_decided", 0) for g in games)}
        return out
    if key == "missed_mate1":
        k = sum(g["features"]["sides"][side]["missed_mate1"] for g in games)
        n = sum(g["features"]["sides"][side]["mate1_chances"] for g in games)
        return _share(k, n)
    if key == "conversion":
        ahead = [g for g in games if _ahead(g["features"], side)]
        return _share(sum(_score(g["features"], side) == 1.0 for g in ahead), len(ahead))
    if key == "comeback":
        behind = [g for g in games if _behind(g["features"], side)]
        return _share(sum(_score(g["features"], side) > 0.0 for g in behind), len(behind))
    if key == "conversion_leaks":
        ahead = [g for g in games if _ahead(g["features"], side)]
        leaks = Counter(g["features"].get("termination") or "unknown"
                        for g in ahead if _score(g["features"], side) < 1.0)
        return {"value": dict(sorted(leaks.items(), key=lambda kv: (-kv[1], kv[0]))), "ci": None,
                "k": sum(leaks.values()), "n": len(ahead)}
    if key == "castled":
        long_games = [g for g in games if g["features"]["plies"] >= rules.CASTLE_MIN_PLIES]
        castles = [g["features"]["sides"][side]["castle"] for g in long_games]
        out = _share(sum(c is not None for c in castles), len(long_games))
        done = [c for c in castles if c is not None]
        out["detail"] = {
            "kingside": (sum(c["side"] == "K" for c in done) / len(done)) if done else None,
            "median_move": median([(c["ply"] + 1) // 2 for c in done]),
        }
        return out
    if key == "kingside_pawn_push_after_castle":
        # Games lasting 10 moves after short castling where the f/g pawn was pushed; detail: score − rating expectation.
        flagged, other = _habit(games, side, "kingside_push")
        out = _share(len(flagged), len(flagged) + len(other))
        resid = [[r for r in (_residual(g["features"], side) for g in group) if r is not None]
                 for group in (flagged, other)]
        out["detail"] = {"outcome": _group_diff(resid[0], resid[1])}
        return out
    if key == "uncastled_open_center":
        # After move 12: not castled, centre open, opponent queen on; detail: share losing 2+ material within 10 moves.
        flagged, other = _habit(games, side, "open_center")
        out = _share(len(flagged), len(flagged) + len(other))
        losses = [[1.0 if g["features"]["sides"][side]["open_center"]["loss"] else 0.0 for g in group]
                  for group in (flagged, other)]
        out["detail"] = {"loss": _group_diff(losses[0], losses[1])}
        return out
    raise KeyError(key)


def compare_z(key: str, a: dict, b: dict) -> float | None:
    """z of b − a with the test that fits the unit; None for descriptive metrics."""
    unit = _SPEC[key][2]
    if a.get("value") is None or b.get("value") is None:
        return None
    if unit == "per100":
        return diff_z(a["value"], a["se"] or 0.0, b["value"], b["se"] or 0.0)
    if unit in ("share", "score") and key != "opening_clock_share":
        return two_prop_z(a["k"], a["n"], b["k"], b["n"])
    return None


def _verdict(key: str, z: float | None, rel: float | None, mine: float | None, opp: float | None) -> str:
    direction = _SPEC[key][3]
    if direction == NEUTRAL or z is None or mine is None or opp is None:
        return "neutral"
    big_gap = rel is None or abs(rel) >= rules.VERDICT_REL      # None = the opponent is 0 but I am not
    if abs(z) < rules.VERDICT_Z or not big_gap:
        return "neutral"
    higher = mine > opp
    return "weakness" if higher == (direction == BAD) else "strength"


def _round(value: Any, digits: int) -> Any:
    if value is None:
        return None
    if isinstance(value, dict):
        return {k: _round(v, digits) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_round(v, digits) for v in value]
    if isinstance(value, float):
        return round(value, digits)
    return value


_DIGITS = {"share": 4, "score": 4, "per100": 3, "seconds": 1, "count": 0}


def metric_row(key: str, games: Sequence[dict]) -> dict:
    """One entry of the response's `metrics[]` (me + the opponents in the same games + verdict)."""
    _key, family, unit, _direction = _SPEC[key]
    mine = side_metric(key, games, "me")
    opp = side_metric(key, games, "opp")
    if key == "opening_clock_share":
        pairs = [(g["features"]["sides"]["me"]["opening_clock_share"],
                  g["features"]["sides"]["opp"]["opening_clock_share"]) for g in games]
        z = paired_z([a - b for a, b in pairs if a is not None and b is not None])
    else:
        z = compare_z(key, opp, mine)
    scalar = isinstance(mine.get("value"), (int, float)) and isinstance(opp.get("value"), (int, float))
    rel = relative(mine["value"], opp["value"]) if scalar else None
    digits = _DIGITS[unit]
    row = {
        "key": key, "family": family, "unit": unit,
        "value": _round(mine["value"], digits), "ci": _round(mine["ci"], digits),
        "n": mine["n"], "events": mine["k"] if unit != "score" else mine["n"],
        "opp": {"value": _round(opp["value"], digits), "ci": _round(opp["ci"], digits), "n": opp["n"]},
        "gap_z": _round(z, 2), "rel": _round(rel, 3),
        "verdict": _verdict(key, z, rel, mine["value"] if scalar else None, opp["value"] if scalar else None),
        "has_examples": key in EXAMPLE_KIND and bool(mine["k"]),
    }
    if "detail" in mine:
        row["detail"] = _round(mine["detail"], 3)
        row["opp"]["detail"] = _round(opp["detail"], 3)
    return row


# Periods and changes

def windows(games: Sequence[dict], size: int) -> list[list[dict]]:
    """`size` games at a time from the most recent game; an oldest remainder under half a window joins the next one.
    Oldest first."""
    out: list[list[dict]] = []
    end = len(games)
    while end > 0:
        start = max(0, end - size)
        out.append(list(games[start:end]))
        end = start
    out.reverse()
    if len(out) >= 2 and len(out[0]) < size and len(out[0]) * 2 < size:
        out[1] = out[0] + out[1]
        out.pop(0)
    return out


def _median_rating(games: Sequence[dict]) -> float | None:
    return median([g["features"]["my_rating"] for g in games if g["features"].get("my_rating") is not None])


def period_row(games: Sequence[dict]) -> dict:
    metrics = {}
    for key in PERIOD_KEYS:
        mine = side_metric(key, games, "me")
        digits = _DIGITS[_SPEC[key][2]]
        metrics[key] = {"value": _round(mine["value"], digits), "ci": _round(mine["ci"], digits)}
    return {"from": games[0].get("end_time"), "to": games[-1].get("end_time"), "n": len(games),
            "median_rating": _median_rating(games), "metrics": metrics}


def _gap(key: str, games: Sequence[dict]) -> float | None:
    mine, opp = side_metric(key, games, "me")["value"], side_metric(key, games, "opp")["value"]
    if mine is None or opp is None:
        return None
    return mine - opp


def change_rows(games: Sequence[dict], size: int) -> list[dict]:
    """Recent window vs all earlier games of the class (none if the earlier set is smaller than one window). A finding
    needs |z|, relative change and event minimums (`rules.CHANGE_*`); a watch only |z|. Each change carries the
    me-minus-opponent gap before and after, so a stronger opponent pool is not mistaken for my progress."""
    if len(games) < 2 * size:
        return []
    earlier, latest = list(games[:-size]), list(games[-size:])
    out = []
    for key in CHANGE_KEYS:
        _key, _family, unit, direction = _SPEC[key]
        before, after = side_metric(key, earlier, "me"), side_metric(key, latest, "me")
        z = compare_z(key, before, after)
        if z is None or before["value"] is None or after["value"] is None:
            continue
        rel = relative(after["value"], before["value"])
        enough = (after["k"] >= rules.CHANGE_MIN_EVENTS) if unit == "per100" else (
            after["n"] >= rules.CHANGE_MIN_GAMES)
        big = rel is None or abs(rel) >= rules.CHANGE_MIN_REL
        if abs(z) >= rules.CHANGE_Z_FINDING and big and enough:
            level = "finding"
        elif abs(z) >= rules.CHANGE_Z_WATCH:
            level = "watch"
        else:
            continue
        went_up = after["value"] > before["value"]
        kind = "worsened" if went_up == (direction == BAD) else "improved"
        digits = _DIGITS[unit]
        gap_before, gap_after = _gap(key, earlier), _gap(key, latest)
        out.append({
            "key": key, "kind": kind, "level": level,
            "before": _round(before["value"], digits), "after": _round(after["value"], digits),
            "z": _round(z, 2), "rel": _round(rel, 3),
            "n_before": before["n"], "n_after": after["n"], "events_after": after["k"],
            "gap_before": _round(gap_before, digits), "gap_after": _round(gap_after, digits),
        })
    return out


# Openings and highlights

def opening_rows(games: Sequence[dict]) -> dict:
    """Lichess families per colour (n ≥ 30): `{family, n, score, ci, expected, diff, claim}`, largest diff first."""
    out: dict[str, list[dict]] = {}
    for color in ("white", "black"):
        mine = [g for g in games if g["features"].get("my_color") == color]
        overall = (sum(_score(g["features"], "me") for g in mine) / len(mine)) if mine else None
        groups: dict[str, list[dict]] = {}
        for g in mine:
            family = (g["features"].get("book") or {}).get("family")
            if family:
                groups.setdefault(family, []).append(g)
        rows = []
        for family, members in groups.items():
            n = len(members)
            if n < rules.OPENING_SHOW_N:
                continue
            total = sum(_score(g["features"], "me") for g in members)
            p, lo, hi = wilson(total, n)
            exps = [e for e in (_expected(g["features"]) for g in members) if e is not None]
            expected = sum(exps) / len(exps) if exps else None
            excludes = overall is not None and (overall < lo or overall > hi)
            rows.append({"family": family, "n": n, "score": round(p, 4), "ci": [round(lo, 4), round(hi, 4)],
                         "expected": _round(expected, 4),
                         "diff": _round(p - expected, 4) if expected is not None else None,
                         "claim": n >= rules.OPENING_CLAIM_N or excludes})
        rows.sort(key=lambda r: (-(r["diff"] if r["diff"] is not None else -9), -r["n"], r["family"]))
        out[color] = rows
    return out


def highlight_rows(metrics: Sequence[dict]) -> list[dict]:
    """3 weaknesses and 3 strengths among non-neutral metrics by |relative gap| (two decimals); ties: time metrics first
    for weaknesses, then metric order. Groups in `HIGHLIGHT_THEMES` keep only the larger effect. No text."""
    order = {key: i for i, key in enumerate(METRIC_KEYS)}

    def effect(row: dict) -> float:
        return 9.99 if row["rel"] is None else round(abs(row["rel"]), 2)

    picked = []
    for verdict in ("weakness", "strength"):
        themes: set[str] = set()              # groups count per verdict side (a strength and a weakness both show)
        rows = [r for r in metrics if r["verdict"] == verdict]
        if verdict == "weakness":
            rows.sort(key=lambda r: (-effect(r), r["family"] != "time", order[r["key"]]))
        else:
            rows.sort(key=lambda r: (-effect(r), order[r["key"]]))
        chosen = []
        for r in rows:
            theme = HIGHLIGHT_THEMES.get(r["key"], r["key"])
            if theme in themes:
                continue
            themes.add(theme)
            chosen.append({"key": r["key"], "verdict": verdict, "value": r["value"], "opp_value": r["opp"]["value"]})
            if len(chosen) >= rules.HIGHLIGHTS_MAX:
                break
        picked += chosen
    return picked


def loss_causes(games: Sequence[dict]) -> dict:
    """Terminations of lost games per side (most first, ties by name): `me` the games I lost, `opp` the games the opponent
    lost in the same set. Draws are nobody's loss."""
    out = {}
    for side, lost in (("me", "loss"), ("opp", "win")):
        losses = [g for g in games if g["features"]["result"] == lost]
        counts = Counter(g["features"].get("termination") or "unknown" for g in losses)
        out[side] = {
            "games": len(games), "losses": len(losses),
            "by": [{"termination": t, "count": c, "share": round(c / len(losses), 4)}
                   for t, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))],
        }
    return out


# Report

def overview(games: Sequence[dict], size: int) -> dict:
    scores = [_score(g["features"], "me") for g in games]
    paired = [(s, e) for s, e in zip(scores, (_expected(g["features"]) for g in games)) if e is not None]
    latest = games[-size:]
    return {
        "games": len(games),
        "from": games[0].get("end_time"), "to": games[-1].get("end_time"),
        "score": round(sum(scores) / len(scores), 4),
        "expected": round(sum(e for _, e in paired) / len(paired), 4) if paired else None,
        "score_minus_expected": round(sum(s - e for s, e in paired) / len(paired), 4) if paired else None,
        "median_rating": _median_rating(games),
        "median_rating_latest": _median_rating(latest),
        "window": size,
        "latest_games": len(latest),
    }


def build_report(records: Iterable[dict], time_class: str, *, indexing: dict | None = None) -> dict:
    """One report (the body of `GET /api/style/report`); `records` may include other time classes and unrated games."""
    if time_class not in rules.TIME_CLASSES:
        raise ValueError(f"unknown time class: {time_class}")
    records = list(records)
    classes = available_classes(records)
    games = class_games(records, time_class)
    size = rules.WINDOWS[time_class]
    report: dict[str, Any] = {
        "time_class": time_class,
        "available": len(games) >= rules.MIN_GAMES,
        "min_games": rules.MIN_GAMES,
        "available_classes": classes,
        "indexing": indexing,
        "overview": None, "metrics": [], "periods": [], "changes": [],
        "openings": {"white": [], "black": []}, "highlights": [], "loss_causes": None,
    }
    if not report["available"]:
        return report
    metrics = [metric_row(key, games) for key in METRIC_KEYS]
    report.update({
        "overview": overview(games, size),
        "metrics": metrics,
        "periods": [period_row(w) for w in windows(games, size)],
        "changes": change_rows(games, size),
        "openings": opening_rows(games),
        "highlights": highlight_rows(metrics),
        "loss_causes": loss_causes(games),
    })
    return report


def _events_of(events: dict, kind: str) -> list[dict]:
    """Events of the example kind (by ply). A subtype kind is that subtype among hanging pieces and material losses."""
    if kind not in SUBTYPE_KINDS:
        return events.get(kind, [])
    by_ply: dict[int, dict] = {}
    for source in ("hang", "material_loss"):
        for event in events.get(source, []):
            if event.get("subtype") == kind:
                by_ply.setdefault(event["ply"], event)
    return [by_ply[ply] for ply in sorted(by_ply)]


def example_rows(records: Iterable[dict], time_class: str, kind: str, *, scope: str = "all",
                 limit: int = 12) -> list[dict]:
    """Examples of my events, most recent game first; `scope="latest"` limits them to the recent window. Same gate as the
    report: fewer than `MIN_GAMES` games give an empty list."""
    games = class_games(records, time_class)
    if len(games) < rules.MIN_GAMES:
        return []
    if scope == "latest":
        games = games[-rules.WINDOWS[time_class]:]
    out = []
    for g in reversed(games):
        features = g["features"]
        for event in _events_of(features["sides"]["me"]["events"], kind):
            out.append({"game_id": g["game_id"], "ply": event["ply"], "end_time": g.get("end_time"),
                        "fen_before": event["fen_before"], "played_uci": event["played_uci"],
                        "better_uci": event["better_uci"], "my_color": features.get("my_color"),
                        "opp_rating": features.get("opp_rating"),
                        # only hanging/material-loss events (and subtypes) have it; the board marks them
                        "lost_square": event.get("lost_square"), "attacker_square": event.get("attacker_square")})
            if len(out) >= limit:
                return out
    return out


__all__ = [
    "METRICS", "METRIC_KEYS", "PERIOD_KEYS", "CHANGE_KEYS", "EXAMPLE_KIND", "SUBTYPE_FIELD", "eligible",
    "class_games",
    "available_classes", "side_metric", "compare_z", "metric_row", "windows", "period_row", "change_rows",
    "opening_rows", "highlight_rows", "loss_causes", "HIGHLIGHT_THEMES", "overview", "build_report", "example_rows",
]

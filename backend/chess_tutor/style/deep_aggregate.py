"""Deep-analysis rows → report block. **Pure functions**: no DB, engine or clock.

Denominator is my judged moves (`unjudged` and unmeasured moves are counted apart). Per-move rates are clustered by
game (`stats.ratio_ci`). Motifs under `MIN_NAMED` events are not named, only grouped as `rare`.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Sequence

from ..analysis.severity import BAD_LABELS
from ..card.select import quiet_line
from .extract import PHASES
from .rules import CLOCK_STATES
from .stats import diff_z, ratio_ci, wilson

MIN_NAMED = 10
"""Motifs with fewer occurrences than this are not named ("too few to judge")."""

CI_MIN_N = 20
"""Minimum denominator for a share's Wilson interval (same as `rules.SUBTYPE_MIN_N`)."""

CLOCK_MIN_MOVES = 30

EXAMPLES_MAX = 6

LABELS = BAD_LABELS
SERIOUS = ("mistake", "blunder")
REF_ABSTAIN = ("no_material", "short_line", "material_unexplained", "not_the_difference")
MISSED_ABSTAIN = ("no_material", "short_line", "material_unexplained", "also_won_by_played", "same_capture_played")


def is_error(row: dict) -> bool:
    return row.get("label") in LABELS


def _judged(row: dict) -> bool:
    return row.get("label") is not None and row.get("label") != "unjudged"


def is_quiet(row: dict) -> bool:
    """The review card's "no line loses a piece within 4 moves": quiet refutation, and missed tactic absent or quiet."""
    detail = row.get("detail") or {}
    ref, missed = detail.get("ref"), detail.get("missed")
    if not quiet_line(ref):
        return False
    return missed is None or quiet_line(missed)


def _per100(games: Sequence[dict], hit, moves_of) -> dict:
    """Games with 0 moves in the group are skipped."""
    xs, ms = [], []
    for g in games:
        m = moves_of(g)
        if m <= 0:
            continue
        xs.append(hit(g))
        ms.append(m)
    k, n = sum(xs), sum(ms)
    est = ratio_ci(xs, ms)
    if est is None:
        return {"k": k, "n": n, "games": len(ms), "per100": (k / n * 100) if n else None, "ci": None, "se": None}
    r, lo, hi, se = est
    return {"k": k, "n": n, "games": len(ms), "per100": r * 100, "ci": [lo * 100, hi * 100], "se": se * 100}


def _count(rows: Iterable[dict], pred) -> int:
    return sum(1 for r in rows if pred(r))


def _share(k: int, n: int) -> dict:
    w = wilson(k, n)
    return {"k": k, "share": w[0] if w else None, "ci": [w[1], w[2]] if w and n >= CI_MIN_N else None}


def _example(game: dict, row: dict, field: str) -> dict:
    detail = row.get("detail") or {}
    line = detail.get("ref" if field == "motif_refutation" else "missed") or {}
    return {"game_id": game["game_id"], "ply": row["ply"], "end_time": game.get("end_time"),
            "label": row.get("label"), "drop": row.get("drop"), "san": detail.get("san"),
            "key_san": line.get("move_san")}


def _newest(games: Sequence[dict]) -> list[dict]:
    return sorted(games, key=lambda g: (g.get("end_time") or 0, g["game_id"]), reverse=True)


def _group_rates(games: Sequence[dict], in_group) -> dict:
    return {
        "errors": _per100(games, lambda g: _count(g["rows"], lambda r: in_group(r) and is_error(r)),
                          lambda g: _count(g["rows"], in_group)),
        "serious": _per100(games, lambda g: _count(g["rows"], lambda r: in_group(r) and r.get("label") in SERIOUS),
                           lambda g: _count(g["rows"], in_group)),
    }


def _distribution(games: Sequence[dict], field: str, abstain: Sequence[str]) -> dict:
    """Motif/abstention distribution of inaccuracies or worse whose `field` was measured; small motifs become `rare`."""
    counts: Counter[str] = Counter()
    by_label: dict[str, Counter[str]] = {}
    examples: dict[str, list[dict]] = {}
    subtypes: Counter[str] = Counter()
    for game in _newest(games):
        for row in sorted(game["rows"], key=lambda r: -r["ply"]):
            code = row.get(field)
            if not is_error(row) or not code:
                continue
            counts[code] += 1
            by_label.setdefault(code, Counter())[row["label"]] += 1
            if code not in abstain:
                bucket = examples.setdefault(code, [])
                if len(bucket) < EXAMPLES_MAX:
                    bucket.append(_example(game, row, field))
            if field == "motif_refutation" and code == "hanging" and row.get("subtype"):
                subtypes[row["subtype"]] += 1
    n = sum(counts.values())
    motifs, rare_k, rare_kinds = [], 0, 0
    for code, k in counts.most_common():
        if code in abstain:
            continue
        if k < MIN_NAMED:
            rare_k += k
            rare_kinds += 1
            continue
        item = {"motif": code, **_share(k, n), "by_label": {lab: by_label[code].get(lab, 0) for lab in LABELS},
                "examples": examples.get(code, [])}
        if code == "hanging":
            named = {sub: c for sub, c in subtypes.items() if c >= MIN_NAMED}
            item["subtypes"] = {"named": named, "other": k - sum(named.values())}     # events without a subtype too
        motifs.append(item)
    motifs.sort(key=lambda m: (-m["k"], m["motif"]))
    return {
        "n": n,
        "motifs": motifs,
        "rare": {"k": rare_k, "kinds": rare_kinds, **({"share": rare_k / n} if n else {"share": None})},
        "abstain": {why: _share(counts.get(why, 0), n) for why in abstain},
    }


def build(games: Sequence[dict]) -> dict:
    """`{available: False, games: 0}` without games."""
    games = [g for g in games if g.get("rows") is not None]
    if not games:
        return {"available": False, "games": 0}
    all_rows = [r for g in games for r in g["rows"]]
    ends = [g["end_time"] for g in games if g.get("end_time")]

    def judged_moves(g: dict) -> int:
        return _count(g["rows"], _judged)

    labels = {lab: _per100(games, lambda g, lab=lab: _count(g["rows"], lambda r: r.get("label") == lab),
                           judged_moves) for lab in LABELS}
    labels["errors"] = _per100(games, lambda g: _count(g["rows"], is_error), judged_moves)
    labels["serious"] = _per100(games, lambda g: _count(g["rows"], lambda r: r.get("label") in SERIOUS),
                                judged_moves)

    phases = {phase: _group_rates(games, lambda r, phase=phase: _judged(r) and r.get("phase") == phase)
              for phase in PHASES}

    clock: dict[str, Any] = {
        state: _group_rates(games, lambda r, state=state: _judged(r) and r.get("clock_state") == state)
        for state in CLOCK_STATES}
    low, ok = clock["low"]["serious"], clock["ok"]["serious"]
    comparable = low["n"] >= CLOCK_MIN_MOVES and ok["n"] >= CLOCK_MIN_MOVES
    clock["comparable"] = comparable
    clock["z"] = (diff_z(ok["per100"], ok["se"], low["per100"], low["se"])
                  if comparable and low["se"] is not None and ok["se"] is not None else None)
    clock["unknown_moves"] = _count(all_rows, lambda r: _judged(r) and r.get("clock_state") is None)

    errors = [r for r in all_rows if is_error(r)]
    with_ref = [r for r in errors if r.get("motif_refutation")]
    quiet_k = _count(with_ref, is_quiet)
    quiet_examples = []
    for game in _newest(games):
        for row in sorted(game["rows"], key=lambda r: -r["ply"]):
            if len(quiet_examples) >= EXAMPLES_MAX:
                break
            if is_error(row) and row.get("motif_refutation") and is_quiet(row):
                quiet_examples.append(_example(game, row, "motif_refutation"))

    return {
        "available": True,
        "games": len(games),
        "from": min(ends) if ends else None,
        "to": max(ends) if ends else None,
        "moves": _count(all_rows, _judged),
        "unjudged": _count(all_rows, lambda r: r.get("label") == "unjudged"),
        "failed": _count(all_rows, lambda r: r.get("label") is None),
        "errors": len(errors),
        "labels": labels,
        "phases": phases,
        "clock": clock,
        "suffered": _distribution(games, "motif_refutation", REF_ABSTAIN),
        "missed": _distribution(games, "motif_missed", MISSED_ABSTAIN),
        "quiet": {**_share(quiet_k, len(with_ref)), "n": len(with_ref), "examples": quiet_examples},
        "min_named": MIN_NAMED,
    }


__all__ = ["MIN_NAMED", "CI_MIN_N", "CLOCK_MIN_MOVES", "EXAMPLES_MAX", "LABELS", "REF_ABSTAIN", "MISSED_ABSTAIN",
           "is_error", "is_quiet", "quiet_line", "build"]

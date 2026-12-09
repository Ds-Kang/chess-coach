"""The recommended move, decided in one place: card, fact panel, board arrows and live screen read `engine.recommended`.
Scores are in pawns from the point of view the lines carry; lines keep the engine's MultiPV order and are never re-sorted.
A node-limited search leaves lower lines one ply shallower: such a line that looks as good as line 1 is stale."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from .severity import OK_MOVE_TOLERANCE

SAME_SEARCH_EPS = 0.05
"""Minimum difference (pawns) that counts as "better" within one search; only centipawn rounding is tolerated."""

LINE_KEYS = ("uci", "san", "score", "mate", "pv_san", "pv_uci")


def _get(line: Any, key: str, default: Any = None) -> Any:
    if isinstance(line, Mapping):
        return line.get(key, default)
    return getattr(line, key, default)


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def score_key(score: Any, mate: Any) -> tuple[int, float]:
    """Comparison key, larger is better: winning mate (shorter higher) > plain score > losing mate (longer higher) >
    unknown score."""
    if _int(mate):
        if mate > 0 or (mate == 0 and _num(score) and score > 0):
            return 3, float(-mate)
        return 1, float(-mate)
    if _num(score):
        return 2, float(score)
    return 0, 0.0


def line_key(line: Any, flip: bool = False) -> tuple[int, float]:
    """`score_key` of a line, using `cp` (unclamped centipawns) when present. `flip`: the line's score is from the
    opponent of the side to move (viewer-perspective stream)."""
    score, mate = _get(line, "score"), _get(line, "mate")
    cp = _get(line, "cp")
    if not _int(mate) and _num(cp):
        score = float(cp) / 100
    if flip:
        score = -score if _num(score) else score
        mate = -mate if _int(mate) else mate
    return score_key(score, mate)


def better(a: Any, b: Any, eps: float = SAME_SEARCH_EPS, *, flip: bool = False) -> bool:
    """Is `a` better than `b`; between plain scores the difference must exceed `eps`."""
    ka, kb = line_key(a, flip), line_key(b, flip)
    if ka[0] != kb[0] or ka[0] != 2:
        return ka > kb
    return round(ka[1] - kb[1], 2) > eps


def stale_flags(lines: Sequence[Any], flip: bool = False) -> list[bool]:
    """Per line: stale = shallower than line 1 yet not clearly below it (with a depth), or above line 1 by more than
    `SAME_SEARCH_EPS` (old cache rows without depth). Line 1 never is; a stale line is never recommended or promoted."""
    lines = list(lines)
    if not lines:
        return []
    first = lines[0]
    first_depth = _get(first, "depth")
    out = [False]
    for line in lines[1:]:
        depth = _get(line, "depth")
        if _int(first_depth) and _int(depth):
            out.append(depth < first_depth and not better(first, line, flip=flip))
        else:
            out.append(better(line, first, flip=flip))
    return out


@dataclass(frozen=True)
class Recommendation:
    """One recommended move (or none) and its reason."""

    line: Any
    reason: str
    """With a move: `top`, `avoids_draw`. Without: `terminal`, `saved_draw`, `no_lines`, `played_best`,
    `played_equal`, `no_better`."""

    def to_dict(self) -> dict | None:
        """API shape; None when there is no move (`none_reason` says why)."""
        if self.line is None:
            return None
        out = {key: _get(self.line, key) for key in LINE_KEYS}
        if _num(out["score"]):
            out["score"] = round(float(out["score"]), 2)
        out["pv_san"] = list(out["pv_san"] or [])
        out["pv_uci"] = list(out["pv_uci"] or [])
        out["reason"] = self.reason
        return out

    @property
    def none_reason(self) -> str | None:
        return self.reason if self.line is None else None


def recommend(lines: Sequence[Any], *, played_uci: str | None = None,
              played_value: tuple[float, int | None] | None = None, blocked: Iterable[str] = (),
              saved_draw: bool = False, terminal: bool = False, flip: bool = False) -> Recommendation:
    """MultiPV 1 (`top`), or none with a reason: `terminal`, `saved_draw` (claimed draw saved a lost game), `no_lines`,
    `played_best`, `played_equal` (played line not stale, within `SAME_SEARCH_EPS` of line 1), `no_better` (draw point:
    no non-stale line beats the game result by more than eps; if one does it is recommended, `avoids_draw`).
    `played_value` (mover's view) is given only when the played move's value is the game result, not an engine line;
    then `blocked` moves and the played move are skipped."""
    if terminal:
        return Recommendation(None, "terminal")
    if saved_draw:
        return Recommendation(None, "saved_draw")
    valid = [line for line in lines if _get(line, "uci")]
    if not valid:
        return Recommendation(None, "no_lines")
    stale = stale_flags(valid, flip=flip)
    top = valid[0]
    if played_value is not None:
        skip = set(blocked) | {played_uci}
        candidate = next((line for line, old in zip(valid, stale) if _get(line, "uci") not in skip and not old), None)
        reference = {"score": played_value[0], "mate": played_value[1]}
        if candidate is None or not better(candidate, reference, flip=flip):
            return Recommendation(None, "no_better")
        return Recommendation(candidate, "top" if candidate is top else "avoids_draw")
    if played_uci and _get(top, "uci") == played_uci:
        return Recommendation(None, "played_best")
    played = next(((line, old) for line, old in zip(valid, stale) if _get(line, "uci") == played_uci), None) \
        if played_uci else None
    if played is not None and not played[1] and not better(top, played[0], flip=flip):
        return Recommendation(None, "played_equal")
    return Recommendation(top, "top")


def alternatives(lines: Sequence[Any], rec: Recommendation, *, ok_moves: Iterable[str], played_uci: str | None = None,
                 played_value: tuple[float, int | None] | None = None, blocked: Iterable[str] = ()) -> list[dict]:
    """Decent alternatives: lines in the judgement's `ok_moves`, minus the recommended and played moves, same-draw
    moves and stale lines, within `OK_MOVE_TOLERANCE` of the recommended (or played / line 1) value."""
    ok = {m for m in ok_moves if isinstance(m, str)}
    valid = [line for line in lines if _get(line, "uci")]
    if not ok or not valid:
        return []
    stale = stale_flags(valid)
    skip = set(blocked) | {played_uci, None if rec.line is None else _get(rec.line, "uci")}
    if rec.line is not None:
        reference = _get(rec.line, "score")
    elif played_value is not None:
        reference = played_value[0]
    else:
        played = next((line for line in valid if _get(line, "uci") == played_uci), None)
        reference = _get(played if played is not None and rec.reason == "played_equal" else valid[0], "score")
    out = []
    for line, old in zip(valid, stale):
        score = _get(line, "score")
        if old or _get(line, "san") not in ok or _get(line, "uci") in skip:
            continue
        if _num(reference) and _num(score) and round(reference - score, 2) > OK_MOVE_TOLERANCE:
            continue
        out.append({"uci": _get(line, "uci"), "san": _get(line, "san"),
                    "score": round(float(score), 2) if _num(score) else None, "mate": _get(line, "mate")})
    return out


def judged_recommendation(lines: Sequence[Any], judgement: Mapping | None, *, played_uci: str | None,
                          blocked: Iterable[str] = (), terminal: bool = False) -> tuple[Recommendation, list[dict]]:
    """Recommended move and alternatives of a judged ply. Without a judgement only the played move's same search is
    used."""
    judgement = judgement or {}
    saved = bool(judgement.get("draw")) and judgement.get("draw_outcome") == "saved"
    played_value = None
    if (judgement.get("draw") or judgement.get("allowed_draw")) and _num(judgement.get("score_after")):
        played_value = (float(judgement["score_after"]), judgement.get("mate_after"))
    blocked = set(blocked) if judgement.get("allowed_draw") else set()
    rec = recommend(lines, played_uci=played_uci, played_value=played_value, blocked=blocked, saved_draw=saved,
                    terminal=terminal)
    alts = alternatives(lines, rec, ok_moves=judgement.get("ok_moves") or [], played_uci=played_uci,
                        played_value=played_value, blocked=blocked)
    return rec, alts


def explanation_line(lines: Sequence[Any], rec: Recommendation, played_uci: str | None) -> Any:
    """The line the fact sheet explains as "the best line": the recommended line, or the played line for `played_best` /
    `played_equal`; else None."""
    if rec.line is not None:
        return rec.line
    if rec.reason in ("played_best", "played_equal"):
        return next((line for line in lines if _get(line, "uci") == played_uci), None)
    return None


__all__ = ["SAME_SEARCH_EPS", "Recommendation", "recommend", "alternatives",
           "judged_recommendation", "explanation_line", "stale_flags", "better", "score_key", "line_key"]

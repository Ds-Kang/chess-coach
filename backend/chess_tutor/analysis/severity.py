"""Evaluation scale (pawns) and move judgement; no engine, no DB (the frontend copies these rules into TS).
- Score = engine cp / 100, clamped at ±10 (`CP_CLAMP`); mate = ±10.0 (`mate == 0` is lost for the side to move).
- Drop = best eval before the move - eval after, mover's view, 2 decimals. Inaccuracy >= 0.5, mistake >= 1, blunder >= 2.
- Decided (|score| >= 5): mover +5 before and after -> `ok`; mover -5 or less before -> `unjudged`; losing the edge is judged.
- Noise sigma = 0.1 (same-setting evaluations differ by that): within 2 sigma of a threshold is `near_threshold`.
- Best set: moves dropping < `BEST_SET_PAWNS` (0.2) from the best; MultiPV 1 is always in it, others only when `ok`.
- Book moves lose the inaccuracy threshold (`BOOK_THRESHOLDS`); the decided and best-set rules come first.
- Claimed draw (last move, threefold / 50 moves, `GameFacts.draw_rule`): after-move score 0.0, no search, no decided
  relief, best set, rank or book; the move before it (`allowed_draw_cap`) follows the same rules when the cap binds."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

CP_CLAMP = 1000

PAWN_CLAMP = CP_CLAMP / 100

SIGMA = 0.1
"""Noise floor of the drop (pawns): two evaluations with the same settings differ by about this much."""

NEAR_SIGMAS = 2

THRESHOLDS: tuple[tuple[float, str], ...] = (
    (2.0, "blunder"),
    (1.0, "mistake"),
    (0.5, "inaccuracy"),
)
"""(threshold, label), largest first."""

INACCURACY_PAWNS = THRESHOLDS[-1][0]

MISTAKE_PAWNS = THRESHOLDS[-2][0]

DECIDED_PAWNS = 5.0

OK_MOVE_TOLERANCE = INACCURACY_PAWNS
"""A "decent alternative" is within this of the best evaluation."""

BEST_SET_PAWNS = round(NEAR_SIGMAS * SIGMA, 6)

BEST_SET_NAMES = 3
"""Most best-set moves the screen names (best move included)."""

LABEL_ORDER = ("ok", "inaccuracy", "mistake", "blunder")

BAD_LABELS = LABEL_ORDER[1:]

JUDGEMENT_LABELS = (*LABEL_ORDER, "unjudged")

LABEL_BADGE = {
    "ok": "",
    "inaccuracy": "?!",
    "mistake": "?",
    "blunder": "??",
    "unjudged": "-",
}

MINUS = "−"
"""The on-screen minus sign; the same character as the frontend's `formatScore`."""

BOOK_DROPPED_LABEL = "inaccuracy"

BOOK_THRESHOLDS: tuple[tuple[float, str], ...] = tuple(
    (t, label) for t, label in THRESHOLDS if label != BOOK_DROPPED_LABEL)


def clamp_cp(cp: float) -> float:
    return max(-CP_CLAMP, min(CP_CLAMP, float(cp)))


def pawns_from_cp_mate(cp: float | None, mate: int | None) -> float:
    """(cp, mate) in the right point of view -> score in pawns; **the single conversion point**. Mate wins over cp
    (±10, `mate == 0` is -10); cp is truncated to an int, clamped and divided by 100."""
    if mate is not None:
        return PAWN_CLAMP if mate > 0 else -PAWN_CLAMP
    if cp is None:
        return 0.0
    return round(clamp_cp(int(cp)) / 100, 2)


def tenths(value: float) -> int:
    """|value| in integer tenths, rounded half away from zero from integer centipawns (no banker's rounding or float
    error: 0.25 -> 0.3, where `round` gives 0.2). Same formula as `tenthsOf` in `lib/format.ts`
    (`tests/test_shared_parity.py`)."""
    cp = int(abs(float(value)) * 100 + 0.5)
    return (cp + 5) // 10


def format_pawns(value: float | None) -> str:
    """Magnitude only, one decimal (`1.5`), for numbers whose direction the sentence already gives."""
    if value is None:
        return "-"
    t = tenths(value)
    return f"{t // 10}.{t % 10}"


def format_score(score: float | None, mate: int | None = None) -> str:
    """`+1.5`, `−0.3`, `0.0`; mate `M3` / `−M3`; mate on the board `#` / `−#`. Same rules as `formatScore` in
    `lib/format.ts`."""
    if mate is not None:
        if mate == 0:
            return "#" if (score or 0) > 0 else f"{MINUS}#"
        return f"M{abs(mate)}" if mate > 0 else f"{MINUS}M{abs(mate)}"
    if score is None:
        return "-"
    t = tenths(score)
    if t == 0:
        return "0.0"
    return f"{'+' if score > 0 else MINUS}{t // 10}.{t % 10}"


def decided_state(score_before: float, score_after: float) -> str | None:
    """`"winning"` / `"losing"` / None (module docstring)."""
    if score_before <= -DECIDED_PAWNS:
        return "losing"
    if score_before >= DECIDED_PAWNS and score_after >= DECIDED_PAWNS:
        return "winning"
    return None


def _thresholds(book: bool) -> tuple[tuple[float, str], ...]:
    return BOOK_THRESHOLDS if book else THRESHOLDS


def label_for(drop: float, *, book: bool = False) -> str:
    """Drop (pawns) -> label; `book` drops the inaccuracy threshold."""
    for threshold, label in _thresholds(book):
        if drop >= threshold:
            return label
    return "ok"


def threshold_distance(drop: float, *, book: bool = False) -> float:
    return min(abs(drop - t) for t, _ in _thresholds(book))


def near_threshold(drop: float, sigma: float = SIGMA, *, book: bool = False) -> bool:
    """Is the distance to a threshold within 2 sigma, boundary included? Rounded to 6 decimals so 0.7 - 0.5 = 0.19999...
    does not shift the boundary."""
    return round(threshold_distance(drop, book=book), 6) <= round(NEAR_SIGMAS * sigma, 6)


def label_band(drop: float, sigma: float = SIGMA, *, book: bool = False) -> list[str]:
    """The two possible labels under a ±2 sigma remeasurement error, weakest first; far from a threshold both are equal."""
    band = NEAR_SIGMAS * sigma
    low = label_for(round(drop - band, 6), book=book)
    high = label_for(round(drop + band, 6), book=book)
    return [low, high]


def decided_reason(kind: str, score: float | None, mate: int | None = None) -> dict:
    """Honesty reason for a decided position. `score`/`mate` are from the reader's point of view (the card renderer
    flips the sign for the opponent's move); None for old or partial sheets."""
    return {"key": "decided", "params": {"kind": kind, "score": score, "mate": mate}}


def within_best_set(gap: float | None) -> bool:
    """Is the gap (pawns) below `BEST_SET_PAWNS`? Compared at two decimals (0.3 - 0.1 = 0.1999...)."""
    if gap is None:
        return False
    return round(float(gap), 2) < BEST_SET_PAWNS


MATE_SLACK = 1
"""Moves a mate may be slower than the best move's mate and still be a best move; a mate in 1 has none."""


def _winning_mate(mate: Any) -> int | None:
    return mate if isinstance(mate, int) and not isinstance(mate, bool) and mate > 0 else None


def keeps_mate(best_mate: int, move_mate: int | None) -> bool:
    """Does a move that mates in `move_mate` (moves from the same position, None without a forced mate) match the best
    move's mate in `best_mate`? Both scores sit at the +10 clamp, so the mate distance decides: at most `MATE_SLACK`
    moves slower, and a mate in 1 only matches another mate in 1."""
    if move_mate is None or move_mate <= 0:
        return False
    return move_mate - best_mate <= (0 if best_mate <= 1 else MATE_SLACK)


def mate_of_move(mate_after: Any) -> int | None:
    """Moves to mate from before the move, given the mover's `mate_after` (0 = the move mated); None without a mate
    for the mover."""
    if isinstance(mate_after, int) and not isinstance(mate_after, bool) and mate_after >= 0:
        return mate_after + 1
    return None


def best_set_sans(lines: Sequence[Any]) -> list[str]:
    """SANs of the best set among MultiPV lines, top line first. `[]` without lines or when the top line has no score
    (the set is measured from MultiPV 1); unscored lower lines are left out. When line 1 mates, a line joins only by
    `keeps_mate` (a check that keeps a won game is not as good as the mate)."""
    lines = list(lines)
    if not lines or lines[0].score is None:
        return []
    top = lines[0].score
    top_mate = _winning_mate(getattr(lines[0], "mate", None))
    if top_mate is not None:
        return [line.san for line in lines if keeps_mate(top_mate, _winning_mate(getattr(line, "mate", None)))]
    return [line.san for line in lines if line.score is not None and within_best_set(top - line.score)]


def in_best_set(drop: float, *, label: str, decided: str | None = None, played_rank: int | None = None,
                played_san: str | None = None, best_set: Sequence[str] = (), mate_before: int | None = None,
                mate_after: int | None = None) -> bool:
    """Withheld judgements never are; MultiPV 1 always is (the judging search's drop is noise); otherwise `ok` and
    drop < 0.2 or in `best_set`. With a forced mate before the move the drop is 0 at the clamp, so `keeps_mate` on the
    mate after it replaces the drop."""
    if decided == "losing" or label == "unjudged":
        return False
    if played_rank == 1:
        return True
    if label != "ok":
        return False
    if played_san and played_san in best_set:
        return True
    best_mate = _winning_mate(mate_before)
    if best_mate is not None:
        return keeps_mate(best_mate, mate_of_move(mate_after))
    return within_best_set(drop)


HONESTY_KEYS = ("decided", "best_set", "near", "negative_drop", "small_drop", "drop", "book", "claimed_draw",
                "allowed_draw")
"""Keys of a judgement's honesty reason (`Judgement.honesty`); the locale pack has one LLM instruction per key
(`locales.core_text().honesty`). Params per key are built by the `*_reason` functions."""

def draw_outcome(score_before: float) -> str:
    """Meaning of a claimed draw for the mover from `score_before`: `gave_up` (>= +0.5), `saved` (<= -0.5), else `level`."""
    if score_before >= INACCURACY_PAWNS:
        return "gave_up"
    if score_before <= -INACCURACY_PAWNS:
        return "saved"
    return "level"


def claimed_draw_reason(rule: str, score_before: float, mate_before: int | None, drop: float, label: str,
                        near: bool) -> dict:
    outcome = draw_outcome(score_before)
    return {"key": "claimed_draw", "params": {"rule": rule, "outcome": outcome, "score": score_before,
                                              "mate": mate_before, "drop": drop, "label": label,
                                              "near": _near_params(drop) if near else None}}


def allowed_draw_reason(rule: str, score_before: float, mate_before: int | None, drop: float, label: str,
                        near: bool) -> dict:
    return {"key": "allowed_draw", "params": {"rule": rule, "score": score_before, "mate": mate_before, "drop": drop,
                                              "label": label, "near": _near_params(drop) if near else None}}


def _near_params(drop: float, *, book: bool = False) -> dict:
    band = label_band(drop, book=book)
    return {"distance": threshold_distance(drop, book=book), "error": NEAR_SIGMAS * SIGMA,
            "low": band[0], "high": band[1]}


def honesty_reason(drop: float, near: bool, score_before: float, score_after: float | None = None, *,
                   mate_before: int | None = None) -> dict:
    """The one sentence the LLM must follow as is (`judgement.honesty`); it also says what not to say. Only the decided
    sentence has a point of view. Without `score_after` it is `score_before - drop`."""
    after = round(score_before - drop, 2) if score_after is None else score_after
    kind = decided_state(score_before, after)
    if kind is not None:
        return decided_reason(kind, score_before, mate_before)
    if near:
        return {"key": "near", "params": {"drop": drop, **_near_params(drop)}}
    if drop < 0:
        # After-move eval above the best line's: a difference between two searches, not a "small difference".
        return {"key": "negative_drop", "params": {"drop": drop}}
    if drop < INACCURACY_PAWNS:
        return {"key": "small_drop", "params": {"drop": drop}}
    return {"key": "drop", "params": {"drop": drop, "label": label_for(drop)}}


def book_honesty_reason(book: dict | None, drop: float, label: str, near: bool) -> dict:
    """A decent move: "do not call it an inaccuracy"; a mistake or worse: also state the loss."""
    return {"key": "book", "params": {"book": dict(book) if book is not None else None, "drop": drop,
                                      "label": label, "near": _near_params(drop, book=True) if near else None}}


def _text():
    """The active locale pack's core-text hook; fills the human-readable fields."""
    from ..locales import core_text
    return core_text()


@dataclass(frozen=True)
class Judgement:
    """Judgement of one move; the fact sheet's `engine.judgement` spreads it. Scores are the mover's view (pawns)."""

    drop: float
    label: str
    near_threshold: bool
    label_band: list[str]
    ok_moves: list[str] = field(default_factory=list)
    honesty: dict | None = None
    """Honesty reason `{key, params}` (`HONESTY_KEYS`); the locale pack builds `honesty_text` from it."""
    confidence: str = "medium"
    score_before: float = 0.0
    score_after: float = 0.0
    mate_before: int | None = None
    mate_after: int | None = None
    decided: str | None = None
    best_san: str | None = None
    played_san: str | None = None
    played_rank: int | None = None
    best_set: list[str] = field(default_factory=list)
    in_best_set: bool = False
    book: dict | None = None
    draw: str | None = None
    """The rule (`"repetition"`/`"fifty"`) when this move made a claimed draw that ended the game."""
    allowed_draw: str | None = None
    """The rule when the opponent claimed a draw right after this move (after-move score capped at 0.0)."""

    @property
    def badge(self) -> str:
        """Badge character drawn on the board; the character, not the colour, carries the meaning."""
        return LABEL_BADGE.get(self.label, "")

    @property
    def label_text(self) -> str:
        return _text().label(self.label)

    @property
    def honesty_text(self) -> str:
        return _text().honesty(self.honesty) if self.honesty else ""

    @property
    def judged(self) -> bool:
        return self.label != "unjudged"

    def to_dict(self) -> dict:
        out = {
            "drop": round(self.drop, 2),
            "label": self.label,
            "label_text": self.label_text,
            "badge": self.badge,
            "near_threshold": self.near_threshold,
            "label_band": list(self.label_band),
            "ok_moves": list(self.ok_moves),
            "honesty_text": self.honesty_text,
            "confidence": self.confidence,
            "score_before": round(self.score_before, 2),
            "score_after": round(self.score_after, 2),
            "mate_before": self.mate_before,
            "mate_after": self.mate_after,
            "decided": self.decided,
            "best_san": self.best_san,
            "played_san": self.played_san,
            "played_rank": self.played_rank,
            "best_set": list(self.best_set),
            "in_best_set": self.in_best_set,
            "book": dict(self.book) if self.book else None,
        }
        if self.draw:
            # Optional fields, only on a claimed-draw move; the screen uses `draw_outcome` to drop "best" and "try instead".
            out["draw"] = self.draw
            out["draw_outcome"] = draw_outcome(self.score_before)
        if self.allowed_draw:
            out["allowed_draw"] = self.allowed_draw
        return out


def judge(score_before: float,
          score_after: float,
          *,
          mate_before: int | None = None,
          mate_after: int | None = None,
          ok_moves: Sequence[str] = (),
          best_san: str | None = None,
          played_san: str | None = None,
          played_rank: int | None = None,
          best_set: Sequence[str] = (),
          book: dict | None = None,
          draw_rule: str | None = None,
          allowed_draw: str | None = None,
          sigma: float = SIGMA) -> Judgement:
    """Judgement from two scores (pawns, mover's view): the best-move eval before the move and the eval after it
    (MultiPV 1); `mate_*` is display only. `best_set` = SANs within 0.2 of the top line (`best_set_sans`). `book`
    (`book.book_move`) drops the inaccuracy threshold. `draw_rule` / `allowed_draw` (the caller passes `score_after`
    capped at 0.0, see `gamefacts`) switch to the claimed-draw rules."""
    if draw_rule or allowed_draw:
        return _judge_claimed_draw(score_before, score_after, rule=draw_rule or allowed_draw,
                                   allowed=not draw_rule, mate_before=mate_before,
                                   ok_moves=ok_moves, best_san=best_san, played_san=played_san,
                                   played_rank=played_rank, sigma=sigma)
    drop = round(score_before - score_after, 2)
    kind = decided_state(score_before, score_after)
    common = dict(ok_moves=list(ok_moves), score_before=score_before, score_after=score_after,
                  mate_before=mate_before, mate_after=mate_after, decided=kind,
                  best_san=best_san, played_san=played_san, played_rank=played_rank,
                  best_set=list(best_set), book=dict(book) if book else None)
    if kind == "losing":
        return Judgement(
            drop=drop, label="unjudged", near_threshold=False, label_band=["unjudged", "unjudged"],
            honesty=decided_reason(kind, score_before, mate_before), confidence="none", **common)
    if kind == "winning":
        return Judgement(
            drop=drop, label="ok", near_threshold=False, label_band=["ok", "ok"],
            honesty=decided_reason(kind, score_before, mate_before), confidence="medium",
            in_best_set=in_best_set(drop, label="ok", decided=kind, played_rank=played_rank,
                                    played_san=played_san, best_set=best_set, mate_before=mate_before,
                                    mate_after=mate_after), **common)

    is_book = book is not None
    label = label_for(drop, book=is_book)
    if in_best_set(drop, label=label, played_rank=played_rank, played_san=played_san, best_set=best_set,
                   mate_before=mate_before, mate_after=mate_after):
        # Best set: the drop is noise between two searches, so never borderline or a mistake (even 0.5+ on MultiPV 1).
        honesty = {"key": "best_set", "params": {"book": dict(book) if is_book else None}}
        return Judgement(
            drop=drop, label="ok", near_threshold=False, label_band=["ok", "ok"],
            honesty=honesty, confidence="medium", in_best_set=True, **common)
    near = near_threshold(drop, sigma, book=is_book)
    band = label_band(drop, sigma, book=is_book)
    if near:
        confidence = "low"
    elif label == "ok":
        confidence = "medium"
    else:
        confidence = "high"
    honesty = (book_honesty_reason(book, drop, label, near) if is_book
               else honesty_reason(drop, near, score_before, score_after, mate_before=mate_before))
    return Judgement(
        drop=drop, label=label, near_threshold=near, label_band=band,
        honesty=honesty, confidence=confidence, **common)


def _judge_claimed_draw(score_before: float, score_after: float, *, rule: str, mate_before: int | None,
                        ok_moves: Sequence[str], best_san: str | None, played_san: str | None,
                        played_rank: int | None, sigma: float, allowed: bool = False) -> Judgement:
    """Judgement of the last move that ended in a claimed draw, or (`allowed`) of the move before it. Drop = eval before
    - 0.0, normal thresholds. No decided relief (a saved lost game is `ok` with a negative drop), best set, rank or
    book: the engine does not know the move history, so it may rank the repeating move first. The played move leaves
    `ok_moves`; after a saving move there are no alternatives."""
    drop = round(score_before - score_after, 2)
    label = label_for(drop)
    near = drop > 0 and near_threshold(drop, sigma)
    band = label_band(drop, sigma) if drop > 0 else ["ok", "ok"]
    confidence = "low" if near else ("medium" if label == "ok" else "high")
    if allowed:
        return Judgement(
            drop=drop, label=label, near_threshold=near, label_band=band,
            ok_moves=[m for m in ok_moves if m != played_san],
            honesty=allowed_draw_reason(rule, score_before, mate_before, drop, label, near), confidence=confidence,
            score_before=score_before, score_after=score_after, mate_before=mate_before, mate_after=None,
            decided=None, best_san=best_san, played_san=played_san, played_rank=played_rank,
            best_set=[], in_best_set=False, book=None, allowed_draw=rule)
    return Judgement(
        drop=drop, label=label, near_threshold=near, label_band=band,
        ok_moves=[] if draw_outcome(score_before) == "saved" else [m for m in ok_moves if m != played_san],
        honesty=claimed_draw_reason(rule, score_before, mate_before, drop, label, near), confidence=confidence,
        score_before=score_before, score_after=score_after, mate_before=mate_before, mate_after=None,
        decided=None, best_san=best_san, played_san=played_san, played_rank=played_rank,
        best_set=[], in_best_set=False, book=None, draw=rule)


def ok_move_threshold(best_score: float, tolerance: float = OK_MOVE_TOLERANCE) -> float:
    """Lowest score that counts as a "decent alternative": best evaluation minus the tolerance."""
    return round(best_score - tolerance, 2)


def judge_lines(score_before: float, score_after: float, lines: Sequence[Any], *, played_uci: str,
                played_san: str | None, mate_before: int | None = None, mate_after: int | None = None,
                book: dict | None = None, draw_rule: str | None = None,
                allowed_draw: str | None = None) -> Judgement:
    """`judge` for a played move; alternatives, rank, best move and best set all come from the same before-move MultiPV
    lines (`cache.Line`s, best first, mover's view)."""
    floor = ok_move_threshold(score_before)
    return judge(score_before, score_after, mate_before=mate_before, mate_after=mate_after,
                 ok_moves=[line.san for line in lines if line.score >= floor],
                 best_san=lines[0].san if lines else None, played_san=played_san,
                 played_rank=next((line.rank for line in lines if line.uci == played_uci), None),
                 best_set=best_set_sans(lines), book=book, draw_rule=draw_rule, allowed_draw=allowed_draw)


__all__ = [
    "CP_CLAMP", "PAWN_CLAMP", "SIGMA", "NEAR_SIGMAS", "THRESHOLDS", "INACCURACY_PAWNS", "DECIDED_PAWNS",
    "OK_MOVE_TOLERANCE", "BEST_SET_PAWNS", "BEST_SET_NAMES", "BOOK_DROPPED_LABEL", "BOOK_THRESHOLDS",
    "LABEL_ORDER", "BAD_LABELS", "JUDGEMENT_LABELS", "LABEL_BADGE", "MINUS", "HONESTY_KEYS", "Judgement",
    "clamp_cp", "pawns_from_cp_mate",
    "tenths", "format_pawns", "format_score", "decided_state",
    "label_for", "threshold_distance", "near_threshold", "label_band", "decided_reason", "honesty_reason",
    "book_honesty_reason", "claimed_draw_reason", "allowed_draw_reason", "draw_outcome", "judge",
    "ok_move_threshold", "judge_lines",
    "within_best_set", "best_set_sans", "in_best_set", "MATE_SLACK", "keeps_mate", "mate_of_move",
]

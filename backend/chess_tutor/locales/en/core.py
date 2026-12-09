"""English text for the analysis core's fact sheet (`locales.CoreText`): the core emits keys and numbers, this fills the
human-readable fields. `honesty` is an instruction for the coach, so it says what not to say; "Do not state flatly" is
the phrase the verifier reads as "the difference is small" (`lexicon.SOFT_HONESTY`). "you"/"your" is the mover in the
sheet and the viewer once the card renderer turns it around (`render.material_for_viewer`)."""
from __future__ import annotations

from typing import Any

import chess

from ...analysis.severity import format_pawns, format_score
from .grammar import count, join, with_article

LABEL_EN = {
    "ok": "decent move",
    "inaccuracy": "inaccuracy",
    "mistake": "mistake",
    "blunder": "blunder",
    "unjudged": "not judged",
}
"""Used in sentences ("a mistake"). `ok` is "decent", not "good", which the verifier reads as a judgement
(`lexicon.UNJUDGED_WORDS`)."""

NO_DROP_EN = "no drop"

BOOK_LABEL_EN = "book move"

BEST_SET_HONESTY_EN = ("The move played is in the best-move set (it is the engine's best move or practically equal to "
                       "it). There is no meaningful drop: do not mention a drop number, and treat it as a move of the "
                       "same class as the best move. Small differences are engine measurement noise.")
"""No number: given a noise value (0.12), the model calls it a drop."""


def label(label: Any) -> str:
    return LABEL_EN.get(label, label)


def format_drop(drop: float | None) -> str:
    """Said as a change (`3.3-point drop`, `no drop` for zero or negative), never "eval −3.3", which reads as "I am 3.3 behind"."""
    if drop is None:
        return "-"
    if drop < 0 or format_pawns(drop) == "0.0":
        return NO_DROP_EN
    return f"{format_pawns(drop)}-point drop"


def decided_honesty(kind: str, score: float | None, mate: int | None = None) -> str:
    """The honesty instruction for a decided position (`score`/`mate` from the reader's side). `kind` is
    `severity.decided_state`: "losing" means not judged, "winning" not counted as a mistake. Without a score the
    number is left out."""
    if kind == "winning":
        tail = ("The side that moved is still ahead by +5.0 or more after the move, so it is not counted as a mistake. "
                "Do not state flatly that this move is a mistake.")
    else:
        tail = "The move is not judged. Do not state flatly that it is good or bad; only describe the position."
    if score is None:
        return f"The game is already decided. {tail}"
    side = "already won" if score > 0 else "already lost"
    return f"The position is {side} (eval {format_score(score, mate)}). {tail}"


def book_name(book: dict | None) -> str:
    """"B01 Scandinavian Defense"; "a known opening" when there is no name."""
    book = book or {}
    text = " ".join(str(part) for part in (book.get("eco"), book.get("name")) if part)
    return text or "a known opening"


def _near(drop: float, near: dict) -> str:
    return (f"The drop ({drop:.2f}) is only {near['distance']:.2f} away from the threshold "
            f"(re-measurement error ±{near['error']:.1f}). "
            f"Do not state flatly whether it is '{LABEL_EN[near['low']]}' or '{LABEL_EN[near['high']]}'.")


def _honesty_book(p: dict) -> str:
    head = f"The move played is in opening theory ({book_name(p['book'])})."
    if p["label"] == "ok":
        text = (f"{head} Do not call it an inaccuracy or a mistake, and do not use the eval difference "
                f"({format_pawns(p['drop'])} points) as a reason for a mistake. Present it as a known opening move.")
    else:
        text = (f"{head} Even so, the eval drops by {format_pawns(p['drop'])} points, so it is "
                f"{with_article(repr_label(p['label']))}. Say both that it is theory and that it loses, and give only "
                f"reasons that are in the fact sheet.")
    if p["near"] is not None:
        text += " " + _near(p["drop"], p["near"])
    return text


def repr_label(key: str) -> str:
    return f"'{LABEL_EN[key]}'"


def _honesty_best_set(p: dict) -> str:
    text = BEST_SET_HONESTY_EN
    if p["book"] is not None:
        text += f" It is also a move from opening theory ({book_name(p['book'])})."
    return text


_DRAW_RULE = {
    "repetition": ("The move played repeated the same position for the third time, and the game ended in a draw "
                   "(threefold repetition)."),
    "fifty": ("With the move played, 50 moves passed with no capture and no pawn move, and the game ended in a draw "
              "(50-move rule)."),
}

_DRAW_AVOID = {"repetition": "a move that avoids the repetition",
               "fifty": "a capture or a pawn move that breaks the 50-move count"}


def _honesty_claimed_draw(p: dict) -> str:
    """The last move that ended the game in a claimed draw; the score is from the mover's side, not turned for a viewer."""
    score = format_score(p["score"], p["mate"])
    head = f"{_DRAW_RULE[p['rule']]} Just before the move, the eval from the mover's side was {score}."
    if p["outcome"] == "gave_up":
        text = (f"{head} This move gave away a winning position as a draw (the eval dropped "
                f"{format_pawns(p['drop'])} points, {repr_label(p['label'])}). Only say that there was "
                f"{_DRAW_AVOID[p['rule']]}; do not say that it was the engine's best move, and do not give reasons "
                f"outside the fact sheet.")
    elif p["outcome"] == "saved":
        text = (f"{head} This move held a worse position to a draw. Do not call it a mistake; describe it as the move "
                f"that saved the draw. The engine's first choice was measured without knowing the move history, so do "
                f"not recommend it as the best move or as a move to play instead.")
    else:
        text = f"{head} The position was about even. Do not describe it as a big loss or a big gain."
    if p["near"] is not None:
        text += " " + _near(p["drop"], p["near"])
    return text


_ALLOWED_DRAW = {
    "repetition": ("After this move the opponent repeated the same position for the third time and claimed a draw, "
                   "and the game ended that way (threefold repetition)."),
    "fifty": ("After this move the opponent claimed a draw by the 50-move rule, and the game ended that way "
              "(50-move rule)."),
}


def _honesty_allowed_draw(p: dict) -> str:
    score = format_score(p["score"], p["mate"])
    text = (f"{_ALLOWED_DRAW[p['rule']]} Just before the move, the eval from the mover's side was {score}, and this "
            f"move opened the way for the opponent to draw (the eval dropped {format_pawns(p['drop'])} points, "
            f"{repr_label(p['label'])}). The engine does not know the move history and still rates the position after "
            f"this move as better, but do not mention that number; only say that {_DRAW_AVOID[p['rule']]} was "
            f"needed.")
    if p["near"] is not None:
        text += " " + _near(p["drop"], p["near"])
    return text


_HONESTY = {
    "decided": lambda p: decided_honesty(p["kind"], p["score"], p["mate"]),
    "claimed_draw": _honesty_claimed_draw,
    "allowed_draw": _honesty_allowed_draw,
    "best_set": _honesty_best_set,
    "near": lambda p: _near(p["drop"], p),
    # The played move scored higher than the best line: "the difference is small" would contradict the number.
    "negative_drop": lambda p: (f"The move played is not worse than the engine's best line (the move played even "
                                f"scored {format_pawns(p['drop'])} points higher; this is a difference between "
                                f"searches). Treat it as a move of the same class as the best move, and do not state "
                                f"flatly that it is better than the best."),
    "small_drop": lambda p: (f"The eval difference is small ({format_pawns(p['drop'])} points). Do not argue for a "
                             f"reason strongly; write that it is closer to a matter of taste."),
    "drop": lambda p: (f"The eval drops by {format_pawns(p['drop'])} points, so it is "
                       f"{with_article(repr_label(p['label']))}. Give only reasons that are in the fact sheet."),
    "book": _honesty_book,
}


def honesty(reason: dict) -> str:
    return _HONESTY[reason["key"]](reason["params"])


PIECE_NAME_EN = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
                 chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}


def piece(piece_type: int) -> str:
    return PIECE_NAME_EN[piece_type]


CASTLED_EN = {True: "castled", False: "not castled", None: "castling unknown"}
"""Three castling states; None is "unknown" because the king's square alone is no proof (`features._castled_from_stack`)."""


def castled(state: Any) -> str:
    return CASTLED_EN.get(state, "unknown")


def material(diff: int) -> str:
    """Text from the side of the sentence's "you" (positive = ahead); the card renderer flips the sign for a viewer of
    the opponent's move."""
    if diff == 0:
        return "material is equal"
    return f"you are {count(abs(diff), 'point')} {'ahead' if diff > 0 else 'behind'} in material"


def worst_reason(mobility: int, max_mobility: int, blockers: list[str]) -> str:
    """Why a piece is the least active. `blockers` are squares of pieces of the **same side** as that piece."""
    return (f"only {count(mobility, 'square')} to go to (at most {max_mobility} in theory)"
            + (f"; pieces of the same side on {join(blockers)} block the way" if blockers else ""))


DELTA_LABELS_EN = {
    "material": "material",
    "bishop_pair": "bishop pair",
    "passed_pawns": "passed pawns",
    "king_safety": "king safety",
    "development": "development",
}


def feature(key: str) -> str:
    return DELTA_LABELS_EN[key]


def delta_value(feature: str, data: dict, *, mover_is_viewer: bool = True) -> str:
    """`data` is the structured value from `features._extract` (mover's side); an unknown feature gives `""`. With
    `mover_is_viewer=False` (the viewer looks at the opponent's move) only the owner changes ("your opponent's bishop
    pair") and material flips. The `True` text is what the sheet stores."""
    who, has = ("you", "have") if mover_is_viewer else ("your opponent", "has")
    whose = "your" if mover_is_viewer else "your opponent's"
    if feature == "material":
        diff = int(data.get("diff") or 0)
        return material(diff if mover_is_viewer else -diff)
    if feature == "bishop_pair":
        return f"{who} {'keep' if mover_is_viewer else 'keeps'} the bishop pair" if data.get("has") \
            else f"{who} {has} no bishop pair"
    if feature == "passed_pawns":
        n = data.get("count") or 0
        return f"{who} {has} {count(n, 'passed pawn')}" if n else f"{who} {has} no passed pawns"
    if feature == "king_safety":
        n = data.get("attackers")
        return f"{count(n, 'attacker')} in the zone around {whose} king ({castled(data.get('castled'))})"
    if feature == "development":
        return f"{whose} development {data.get('score')}/5"
    return ""


DELTA_BASIS_EN = "decisive features of the positions at the end of the best line and of the played line, compared"


def delta_basis() -> str:
    """What the delta table compares (`delta_info.basis`). Shown neither on screen nor to the coach."""
    return DELTA_BASIS_EN


__all__ = [
    "LABEL_EN", "NO_DROP_EN", "BOOK_LABEL_EN", "BEST_SET_HONESTY_EN", "PIECE_NAME_EN", "CASTLED_EN",
    "DELTA_LABELS_EN", "DELTA_BASIS_EN",
    "label", "honesty", "piece", "castled", "material", "worst_reason", "feature", "delta_value", "delta_basis",
    "format_drop", "decided_honesty", "book_name",
]

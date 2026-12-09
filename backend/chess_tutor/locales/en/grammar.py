"""English grammar helpers: articles ("a pawn", "an inaccuracy"), plurals, lists ("e4, d4 and c4") and sentence
capitals. Pawn-unit numbers come from `analysis.severity` (`format_pawns`, `format_score`), the same strings as the
board and the eval bar.
"""
from __future__ import annotations

import re
from typing import Iterable

_VOWEL_SOUND = ("a", "e", "i", "o", "u")
_CONSONANT_SOUND = ("one", "uni", "use", "eu")
"""Words that start with a vowel letter but a consonant sound ("a one-move win", "a unique move")."""


def article(word: str) -> str:
    """`a` or `an` for the word that follows. Quotes and brackets in front of the word are skipped."""
    bare = (word or "").lstrip("‘'\"“(").lower()
    if bare[:1].isdigit():
        return "an" if _VOWEL_NUMBER.match(bare) else "a"       # "an 8.5-point drop", "an 11-point lead"
    if bare.startswith(_CONSONANT_SOUND):
        return "a"
    return "an" if bare.startswith(_VOWEL_SOUND) else "a"


_VOWEL_NUMBER = re.compile(r"8|1[18](?!\d)")
"""Numbers said with a vowel first: eight, eighty, eight hundred ...; eleven and eighteen."""


def with_article(word: str) -> str:
    return f"{article(word)} {word}"


def plural(count: int | float, singular: str, plural_form: str | None = None) -> str:
    """The noun for a count: `1 pawn`, `2 pawns`, `0 pawns`. Only the noun, the number is the caller's."""
    return singular if count == 1 else (plural_form or f"{singular}s")


def count(n: int | float, singular: str, plural_form: str | None = None) -> str:
    return f"{n} {plural(n, singular, plural_form)}"


def join(items: Iterable[str], word: str = "and") -> str:
    """`e4`, `e4 and d4`, `e4, d4 and c4` (no serial comma, the house style of the cards)."""
    items = [item for item in items if item]
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} {word} {items[-1]}"


def cap(text: str) -> str:
    """Capital first letter, the rest unchanged (`your knight` -> `Your knight`, SAN such as `exd5` stays as it is)."""
    if not text or _PAWN_SAN.match(text):
        return text           # a pawn move or a square starts lower case on purpose ("exd5 is a good move")
    return text[0].upper() + text[1:]


_PAWN_SAN = re.compile(r"[a-h](?:x[a-h])?[1-8]")


__all__ = ["article", "with_article", "plural", "count", "join", "cap"]

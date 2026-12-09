"""Korean particle (josa) choice: "은/는", "이/가", "을/를", "으로/로" by the final consonant (batchim) of the word as read
aloud (SAN, square, piece name). The frontend has the same rules (`frontend/src/i18n/ko/grammar.ts`)."""
from __future__ import annotations

# Final consonant as read aloud: None = none, "ㄹ" = rieul ("로" in 으로/로), "o" = any other. SAN ends in a digit
# (Bxf3 → "삼"); promotion (e8=Q → "큐") and castling (O-O → "오") end in a Latin letter.
_DIGIT_JONG = {"0": "o", "1": "ㄹ", "2": None, "3": "o", "4": None,
               "5": None, "6": "o", "7": "ㄹ", "8": "ㄹ", "9": None}
# Latin letter names: only L, M, N, R (엘·엠·엔·알) have a batchim.
_LETTER_JONG = {"L": "ㄹ", "M": "o", "N": "o", "R": "ㄹ"}


def _jong(word: str) -> str | None:
    """Batchim kind of the last character as read (`_DIGIT_JONG`). Check and annotation marks and quotes are not read; a
    parenthesised addition is skipped (`나이트(g8)` → "나이트"); Latin letters are read by name (`e8=Q` → "큐")."""
    token = (word or "").rstrip("+#!?]》”’\"' ")
    while token.endswith(")") and "(" in token:
        token = token[:token.rindex("(")].rstrip()
    token = token.rstrip("+#!?]》”’\"' ")
    if not token:
        return None
    last = token[-1]
    if last in _DIGIT_JONG:
        return _DIGIT_JONG[last]
    code = ord(last)
    if 0xAC00 <= code <= 0xD7A3:
        rest = (code - 0xAC00) % 28
        return None if rest == 0 else ("ㄹ" if rest == 8 else "o")
    return _LETTER_JONG.get(last.upper())


def _j(word: str, with_jong: str, without_jong: str) -> str:
    """Attach the particle that fits the batchim: `_j("Bxf3", "은", "는")` → "Bxf3은". "으로/로" is "로" after a rieul."""
    if word is None:
        return without_jong      # no word: the particle alone (never "None" + particle)
    word = str(word)
    jong = _jong(word)
    if with_jong == "으로" and jong == "ㄹ":
        return f"{word}{without_jong}"
    return f"{word}{with_jong if jong else without_jong}"


josa = _j
"""Public name of `_j`, for other modules that pick the particle after a SAN or square."""


__all__ = ["josa"]

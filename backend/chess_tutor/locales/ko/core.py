"""The analysis core's Korean: fills the fact sheet's human-text fields (`label_text`, `honesty_text`, `text`,
`castled_text`, `type_text`, `reason`, `feature_text`, delta `best`/`played`). The core emits only keys and numbers and
calls this pack through `chess_tutor.locales.core_text()` (hook shape: `locales.CoreText`)."""
from __future__ import annotations

from typing import Any

import chess

from ...analysis.severity import format_pawns, format_score


LABEL_KO = {
    "ok": "괜찮은 수",
    "inaccuracy": "부정확",
    "mistake": "실수",
    "blunder": "큰 실수",
    "unjudged": "판정 보류",
}
"""On-screen judgement label names; same as `judgement.name` in the frontend's Korean pack (`i18n/ko/palette.ts`,
`tests/test_shared_parity.py`)."""

NO_DROP_KO = "하락 없음"
"""On-screen text for no drop (zero or negative) or a move in the best set; same wording as the frontend's `formatDrop`."""

BOOK_LABEL_KO = "이론 수"
"""On-screen name of an opening book move (label `ok`); same as `judgement.name.book` in the frontend's Korean pack. Its
badge is the shorter "이론" (`judgement.bookBadge`), so the card never shows the same word twice."""

BEST_SET_HONESTY_KO = ("둔 수는 최선수 묶음에 든다(엔진 최선수이거나 최선수와 평가가 거의 같다). 의미 있는 하락이 없다 — "
                       "하락 숫자를 말하지 말고 최선수와 같은 급의 수로 쓸 것. 작은 차이는 엔진 측정 오차다.")
"""LLM instruction for a move in the best set. No number: a noise number (0.12) would be reported as a drop."""


def label(label: Any) -> str:
    """Unknown keys pass through."""
    return LABEL_KO.get(label, label)


def format_drop_ko(drop: float | None) -> str:
    """A score drop as a change: `3.3점 하락`, or `하락 없음` for zero or negative. Never "eval −3.3": next to an eval
    value (+0.7) it reads as "I am 3.3 behind"."""
    if drop is None:
        return "-"
    if drop < 0 or format_pawns(drop) == "0.0":
        return NO_DROP_KO
    return f"{format_pawns(drop)}점 하락"


def decided_honesty_ko(kind: str, score: float | None, mate: int | None = None) -> str:
    """Honesty sentence (LLM instruction) for a decided position; `score` and `mate` are from the side reading the
    sentence. `kind` is the mover's state (`severity.decided_state`). Without a score the number and the won/lost wording
    are left out."""
    if kind == "winning":
        tail = ("수를 둔 쪽이 수 뒤에도 +5.0 이상 앞서 있어 실수로 치지 않는다. "
                "이 수를 실수라고 단정하지 말 것.")
    else:
        tail = "판정하지 않는다. 이 수를 좋다/나쁘다로 단정하지 말고 국면 설명만 할 것."
    if score is None:
        return f"이미 승부가 기운 포지션이다. {tail}"
    side = "이미 이긴" if score > 0 else "이미 진"
    return f"{side} 포지션이다(평가 {format_score(score, mate)}). {tail}"


def book_name_ko(book: dict | None) -> str:
    """"B01 Scandinavian Defense"; "known opening" when there is no name."""
    book = book or {}
    text = " ".join(str(part) for part in (book.get("eco"), book.get("name")) if part)
    return text or "알려진 오프닝"


def _near_ko(drop: float, near: dict) -> str:
    """Near-threshold tail: the drop, its distance to the threshold, the re-measurement error and the two possible labels."""
    return (f"하락폭({drop:.2f})이 문턱에서 {near['distance']:.2f}밖에 안 떨어져 있다"
            f"(재측정 오차 ±{near['error']:.1f}). "
            f"'{LABEL_KO[near['low']]}'인지 '{LABEL_KO[near['high']]}'인지 단정하지 말 것.")


def _honesty_book(p: dict) -> str:
    head = f"둔 수는 오프닝 이론에 있는 수다({book_name_ko(p['book'])})."
    if p["label"] == "ok":
        text = (f"{head} 부정확·실수라고 부르지 말고, 평가 차이({format_pawns(p['drop'])}점)를 실수의 근거로 말하지 말 것. "
                f"알려진 오프닝 수라고 소개할 것.")
    else:
        text = (f"{head} 그래도 평가가 {format_pawns(p['drop'])}점 떨어져 '{LABEL_KO[p['label']]}'다. "
                f"이론에 있다는 것과 손해를 함께 말하고, 사실 시트에 있는 근거만 댈 것.")
    if p["near"] is not None:
        text += " " + _near_ko(p["drop"], p["near"])
    return text


def _honesty_best_set(p: dict) -> str:
    text = BEST_SET_HONESTY_KO
    if p["book"] is not None:
        text += f" 오프닝 이론에 있는 수이기도 하다({book_name_ko(p['book'])})."
    return text


_DRAW_RULE_KO = {
    "repetition": "둔 수로 같은 포지션이 세 번째로 나와 게임이 무승부로 끝났다(3회 반복).",
    "fifty": "둔 수로 50수 동안 잡기도 폰 이동도 없게 되어 게임이 무승부로 끝났다(50수 규칙).",
}

_DRAW_AVOID_KO = {"repetition": "반복을 피하는 수", "fifty": "잡기나 폰 이동으로 50수를 끊는 수"}


def _honesty_claimed_draw(p: dict) -> str:
    """The move that ended the game in a claimed draw. The score is from the mover's side, not flipped for the viewer."""
    score = format_score(p["score"], p["mate"])
    head = f"{_DRAW_RULE_KO[p['rule']]} 수 직전 평가는 둔 쪽 기준 {score}였다."
    if p["outcome"] == "gave_up":
        text = (f"{head} 앞서던 판을 무승부로 넘긴 수다(평가 {format_pawns(p['drop'])}점 하락, "
                f"'{LABEL_KO[p['label']]}'). {_DRAW_AVOID_KO[p['rule']]}가 있었다고만 말하고, 엔진 최선수였다는 말이나 "
                f"사실 시트 밖의 이유를 대지 말 것.")
    elif p["outcome"] == "saved":
        text = (f"{head} 밀리던 판을 무승부로 지킨 수다. 실수라고 부르지 말고 비김을 지켜 낸 수로 말할 것. "
                f"엔진의 1순위 수는 수순을 모르고 잰 수라 최선수나 대신 둘 수로 권하지 말 것.")
    else:
        text = f"{head} 평가가 비슷한 판이었다. 큰 손해나 이득으로 말하지 말 것."
    if p["near"] is not None:
        text += " " + _near_ko(p["drop"], p["near"])
    return text


_ALLOWED_DRAW_KO = {
    "repetition": "이 수 뒤 상대가 같은 포지션을 세 번째로 만들어 무승부를 요구했고 게임이 그렇게 끝났다(3회 반복).",
    "fifty": "이 수 뒤 상대가 50수 규칙으로 무승부를 요구했고 게임이 그렇게 끝났다(50수 규칙).",
}


def _honesty_allowed_draw(p: dict) -> str:
    """A move that let the opponent claim a draw. The score is **from the mover's side**."""
    score = format_score(p["score"], p["mate"])
    text = (f"{_ALLOWED_DRAW_KO[p['rule']]} 수 직전 평가는 둔 쪽 기준 {score}였고, 이 수로 상대가 비길 길이 열렸다"
            f"(평가 {format_pawns(p['drop'])}점 하락, '{LABEL_KO[p['label']]}'). 엔진은 수순을 몰라 이 수 뒤를 앞선 판으로 "
            f"재지만 그 숫자를 말하지 말고, {_DRAW_AVOID_KO[p['rule']]}가 필요했다고만 말할 것.")
    if p["near"] is not None:
        text += " " + _near_ko(p["drop"], p["near"])
    return text


_HONESTY = {
    "decided": lambda p: decided_honesty_ko(p["kind"], p["score"], p["mate"]),
    "claimed_draw": _honesty_claimed_draw,
    "allowed_draw": _honesty_allowed_draw,
    "best_set": _honesty_best_set,
    "near": lambda p: _near_ko(p["drop"], p),
    # The eval after the played move came out higher than the best line's: only a difference between two searches, so
    # "the difference is small" would contradict the number.
    "negative_drop": lambda p: (f"둔 수가 엔진 최선 수순보다 못하지 않다(둔 수 쪽 평가가 오히려 "
                                f"{format_pawns(p['drop'])}점 높게 나왔다. 검색끼리의 차이다). "
                                f"최선과 같은 급의 수로 쓰고, 최선보다 낫다고 단정하지 말 것."),
    "small_drop": lambda p: (f"평가 차이가 작다({format_pawns(p['drop'])}점). 이유를 강하게 말하지 말고 "
                             f"'취향 차이에 가깝다'는 쪽으로 쓸 것."),
    "drop": lambda p: (f"평가가 {format_pawns(p['drop'])}점 떨어져 '{LABEL_KO[p['label']]}'다. "
                       f"사실 시트에 있는 근거만 댈 것."),
    "book": _honesty_book,
}
"""Honesty reason key (`severity.HONESTY_KEYS`) → LLM instruction. The LLM follows these as written, so each says what
not to say."""


def honesty(reason: dict) -> str:
    return _HONESTY[reason["key"]](reason["params"])


PIECE_NAME_KO = {chess.PAWN: "폰", chess.KNIGHT: "나이트", chess.BISHOP: "비숍",
                 chess.ROOK: "룩", chess.QUEEN: "퀸", chess.KING: "킹"}
"""Piece names; used by the fact sheet's `material.counts` keys, a hanging piece's `piece` and the worst piece's `type_text`."""


def piece(piece_type: int) -> str:
    return PIECE_NAME_KO[piece_type]


CASTLED_KO = {True: "캐슬링 완료", False: "캐슬링 안 함", None: "캐슬링 여부 불명"}
"""Three castling states; None is "unknown": no guessing from the king square alone (`features._castled_from_stack`)."""


def castled(state: Any) -> str:
    return CASTLED_KO.get(state, "불명")


def material_text_ko(diff: int) -> str:
    """`diff` is from the sentence's "my" side (positive = I am ahead). The card renderer calls it again with the sign
    flipped for a viewer looking at the opponent's move."""
    if diff == 0:
        return "물량 동등"
    return f"내가 {abs(diff)}점 {'앞선다' if diff > 0 else '뒤진다'}"


material = material_text_ko


def worst_reason_ko(mobility: int, max_mobility: int, blockers: list[str], owner: str = "같은 편") -> str:
    """Reason sentence for the worst piece; `blockers` are squares of same-side pieces. The fact sheet carries the
    colour-neutral owner "같은 편" ("same side"), since "my pieces" would be wrong for one colour."""
    return (f"갈 수 있는 칸이 {mobility}개뿐이다(이론 최대 {max_mobility})"
            + (f", {owner} 기물 {', '.join(blockers)}가 길을 막는다" if blockers else ""))


def worst_reason(mobility: int, max_mobility: int, blockers: list[str]) -> str:
    return worst_reason_ko(mobility, max_mobility, blockers)


DELTA_LABELS = {
    "material": "물량",
    "bishop_pair": "비숍 쌍",
    "passed_pawns": "통과한 폰",
    "king_safety": "킹 안전",
    "development": "전개",
}
"""Comparison table row names (keys from `features.DELTA_FEATURES`, same order)."""


def feature(key: str) -> str:
    return DELTA_LABELS[key]


def delta_text(feature: str, data: dict, *, mover_is_viewer: bool = True) -> str:
    """`data` is the structured value from `features._extract` (mover's side); `""` for an unknown row. With
    `mover_is_viewer` False (the viewer looks at the opponent's move) the person flips and material is negated. True
    is what the fact sheet carries in `delta[].best/played`."""
    who = "내" if mover_is_viewer else "상대"
    if feature == "material":
        diff = int(data.get("diff") or 0)
        return material_text_ko(diff if mover_is_viewer else -diff)
    if feature == "bishop_pair":
        return f"{who} 비숍 쌍 {'유지' if data.get('has') else '없음'}"
    if feature == "passed_pawns":
        count = data.get("count") or 0
        return f"{who} 통과한 폰 {count}개" if count else f"{who} 통과한 폰 없음"
    if feature == "king_safety":
        return f"{who} 킹존 공격자 {data.get('attackers')}명({castled(data.get('castled'))})"
    if feature == "development":
        return f"{who} 전개 {data.get('score')}/5"
    return ""


delta_value = delta_text


DELTA_BASIS_KO = "최선 수순 / 둔 수 수순 끝 포지션의 결정적 특징 비교"


def delta_basis() -> str:
    return DELTA_BASIS_KO


__all__ = [
    "LABEL_KO", "NO_DROP_KO", "BOOK_LABEL_KO", "BEST_SET_HONESTY_KO", "PIECE_NAME_KO", "CASTLED_KO",
    "DELTA_LABELS", "DELTA_BASIS_KO",
    "label", "honesty", "piece", "castled", "material", "worst_reason", "feature", "delta_value", "delta_basis",
    "format_drop_ko", "decided_honesty_ko", "book_name_ko",
    "material_text_ko", "worst_reason_ko", "delta_text",
]

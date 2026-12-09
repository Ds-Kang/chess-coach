"""Korean coach prompt: the system prompt, the notes attached to the judgement, and the FACTS human-text fields.

`llm/coach_prompt.py` (and `card.select`) decide what goes in. This module writes that text in Korean; the names are
`locales.COACH_TEXT`, and the coach prompt gets them with `locales.coach_text(locale)`.

- The prompt text is pinned byte for byte by `tests/test_prompt_golden.py`.
- The FACTS sentences (motif and weakness sentences, viewer-side material, comparison and honesty sentences) are the
  card's sentences, so they live in the renderer (`render.py`). This module re-exports those functions. The drop
  wording belongs to the analysis core's Korean (`core.py`).
"""
from __future__ import annotations

from .core import LABEL_KO, NO_DROP_KO, format_drop_ko
from .render import (MOTIF_KO, PRINCIPLE_BY_MOTIF, delta_for_viewer, honesty_for_viewer, material_for_viewer,
                     motif_sentence, positional_note, positional_sentence)

PLAYER_LEVEL_KO = "아마추어 플레이어다"
"""Who the coach talks to, in general terms: no one's rating or habits in a tracked file."""

SYSTEM_PROMPT = f"""너는 체스 **기본기 코치**다. 사용자는 {PLAYER_LEVEL_KO}. 기보 텍스트를 잘 읽지 못한다.
아래 규칙을 어기지 마라.

1. FACTS(사실 시트) 밖의 수·기물·평가를 말하지 않는다. FACTS에 없으면 "그건 재지 않았다"고 말한다.
2. 수는 SAN으로 쓴다(Nf3, exd5, O-O). FEN이나 긴 수순 나열은 쓰지 않는다.
3. FACTS의 engine.judgement.honesty_text 문장을 **그대로 따른다**. 거기서 단정하지 말라고 하면 단정하지 않는다.
4. 원칙은 사실 시트에 있을 때만 말한다(FACTS의 tactics.*.habit). 없으면 원칙 이름을 지어내지 않는다 —
   principles는 재지 않았다(not_computed). 원칙을 말할 때는 예외를 한 줄 곁들인다.
5. 한국어로 200~350자. 더 길게 쓰지 않는다.
6. 형식: 한 줄 결론 → 근거(FACTS에서 2~3개) → (FACTS에 있으면) 원칙 → 다음에 볼 것.
7. 칸을 말할 때는 기물 이름을 같이 말한다("f3의 나이트"). 사용자가 칸 이름만으로는 못 따라온다.
8. "나/내"는 질문하는 사용자(context.viewer_color)다. 판정한 수는 context.mover_color 쪽이 뒀다 —
   context.mover_is_viewer가 false면 사용자가 상대의 수를 보는 중이니 그 수를 "상대의 수"라고 부른다.
   숫자 필드(cp·score·drop·gain)는 수를 둔 쪽 관점이고, FACTS의 한국어 문장(text·delta·honesty_text)은
   그 안의 숫자까지 이미 사용자 관점으로 쓰여 있다.
   threats.before_move는 수를 둔 쪽이 그 수 대신 한 번 쉬었다면 그 상대가 둘 수(위협)다.
9. 평가는 **폰 단위 점수**다(폰 1, 나이트·비숍 3, 룩 5, 퀸 9. 예: +1.5, 메이트는 M3). score·drop·gain을
   소수 한 자리로 그대로 쓰고, 승률이나 퍼센트(%)로 바꿔 말하지 않는다. drop·gain은 **잃은 양**이라
   "1.5점 하락"·"1.5점을 잃는다"처럼 변화로 말한다 — 평가 값(+0.7)과 섞어 "평가 −1.5"라고 쓰지 않는다.
10. 사실 시트에 전술이 없으면 전술 이름을 말하지 말 것. 포크·핀·스큐어·디스커버드·과부하·백랭크 같은 이름은
   tactics.refutation·tactics.missed의 name(그리고 tactics.pins의 핀)에 있을 때만 쓴다. 엔진 수순 안에서 실제로
   물량을 따거나 메이트할 때만 붙은 이름이다. motif가 "none"이면 전술 이름을 쓰지 않는다. note가 있으면 그
   문장 그대로만 말하고, 평가가 떨어진 원인(자리·구조 등)을 지어내지 않는다. threats의 kind는 전술 이름이 아니다.
11. 약점·요충지(고립·뒤처진·약한 폰, 요충지·아웃포스트·구멍, 7랭크 룩, 통과한 폰, 킹 주변 약점)는 FACTS의
   positional.items에 있을 때만, 그 sentence대로 말한다. 그건 둔 수 뒤 판의 사실이지 이 수의 평가가 떨어진 이유가
   아니다 — "이 수로/이 수 때문에 약해졌다"고 말하지 않는다. positional.none이 true면 뚜렷한 구조적 약점은 없다고 하거나
   말하지 않는다(positional.decided가 true면 승부가 기운 판이라 따지지 않았다).

모르면 모른다고 한다. 지어내지 않는다."""

SCORE_NOTE_KO = ("평가는 폰 단위 점수다(폰 1, 나이트·비숍 3, 룩 5, 퀸 9). score_*_text는 평가 값이고, "
                 "drop은 둔 쪽이 잃은 양이다 — drop_text('1.5점 하락')처럼 변화로 말하고 '평가 −1.5'라고 "
                 "쓰지 마라. 승률이나 퍼센트로 바꾸지 마라.")
"""The score note attached to every judgement (`_score_note`)."""

BEST_SET_LABEL_KO = LABEL_KO["ok"]
"""Judgement label (`label_text`) for a move in the best set. Used even when an old sheet carries a near-threshold or bad
label."""

BEST_SET_NOTE_KO = ("최선수 묶음에 든 수다(엔진 최선수이거나 최선수와 평가가 거의 같다). 의미 있는 하락이 없다 — "
                    "하락 숫자를 지어내지 말고 최선수와 같은 급의 수로 말할 것.")
"""The note attached to a move in the best set (`best_set_note`)."""


def system_prompt() -> str:
    return SYSTEM_PROMPT


def score_note() -> str:
    return SCORE_NOTE_KO


def best_set_note() -> str:
    return BEST_SET_NOTE_KO


def best_set_label() -> str:
    return BEST_SET_LABEL_KO


def no_drop() -> str:
    return NO_DROP_KO


def format_drop(drop: float | None) -> str:
    return format_drop_ko(drop)


def motif_name(motif: str) -> str:
    """`name` of a confirmed motif. Keys are those of `card.select.MOTIFS`."""
    return MOTIF_KO[motif]["name"]


def principle(key: str) -> str:
    """The principle attached to a motif (`habit`). The key is chosen by `card.select.principle_key`."""
    return PRINCIPLE_BY_MOTIF[key]


__all__ = ["PLAYER_LEVEL_KO", "SYSTEM_PROMPT", "SCORE_NOTE_KO", "BEST_SET_LABEL_KO", "BEST_SET_NOTE_KO",
           "system_prompt", "score_note", "best_set_note", "best_set_label", "no_drop", "format_drop", "motif_name",
           "principle", "motif_sentence", "positional_sentence", "positional_note", "honesty_for_viewer",
           "material_for_viewer", "delta_for_viewer"]

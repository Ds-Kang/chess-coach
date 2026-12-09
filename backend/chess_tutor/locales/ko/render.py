"""Line plans → Korean sentences; never calls an LLM. `card.select` decides what to say, this module writes one Korean
sentence per sentence key (`_SENTENCES`): particles (`josa.py`), person, word order.
It does not import `chess_tutor.llm`: the chat `template` event must finish within 0.2 s (`tests/test_locales.py` checks
the imports). Every line also carries `squares` and `moves`; the frontend draws them and the sentence is the caption."""
from __future__ import annotations

from typing import Any, Callable

import chess

from ...analysis.severity import format_pawns, format_score
from ...card import select as S
from .. import pack_common as P

from .core import (  # noqa: F401
    BEST_SET_HONESTY_KO,
    BOOK_LABEL_KO,
    DELTA_LABELS,
    LABEL_KO,
    NO_DROP_KO,
    PIECE_NAME_KO,
    book_name_ko,
    decided_honesty_ko,
    delta_text,
    format_drop_ko,
    material_text_ko,
)

from .josa import _j, josa

ME, OPPONENT = S.ME, S.OPPONENT

KIND_KO = {
    "capture": "기물을 잡는 수", "mate": "메이트로 가는 수",
    "fork": "두 개를 동시에 노리는 수",
    # Whose camp is not said: a threat always points at the mover's camp.
    "infiltrate": "진영 깊숙이 파고드는 수",
    "other": "조용한 노림수",
}
"""Kind names for threats without a piece name (`kind` of `threats.classify_threat`)."""

ANSWER_MIN = 200
ANSWER_MAX = 350
"""Character range of the template answer. Same as the coach prompt's "200-350 characters"."""

SOURCE = "render_ko"

CASTLED_KO = {True: "캐슬링 완료", False: "캐슬링 안 함"}
"""None (castling unknown) has no text: what is unknown is not said."""

MOTIF_KO: dict[str, dict[str, str]] = {
    # name: short name for cards and lists. found: the word that fills "더 좋은 수 X에는 ___이/가 있었어요".
    "fork": {"name": "포크", "found": "포크"},
    "discovered_attack": {"name": "디스커버드 공격", "found": "디스커버드 공격"},
    "discovered_check": {"name": "디스커버드 체크", "found": "디스커버드 체크"},
    "pin": {"name": "핀", "found": "핀"},
    "skewer": {"name": "스큐어", "found": "스큐어"},
    "pinned_defender": {"name": "묶인 수비 기물", "found": "핀에 묶인 수비 기물을 노리는 수"},
    "removal_of_defender": {"name": "수비 기물 없애기", "found": "수비 기물 없애기"},
    "overload": {"name": "과부하", "found": "과부하 공략"},
    "recapture_allows_mate": {"name": "되잡으면 메이트", "found": "되잡으면 메이트가 되는 잡기"},
    "trapped": {"name": "갇힌 기물", "found": "기물 가두기"},
    "hanging": {"name": "걸린 기물", "found": "걸린 기물 잡기"},
    "loose_material": {"name": "흩어진 기물 줍기", "found": "지켜지지 않은 기물 줍기"},
    "promotion": {"name": "승격", "found": "폰 승격"},
    "threatens_mate": {"name": "메이트 위협", "found": "메이트 위협"},
    "mate": {"name": "메이트", "found": "메이트"},
    "back_rank_mate": {"name": "백랭크 메이트", "found": "백랭크 메이트"},
}
"""Korean motif names (keys from `card.select.MOTIFS`); the tactic names `verify` looks for come from `name` too."""

MOTIF_NAME_EXTRA_KO = {"double_check": "더블 체크"}
"""Labels that are not motif keys (`motif.name`): a discovered check that is a double check."""

NO_LINE_LOSS_KO = "4수 안에 기물을 잃는 수순은 보이지 않아요."
EVEN_TRADE_KO = "4수 안의 교환은 맞교환이라 물량은 그대로예요."
WORSE_POSITION_KO = "엔진은 이 수 뒤 포지션을 더 나쁘게 봐요."
DEEPER_KO = "엔진이 본 이유는 더 깊은 수순에 있어요."
"""Fragments for a bad move with no material change (`note.quiet`). No cause is asserted: a deeper search finds a material
line behind 22% of such moves (measured, depth 22)."""

PRINCIPLE_BY_MOTIF = {
    "hanging_moved_into_attack": "원칙: 기물을 옮기기 전에 그 칸을 상대가 공격하는지 확인해요. 수순 안에서 되찾으면 예외예요.",
    "hanging_ignored_threat": "원칙: 수를 고르기 전에 상대의 직전 수가 무엇을 노리는지 먼저 봐요. 더 큰 반격이 있으면 예외예요.",
    "hanging_defender_moved_away": "원칙: 기물을 옮기기 전에 그 기물이 지키던 것이 무엇인지 확인해요.",
    "hanging_line_opened": "원칙: 기물을 옮기기 전에 그 기물이 막고 있던 줄이 무엇인지 확인해요.",
    "fork": "원칙: 두 기물이 한 수에 함께 공격받는 자리(같은 나이트 거리·같은 줄)를 피해요.",
    "skewer": "원칙: 값진 기물을 같은 줄에 앞뒤로 세워 두지 않아요.",
    "pin": "원칙: 핀에 묶인 기물은 수비로 치지 않고, 묶인 기물을 더 공격받지 않게 해요.",
    "pinned_defender": "원칙: 핀에 묶인 기물은 수비로 치지 않아요.",
    "overload": "원칙: 한 기물이 두 곳을 지키고 있으면 둘 다 지켜지는 게 아니에요.",
    "back_rank_mate": "원칙: 킹 앞 폰이 다 막혀 있으면 숨 쉴 칸을 하나 만들어 둬요.",
}
"""Refutation motif → one-line principle (keys from `card.select.PRINCIPLE_MOTIFS`)."""

_PIECE_KO = {chess.piece_name(piece_type): name for piece_type, name in PIECE_NAME_KO.items()}

_COLOUR_KO = {"light": "흰", "dark": "검은"}

_TAG_KO = {("weakness", ME): "내 약점", ("weakness", OPPONENT): "상대 약점",
           ("strength", ME): "내 강점", ("strength", OPPONENT): "상대 강점"}


# The plan's sides ("me"/"opponent") are already viewer-relative (`card.select`). The plan carries `mover` because, when
# the owner is Black and looks at a White move, "the move I played" would call the opponent's piece mine. When the
# game's owner is unknown (`pack_common.viewing`) the viewer is White, and the sides are 백 and 흑 throughout.

class _BySide:
    """One word per side: the person ("내"/"상대"), or the colour ("백"/"흑") when the owner is unknown."""
    __slots__ = ("person", "colour")

    def __init__(self, person: dict[str, str], colour: dict[str, str]) -> None:
        self.person, self.colour = person, colour

    def __getitem__(self, side: str) -> str:
        return (self.person if P.viewer_known() else self.colour)[side]


_LABEL = _BySide({ME: "내", OPPONENT: "상대"}, {ME: "백", OPPONENT: "흑"})

_GA = _BySide({ME: "내가", OPPONENT: "상대가"}, {ME: "백이", OPPONENT: "흑이"})

_NEUN = _BySide({ME: "나는", OPPONENT: "상대는"}, {ME: "백은", OPPONENT: "흑은"})

_UI = _BySide({ME: "내", OPPONENT: "상대의"}, {ME: "백의", OPPONENT: "흑의"})
"""Attributive form for whose reply: "상대의 최선 응수", "내 최선 응수" ("나의" reads badly)."""

_NOUN = _BySide({ME: "나", OPPONENT: "상대"}, {ME: "백", OPPONENT: "흑"})

_EGE = _BySide({ME: "나에게", OPPONENT: "상대에게"}, {ME: "백에게", OPPONENT: "흑에게"})


def _other(side: str) -> str:
    return S.other_side(side)


def _bare(side: str) -> bool:
    """My own move is said without a person ("e4는 …"); with the owner unknown every side is named."""
    return side == ME and P.viewer_known()


def _mover_ui(mover: str) -> str:
    return "" if _bare(mover) else f"{_UI[mover]} "


def _head(p: dict) -> str:
    return f"{_mover_ui(p['mover'])}{p['san']}"


def _name(piece: str | None) -> str:
    return _PIECE_KO.get(piece, "기물") if piece else "기물"


def _piece_ko(who: str, piece: str, square: str) -> str:
    """The square goes before the piece ("내 e7 퀸"): a particle after a parenthesis (`퀸(e7)`) is read differently by
    different readers."""
    return f"{who} {square} {piece}".strip()


def _target_ko(t: dict, owner: bool = True) -> str:
    who, name = _LABEL[t["side"]], _name(t["piece"])
    if name == "킹":
        return f"{who} 킹" if owner else "킹"
    return _piece_ko(who if owner else "", name, t["square"])


def _pieces_ko(victims: list[dict]) -> str:
    out = ""
    last = None
    for i, v in enumerate(victims):
        if i:
            out = _j(out, "과", "와") + " "
        out += _piece_ko(_LABEL[v["side"]] if v["side"] != last else "", _name(v["piece"]), v["square"])
        last = v["side"]
    return out


def _pieces_obj(victims: list[dict]) -> str:
    return _j(_pieces_ko(victims), "을", "를")


def _targets_obj(items: list[dict]) -> str:
    text, last = "", None
    for i, item in enumerate(items):
        if i:
            text = _j(text, "과", "와") + " "
        text += _target_ko(item, owner=item["side"] != last)
        last = item["side"]
    return _j(text, "을", "를")


def _from_opening(opening: str | None) -> str:
    """"Sicilian Defense에 나오는 " before "알려진 오프닝 수": the name stays in English (no Korean names in the pack), so
    it takes "에", which does not change with the final sound."""
    return f"{opening}에 나오는 " if opening else ""


def _theory(opening: str | None, bare: str = "이론") -> str:
    """"Sicilian Defense 이론" (the opening's theory), or `bare` without a name."""
    return f"{opening} 이론" if opening else bare


def _label_ko(label: Any) -> str:
    return LABEL_KO.get(label, label)


def _kind_ko(kind: str | None) -> str:
    return KIND_KO.get(kind or "other", "노림수")


def _motif_name(name: str) -> str:
    return MOTIF_NAME_EXTRA_KO.get(name) or MOTIF_KO[name]["name"]


def say(plan: dict | None) -> str:
    """No plan gives `""`."""
    if not plan:
        return ""
    return _SENTENCES[plan["key"]](plan["params"])


# Honesty: on-screen sentences for the viewer in plain words; `judgement.honesty_text` is an LLM instruction with raw values.

def _score_words(known: bool) -> tuple[str, str, str]:
    """(score name, viewer subject, opponent subject). With the owner's colour unknown it is White's side, like the eval
    bar and graph."""
    if known:
        return "내 평가", "내가", "상대가"
    return "백 기준 평가", "백이", "흑이"


def _score_text(p: dict) -> str | None:
    return None if p["score"] is None else format_score(p["score"], p["mate"])


def _honesty_losing(p: dict) -> str:
    score = _score_text(p)
    name = _score_words(p["viewer_known"])[0]
    if score is None:
        return "이미 승부가 기운 포지션이에요. 그래서 이 수를 좋다 나쁘다로 가르지 않아요."
    return f"이미 승부가 기운 포지션이에요({name} {score}). 그래서 이 수를 좋다 나쁘다로 가르지 않아요."


def _honesty_winning(p: dict) -> str:
    # One point of view only (the viewer): number, sign and subject must all point at the same side.
    score = _score_text(p)
    name, viewer_ga, other_ga = _score_words(p["viewer_known"])
    if p["leader"] == ME:
        head = (f"{viewer_ga} 이미 크게 앞선 포지션이에요({name} {score}). " if score
                else f"{viewer_ga} 이미 크게 앞선 포지션이에요. ")
        return head + f"이 수 뒤에도 {name}가 +5.0 이상이라 실수로 치지 않아요."
    head = (f"{other_ga} 이미 크게 앞선 포지션이에요({name} {score}). " if score
            else f"{other_ga} 이미 크게 앞선 포지션이에요. ")
    return head + f"이 수 뒤에도 {name}가 −5.0 이하라 {other_ga[:-1]}의 실수로 치지 않아요."


def _conclusion_decided(p: dict) -> str:
    """Who is well ahead, with the pre-move eval: mine, or White's when the owner's colour is unknown."""
    score = _score_text(p)
    if p["viewer_known"]:
        state = "크게 앞서 있어요" if p["leader"] == ME else "크게 불리해요"
        return f"지금 {_j(score, '으로', '로')} {state}." if score else f"지금 {state}."
    side = "백이" if p["leader"] == ME else "흑이"
    if score is None:
        return f"지금 {side} 크게 앞서 있어요."
    return f"지금 백 기준 평가 {_j(score, '으로', '로')} {side} 크게 앞서 있어요."


def _honesty_near_book(p: dict) -> str:
    # A book move judged decent gets no drop number.
    low, high = _label_ko(p["low"]), _label_ko(p["high"])
    lost = f"{format_pawns(p['drop'])}점 하락이라 " if p["bad"] else ""
    return (f"이론에 있는 수지만 {lost}{_j(f'‘{low}’', '과', '와')} ‘{high}’의 경계예요. "
            f"다시 계산하면 판정이 바뀔 수 있으니 등급보다 이유를 봐 주세요.")


def _honesty_near(p: dict) -> str:
    # A drop is written as a change ("1.1점 하락"); "eval 1.1" would be confused with an eval value (+0.7).
    low, high = _label_ko(p["low"]), _label_ko(p["high"])
    return (f"{format_pawns(p['drop'])}점 하락은 {_j(f'‘{low}’', '과', '와')} ‘{high}’의 경계예요. "
            f"다시 계산하면 판정이 바뀔 수 있으니 등급보다 이유를 봐 주세요.")


def _ahead_before(p: dict, score: str, level: str) -> str:
    """Who was ahead before a draw, from the viewer's side; `level` is the sentence for an even score."""
    name, viewer_ga, other_ga = _score_words(p["viewer_known"])
    if p["score"] >= 0.5:
        return f"그 전에는 {viewer_ga} 앞서 있었어요({name} {score})."
    if p["score"] <= -0.5:
        return f"그 전에는 {other_ga} 앞서 있었어요({name} {score})."
    return f"{level}({name} {score})."


_DRAW_HOW = {"repetition": "같은 수를 반복해", "fifty": "50수 동안 잡기도 폰 이동도 없어"}
"""How the claimed draw came about, for the head sentence ("같은 수를 반복해 무승부가 됐어요")."""


def _honesty_claimed_draw(p: dict) -> str:
    """The last move ended the game in a claimed draw: what drew it, and who was ahead before. A losing side that drew
    "held the draw" (무승부를 지켰어요); the subject is the mover."""
    subject = _loss_who(p["who"])
    result = "무승부를 지켰어요" if p["outcome"] == "saved" else "무승부가 됐어요"
    head = f"{subject}{_DRAW_HOW[p['rule']]} {result}."
    score = _score_text(p)
    if score is None:
        return head
    return f"{head} {_ahead_before(p, score, '그 전 평가도 비슷했어요')}"


_DRAW_WHY = {"repetition": "같은 포지션을 세 번째로 만들어", "fifty": "50수 규칙을 채워"}

_GAME_OVER = {"checkmate": "체크메이트예요.", "stalemate": "스테일메이트라 무승부예요.",
              "insufficient_material": "양쪽 모두 메이트할 기물이 모자라는 포지션을 만들어 무승부예요.",
              "repetition": "같은 포지션을 반복해 무승부예요.", "fifty": "50수 규칙을 채워 무승부예요."}

_DRAW_WHY_END = {"gave_up": "앞서던 판이 무승부로 끝났어요.", "saved": "밀리던 판을 무승부로 지켰어요.",
                 "level": "게임이 무승부로 끝났어요."}

_DRAW_END = {"gave_up": "앞서던 판을 무승부로 끝낸 수예요", "saved": "밀리던 판을 무승부로 지킨 수예요",
             "level": "비슷한 판을 무승부로 끝낸 수예요"}


_ALLOWED_HOW = {"repetition": "같은 수를 반복해", "fifty": "50수 규칙으로"}

_ALLOWED_WHY = {"repetition": "같은 포지션을 세 번째로 만들", "fifty": "50수 규칙으로 비길"}


def _honesty_allowed_draw(p: dict) -> str:
    """A move that let the opponent claim a draw: who drew and how, then who was ahead before. The side that drew is the
    mover's opponent."""
    claimer = _GA[_other(p["who"])]
    head = f"이 수 뒤 {claimer} {_ALLOWED_HOW[p['rule']]} 무승부를 만들었어요."
    score = _score_text(p)
    if score is None:
        return head
    return f"{head} {_ahead_before(p, score, '그 전 평가는 비슷했어요')}"


def _next_allowed_draw(p: dict) -> str:
    if p["mover"] == ME:
        return ("다음에 볼 것: 이 수 전 포지션에서 같은 포지션이 반복되지 않는 수를 찾아보세요." if p["rule"] == "repetition"
                else "다음에 볼 것: 이 수 전 포지션에서 폰을 밀거나 기물을 바꿔 50수를 끊는 수를 찾아보세요.")
    return "다음에 볼 것: 무승부로 끝나기 전 수순을 보드에서 따라가 보세요."



def _tail(p: dict) -> str:
    return say(p["tail"])


def _loss_who(mover: str) -> str:
    return "" if _bare(mover) else f"{_GA[mover]} "


def _refutation_motif(p: dict) -> str:
    attacker = _LABEL[_other(p["mover"])]
    lead = f"{_head(p)} 뒤 {attacker} 수순에서 " if p["pre"] else f"{_head(p)} 뒤 "
    return f"{lead}{say(p['body'])}{_tail(p)}."


def _refutation_moved_into_attack(p: dict) -> str:
    return (f"{_j(_head(p), '은', '는')} 공격받는 칸으로 옮긴 수예요. "
            f"{_GA[_other(p['mover'])]} {_j(p['move'], '으로', '로')} {_j(_target_ko(p['target']), '을', '를')} "
            f"잡아요{_tail(p)}.")


def _refutation_ignored_threat(p: dict) -> str:
    mover = p["mover"]
    lost = (f"{_UI[_other(mover)]} 위협을 놓쳤어요" if _bare(mover)
            else f"{_GA[mover]} {_UI[_other(mover)]} 위협을 놓쳤어요")
    return (f"{lost}. 두기 전부터 공격받던 {_j(_target_ko(p['target']), '을', '를')} "
            f"{_GA[_other(p['mover'])]} {_j(p['move'], '으로', '로')} 잡아요{_tail(p)}.")


def _refutation_defender_moved_away(p: dict) -> str:
    return (f"{_j(_head(p), '으로', '로')} {_target_ko(p['target'])}의 수비가 빠졌어요. "
            f"{_GA[_other(p['mover'])]} {_j(p['move'], '으로', '로')} 그 기물을 잡아요{_tail(p)}.")


def _refutation_line_opened(p: dict) -> str:
    return (f"{_j(_head(p), '으로', '로')} 막고 있던 줄이 열려 {_j(_target_ko(p['target']), '이', '가')} 공격받게 됐어요. "
            f"{_GA[_other(p['mover'])]} {_j(p['move'], '으로', '로')} 잡아요{_tail(p)}.")


def _body_words(p: dict) -> tuple[str, str]:
    """The key move of a motif description as subject ("상대 Nf6+이") and as means ("상대 Kb7로"), so one clause never has
    two subjects. Without a move: "수순이"/"수순으로"."""
    who = _LABEL[p["actor"]] if p["actor"] else ""
    san = p["move"]
    ga = f"{who} {_j(san, '이', '가')}".strip() if san else f"{who} 수순이".strip()
    ro = f"{who} {_j(san, '으로', '로')}".strip() if san else f"{who} 수순으로".strip()
    return ga, ro


def _body_piece(p: dict) -> str:
    """The piece executing the motif ("e1 룩"); it belongs to the side playing the key move, so no person word is added."""
    piece = p["piece"]
    return _piece_ko("", _name(piece["piece"]), piece["square"]) if piece else ""


def _body_discovered_check(p: dict) -> str:
    ga, ro = _body_words(p)
    piece = _body_piece(p)
    tail = "더블 체크예요" if p["double"] else "디스커버드 체크예요"
    return f"{ro} 열린 줄로 {_j(piece, '이', '가')} 킹에 체크를 거는 {tail}" if piece else f"{ga} {tail}"


def _body_discovered_attack(p: dict) -> str:
    ga, ro = _body_words(p)
    piece = _body_piece(p)
    if piece:
        return f"{ro} 열린 줄로 {_j(piece, '이', '가')} {_targets_obj([p['target']])} 노리는 디스커버드 공격이에요"
    return f"{ga} {_targets_obj([p['target']])} 노리는 디스커버드 공격이에요"


def _pin_behind(p: dict) -> str:
    if p["absolute"]:
        return "킹"
    return _name(p["behind"]["piece"]) if p["behind"] else ""


def _body_pin(p: dict) -> str:
    ga, _ro = _body_words(p)
    behind = _pin_behind(p)
    where = f"{behind} 앞에 " if behind else ""
    return f"{ga} {_targets_obj([p['target']])} {where}묶는 핀이에요"


def _body_pin_existing(p: dict) -> str:
    # The pin already existed and the key move exploits it ("d5가 묶인 나이트를 노려요").
    ga, _ro = _body_words(p)
    behind = _pin_behind(p)
    pinned = _j(_target_ko(p["target"]), "이", "가")
    shield = f"{_j(behind, '을', '를')} 가리는 " if behind else ""
    return f"{pinned} {_body_piece(p)}에 묶여 {shield}핀이에요. {ga} 그 틈을 노려요"


def _body_mate(p: dict) -> str:
    ga, _ro = _body_words(p)
    what = "백랭크 메이트" if p["back_rank"] else "메이트"
    n = p["mate_in"]
    return f"{ga} {what}로 이어져요" + (f"({n}수)" if isinstance(n, int) and n > 1 else "")


def _missed_later(p: dict) -> str:
    return f"(이어서 {p['move']})" if p["later"] else ""


def _missed_single(p: dict) -> str:
    """E.g. "대신 더 좋은 수 Bxf7+에는 디스커버드 공격이 있었어요 — 퀸을 딸 수 있었어요"; "상대의 더 좋은 수 …" for the opponent's
    move."""
    found = MOTIF_KO[p["motif"]]["found"]
    head = "대신 더 좋은 수" if p["mover"] == ME else f"{_UI[p['mover']]} 더 좋은 수"
    return f"{head} {p['best']}에는 {_j(found, '이', '가')} 있었어요{_missed_later(p)}{say(p['gain'])}."


def _missed_among_many(p: dict) -> str:
    found = MOTIF_KO[p["motif"]]["found"]
    return (f"{_lead(p['mover'])} {', '.join(p['names'])}처럼 좋은 수가 여럿 있었어요. "
            f"그중 {p['best']}에는 {_j(found, '이', '가')} 있었어요{_missed_later(p)}{say(p['gain'])}.")


def _threat_what_capture(p: dict) -> str:
    if p["others"]:
        return f"{_pieces_obj(p['taken'])} 잡으며 {_pieces_ko(p['others'])}도 노리는 수"
    return f"{_pieces_obj(p['taken'])} 잡는 수"


def _clause_subject(p: dict) -> str:
    return _j(_name(p["actor"]), "이", "가")


def _threat_clause_capture(p: dict) -> str:
    tail = f" {_pieces_ko(p['others'])}도 노려요" if p["others"] else ""
    return f"{_clause_subject(p)} {_pieces_obj(p['taken'])} 잡{'고' if tail else '아요'}{tail}"


def _note_quiet(p: dict) -> str:
    head = EVEN_TRADE_KO if p["exchanged"] else NO_LINE_LOSS_KO
    return f"{head} {DEEPER_KO if p['deeper'] else WORSE_POSITION_KO}"


def _motif_line(p: dict) -> str:
    # Same text as the board arrow label: name + "상대 수"/"내 수" (viewer-relative, `viz.motifScene`). The person goes on
    # the move, not the name: "opponent's hanging piece" reads backwards.
    head = "전술" if p["which"] == "refutation" else "놓친 전술"
    return f"{head}: {_motif_name(p['name'])}" + (f" · {_LABEL[p['actor']]} 수 {p['move']}" if p["move"] else "")


# Weaknesses and outposts: only facts about the current board. No advice and nothing tying it to this move; "노려요"
# ("attacks") only for a piece attacking right now.

def _sides(owner: str) -> tuple[str, str, str]:
    """(owner, the other side, the other side as a noun): "내", "상대", "상대" or "상대", "내", "나"."""
    return _LABEL[owner], _LABEL[_other(owner)], _NOUN[_other(owner)]


def _positional_weak_pawn(p: dict) -> str:
    who, them, _noun = _sides(p["owner"])
    sq = p["square"]
    if p["type"] == "backward":
        head = f"{who} {sq} 폰은 옆 폰들보다 뒤처져 폰으로 지킬 수 없는 약한 폰이에요."
    else:
        head = f"{who} {sq} 폰은 옆 파일에 같은 편 폰이 없는 고립된 약한 폰이에요."
    attackers, defenders = p["attackers"], p["defenders"]
    heavy = _PIECE_KO[p["heavy"]] if p["heavy"] else None
    file_ = p["file"]
    if heavy and file_ and attackers >= 2:
        attack = f"{file_}파일의 {them} {_j(heavy, '을', '를')} 포함해 {them} 기물 {attackers}개가 노리고"
    elif heavy and file_:
        attack = f"{file_}파일의 {them} {_j(heavy, '이', '가')} 노리고"
    else:
        attack = f"{them} 기물 {attackers}개가 노리고"
    guard = f"{who} 기물 {defenders}개가 지켜요" if defenders else f"지키는 {who} 기물은 없어요"
    return f"{head} {attack}, {guard}."


def _shelter_open_file(p: dict) -> str:
    # "a file without pawns" means no pawn of the king's side: the attacker's pawn may still be on that file (Qg3 + g2).
    who, them, _noun = _sides(p["owner"])
    return f"{who} 폰이 없는 {p['file']}파일에 {them} {_j(_PIECE_KO[p['piece']], '이', '가')} 있"


def _shelter_colour(p: dict) -> str:
    # No square name (g7): there is no pawn on it any more, so reading it as "my g7 pawn" would be wrong.
    _who, _them, them_noun = _sides(p["owner"])
    return f"킹 앞 {p['file']}파일 폰이 떠났고 {_COLOUR_KO[p['colour']]} 칸 비숍은 {them_noun}에게만 있"


def _positional_king_shelter(p: dict) -> str:
    who, them, _noun = _sides(p["owner"])
    head = f"{who} 킹 주변이 약해요 — {'고, '.join(say(r) for r in p['reasons'])}어요."
    # If the previous sentence already named the opponent's queen, the queen note is not repeated (`queen_note` is false).
    return f"{head} {them} 퀸이 판에 있어요." if p["queen_note"] else head


def _positional_passed_pawn(p: dict) -> str:
    who, them, _noun = _sides(p["owner"])
    return (f"{them} {p['square']} 폰은 통과한 폰이에요. 승격까지 {p['to_go']}칸 남았고, "
            f"막거나 잡을 {who} 폰이 없어요.")


def _positional_outpost_piece(p: dict) -> str:
    who, them, _noun = _sides(p["owner"])
    name = _PIECE_KO[p["piece"]] if p["piece"] else "기물"
    return (f"{them} {_j(name, '이', '가')} {p['square']} 요충지에 있어요. "
            f"{who} 폰으로는 쫓아낼 수 없고, {them} 폰이 받쳐 줘요.")


def _positional_rook_seventh(p: dict) -> str:
    who, them, _noun = _sides(p["owner"])
    pawns = p["pawns"]
    tail = f"그 줄에 {who} 폰이 {pawns}개 있어요." if pawns else f"{who} 킹은 맨 뒷줄에 있어요."
    return f"{them} {p['square']} 룩이 {who} 진영 둘째 줄까지 들어왔어요. {tail}"


# Fact panel: every on-screen sentence is in the polite haeyo style, with no developer terms.

def _judgement_best_set(p: dict) -> str:
    # No drop number. If the raw value is 0.1 or more, say once that it is calculation noise.
    what = "엔진 최선수" if p["engine_best"] else "최선수와 차이 없는 수"
    noise = " 아주 작은 점수 차이는 엔진 계산 오차예요." if p["noise"] else ""
    return f"{_GA[p['mover']]} 둔 수 {p['san']} — {what}, {NO_DROP_KO}.{noise}"


def _judgement_near(p: dict) -> str:
    drop = format_drop_ko(p["drop"])
    lead = (f"{_theory(p['opening'])}에 있는 수지만 {_j(drop, '이에요', '예요')}"
            if p["opening"] is not None else drop)
    return (f"{_GA[p['mover']]} 둔 수 {p['san']} — {lead}. "
            f"{_j(_label_ko(p['low']), '과', '와')} {_label_ko(p['high'])} 사이예요.")


def _judgement_label(p: dict) -> str:
    badge = p["badge"]
    return f"{_label_ko(p['label'])}{(' ' + badge) if badge else ''}"


def _with_pv(head: str, p: dict) -> str:
    strip = " ".join(p["pv"])
    return f"{head}. 이어지는 수순: {strip}." if strip else f"{head}."


def _best_played(p: dict) -> str:
    return _with_pv(f"{_LABEL[p['mover']]} 수가 곧 최선수예요", p)


def _best_first_in_set(p: dict) -> str:
    # The played move is in the best set too: no "the best move is X".
    mover = p["mover"]
    return _with_pv(f"엔진이 꼽은 {_mover_ui(mover)}1순위는 {_j(p['best'], '이에요', '예요')}. "
                    f"{_LABEL[mover]} 수도 차이 없는 좋은 수예요", p)


def _best_best(p: dict) -> str:
    return _with_pv(f"{_mover_ui(p['mover'])}최선수는 {_j(p['best'], '이에요', '예요')}", p)


def _threat(p: dict) -> str:
    # With a known target piece, name it instead of "a quiet threat"; the name includes the square, so the square tail goes.
    named = say(p["what"])
    kind_ko = named or _kind_ko(p["kind"])
    tail = f" 노리는 칸: {', '.join(p['targets'])}." if p["targets"] and not named else ""
    mover = p["mover"]
    return (f"{_GA[mover]} 한 번 쉬면 {_NEUN[_other(mover)]} {_j(p['threat'], '을', '를')} "
            f"둘 수 있어요. {kind_ko}이고, {_GA[mover]} {format_pawns(p['gain'])}점을 잃어요.{tail}")


def _threat_after(p: dict) -> str:
    # The mover is the side that loses: looking at the opponent's move, "상대가" ("the opponent") loses.
    mover = p["mover"]
    kind_ko = say(p["what"]) or _kind_ko(p["kind"])
    return (f"{_GA[mover]} 수를 둔 뒤 {_UI[_other(mover)]} 최선 응수는 "
            f"{_j(p['reply'], '이에요', '예요')} — {kind_ko}. 그 수순에서 {_GA[mover]} "
            f"{format_pawns(p['gain'])}점을 잃어요.")


def _hanging_subject(side: str, piece: str | None, square: Any) -> str:
    return _piece_ko(_LABEL[side], _name(piece), str(square or ""))


def _hanging(p: dict) -> str:
    attackers = ", ".join(p["attackers"])
    return (f"{_j(_hanging_subject(p['side'], p['piece'], p['square']), '은', '는')} 지켜 주는 기물 없이 공격받고 있어요"
            + (f"(공격하는 기물: {attackers})." if attackers else "."))


def _pin(p: dict) -> str:
    pinned = _piece_ko(_LABEL[p["pinned"]["side"]], _name(p["pinned"]["piece"]), p["pinned"]["square"])
    pinner = _piece_ko(_LABEL[p["pinner"]["side"]], _name(p["pinner"]["piece"]), p["pinner"]["square"])
    behind = "킹" if p["behind"] == "king" else _name(p["behind"])
    return f"{_j(pinned, '이', '가')} {pinner}에 묶여 있어요(뒤에 {behind})."


def _feature_worst_piece(p: dict) -> str:
    """Only the number of reachable squares: the activity ratio and "heuristic" stay off screen."""
    who = _LABEL[p["mover"]]
    text = f"{who} 기물 중 가장 답답한 건 {_j(p['piece_label'], '이에요', '예요')}."
    mobility = p["mobility"]
    if mobility is not None:
        text += (" 갈 수 있는 칸이 없어요." if mobility == 0
                 else f" 갈 수 있는 칸이 {mobility}개뿐이에요." if mobility <= 3
                 else f" 갈 수 있는 칸은 {mobility}개예요.")
        if p["blockers"]:
            text += f" {who} 기물 {_j(', '.join(p['blockers']), '이', '가')} 길을 막고 있어요."
    return text


def _feature_king(p: dict) -> str:
    castled_ko = CASTLED_KO.get(p["castled"])   # unknown (None): leave castling out
    text = f"{_LABEL[p['mover']]} 킹은 {p['square']}에 있어요" + (f"({castled_ko})." if castled_ko else ".")
    attackers = p["attackers"]
    if attackers is not None:
        opp = _LABEL[_other(p["mover"])]
        text += (f" 킹 주변을 노리는 {opp} 기물은 {attackers}개예요." if attackers
                 else f" 킹 주변을 노리는 {opp} 기물은 없어요.")
    return text


def _material_ui(diff: int) -> str:
    if diff == 0:
        return "물량이 같아요"
    return f"{_GA[ME]} {abs(diff)}점 {'앞서요' if diff > 0 else '뒤져요'}"


def _delta(p: dict) -> str:
    """When the played move is in the best set too the head is "1순위 수를 두면": "최선수를 두면" would read as if the played
    move were not best."""
    lead = "1순위 수를 두면" if p["first_in_set"] else "최선수를 두면"
    return f"{DELTA_LABELS[p['feature']]}: {lead} {say(p['best'])}. 둔 수로는 {say(p['played'])}."


# One delta cell (haeyo style, viewer's side): the values of `core.delta_text` in plain words, with no activity numbers.

def _delta_passed(p: dict) -> str:
    who = _LABEL[p["side"]]
    return f"{who} 통과한 폰이 {p['count']}개예요" if p["count"] else f"{who} 통과한 폰은 없어요"


def _delta_king(p: dict) -> str:
    who = _LABEL[p["side"]]
    return f"{who} 킹 주변을 노리는 기물이 {p['count']}개예요" if p["count"] else f"{who} 킹 주변을 노리는 기물은 없어요"


def _delta_development(p: dict) -> str:
    score = f"{p['score']}/5"
    return f"{_LABEL[p['side']]} 기물 전개가 {_j(score, '이에요', '예요')}"


def _plan_maneuver(p: dict) -> str:
    # The route belongs to a piece of the mover in the best line.
    piece = _PIECE_KO[p["piece"]] if p["piece"] else p["symbol"]
    route = p["route"]
    return f"엔진 최선 수순 속 {_LABEL[p['mover']]} 계획: {piece} {route[0]} → {' → '.join(route[1:])}."


def _width(p: dict) -> str:
    # Plies are not a screen unit: the plan already converted them to moves.
    head = ONLY_MOVE_KO if p["count"] == 1 else ""
    tail = f"손해는 약 {p['moves']}수 뒤에 물량 차이로 드러나요." if p["moves"] is not None else ""
    return " ".join(part for part in (head, tail) if part)



def _why_defused(p: dict) -> str:
    return f"{_UI[_other(p['mover'])]} 최선 응수는 여전히 {_j(p['threat'], '이지만', '지만')}, 이제는 위협이 되지 않아요."


def _why_reply_clause(p: dict) -> str:
    return f"{_head(p)} 뒤 {_GA[_other(p['mover'])]} {_j(p['reply'], '을', '를')} 두면 {say(p['clause'])}."


def _lead(mover: str) -> str:
    return "대신" if mover == ME else f"{_EGE[mover]}는"


# Template answer: the deterministic chat "summary", haeyo style, from the viewer's side (`docs/WEBAPP_CONTRACT.md`
# section 5).

def _topic(p: dict) -> str:
    return _j(_head(p), "은", "는")


def _evidence_best(p: dict) -> str:
    # When the played move is in the best set too, "the best move is X" reads as if it were not best.
    mover_ui = _mover_ui(p["mover"])
    lead = f"엔진이 꼽은 {mover_ui}1순위는" if p["first_in_set"] else f"{mover_ui}최선수는"
    strip = " ".join(p["pv"])
    if strip:
        return f"{lead} {p['best']}, 이어지는 수순은 {_j(strip, '이에요', '예요')}."
    return f"{lead} {_j(p['best'], '이에요', '예요')}."


ONLY_MOVE_KO = "괜찮은 수가 하나뿐인 포지션이에요."


def _evidence_threat(p: dict) -> str:
    # A named target says what the move takes ("내 e5 폰을 잡는 수"), as the card's threat line does.
    what = say(p["what"]) or _kind_ko(p["kind"])
    return (f"{_GA[p['mover']]} 한 번 쉬면 {_NEUN[_other(p['mover'])]} {_j(p['threat'], '을', '를')} "
            f"둘 수 있어요({what}, {format_pawns(p['gain'])}점 손해).")


_SENTENCES: dict[str, Callable[[dict], str]] = {
    "honesty.losing": _honesty_losing,
    "honesty.winning": _honesty_winning,
    "honesty.best_set": lambda p: "최선수와 차이 없어요. 아주 작은 점수 차이는 엔진 계산 오차라 하락으로 치지 않아요.",
    "honesty.near_book": _honesty_near_book,
    "honesty.near": _honesty_near,
    "honesty.near_same": lambda p: (f"{format_pawns(p['drop'])}점 하락은 판정 기준에 가까워요. "
                                    f"다시 계산하면 판정이 바뀔 수 있어요."),
    "honesty.negative_drop": lambda p: "엔진 최선 수순 못지않은 수예요. 최선수와 같은 급으로 보면 돼요.",
    "honesty.small": lambda p: f"최선수와 차이가 작아요({format_pawns(p['drop'])}점). 취향 차이에 가까워요.",
    "honesty.drop": lambda p: f"{format_pawns(p['drop'])}점 하락이라 ‘{_label_ko(p['label'])}’예요.",
    "honesty.claimed_draw": _honesty_claimed_draw,
    "honesty.allowed_draw": _honesty_allowed_draw,
    "judgement.unjudged": lambda p: (f"{_GA[p['mover']]} 둔 수는 {_j(p['san'], '이에요', '예요')}. "
                                     f"이미 승부가 기운 포지션이라 판정하지 않아요."),
    "judgement.winning": lambda p: (f"{_GA[p['mover']]} 둔 수는 {_j(p['san'], '이에요', '예요')}. "
                                    f"이미 크게 앞선 포지션이라 실수로 치지 않아요."),
    "judgement.book": lambda p: (f"{_GA[p['mover']]} 둔 수 {p['san']} — {BOOK_LABEL_KO}, "
                                 f"{_from_opening(p['opening'])}알려진 오프닝 수예요."),
    "judgement.best_set": _judgement_best_set,
    "judgement.near": _judgement_near,
    "judgement.book_bad": lambda p: (f"{_GA[p['mover']]} 둔 수 {p['san']} — {_judgement_label(p)}, "
                                     f"{_theory(p['opening'])}에 있는 수지만 "
                                     f"{_j(format_drop_ko(p['drop']), '이에요', '예요')}."),
    "judgement.plain": lambda p: (f"{_GA[p['mover']]} 둔 수 {p['san']} — {_judgement_label(p)}, "
                                  f"{format_drop_ko(p['drop'])}."),
    "judgement.pending": lambda p: (f"{_GA[p['mover']]} 둔 수는 {_j(p['san'], '이에요', '예요')}. "
                                    f"판정은 아직 없어요."),
    "why": lambda p: " ".join(say(part) for part in p["parts"]),
    "why.book_bad": lambda p: (f"{_topic(p)} {_theory(p['opening'], '오프닝 이론')}에 있는 수지만 "
                               f"{format_pawns(p['drop'])}점을 잃어요."),
    "why.book": lambda p: f"{_topic(p)} {_from_opening(p['opening'])}알려진 오프닝 수예요.",
    "why.book_engine_best": lambda p: "엔진이 꼽은 최선수이기도 해요.",
    "why.book_engine_first": lambda p: f"엔진이 꼽은 1순위는 {_j(p['best'], '이에요', '예요')}.",
    "why.claimed_draw": lambda p: f"{_topic(p)} {_DRAW_WHY[p['rule']]} {_DRAW_WHY_END[p['outcome']]}",
    "why.game_over": lambda p: f"{_topic(p)} {_GAME_OVER[p['kind']]}",
    "why.claimed_draw_avoid": lambda p: f"{_lead(p['mover'])} {_j(p['best'], '이', '가')} 게임을 이어 가는 수였어요.",
    "why.allowed_draw": lambda p: (f"{_topic(p)} {_GA[_other(p['mover'])]} {_ALLOWED_WHY[p['rule']]} 수 있게 해 줬어요. "
                                   + (f"그 무승부로 {format_pawns(p['drop'])}점을 잃었어요." if p["drop"] >= 0.5
                                      else "비슷한 판이라 큰 손해는 아니었어요.")),
    "why.engine_best": lambda p: f"{_topic(p)} 엔진이 꼽은 최선수예요.",
    "why.also_good": lambda p: f"{', '.join(p['names'])}도 차이 없는 좋은 수예요.",
    "why.prevented": lambda p: (f"이 수 뒤에는 {_UI[_other(p['mover'])]} {_j(p['threat'], '이', '가')} "
                                f"더 이상 통하지 않아요."),
    "why.defused": _why_defused,
    "why.old_threat": lambda p: "두기 전부터 있던 노림수예요.",
    "why.reply_clause": _why_reply_clause,
    "why.reply": lambda p: f"{_head(p)} 뒤 {_UI[_other(p['mover'])]} 최선 응수는 {_j(p['reply'], '이에요', '예요')}.",
    "why.many_good": lambda p: f"{_lead(p['mover'])} {', '.join(p['names'])}처럼 좋은 수가 여럿 있었어요.",
    "why.best": lambda p: f"{_lead(p['mover'])} {_j(p['best'], '이', '가')} 최선이었어요.",
    "why.in_best_set": lambda p: f"{_topic(p)} 엔진 최선수와 차이 없는 좋은 수예요.",
    "why.ok_many": lambda p: (f"{_topic(p)} 괜찮은 수예요. 엔진이 보기엔 {', '.join(p['names'])}처럼 "
                              f"더 좋은 수가 여럿 있어요."),
    "why.ok": lambda p: f"{_topic(p)} 괜찮은 수예요. 엔진의 최선은 {_j(p['best'], '이에요', '예요')}.",
    "refutation.moved_into_attack": _refutation_moved_into_attack,
    "refutation.ignored_threat": _refutation_ignored_threat,
    "refutation.defender_moved_away": _refutation_defender_moved_away,
    "refutation.line_opened": _refutation_line_opened,
    "refutation.motif": _refutation_motif,
    "motif_body.fork": lambda p: f"{_body_words(p)[0]} {_targets_obj(p['targets'])} 함께 노리는 포크예요",
    "motif_body.discovered_check": _body_discovered_check,
    "motif_body.discovered_attack": _body_discovered_attack,
    "motif_body.pin": _body_pin,
    "motif_body.pin_existing": _body_pin_existing,
    "motif_body.skewer": lambda p: (f"{_body_words(p)[0]} {_j(_target_ko(p['front']), '을', '를')} 몰아내고 "
                                    f"뒤의 {_j(_target_ko(p['back'], owner=False), '을', '를')} 노리는 스큐어예요"),
    "motif_body.pinned_defender": lambda p: (f"{_j(_target_ko(p['guarded']), '을', '를')} 지키는 "
                                             f"{_j(_target_ko(p['defender'], owner=False), '이', '가')} 핀에 묶여 "
                                             f"지키지 못해요. {_body_words(p)[0]} 그 틈을 노려요"),
    "motif_body.removal_of_defender": lambda p: (f"{_body_words(p)[0]} {_j(_target_ko(p['guarded']), '을', '를')} 지키던 "
                                                 f"{_j(_target_ko(p['defender'], owner=False), '을', '를')} "
                                                 f"먼저 없애는 수비 기물 없애기예요"),
    "motif_body.overload": lambda p: (f"{_body_words(p)[0]} {_j(_target_ko(p['target']), '을', '를')} 지키던 기물을 "
                                      f"끌어내요. 한 기물이 두 곳을 지키다 무너지는 과부하예요"),
    "motif_body.recapture_allows_mate": lambda p: (f"{_body_words(p)[0]} {_targets_obj([p['target']])} 잡아요. "
                                                   f"되잡으면 메이트라서 사실상 공짜예요"),
    "motif_body.trapped": lambda p: f"{_body_words(p)[1]} {_j(_target_ko(p['target']), '이', '가')} 도망칠 칸 없이 갇혀요",
    "motif_body.hanging": lambda p: f"{_body_words(p)[0]} {_targets_obj([p['target']])} 잡아요",
    "motif_body.loose_material": lambda p: f"{_body_words(p)[0]} 지켜지지 않은 기물을 차례로 주워요",
    "motif_body.promotion": lambda p: f"{_body_words(p)[1]} 폰이 승격해요",
    "motif_body.threatens_mate": lambda p: (f"{_body_words(p)[0]} 메이트를 노려요. "
                                            f"그걸 막느라 다른 기물을 지킬 틈이 없어요"),
    "motif_body.mate": _body_mate,
    "motif_body.named": lambda p: f"{_body_words(p)[0]} {_j(MOTIF_KO[p['motif']]['name'], '이에요', '예요')}",
    "tail.lose_piece": lambda p: f" — {_loss_who(p['mover'])}{_j(_name(p['piece']), '을', '를')} 잃어요",
    "tail.lose_material": lambda p: f" — {_loss_who(p['mover'])}물량 {p['gain']}점을 잃어요",
    "tail.net_loss": lambda p: f" — 결국 {_loss_who(p['mover'])}물량 {p['gain']}점을 잃어요",
    "missed.single": _missed_single,
    "missed.among_many": _missed_among_many,
    "gain.piece": lambda p: f" — {_j(_name(p['piece']), '을', '를')} 딸 수 있었어요",
    "gain.material": lambda p: f" — 물량 {p['gain']}점을 딸 수 있었어요",
    "threat_what.capture": _threat_what_capture,
    "threat_what.fork": lambda p: f"{_pieces_obj(p['targets'])} 동시에 노리는 수",
    "threat_what.attack": lambda p: f"{_pieces_obj(p['targets'])} 노리는 수",
    "threat_clause.mate": lambda p: "메이트로 이어져요",
    "threat_clause.capture": _threat_clause_capture,
    "threat_clause.fork": lambda p: f"{_clause_subject(p)} {_pieces_obj(p['targets'])} 동시에 노려요",
    "threat_clause.attack": lambda p: f"{_clause_subject(p)} {_pieces_obj(p['targets'])} 노려요",
    "note.quiet": _note_quiet,
    "motif.line": _motif_line,
    "positional.weak_pawn": _positional_weak_pawn,
    "positional.king_shelter": _positional_king_shelter,
    "positional.passed_pawn": _positional_passed_pawn,
    "positional.outpost_piece": _positional_outpost_piece,
    "positional.rook_seventh": _positional_rook_seventh,
    "shelter.open_file": _shelter_open_file,
    "shelter.damaged": lambda p: f"킹 앞 폰 {p['count']}개가 없거나 앞으로 나갔",
    "shelter.colour": _shelter_colour,
    "best.played": _best_played,
    "best.first_in_set": _best_first_in_set,
    "best.best": _best_best,
    "alternatives": lambda p: "비슷하게 괜찮은 수: " + ", ".join(p["moves"]) + ".",
    "threat": _threat,
    "threat_prevented.played": lambda p: (f"{_LABEL[p['mover']]} 수 {p['played']} 뒤에는 {_UI[_other(p['mover'])]} "
                                          f"노림수 {_j(p['threat'], '이', '가')} 더 이상 통하지 않아요."),
    "threat_prevented.best": lambda p: f"최선수를 두면 노림수 {_j(p['prevents'], '은', '는')} 더 이상 통하지 않아요.",
    "threat_defused": lambda p: (f"{_LABEL[p['mover']]} 수 {p['played']} 뒤에도 {_UI[_other(p['mover'])]} 최선 응수는 "
                                 f"{_j(p['threat'], '이에요', '예요')}. 다만 이제는 위협이 되지 않아요."),
    "threat_allowed": lambda p: f"{_GA[p['mover']]} 수를 둔 뒤에도 {_j(p['threat'], '이', '가')} 그대로 남아요.",
    "threat_after": _threat_after,
    "hanging": _hanging,
    "mate_threat.now": lambda p: f"{_GA[p['mover']]} 지금 {_j(p['move'], '으로', '로')} 메이트할 수 있는 포지션이에요.",
    "mate_threat.if_pass": lambda p: (f"{_GA[p['mover']]} 한 번 쉬면 {_NEUN[_other(p['mover'])]} "
                                      f"{_j(p['move'], '으로', '로')} 메이트할 수 있어요."),
    "pin": _pin,
    "feature.worst_piece": _feature_worst_piece,
    "feature.king": _feature_king,
    "feature.material": lambda p: ("물량은 같아요." if p["diff"] == 0
                                   else f"물량은 {_GA[ME]} {abs(p['diff'])}점 {'앞서요' if p['diff'] > 0 else '뒤져요'}."),
    "delta": _delta,
    "delta_value.material": lambda p: _material_ui(p["diff"]),
    "delta_value.bishop_pair": lambda p: f"{_LABEL[p['side']]} 비숍 쌍이 {'있어요' if p['has'] else '없어요'}",
    "delta_value.passed_pawns": _delta_passed,
    "delta_value.king_safety": _delta_king,
    "delta_value.development": _delta_development,
    "plan.maneuver": _plan_maneuver,
    "width": _width,
    "conclusion.best_only": lambda p: f"이 포지션의 최선수는 {_j(p['best'], '이에요', '예요')}.",
    "conclusion.unseen": lambda p: "이 포지션은 아직 엔진이 보지 않았어요.",
    "conclusion.no_judgement": lambda p: f"{_topic(p)} 아직 판정하지 않았어요.",
    "conclusion.decided": _conclusion_decided,
    "conclusion.book": lambda p: f"{_topic(p)} {_from_opening(p['opening'])}알려진 오프닝 수예요.",
    "conclusion.book_bad": lambda p: (f"{_topic(p)} 오프닝 이론에 있지만 {_j(_label_ko(p['label']), '이에요', '예요')}"
                                      f"({format_drop_ko(p['drop'])})."),
    "conclusion.engine_best": lambda p: f"{_topic(p)} 엔진 최선수예요({NO_DROP_KO}).",
    "conclusion.game_over": lambda p: f"{_topic(p)} {_GAME_OVER[p['kind']]}",
    "conclusion.best_set": lambda p: f"{_topic(p)} 최선수와 차이 없는 좋은 수예요({NO_DROP_KO}).",
    "conclusion.ok_negative": lambda p: f"{_topic(p)} 괜찮은 수예요(엔진 최선 수순 못지않아요).",
    "conclusion.ok": lambda p: f"{_topic(p)} 괜찮은 수예요(최선과 {format_pawns(p['drop'])}점 차이).",
    "conclusion.bad": lambda p: (f"{_topic(p)} {_j(_label_ko(p['label']), '이에요', '예요')}"
                                 f"({format_drop_ko(p['drop'])})."),
    "next.allowed_draw": _next_allowed_draw,
    "conclusion.allowed_draw": lambda p: (
        f"{_topic(p)} {_EGE[_other(p['mover'])]} 무승부 길을 열어 준 "
        + (f"{_j(_label_ko(p['label']), '이에요', '예요')}({format_drop_ko(p['drop'])})." if p["label"] != "ok"
           else "수예요. 비슷한 판이라 큰 손해는 아니에요.")),
    "conclusion.claimed_draw": lambda p: (f"{_topic(p)} {_DRAW_END[p['outcome']]}"
                                          + (f"({format_drop_ko(p['drop'])})." if p["outcome"] == "gave_up" else ".")),
    "evidence.best": _evidence_best,
    "evidence.threat": _evidence_threat,
    "evidence.threat_allowed": lambda p: f"{_GA[p['mover']]} 수를 둔 뒤에도 {_j(p['threat'], '이', '가')} 그대로 남아요.",
    "evidence.threat_after": lambda p: (f"{_LABEL[p['mover']]} 수 뒤 {_UI[_other(p['mover'])]} 최선 응수는 "
                                        f"{p['reply']}이고, 그 수순에서 {_GA[p['mover']]} "
                                        f"{format_pawns(p['gain'])}점을 잃어요."),
    "evidence.prevented": lambda p: f"최선수를 두면 {_j(p['prevents'], '은', '는')} 더 이상 통하지 않아요.",
    "evidence.hanging": lambda p: (f"{_j(_hanging_subject(p['mover'], p['piece'], p['square']), '이', '가')} "
                                   f"지켜 주는 기물 없이 공격받고 있어요."),
    "evidence.revealed": lambda p: f"손해는 약 {p['moves']}수 뒤에 물량 차이로 드러나요.",
    "evidence.width": lambda p: ONLY_MOVE_KO,
    "evidence.worst_piece": lambda p: f"{_LABEL[p['mover']]} 기물 중에서는 {_j(p['piece_label'], '이', '가')} 가장 답답해요.",
    # A principle reads the same whoever played the move: no "my"/"opponent".
    "principle.threat_first": lambda p: "원칙: 수를 고르기 전에 상대가 노리는 수부터 세어 봐요. 반격이 더 크면 예외예요.",
    "principle.motif": lambda p: PRINCIPLE_BY_MOTIF[p["motif"]],
    "principle.no_free_material": lambda p: "원칙: 기물을 공짜로 내주지 않아요. 수순 안에서 되찾는 희생이면 예외예요.",
    "principle.forcing_first": lambda p: "원칙: 체크·잡기·위협 같은 강제수를 먼저 세고, 그다음에 조용한 수를 봐요.",
    "principle.single_move": lambda p: "원칙: 괜찮은 수가 하나뿐일 때는 후보를 넓히지 말고 그 한 수를 끝까지 읽어요.",
    "principle.allowed_draw": lambda p: ("원칙: 앞서 있을 때는 상대가 같은 포지션을 세 번 만들 수 있는지 먼저 봐요."
                                         if p["rule"] == "repetition"
                                         else "원칙: 앞서 있을 때는 50수가 차기 전에 폰을 밀거나 기물을 바꿔요."),
    "principle.quiet_worst_piece": lambda p: "원칙: 조용한 포지션에서는 가장 답답한 기물부터 살려요. 강제수가 있으면 그게 먼저예요.",
}
"""Sentence key (`card.select.SENTENCES`) → Korean sentence. One per key (compared by `tests/test_card_select.py`)."""



def _tag(tag: str, side: str) -> str:
    return _TAG_KO[(tag, side)] if P.viewer_known() else f"{_LABEL[side]} {_TAG_KO[(tag, ME)].split()[-1]}"


def render_line(plan: dict) -> dict:
    """A fact panel line `{kind, text, squares[], moves[]}` (+ `motif`, `positional`). The key order is part of the
    contract."""
    return P.line_dict(plan, say, _motif_name, _tag)


def render_fact_lines(factsheet: dict) -> list[dict]:
    """Kinds and order come from `card.select.fact_line_plans`; with `near_threshold` (or an unjudged move) the honesty
    line is always first (measurement noise σ≈0.03)."""
    return P.fact_lines(factsheet, render_line)


def positional_sentence(item: dict) -> str | None:
    """Up to two short sentences. None for an unknown kind."""
    return P.optional_say(S.positional_sentence_plan(item), say)


def positional_note(factsheet) -> str | None:
    """One or two sentences for a bad move with no material change (no cause asserted); None if nothing can be said."""
    return P.optional_say(S.positional_note_plan(factsheet), say)


def motif_sentence(factsheet, which: str) -> str | None:
    """The `tactics.<which>` motif as on screen (user's side). The coach prompt carries it as is."""
    return P.optional_say(S.motif_sentence_plan(factsheet, which), say)


QUESTION_FOCUS_KO = (("best", ("뒀어야", "둬야", "최선", "더 좋은", "대신")),
                     ("threat", ("노림수", "위협", "노리", "속셈", "의도")))
"""Question words → `select.ANSWER_FOCUS` (the chips "뭘 뒀어야 했어요?" and "상대 노림수는?"); any other question keeps
the default order."""


def render_answer(factsheet: dict, question: str | None = None) -> str:
    """Deterministic Korean answer from the fact sheet alone: conclusion → evidence (2-3 facts) → principle → what to look
    at next, 200-350 characters. A decided position opens with who is ahead. The question only decides which evidence
    comes first (`QUESTION_FOCUS_KO`)."""
    return P.answer(factsheet, say, ANSWER_MIN, ANSWER_MAX, P.question_focus(question, QUESTION_FOCUS_KO))


def render_template_event(factsheet: dict, question: str | None = None) -> dict:
    return P.template_event(render_answer(factsheet, question), factsheet, SOURCE)


# Coach FACTS sentences: mover's side → viewer's side (`coach_prompt.trim_facts`). Some sheet sentences are built from the
# mover's side (material `text`, delta `best`/`played`, a decided `honesty_text`); for the opponent's move they are
# rebuilt from structured data, and without it nothing is said (a blank beats a flipped fact).

def honesty_for_viewer(factsheet) -> str:
    """The honesty instruction (for the LLM) from the viewer's side; only the decided-position sentence has a point of
    view. An opening book move always says so."""
    return P.honesty_for_viewer(factsheet, best_set_text=BEST_SET_HONESTY_KO, decided_text=decided_honesty_ko,
                                book_marker="오프닝 이론",
                                book_suffix=lambda book: f" 오프닝 이론에 있는 수이기도 하다({book_name_ko(book)}).")


def material_for_viewer(factsheet, material: dict | None) -> str:
    """`""` if it cannot be built."""
    return P.material_for_viewer(factsheet, material, material_text_ko)


def delta_for_viewer(factsheet, row: dict) -> tuple[str, str] | None:
    """The row's (best, played) texts from the viewer's side. None if they cannot be built."""
    return P.delta_for_viewer(factsheet, row, delta_text)


__all__ = ["render_answer", "render_fact_lines", "render_template_event",
           "motif_sentence", "positional_note", "positional_sentence",
           "MOTIF_KO", "NO_LINE_LOSS_KO", "EVEN_TRADE_KO", "WORSE_POSITION_KO", "DEEPER_KO",
           "PRINCIPLE_BY_MOTIF",
           "honesty_for_viewer", "josa", "material_for_viewer", "delta_for_viewer",
           "LABEL_KO", "KIND_KO", "ANSWER_MIN", "ANSWER_MAX", "SOURCE", "NO_DROP_KO", "format_drop_ko"]

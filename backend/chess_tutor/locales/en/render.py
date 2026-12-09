"""Line plans -> English sentences. Never calls an LLM and imports neither `chess_tutor.llm` nor an engine (the
`template` event must be ready within 0.2 s; `tests/test_locales.py` reads the imports).
Voice: a club player around 1200; plain words, standard chess terms; sides are viewer-relative ("you", "your opponent",
then "they"); scores are pawn units, and a drop is a change ("a 1.5-point drop"), never "eval −1.5"."""
from __future__ import annotations

from contextvars import ContextVar
from typing import Any, Callable

import chess

from ...analysis.severity import format_pawns, format_score
from ...card import select as S
from .. import pack_common as P
from .core import (BEST_SET_HONESTY_EN, BOOK_LABEL_EN, LABEL_EN, NO_DROP_EN, PIECE_NAME_EN, book_name,
                   decided_honesty, delta_value, feature, format_drop, material)
from .grammar import cap, count, join, with_article

ME, OPPONENT = S.ME, S.OPPONENT

SOURCE = "render_en"

KIND_EN = {
    "capture": "takes a piece",
    "mate": "heads for mate",
    "fork": "hits two pieces at once",
    # Not "whose camp": the threat always goes into the mover's camp.
    "infiltrate": "gets deep into the other side's half",
    "other": "is a quiet threat",
}
"""Threat kinds that could not be named by their target (`threats.classify_threat`'s `kind`), said of the move
("Nxe5, which takes a piece")."""

ANSWER_MIN = 420
ANSWER_MAX = 740
"""The template answer's length window in characters: English runs about 2.1x the Korean window (200–350)."""

CASTLED_TEXT = {True: "castled", False: "not castled"}
"""None (castling unknown) has no text: what is not known is not said."""

MOTIF_EN: dict[str, dict[str, str]] = {
    # name: the short name on cards and lists. found: what the better move does ("Instead, X was better: it ___").
    "fork": {"name": "fork", "found": "sets up a fork"},
    "discovered_attack": {"name": "discovered attack", "found": "sets up a discovered attack"},
    "discovered_check": {"name": "discovered check", "found": "gives a discovered check"},
    "pin": {"name": "pin", "found": "sets up a pin"},
    "skewer": {"name": "skewer", "found": "sets up a skewer"},
    "pinned_defender": {"name": "pinned defender", "found": "hits a defender that is pinned"},
    "removal_of_defender": {"name": "removing the defender", "found": "removes a defender"},
    "overload": {"name": "overload", "found": "overloads a defender"},
    "recapture_allows_mate": {"name": "mate if recaptured", "found": "takes a piece that can't be taken back without mate"},
    "trapped": {"name": "trapped piece", "found": "traps a piece"},
    "hanging": {"name": "hanging piece", "found": "takes a hanging piece"},
    "loose_material": {"name": "loose pieces", "found": "picks up undefended pieces"},
    "promotion": {"name": "promotion", "found": "promotes a pawn"},
    "threatens_mate": {"name": "mate threat", "found": "threatens mate"},
    "mate": {"name": "mate", "found": "gives mate"},
    "back_rank_mate": {"name": "back-rank mate", "found": "gives a back-rank mate"},
}
"""English motif names (keys are `card.select.MOTIFS`); the verifier's tactic words follow them."""

MOTIF_NAME_EXTRA_EN = {"double_check": "double check"}
"""A board-block name that is not a motif key (`motif.name`): a discovered check that is a double check."""

NO_LINE_LOSS_EN = "No line within 4 moves loses material."
EVEN_TRADE_EN = "The trades within 4 moves are even, so they don't change the material."
WORSE_POSITION_EN = "The engine just rates the position after this move as worse."
DEEPER_EN = "The engine's reason lies deeper in the line."
"""Pieces of the quiet-line note (`note.quiet`); they never name a cause (a deeper search finds a material line behind
22% of these moves)."""

PRINCIPLE_BY_MOTIF = {
    "hanging_moved_into_attack": ("Principle: before you move a piece, check whether your opponent attacks that square. "
                                  "The exception: you win the material back in the line."),
    "hanging_ignored_threat": ("Principle: before you choose a move, look at what your opponent's last move threatens. "
                               "The exception: you have a bigger counterattack."),
    "hanging_defender_moved_away": "Principle: before you move a piece, check what it was defending.",
    "hanging_line_opened": "Principle: before you move a piece, check which line it was blocking.",
    "fork": ("Principle: avoid squares where one move can hit two of your pieces (a knight's jump apart, or on the same "
             "line)."),
    "skewer": "Principle: don't line up valuable pieces one behind the other.",
    "pin": "Principle: a pinned piece is not a real defender, so don't let it come under more attack.",
    "pinned_defender": "Principle: don't count a pinned piece as a defender.",
    "overload": "Principle: one piece guarding two things is not really guarding both.",
    "back_rank_mate": "Principle: when the pawns in front of your king are all on their home squares, make an escape square.",
}
"""Refutation motif -> one principle (keys are `card.select.PRINCIPLE_MOTIFS`)."""

_PIECE_EN = {chess.piece_name(piece_type): name for piece_type, name in PIECE_NAME_EN.items()}

_COLOUR_EN = {"light": "light-squared", "dark": "dark-squared"}

_TAG_EN = {("weakness", ME): "Your weakness", ("weakness", OPPONENT): "Opponent's weakness",
           ("strength", ME): "Your strength", ("strength", OPPONENT): "Opponent's strength"}


# Plan sides ("me"/"opponent") are already viewer-relative (`card.select`); these become English persons. The opponent
# is named once per text ("your opponent"), then "they"/"them"/"their": with two sides "they" can only mean the
# opponent. The helpers are called in text order, so the first one called is the one written first. When the game's
# owner is unknown (`pack_common.viewing`) the viewer is White, and the sides are "White" and "Black" throughout.

_SIDE_COLOUR_EN = {ME: "White", OPPONENT: "Black"}


def _colour(side: str) -> str | None:
    """The side's colour when the owner is unknown, else None (the side is a person)."""
    return None if P.viewer_known() else _SIDE_COLOUR_EN[side]

class _Said:
    """What the text being written has named so far: the opponent, and the moves (SAN)."""
    __slots__ = ("opponent", "sans")

    def __init__(self, opponent: bool = False, sans: frozenset[str] = frozenset()) -> None:
        self.opponent = opponent
        self.sans = set(sans)

    def copy(self) -> "_Said":
        return _Said(self.opponent, frozenset(self.sans))


_SAID: ContextVar[_Said | None] = ContextVar("render_en_said", default=None)


def _opponent_named() -> bool:
    """Whether the opponent was named before; from now on it is."""
    said = _SAID.get()
    if said is None:
        return False
    named, said.opponent = said.opponent, True
    return named


def _who(side: str) -> str:
    """Subject: "you", "your opponent", then "they"."""
    colour = _colour(side)
    if colour:
        return colour
    if side == ME:
        return "you"
    return "they" if _opponent_named() else "your opponent"


def _whom(side: str) -> str:
    """Object: "you", "your opponent", then "them"."""
    colour = _colour(side)
    if colour:
        return colour
    if side == ME:
        return "you"
    return "them" if _opponent_named() else "your opponent"


def _whose(side: str) -> str:
    """Possessive: "your", "your opponent's", then "their"."""
    colour = _colour(side)
    if colour:
        return f"{colour}'s"
    if side == ME:
        return "your"
    return "their" if _opponent_named() else "your opponent's"


def _agree(subject: str, base: str, third: str | None = None) -> str:
    """The verb for a subject: "you lose", "they lose", "your opponent loses"."""
    return base if subject in ("you", "they") else (third or f"{base}s")


def _does(side: str, base: str, third: str | None = None) -> str:
    who = _who(side)
    return f"{who} {_agree(who, base, third)}"


def _other(side: str) -> str:
    return S.other_side(side)


def _head(p: dict) -> str:
    """The judged move: "Nf3", "your opponent's Nf3"; once the opponent and the move are named, the SAN alone."""
    san = p["san"]
    said = _SAID.get()
    known = said is not None and san in said.sans
    if said is not None:
        said.sans.add(san)
    if _colour(p["mover"]):
        return san if known else f"{_whose(p['mover'])} {san}"
    if p["mover"] == ME:
        return san
    if known and said.opponent:
        return san
    return f"{_whose(OPPONENT)} {san}"


def _topic(p: dict) -> str:
    return cap(_head(p))


def _name(piece: str | None) -> str:
    """"piece" when unknown."""
    return _PIECE_EN.get(piece, "piece") if piece else "piece"


def _piece_en(whose: str, piece: str, square: str) -> str:
    head = whose or "the"
    return f"{head} {piece} on {square}" if square else f"{head} {piece}"


def _target_en(t: dict, whose: str | None = None) -> str:
    """The king has no square ("your king"). `whose` overrides the owner word."""
    owner = _whose(t["side"]) if whose is None else whose
    name = _name(t["piece"])
    if name == "king":
        return f"{owner} king"
    return _piece_en(owner, name, t["square"])


def _owned(items: list[dict], phrase: Callable[[dict, str], str]) -> list[str]:
    """`phrase(item, whose)` per item. The next piece of the same side does not repeat a long owner: "your opponent's
    rook on a8 and their king", "their rook on a8 and the king"; "your" stays "your"."""
    parts, last, owner = [], None, ""
    for item in items:
        side = item["side"]
        if side != last:
            whose = owner = _whose(side)
        elif _colour(side):
            whose = owner
        else:
            whose = "your" if side == ME else ("the" if owner == "their" else "their")
        parts.append(phrase(item, whose))
        last = side
    return parts


def _piece_phrase(v: dict, whose: str) -> str:
    return _piece_en(whose, _name(v["piece"]), v["square"])


def _pieces_en(victims: list[dict]) -> str:
    return join(_owned(victims, _piece_phrase))


def _targets_en(items: list[dict]) -> str:
    return join(_owned(items, _target_en))


def _takes_and_hits(taken: list[dict], others: list[dict]) -> str:
    """"takes your bishop on e7 and hits your knight on d7": one owner list across both groups."""
    parts = _owned(taken + others, _piece_phrase)
    head = f"takes {join(parts[:len(taken)])}"
    return f"{head} and hits {join(parts[len(taken):])}" if others else head


def _paren(opening: str | None) -> str:
    return f" ({opening})" if opening else ""


def _label(label: Any) -> str:
    return LABEL_EN.get(label, label)


def _a_label(label: Any) -> str:
    return with_article(_label(label))


def _quoted(label: Any) -> str:
    """A grade named as a name, capitalised as on the screen's labels: "between ‘Mistake’ and ‘Blunder’"."""
    return f"‘{cap(_label(label))}’"


def _kind_en(kind: str | None) -> str:
    return KIND_EN.get(kind or "other", "is a threat")


def _motif_name(name: str) -> str:
    return MOTIF_NAME_EXTRA_EN.get(name) or MOTIF_EN[name]["name"]


def _points(value: float) -> str:
    """A decimal always takes the plural ("0.5 points")."""
    return f"{format_pawns(value)} points"


def _drop_phrase(drop: float | None) -> str:
    text = format_drop(drop)
    return text if text in (NO_DROP_EN, "-") else with_article(text)


def say(plan: dict | None) -> str:
    """No plan gives `""`. A sentence inside another one goes on with what the outer one has named."""
    if not plan:
        return ""
    if _SAID.get() is not None:
        return _SENTENCES[plan["key"]](plan["params"])
    return _say_in(plan, _Said())


def _say_in(plan: dict | None, said: _Said) -> str:
    token = _SAID.set(said)
    try:
        return say(plan)
    finally:
        _SAID.reset(token)


# Honesty: the viewer gets the coach's `judgement.honesty_text` instruction in plain words with pawn-unit scores.

def _score_name(known: bool) -> str:
    """An unknown owner colour means White's score, as on the eval bar."""
    return "your eval" if known else "White's eval"


def _side_word(side: str, known: bool) -> str:
    """The subject for a side in the eval sentences: a person, or "White"/"Black" when the owner's colour is unknown."""
    if known:
        return _who(side)
    return "White" if side == ME else "Black"


def _possessive(subject: str) -> str:
    return {"you": "your", "they": "their", "your opponent": "your opponent's"}.get(subject, f"{subject}'s")


def _was(subject: str) -> str:
    return "were" if subject in ("you", "they") else "was"


def _score_text(p: dict) -> str | None:
    return None if p["score"] is None else format_score(p["score"], p["mate"])


def _honesty_losing(p: dict) -> str:
    score = _score_text(p)
    name = _score_name(p["viewer_known"])
    if score is None:
        return "The game is already decided, so this move isn't graded as good or bad."
    return f"The game is already decided ({name} {score}), so this move isn't graded as good or bad."


def _honesty_winning(p: dict) -> str:
    # One point of view only (the viewer's): number, sign and subject must point at the same side.
    score = _score_text(p)
    known = p["viewer_known"]
    name = _score_name(known)
    lead_viewer = p["leader"] == ME
    leader = _side_word(p["leader"], known)
    be = "are" if leader in ("you", "they") else "is"
    head = (f"{cap(leader)} {be} already far ahead ({name} {score}). " if score
            else f"{cap(leader)} {be} already far ahead. ")
    if lead_viewer:
        return head + f"Even after this move, {name} stays at +5.0 or more, so it doesn't count as a mistake."
    return (head + f"Even after this move, {name} stays at −5.0 or less, so it doesn't count as "
            f"{_possessive(_side_word(OPPONENT, known))} mistake.")


def _conclusion_decided(p: dict) -> str:
    """Who is well ahead, with the pre-move eval: the viewer's, or White's when the owner's colour is unknown."""
    score = _score_text(p)
    known = p["viewer_known"]
    if known:
        head = "You're well ahead" if p["leader"] == ME else "You're well behind"
        return f"{head} ({score})." if score else f"{head}."
    leader = _side_word(p["leader"], known)
    return f"{leader} is well ahead ({_score_name(known)} {score})." if score else f"{leader} is well ahead."


ONLY_MOVE_EN = "There is only one decent move in this position."

REGRADE_EN = "Another calculation could grade it differently, so focus on the reason, not the grade."


def _honesty_near_book(p: dict) -> str:
    # A book move judged good shows no drop number.
    lost = f"with {_drop_phrase(p['drop'])} " if p["bad"] else ""
    return (f"This is a book move, but {lost}it is on the border between {_quoted(p['low'])} and "
            f"{_quoted(p['high'])}. {REGRADE_EN}")


def _honesty_near(p: dict) -> str:
    # A drop is always a **change** ("a 1.1-point drop"), never "eval 1.1", which looks like an eval value (+0.7).
    return (f"{cap(_drop_phrase(p['drop']))} is on the border between {_quoted(p['low'])} and {_quoted(p['high'])}. "
            f"{REGRADE_EN}")


def _draw_tail(p: dict, even: str) -> str:
    """The score before a claimed or allowed draw: who was ahead (viewer's side)."""
    score = _score_text(p)
    known = p["viewer_known"]
    name = _score_name(known)
    if p["score"] >= 0.5 or p["score"] <= -0.5:
        ahead = _side_word(ME if p["score"] >= 0.5 else OPPONENT, known)
        return f"Before that, {ahead} {_was(ahead)} ahead ({name} {score})."
    return f"{even} ({name} {score})."


def _honesty_claimed_draw(p: dict) -> str:
    """The last move ended the game in a claimed draw: how, and who was ahead before. A side that was losing "held the
    draw"; the subject is the mover."""
    who = _who(p["who"])
    saved = p["outcome"] == "saved"
    if p["rule"] == "repetition":
        head = (f"{cap(who)} repeated the same moves and held the draw." if saved
                else f"{cap(who)} repeated the same moves, and the game was drawn.")
    else:
        head = ("After 50 moves with no capture and no pawn move, " + (f"{who} held the draw." if saved
                                                                      else "the game was drawn."))
    if _score_text(p) is None:
        return head
    return f"{head} {_draw_tail(p, 'The position before was about even too')}"


_DRAW_WHY = {"repetition": "repeats the position for the third time", "fifty": "completes the 50-move rule"}

_DRAW_END = {"gave_up": "turns a winning position into a draw", "saved": "saves a losing position with a draw",
             "level": "ends an even game in a draw"}

_GAME_OVER = {"checkmate": "is checkmate", "stalemate": "is stalemate, so the game is a draw",
              "insufficient_material": "leaves too little material to checkmate, so the game is a draw",
              "repetition": "repeats the position, so the game is a draw by repetition",
              "fifty": "completes the 50-move rule, so the game is a draw"}

_ALLOWED_HOW = {"repetition": "by repeating the position", "fifty": "by the 50-move rule"}

_ALLOWED_WHY = {"repetition": "repeat the position for the third time", "fifty": "draw by the 50-move rule"}


def _honesty_allowed_draw(p: dict) -> str:
    """A move that allowed the opponent's claimed draw: who drew next and how, then who was ahead before."""
    claimer = _who(_other(p["who"]))
    head = f"After this move, {claimer} drew {_ALLOWED_HOW[p['rule']]}."
    if _score_text(p) is None:
        return head
    return f"{head} {_draw_tail(p, 'The position before was about even')}"


def _next_allowed_draw(p: dict) -> str:
    if p["mover"] == ME:
        return ("Next: in the position before this move, find a move that doesn't let the position repeat."
                if p["rule"] == "repetition"
                else "Next: in the position before this move, find a pawn push or a trade that resets the 50-move count.")
    return "Next: step through the moves before the draw on the board."


# Refutations, missed tactics, threats: sentence parts

def _tail(p: dict) -> str:
    return say(p["tail"])


def _takes(p: dict) -> str:
    return cap(_does(_other(p["mover"]), "take"))


def _refutation_motif(p: dict) -> str:
    head = _head(p)
    lead = (f"After {head}, a few moves into {_whose(_other(p['mover']))} line, " if p["pre"] else f"After {head}, ")
    return f"{lead}{say(p['body'])}{_tail(p)}."


def _refutation_moved_into_attack(p: dict) -> str:
    return (f"{_topic(p)} moves onto a square that is already attacked. {_takes(p)} {_target_en(p['target'])} with "
            f"{p['move']}{_tail(p)}.")


def _refutation_ignored_threat(p: dict) -> str:
    lost = f"{cap(_who(p['mover']))} missed {_whose(_other(p['mover']))} threat"
    return (f"{lost}. {cap(_target_en(p['target']))} was already under attack before the move, and "
            f"{_does(_other(p['mover']), 'take')} it with {p['move']}{_tail(p)}.")


def _refutation_defender_moved_away(p: dict) -> str:
    return (f"{_topic(p)} leaves {_target_en(p['target'])} without a defender. {_takes(p)} it with "
            f"{p['move']}{_tail(p)}.")


def _refutation_line_opened(p: dict) -> str:
    return (f"{_topic(p)} opens a line it was blocking, and {_target_en(p['target'])} comes under attack. "
            f"{_takes(p)} it with {p['move']}{_tail(p)}.")


def _body_subject(p: dict) -> str:
    """The key move as a subject ("your opponent's Nf6+", "your d5", "Kb2"); "the line" without a move."""
    san = p["move"]
    actor = p["actor"]
    if not san:
        return f"{_whose(actor)} line" if actor else "the line"
    return f"{_whose(actor)} {san}" if actor else san


def _body_piece(p: dict) -> str:
    """The piece that carries the motif; it belongs to the side that plays the key move."""
    piece = p["piece"]
    return _piece_en("the", _name(piece["piece"]), piece["square"]) if piece else ""


def _body_discovered_check(p: dict) -> str:
    what = "a double check" if p["double"] else "a discovered check"
    piece = _body_piece(p)
    if piece:
        return f"{_body_subject(p)} opens a line for {piece} to check the king: {what}"
    return f"{_body_subject(p)} is {what}"


def _body_discovered_attack(p: dict) -> str:
    piece = _body_piece(p)
    if piece:
        return (f"{_body_subject(p)} opens a line for {piece} to hit {_targets_en([p['target']])}: "
                f"a discovered attack")
    return f"{_body_subject(p)} is a discovered attack on {_targets_en([p['target']])}"


def _pin_behind(p: dict) -> str:
    if p["absolute"]:
        return "king"
    return _name(p["behind"]["piece"]) if p["behind"] else ""


def _body_pin(p: dict) -> str:
    behind = _pin_behind(p)
    to = f" to the {behind}" if behind else ""
    return f"{_body_subject(p)} pins {_targets_en([p['target']])}{to}"


def _body_pin_existing(p: dict) -> str:
    # The pin was already there; the key move hits the pinned piece ("d5 attacks the pinned knight").
    behind = _pin_behind(p)
    to = f" to the {behind}" if behind else ""
    return (f"{_target_en(p['target'])} is pinned{to} by {_body_piece(p) or 'a piece'}, and "
            f"{_body_subject(p)} attacks it")


def _body_mate(p: dict) -> str:
    what = "a back-rank mate" if p["back_rank"] else "mate"
    n = p["mate_in"]
    return f"{_body_subject(p)} leads to {what}" + (f" (mate in {n})" if isinstance(n, int) and n > 1 else "")


def _missed_later(p: dict) -> str:
    return f" (the key move, {p['move']}, comes later)" if p["later"] else ""


def _missed_single(p: dict) -> str:
    """E.g. "Instead, Nxe6 was better: it sets up a discovered attack, winning a bishop" (opponent: "For your opponent, ...")."""
    found = MOTIF_EN[p["motif"]]["found"]
    return f"{_lead(p['mover'])} {p['best']} was better: it {found}{_missed_later(p)}{say(p['gain'])}."


def _missed_among_many(p: dict) -> str:
    found = MOTIF_EN[p["motif"]]["found"]
    return (f"{_several(p['mover'], p['names'])} Of those, {p['best']} {found}{_missed_later(p)}"
            f"{say(p['gain'])}.")


def _several(mover: str, names: list[str]) -> str:
    if mover == ME:
        return f"Instead, there were several good moves, such as {join(names)}."
    return f"{cap(_who(OPPONENT))} had several good moves instead, such as {join(names)}."


def _clause_subject(p: dict) -> str:
    return f"the {_name(p['actor'])}"


def _note_quiet(p: dict) -> str:
    head = EVEN_TRADE_EN if p["exchanged"] else NO_LINE_LOSS_EN
    return f"{head} {DEEPER_EN if p['deeper'] else WORSE_POSITION_EN}"


def _motif_line(p: dict) -> str:
    # Same text as the board arrow label: "· dxc4 by your opponent", not "· your move Nc7+" (how an answer names the
    # played move).
    head = "Tactic" if p["which"] == "refutation" else "Missed tactic"
    return f"{head}: {_motif_name(p['name'])}" + (f" · {p['move']} by {_whom(p['actor'])}" if p["move"] else "")


# Weaknesses and key squares: facts about the board now. No advice, no link to the move; "attacks" only for a piece
# that attacks right now.

def _sides(owner: str) -> tuple[str, str]:
    return owner, _other(owner)


def _positional_weak_pawn(p: dict) -> str:
    owner, them = _sides(p["owner"])
    sq = p["square"]
    if p["type"] == "backward":
        head = (f"{cap(_whose(owner))} pawn on {sq} is a backward pawn: it has fallen behind the pawns next to it, so "
                f"no pawn can defend it.")
    else:
        head = (f"{cap(_whose(owner))} pawn on {sq} is an isolated pawn: there are no friendly pawns on the files "
                f"next to it.")
    attackers, defenders = p["attackers"], p["defenders"]
    heavy = _PIECE_EN[p["heavy"]] if p["heavy"] else None
    file_ = p["file"]
    if heavy and file_ and attackers >= 2:
        attack = f"{attackers} of {_whose(them)} pieces attack it, including {_whose(them)} {heavy} on the {file_}-file"
    elif heavy and file_:
        attack = f"{_whose(them)} {heavy} on the {file_}-file attacks it"
    else:
        attack = (f"{attackers} of {_whose(them)} pieces attack it" if attackers != 1
                  else f"1 of {_whose(them)} pieces attacks it")
    whose = _whose(owner)
    if defenders:
        guard = (f"{defenders} of {whose} pieces defend it" if defenders != 1
                 else f"1 of {whose} pieces defends it")
    else:
        guard = f"none of {whose} pieces defend it"
    return f"{head} {cap(attack)}, and {guard}."


def _shelter_open_file(p: dict) -> str:
    # "a file with no pawn" means no pawn of the **king's** side: the attacker's own pawn may still be there.
    owner, them = _sides(p["owner"])
    piece = f"{_whose(them)} {_PIECE_EN[p['piece']]}"
    return f"{piece} is on the {p['file']}-file, where {_does(owner, 'have', 'has')} no pawn"


def _shelter_damaged(p: dict) -> str:
    n = p["count"]
    return (f"{count(n, 'pawn')} in front of the king {'is' if n == 1 else 'are'} gone or "
            f"{'has' if n == 1 else 'have'} moved up")


def _shelter_colour(p: dict) -> str:
    # No square name (g7): the pawn has left it, and "your pawn on g7" would be wrong.
    owner, them = _sides(p["owner"])
    head = f"the {p['file']}-pawn in front of the king has left"
    return f"{head}, and only {_does(them, 'have', 'has')} a {_COLOUR_EN[p['colour']]} bishop"


def _positional_king_shelter(p: dict) -> str:
    owner, them = _sides(p["owner"])
    # Reasons are whole clauses; a semicolon keeps "where you have no pawn" from running into the next one.
    head = f"The shelter around {_whose(owner)} king is weak: {'; '.join(say(r) for r in p['reasons'])}."
    # A reason that already named the opponent's queen is not repeated (`queen_note`).
    return f"{head} {cap(_whose(them))} queen is still on the board." if p["queen_note"] else head


def _positional_passed_pawn(p: dict) -> str:
    owner, them = _sides(p["owner"])
    n = p["to_go"]
    return (f"{cap(_whose(them))} pawn on {p['square']} is a passed pawn. It is {count(n, 'square')} from promotion, "
            f"and {_does(owner, 'have', 'has')} no pawn to stop it or take it.")


def _positional_outpost_piece(p: dict) -> str:
    owner, them = _sides(p["owner"])
    name = _PIECE_EN[p["piece"]] if p["piece"] else "piece"
    return (f"{cap(_whose(them))} {name} sits on {p['square']}, a strong outpost. {cap(_who(owner))} can't chase it "
            f"away with a pawn, and {_whose(them)} pawns support it.")


def _positional_rook_seventh(p: dict) -> str:
    owner, them = _sides(p["owner"])
    head = f"{cap(_whose(them))} rook on {p['square']} has reached {_whose(owner)} second rank."
    pawns = p["pawns"]
    if pawns:
        return f"{head} {cap(_does(owner, 'have', 'has'))} {count(pawns, 'pawn')} on that rank."
    return f"{head} {cap(_whose(owner))} king is still on its home rank."


def _your_move(p: dict) -> str:
    return f"{cap(_whose(p['mover']))} move {p['san']}"


def _played(p: dict) -> str:
    return f"{cap(_who(p['mover']))} played {p['san']}"


def _judgement_best_set(p: dict) -> str:
    # No drop number. When the raw value is 0.1 or more, say once that it is engine noise.
    what = "the engine's best move" if p["engine_best"] else "as good as the best move"
    noise = " Tiny score differences are engine noise." if p["noise"] else ""
    return f"{_your_move(p)} — {what}, {NO_DROP_EN}.{noise}"


def _judgement_near(p: dict) -> str:
    head = _your_move(p)
    drop = _drop_phrase(p["drop"])
    lead = (f"a book move{_paren(p['opening'])}, but {drop}" if p["opening"] is not None else drop)
    return f"{head} — {lead}. It's on the border between {_quoted(p['low'])} and {_quoted(p['high'])}."


def _judgement_label(p: dict) -> str:
    """The grade as the label the screen shows ("Blunder ??")."""
    badge = p["badge"]
    return f"{cap(_label(p['label']))}{(' ' + badge) if badge else ''}"


def _with_pv(head: str, p: dict) -> str:
    """Appends the line after the best move (up to 4 moves)."""
    strip = " ".join(p["pv"])
    return f"{head}. The line goes: {strip}." if strip else f"{head}."


def _best_played(p: dict) -> str:
    return _with_pv(f"{cap(_whose(p['mover']))} move is the engine's best move", p)


def _for_mover(mover: str) -> str:
    return "" if mover == ME else f" for {_whom(OPPONENT)}"


def _best_first_in_set(p: dict) -> str:
    # The played move is in the best set too: never "the best move is X" here.
    mover = p["mover"]
    head = f"The engine's first choice{_for_mover(mover)} is {p['best']}."
    return _with_pv(f"{head} {cap(_whose(mover))} move is just as good", p)


def _best_best(p: dict) -> str:
    mover = p["mover"]
    head = f"The best move is {p['best']}" if mover == ME else f"{cap(_whose(OPPONENT))} best move is {p['best']}"
    return _with_pv(head, p)


def _if_skipped(mover: str) -> str:
    who = _who(mover)
    move = "a move" if _colour(mover) else "your move" if mover == ME else "their move"
    return f"If {who} skipped {move}, {_who(_other(mover))} could"


def _threat(p: dict) -> str:
    # A threat with a named target says the target; the squares go then. The sides are named before the target.
    mover = p["mover"]
    lead = _if_skipped(mover)
    named = say(p["what"])
    kind = named or _kind_en(p["kind"])
    tail = f" Target squares: {', '.join(p['targets'])}." if p["targets"] and not named else ""
    return (f"{lead} play {p['threat']}, which {kind}. {cap(_who(mover))} would lose {_points(p['gain'])}."
            f"{tail}")


def _threat_after(p: dict) -> str:
    # The side that loses is the mover: "your opponent" loses when you look at their move.
    mover = p["mover"]
    head = f"After {_whose(mover)} move, {_whose(_other(mover))} best reply is {p['reply']}"
    kind = say(p["what"]) or _kind_en(p["kind"])
    return f"{head}, which {kind}. In that line {_does(mover, 'lose')} {_points(p['gain'])}."


def _hanging_subject(side: str, piece: str | None, square: Any) -> str:
    return _piece_en(_whose(side), _name(piece), str(square or ""))


def _hanging(p: dict) -> str:
    attackers = join(p["attackers"])
    return (f"{cap(_hanging_subject(p['side'], p['piece'], p['square']))} is under attack and undefended"
            + (f" (attacked from {attackers})." if attackers else "."))


def _pin(p: dict) -> str:
    """A pin on the board now. A static fact: it never says the pin wins."""
    pinned = _piece_en(_whose(p["pinned"]["side"]), _name(p["pinned"]["piece"]), p["pinned"]["square"])
    pinner = _piece_en(_whose(p["pinner"]["side"]), _name(p["pinner"]["piece"]), p["pinner"]["square"])
    behind = "king" if p["behind"] == "king" else _name(p["behind"])
    return f"{cap(pinned)} is pinned by {pinner} (the {behind} is behind it)."


def _feature_worst_piece(p: dict) -> str:
    """Only the number of squares, never the activity ratio."""
    mover = p["mover"]
    text = f"{cap(_whose(mover))} least active piece is {p['piece_label']}."
    mobility = p["mobility"]
    if mobility is not None:
        text += (" It has no squares to go to." if mobility == 0
                 else f" It has only {count(mobility, 'square')} to go to." if mobility <= 3
                 else f" It has {count(mobility, 'square')} to go to.")
        blockers = p["blockers"]
        if blockers:
            pieces = "piece" if len(blockers) == 1 else "pieces"
            verb = "is" if len(blockers) == 1 else "are"
            text += f" {cap(_whose(mover))} own {pieces} on {join(blockers)} {verb} in the way."
    return text


def _feature_king(p: dict) -> str:
    castled = CASTLED_TEXT.get(p["castled"])        # unknown (None): castling is not mentioned
    text = f"{cap(_whose(p['mover']))} king is on {p['square']}" + (f" ({castled})." if castled else ".")
    attackers = p["attackers"]
    if attackers is not None:
        opp = _whose(_other(p["mover"]))
        if attackers == 0:
            text += f" None of {opp} pieces are aimed at the squares around it."
        else:
            text += (f" {attackers} of {opp} pieces {'is' if attackers == 1 else 'are'} aimed at the squares "
                     f"around it.")
    return text


def _material(diff: int) -> str:
    """`core.material` (the viewer is "you"), or by colour when the owner is unknown."""
    colour = _colour(ME)
    if colour is None or diff == 0:
        return material(diff)
    return f"{colour} is {count(abs(diff), 'point')} {'ahead' if diff > 0 else 'behind'} in material"


def _material_line(diff: int) -> str:
    return cap(_material(diff)) + "."


def _delta(p: dict) -> str:
    """When the played move is in the best set too the head says "first choice": "the best move" would make it sound
    worse."""
    lead = "with the engine's first choice" if p["first_in_set"] else "with the best move"
    best = say(p["best"])
    return f"{cap(feature(p['feature']))}: {lead}, {best}. With the move played, {say(p['played'])}."


# One delta value (viewer's side, a clause without a full stop): `core.delta_value` in plain words.

def _delta_bishop_pair(p: dict) -> str:
    side = p["side"]
    if p["has"]:
        return f"{_does(side, 'have', 'has')} the bishop pair"
    who = _who(side)
    return f"{who} {_agree(who, 'don', 'doesn')}'t have the bishop pair"


def _delta_passed(p: dict) -> str:
    side, n = p["side"], p["count"]
    return f"{_does(side, 'have', 'has')} {count(n, 'passed pawn') if n else 'no passed pawns'}"


def _delta_king(p: dict) -> str:
    n = p["count"]
    king = f"{_whose(p['side'])} king"
    if not n:
        return f"no pieces are aimed at the squares around {king}"
    return f"{count(n, 'piece')} {'is' if n == 1 else 'are'} aimed at the squares around {king}"


def _plan_maneuver(p: dict) -> str:
    # The route belongs to the **mover's** piece in the engine's best line.
    piece = _PIECE_EN[p["piece"]] if p["piece"] else p["symbol"]
    route = p["route"]
    return f"{cap(_whose(p['mover']))} plan in the engine's best line: {piece} {route[0]} → {' → '.join(route[1:])}."


def _width(p: dict) -> str:
    # Plies are not a screen unit: the plan already turned them into moves (one move each). Only a move that lost
    # something gets a tail.
    n = p["moves"]
    head = ONLY_MOVE_EN if p["count"] == 1 else ""
    tail = f"The loss shows up as material about {count(n, 'move')} later." if n is not None else ""
    return " ".join(part for part in (head, tail) if part)


def _why_defused(p: dict) -> str:
    return f"{cap(_whose(_other(p['mover'])))} best reply is still {p['threat']}, but it's no longer a threat."


def _why_reply_clause(p: dict) -> str:
    head = _head(p)
    reply = f"if {_does(_other(p['mover']), 'play')} {p['reply']}"
    return f"After {head}, {reply}, {say(p['clause'])}."


def _lead(mover: str) -> str:
    """"For your opponent," stays whole: it is how the verifier tells whose best move a sentence names."""
    if mover == ME:
        return "Instead,"
    colour = _colour(mover)
    if colour:
        return f"For {colour},"
    _opponent_named()
    return "For your opponent,"


def _also_good(p: dict) -> str:
    names = p["names"]
    return f"{join(names)} {'is' if len(names) == 1 else 'are'} just as good."


# Template answer: the deterministic chat "summary", from the viewer's side (`docs/WEBAPP_CONTRACT.md` section 5).

def _evidence_best(p: dict) -> str:
    # In the best set, "the best move is X" would make the played move sound worse.
    mover = p["mover"]
    if p["first_in_set"]:
        lead = f"The engine's first choice{_for_mover(mover)} is"
    else:
        lead = "The best move is" if mover == ME else f"{cap(_whose(OPPONENT))} best move is"
    strip = " ".join(p["pv"])
    if strip:
        return f"{lead} {p['best']}, and the line goes {strip}."
    return f"{lead} {p['best']}."


def _evidence_threat(p: dict) -> str:
    # A named target says what the move takes ("takes your pawn on e5"), as the card's threat line does.
    mover = p["mover"]
    loss = with_article(f"{format_pawns(p['gain'])}-point")
    lead = _if_skipped(mover)
    return f"{lead} play {p['threat']}, which {say(p['what']) or _kind_en(p['kind'])} ({loss} loss)."


def _threat_defused(p: dict) -> str:
    mover = p["mover"]
    head = f"After {_whose(mover)} move {p['played']}, {_whose(_other(mover))} best reply is still {p['threat']}."
    return f"{head} But it's no longer a threat."


def _threat_allowed(p: dict) -> str:
    return f"The threat {p['threat']} is still there after {_whose(p['mover'])} move."


def _conclusion_allowed_draw(p: dict) -> str:
    head = _topic(p)
    whom = _whom(_other(p["mover"]))
    if p["label"] != "ok":
        return f"{head} is {_a_label(p['label'])} that opened the way to a draw for {whom} ({format_drop(p['drop'])})."
    return f"{head} opened the way to a draw for {whom}. The position was about even, so it isn't a big loss."


_SENTENCES: dict[str, Callable[[dict], str]] = {
    "honesty.losing": _honesty_losing,
    "honesty.winning": _honesty_winning,
    "honesty.best_set": lambda p: ("No real difference from the best move. Tiny score differences are engine noise, "
                                   "not a drop."),
    "honesty.near_book": _honesty_near_book,
    "honesty.near": _honesty_near,
    "honesty.near_same": lambda p: (f"{cap(_drop_phrase(p['drop']))} is close to a grade border. "
                                    f"Another calculation could grade it differently."),
    "honesty.negative_drop": lambda p: "This move is just as good as the engine's best line. Treat it like the best move.",
    "honesty.small": lambda p: (f"Close to the best move ({_points(p['drop'])} apart). It's closer to a matter of "
                                f"taste."),
    "honesty.drop": lambda p: f"With {_drop_phrase(p['drop'])}, it's {with_article(_quoted(p['label']))}.",
    "honesty.claimed_draw": _honesty_claimed_draw,
    "honesty.allowed_draw": _honesty_allowed_draw,
    "judgement.unjudged": lambda p: f"{_played(p)}. The game is already decided, so the move isn't judged.",
    "judgement.winning": lambda p: (f"{_played(p)}. The position was already won by a wide margin, so it doesn't "
                                    f"count as a mistake."),
    "judgement.book": lambda p: f"{_your_move(p)} — {cap(BOOK_LABEL_EN)}: a known opening move{_paren(p['opening'])}.",
    "judgement.best_set": _judgement_best_set,
    "judgement.near": _judgement_near,
    "judgement.book_bad": lambda p: (f"{_your_move(p)} — {_judgement_label(p)}: a book move{_paren(p['opening'])}, "
                                     f"but {_drop_phrase(p['drop'])}."),
    "judgement.plain": lambda p: f"{_your_move(p)} — {_judgement_label(p)}, {_drop_phrase(p['drop'])}.",
    "judgement.pending": lambda p: f"{_played(p)}. It hasn't been judged yet.",
    "why": lambda p: " ".join(say(part) for part in p["parts"]),
    "why.book_bad": lambda p: (f"{_topic(p)} is in opening theory{_paren(p['opening'])}, but it loses "
                               f"{_points(p['drop'])}."),
    "why.book": lambda p: f"{_topic(p)} is a known opening move{_paren(p['opening'])}.",
    "why.book_engine_best": lambda p: "It's also the engine's best move.",
    "why.book_engine_first": lambda p: f"The engine's first choice is {p['best']}.",
    "why.claimed_draw": lambda p: f"{_topic(p)} {_DRAW_WHY[p['rule']]} and {_DRAW_END[p['outcome']]}.",
    "why.game_over": lambda p: f"{_topic(p)} {_GAME_OVER[p['kind']]}.",
    "why.claimed_draw_avoid": lambda p: f"{_lead(p['mover'])} {p['best']} would have kept the game going.",
    "why.allowed_draw": lambda p: (f"{_topic(p)} lets {_whom(_other(p['mover']))} {_ALLOWED_WHY[p['rule']]}. "
                                   + (f"That draw cost {_points(p['drop'])}." if p["drop"] >= 0.5
                                      else "The position was about even, so it wasn't a big loss.")),
    "why.engine_best": lambda p: f"{_topic(p)} is the engine's best move.",
    "why.also_good": _also_good,
    "why.prevented": lambda p: f"After this move, {_whose(_other(p['mover']))} {p['threat']} no longer works.",
    "why.defused": _why_defused,
    "why.old_threat": lambda p: "This threat was already there before the move.",
    "why.reply_clause": _why_reply_clause,
    "why.reply": lambda p: f"After {_head(p)}, {_whose(_other(p['mover']))} best reply is {p['reply']}.",
    "why.many_good": lambda p: _several(p["mover"], p["names"]),
    "why.best": lambda p: f"{_lead(p['mover'])} {p['best']} was best.",
    "why.in_best_set": lambda p: f"{_topic(p)} is as good as the engine's best move.",
    "why.ok_many": lambda p: (f"{_topic(p)} is a decent move. The engine sees several better ones, such as "
                              f"{join(p['names'])}."),
    "why.ok": lambda p: f"{_topic(p)} is a decent move. The engine's best move is {p['best']}.",
    "refutation.moved_into_attack": _refutation_moved_into_attack,
    "refutation.ignored_threat": _refutation_ignored_threat,
    "refutation.defender_moved_away": _refutation_defender_moved_away,
    "refutation.line_opened": _refutation_line_opened,
    "refutation.motif": _refutation_motif,
    "motif_body.fork": lambda p: f"{_body_subject(p)} forks {_targets_en(p['targets'])}",
    "motif_body.discovered_check": _body_discovered_check,
    "motif_body.discovered_attack": _body_discovered_attack,
    "motif_body.pin": _body_pin,
    "motif_body.pin_existing": _body_pin_existing,
    "motif_body.skewer": lambda p: (f"{_body_subject(p)} drives away {_target_en(p['front'])} and hits "
                                    f"{_target_en(p['back'], 'the')} behind it: a skewer"),
    "motif_body.pinned_defender": lambda p: (f"{_target_en(p['defender'], 'the')} that guards "
                                             f"{_target_en(p['guarded'])} is pinned and can't defend, and "
                                             f"{_body_subject(p)} takes advantage of it"),
    "motif_body.removal_of_defender": lambda p: (f"{_body_subject(p)} first removes {_target_en(p['defender'], 'the')} "
                                                 f"that was guarding {_target_en(p['guarded'])}: removing the "
                                                 f"defender"),
    "motif_body.overload": lambda p: (f"{_body_subject(p)} pulls away the piece that guarded "
                                      f"{_target_en(p['target'])}: it was overloaded, guarding two things at once"),
    "motif_body.recapture_allows_mate": lambda p: (f"{_body_subject(p)} takes {_targets_en([p['target']])}, and "
                                                   f"taking back runs into mate, so it is as good as free"),
    "motif_body.trapped": lambda p: (f"{_body_subject(p)} traps {_target_en(p['target'])}, which has no square to "
                                     f"escape to"),
    "motif_body.hanging": lambda p: f"{_body_subject(p)} takes {_targets_en([p['target']])}",
    "motif_body.loose_material": lambda p: f"{_body_subject(p)} picks up undefended pieces one by one",
    "motif_body.promotion": lambda p: f"{_body_subject(p)} promotes a pawn",
    "motif_body.threatens_mate": lambda p: (f"{_body_subject(p)} threatens mate, which leaves no time to protect the "
                                            f"other pieces"),
    "motif_body.mate": _body_mate,
    "motif_body.named": lambda p: f"{_body_subject(p)} is {with_article(MOTIF_EN[p['motif']]['name'])}",
    "tail.lose_piece": lambda p: (f" — {_does(p['mover'], 'lose')} "
                                  f"{with_article(_name(p['piece']))}"),
    "tail.lose_material": lambda p: (f" — {_does(p['mover'], 'lose')} "
                                     f"{count(p['gain'], 'point')} of material"),
    "tail.net_loss": lambda p: (f" — in the end {_does(p['mover'], 'lose')} "
                                f"{count(p['gain'], 'point')} of material"),
    "missed.single": _missed_single,
    "missed.among_many": _missed_among_many,
    "gain.piece": lambda p: f", winning {with_article(_name(p['piece']))}",
    "gain.material": lambda p: f", winning {count(p['gain'], 'point')} of material",
    # What a threat move does, said of the move ("Nxe7, which takes ...").
    "threat_what.capture": lambda p: _takes_and_hits(p["taken"], p["others"]),
    "threat_what.fork": lambda p: f"hits {_pieces_en(p['targets'])} at once",
    "threat_what.attack": lambda p: f"attacks {_pieces_en(p['targets'])}",
    "threat_clause.mate": lambda p: "it leads to mate",
    "threat_clause.capture": lambda p: f"{_clause_subject(p)} {_takes_and_hits(p['taken'], p['others'])}",
    "threat_clause.fork": lambda p: f"{_clause_subject(p)} hits {_pieces_en(p['targets'])} at once",
    "threat_clause.attack": lambda p: f"{_clause_subject(p)} attacks {_pieces_en(p['targets'])}",
    "note.quiet": _note_quiet,
    "motif.line": _motif_line,
    "positional.weak_pawn": _positional_weak_pawn,
    "positional.king_shelter": _positional_king_shelter,
    "positional.passed_pawn": _positional_passed_pawn,
    "positional.outpost_piece": _positional_outpost_piece,
    "positional.rook_seventh": _positional_rook_seventh,
    "shelter.open_file": _shelter_open_file,
    "shelter.damaged": _shelter_damaged,
    "shelter.colour": _shelter_colour,
    "best.played": _best_played,
    "best.first_in_set": _best_first_in_set,
    "best.best": _best_best,
    "alternatives": lambda p: "Other decent moves: " + ", ".join(p["moves"]) + ".",
    "threat": _threat,
    "threat_prevented.played": lambda p: (f"After {_whose(p['mover'])} move {p['played']}, the threat {p['threat']} "
                                          f"no longer works."),
    "threat_prevented.best": lambda p: f"The best move stops the threat {p['prevents']}.",
    "threat_defused": _threat_defused,
    "threat_allowed": _threat_allowed,
    "threat_after": _threat_after,
    "hanging": _hanging,
    "mate_threat.now": lambda p: f"{cap(_who(p['mover']))} can mate right now with {p['move']}.",
    "mate_threat.if_pass": lambda p: f"{_if_skipped(p['mover'])} mate with {p['move']}.",
    "pin": _pin,
    "feature.worst_piece": _feature_worst_piece,
    "feature.king": _feature_king,
    "feature.material": lambda p: _material_line(p["diff"]),
    "delta": _delta,
    "delta_value.material": lambda p: _material(p["diff"]),
    "delta_value.bishop_pair": _delta_bishop_pair,
    "delta_value.passed_pawns": _delta_passed,
    "delta_value.king_safety": _delta_king,
    "delta_value.development": lambda p: f"{_whose(p['side'])} development is at {p['score']}/5",
    "plan.maneuver": _plan_maneuver,
    "width": _width,
    "conclusion.best_only": lambda p: f"The best move in this position is {p['best']}.",
    "conclusion.unseen": lambda p: "The engine hasn't looked at this position yet.",
    "conclusion.no_judgement": lambda p: f"{_topic(p)} hasn't been judged yet.",
    "conclusion.decided": _conclusion_decided,
    "conclusion.book": lambda p: f"{_topic(p)} is a known opening move{_paren(p['opening'])}.",
    "conclusion.book_bad": lambda p: (f"{_topic(p)} is in opening theory, but it's {_a_label(p['label'])} "
                                      f"({format_drop(p['drop'])})."),
    "conclusion.engine_best": lambda p: f"{_topic(p)} is the engine's best move ({NO_DROP_EN}).",
    "conclusion.best_set": lambda p: f"{_topic(p)} is as good as the best move ({NO_DROP_EN}).",
    "conclusion.ok_negative": lambda p: f"{_topic(p)} is a decent move (as good as the engine's best line).",
    "conclusion.ok": lambda p: f"{_topic(p)} is a decent move ({_points(p['drop'])} from the best).",
    "conclusion.bad": lambda p: f"{_topic(p)} is {_a_label(p['label'])} ({format_drop(p['drop'])}).",
    "next.allowed_draw": _next_allowed_draw,
    "conclusion.allowed_draw": _conclusion_allowed_draw,
    "conclusion.game_over": lambda p: f"{_topic(p)} {_GAME_OVER[p['kind']]}.",
    "conclusion.claimed_draw": lambda p: (f"{_topic(p)} {_DRAW_END[p['outcome']]}"
                                          + (f" ({format_drop(p['drop'])})." if p["outcome"] == "gave_up" else ".")),
    "evidence.best": _evidence_best,
    "evidence.threat": _evidence_threat,
    "evidence.threat_allowed": _threat_allowed,
    "evidence.threat_after": lambda p: (f"After {_whose(p['mover'])} move, {_whose(_other(p['mover']))} best reply is "
                                        f"{p['reply']}, and in that line {_does(p['mover'], 'lose')} "
                                        f"{_points(p['gain'])}."),
    "evidence.prevented": lambda p: f"With the best move, {p['prevents']} no longer works.",
    "evidence.hanging": lambda p: (f"{cap(_hanging_subject(p['mover'], p['piece'], p['square']))} is under attack and "
                                   f"undefended."),
    "evidence.revealed": lambda p: f"The loss shows up as material about {count(p['moves'], 'move')} later.",
    "evidence.width": lambda p: ONLY_MOVE_EN,
    "evidence.worst_piece": lambda p: f"Among {_whose(p['mover'])} pieces, {p['piece_label']} is the least active.",
    # A principle is the same whoever played the move: no "you"/"your opponent" about the mover.
    "principle.threat_first": lambda p: ("Principle: before you choose a move, check what your opponent is threatening. "
                                         "The exception: your own counterattack is bigger."),
    "principle.motif": lambda p: PRINCIPLE_BY_MOTIF[p["motif"]],
    "principle.no_free_material": lambda p: ("Principle: don't give pieces away for free. The exception: a sacrifice "
                                             "you win back in the line."),
    "principle.forcing_first": lambda p: ("Principle: look at forcing moves (checks, captures and threats) first, then "
                                          "at quiet moves."),
    "principle.single_move": lambda p: ("Principle: when only one move is decent, stop comparing candidates and "
                                        "calculate that move to the end."),
    "principle.allowed_draw": lambda p: ("Principle: when you're ahead, first check whether your opponent can repeat "
                                         "the same position three times."
                                         if p["rule"] == "repetition"
                                         else "Principle: when you're ahead, push a pawn or trade pieces before the 50 "
                                              "moves run out."),
    "principle.quiet_worst_piece": lambda p: ("Principle: in a quiet position, improve your least active piece first. "
                                              "If there is a forcing move, it comes first."),
}
"""Sentence key (`card.select.SENTENCES`) -> English sentence, one per key (`tests/test_pack_parity.py`)."""



def _tag(tag: str, side: str) -> str:
    colour = _colour(side)
    return f"{colour}'s {tag}" if colour else _TAG_EN[(tag, side)]


def render_line(plan: dict) -> dict:
    """A fact panel line `{kind, text, squares[], moves[]}` (+ `motif`/`positional`). The key order is part of the
    contract (the same as the Korean pack)."""
    return P.line_dict(plan, say, _motif_name, _tag)


def render_fact_lines(factsheet: dict) -> list[dict]:
    return P.fact_lines(factsheet, render_line)


def positional_sentence(item: dict) -> str | None:
    """Up to two short sentences. None for an unknown kind."""
    return P.optional_say(S.positional_sentence_plan(item), say)


def positional_note(factsheet) -> str | None:
    """The quiet-line note (never names a cause). None when there is nothing to say."""
    return P.optional_say(S.positional_note_plan(factsheet), say)


def motif_sentence(factsheet, which: str) -> str | None:
    """`tactics.<which>` as the screen's sentence (viewer's side). The coach prompt carries this sentence as is."""
    return P.optional_say(S.motif_sentence_plan(factsheet, which), say)


QUESTION_FOCUS_EN = (("best", ("should", "best move", "better move", "instead", "have played")),
                     ("threat", ("threat", "idea", "aiming", "up to")))
"""Question words -> `select.ANSWER_FOCUS` (the chips "What should I have played?" and "What is my opponent's idea?");
any other question keeps the default order."""


def render_answer(factsheet: dict, question: str | None = None) -> str:
    """The deterministic English answer from the fact sheet alone: conclusion -> evidence (2-3 facts) -> principle -> next,
    fitted to `ANSWER_MIN`–`ANSWER_MAX`. The question only decides which evidence comes first (`QUESTION_FOCUS_EN`).
    What the head names carries on into the later sentences ("Your opponent's Bc4 is a blunder. Bc4 moves onto ...");
    each later sentence starts from the head alone, because the fit may leave any of them out."""
    plan = S.answer_plan(factsheet, P.question_focus(question, QUESTION_FOCUS_EN))
    with P.viewing(factsheet):
        said = _Said()
        head = " ".join(_say_in(part, said) for part in plan["head"])

        def later(part: dict | None) -> str:
            return _say_in(part, said.copy())

        return S.fit_answer(head, [later(e) for e in plan["evidence"]], later(plan["principle"]),
                            later(plan["next"]), ANSWER_MIN, ANSWER_MAX)


def render_template_event(factsheet: dict, question: str | None = None) -> dict:
    return P.template_event(render_answer(factsheet, question), factsheet, SOURCE)


# Coach FACTS sentences: mover's side -> viewer's side (`coach_prompt.trim_facts`). A few sheet texts are written from the
# mover's side; for the opponent's move they are rebuilt from the structured values, and without those values nothing
# is said (a gap beats a flipped fact).

def honesty_for_viewer(factsheet) -> str:
    """The judgement's honesty instruction (for the coach) from the viewer's side; only a decided position has a side.
    An opening-theory move always says so."""
    return P.honesty_for_viewer(factsheet, best_set_text=BEST_SET_HONESTY_EN, decided_text=decided_honesty,
                                book_marker="opening theory",
                                book_suffix=lambda book: f" It is also a move from opening theory ({book_name(book)}).")


def material_for_viewer(factsheet, material_block: dict | None) -> str:
    """`features.*.material` from the viewer's side. `""` when it can't be built."""
    return P.material_for_viewer(factsheet, material_block, material)


def delta_for_viewer(factsheet, row: dict) -> tuple[str, str] | None:
    """The row's (best, played) texts from the viewer's side. None when they can't be built."""
    return P.delta_for_viewer(factsheet, row, delta_value)


__all__ = ["say", "render_line", "render_fact_lines", "render_answer", "render_template_event", "motif_sentence",
           "positional_sentence", "positional_note", "honesty_for_viewer", "material_for_viewer", "delta_for_viewer",
           "MOTIF_EN", "MOTIF_NAME_EXTRA_EN", "PRINCIPLE_BY_MOTIF", "KIND_EN", "ANSWER_MIN", "ANSWER_MAX", "SOURCE",
           "NO_LINE_LOSS_EN", "EVEN_TRADE_EN", "WORSE_POSITION_EN", "DEEPER_EN"]

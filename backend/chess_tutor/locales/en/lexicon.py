"""English verifier lexicon: the patterns, word lists and issue wording `llm/verify.py` uses to read an answer.
When in doubt, don't flag: a warning on a correct sentence is worse than a missed wrong one.
English puts the preposition or verb before the word (Korean: a particle after), so a pattern that must capture one
group from two word orders uses look-aheads (`re` has no branch reset)."""
from __future__ import annotations

import re

import chess

from ..verify_tokens import SAN_RE

# Pieces and squares, tone

PIECE_WORDS = {"king": chess.KING, "queen": chess.QUEEN, "rook": chess.ROOK,
             "bishop": chess.BISHOP, "knight": chess.KNIGHT, "pawn": chess.PAWN,
             "King": chess.KING, "Queen": chess.QUEEN, "Rook": chess.ROOK,
             "Bishop": chess.BISHOP, "Knight": chess.KNIGHT, "Pawn": chess.PAWN}

PIECE_WORD_OF = {chess.KING: "king", chess.QUEEN: "queen", chess.ROOK: "rook",
                 chess.BISHOP: "bishop", chess.KNIGHT: "knight", chess.PAWN: "pawn"}

_PIECE_ALT = "|".join(PIECE_WORDS)
_PIECE_WORD = rf"(?:{_PIECE_ALT})s?"
_SQ = r"[a-h][1-8](?![0-9A-Za-z])"

_SQUARE_PIECE = rf"(?:[a-h][1-8][ \t]*-?[ \t]*{_PIECE_WORD}\b|{_PIECE_WORD}[ \t]+(?:on|at|from)[ \t]+{_SQ})"
SQUARE_PIECE_RE = re.compile(
    rf"(?=(?:{_SQUARE_PIECE}))(?=\D*?([a-h][1-8]))(?=[^.!?\n]*?\b({_PIECE_ALT}))(?:{_SQUARE_PIECE})")
"""A piece on a square: "the knight on f3", "your f3 knight". Groups: (square, piece word), in either word order."""

STRONG_WORDS = (
    "blunder", "Blunder", "terrible", "Terrible", "awful", "Awful", "disaster", "Disaster", "catastroph",
    "Catastroph", "fatal", "Fatal", "horrible", "Horrible", "game-losing", "losing move", "throws away",
    "threw away", "thrown away", "huge mistake", "big mistake", "serious mistake", "decisive mistake",
    "worst move", "the worst",
)
"""Words that must not be used when the difference is small (plain substrings: "blunder" finds "blundered")."""

STRONG_ADVICE_RE = re.compile(
    r"\bblunder[ \t-]*check(?:s|ed|ing|er|list)?\b(?![ \t]+(?:confirm|show|reveal|found|find|say)\w*)"
    r"|\bcheck(?:s|ed|ing)?[ \t]+(?:(?:every|each|your|the)[ \t]+(?:move[ \t]+)?)?for[ \t]+blunders?\b"
    r"|\bblunder[ \t-]*(?:proof|prevention|habit)\b|\b(?:avoid|prevent)(?:s|ed|ing)?[ \t]+blunders\b", re.IGNORECASE)
"""Advice about a habit, not a verdict: "do a quick blunder check", "check every move for blunders"."""

UNJUDGED_WORDS = ("mistake", "Mistake", "bad move", "Bad move", "good move", "Good move", "not the best", "blunder",
                  "Blunder", "inaccuracy", "Inaccuracy")

NEGATED_AFTER_RE = re.compile(
    r"^(?:-?free\b|[ \t]+(?:is|was|would[ \t]+be)[ \t]+not\b|[ \t]+(?:isn[’']t|wasn[’']t|aren[’']t)\b|[ \t]+or[ \t]+not\b"
    r"|[ \t]*\?[ \t]*(?:no|not)\b|[ \t-]+checks?\b)")
"""A negation right after a word: "blunder-free", "a blunder is not what happened"."""

NEGATED_BEFORE_RE = re.compile(
    r"(?:(?:\b(?:no|not|never|without|hardly|nor|neither|far[ \t]+from)|n[’']t)(?:[ \t]+[\w’'-]+){0,3}[ \t]+|[‘'\"“])$",
    re.IGNORECASE)
"""A negation right before a word, at most three words between: "not a blunder", "there is no fork". Read in the 24
characters in front. An opening quote counts too: a quoted grade name is mentioned, not asserted."""

MINIMIZING_RE = re.compile(
    r"(?<!not a )(?<!n't a )(?<!n’t a )(?<!no )(?<!not )"
    r"\b(?:(?:a[ \t]+)?(?:good|fine|solid|decent|reasonable|okay|ok)[ \t]+move\b|not[ \t]+(?:that[ \t]+)?bad\b|no[ \t]+problem\b"
    r"|(?:a[ \t]+)?minor[ \t]+(?:slip|inaccuracy|error|issue)|(?:a[ \t]+)?(?:small|tiny|slight)[ \t]+(?:difference|inaccuracy)"
    r"|(?:a[ \t]+)?matter[ \t]+of[ \t]+taste|no[ \t]+(?:big|real|huge)[ \t]+difference|hardly[ \t]+matters|barely[ \t]+matters)",
    re.IGNORECASE)
"""Words that play a mistake or a blunder **down**. Only checked in a sentence about the played move."""

CONTRAST_AFTER_RE = re.compile(r"^[ \t]*,?[ \t]*(?:but|yet|however|though|although|until|at[ \t]+first)\b", re.IGNORECASE)
""""looks like a good move, but ..." does not play the move down."""


# Square words, spoken moves

SQUARE_WORD_RE = re.compile(
    r"(?:\b[Ss]quares?[ \t]*:?[ \t]+(?:on[ \t]+)?"
    r"|(?<![0-9A-Za-z])(?=[a-h][1-8](?:[ \t]*-?[ \t]*squares?\b|(?:[ \t]*[-–][ \t]*[a-h][1-8])?[ \t]+diagonal\b)))([a-h][1-8])"
    r"(?![0-9A-Za-z])")

_SQUARE_WORDS = (r"on|to|at|from|into|onto|toward|towards|via|of|near|behind|around|across|over|through|against|"
                 r"guard|guards|guarded|guarding|defend|defends|defended|defending|protect|protects|protected|"
                 r"protecting|cover|covers|covered|covering|control|controls|controlled|controlling|attack|attacks|"
                 r"attacked|attacking|target|targets|targeted|targeting|eye|eyes|eyeing|hit|hits|hitting|watch|watches|"
                 r"watching|occupy|occupies|occupied|occupying|reach|reaches|reached|reaching|weaken|weakens|weakened|"
                 r"weakening|aim|aims|aimed|aiming")
SQUARE_PARTICLE_RE = re.compile(
    rf"(?<![0-9A-Za-z])(?=(?:{_SQUARE_WORDS})[ \t]+(?:the[ \t]+)?([a-h][1-8])(?![0-9A-Za-z]))({_SQUARE_WORDS})\b",
    re.IGNORECASE)
"""A coordinate after a preposition or guarding verb is a square, not a move ("the pawn on d3"); "with e4" is a move."""

MOVE_VERB_RE = re.compile(r"(?!)")
"""Never matches: English puts the verb first ("play d4"), and a bare "d4" is read as a move anyway."""

PIECE_TO_RE = re.compile(
    r"\b(King|Queen|Rook|Bishop|Knight|king|queen|rook|bishop|knight)[ \t]+(?:back[ \t]+|over[ \t]+|across[ \t]+|up[ \t]+|down[ \t]+)?"
    r"(?:to|goes[ \t]+to|jumps[ \t]+to|comes[ \t]+to|heads[ \t]+to|into)[ \t]+([a-h][1-8])(?![0-9A-Za-z])")


# Roles and ownership

_SAN = SAN_RE.pattern
_OWNER = (r"(?:(?:(?<![\w’'])(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?"
          r"(?<![\w’'])(?P<owner>opponent(?:[’']s)?|[Yy]our|[Mm]y|[Oo]ur)[ \t]+)?")
"""An owner word in front of a role ("your opponent's", "my"); the group starts with `OPPONENT` for the other side."""

_NOT_THEIRS = r"(?<!their )(?<!Their )(?<!his )(?<!her )(?<!White's )(?<!Black's )(?<!White’s )(?<!Black’s )"
"""Owners that the role checks can't place ("their best move", "Black's best move"): the claim is skipped."""

_BEST_HEAD = (r"(?:best|strongest|top)(?:[ \t]+(?:move|choice|option|line|continuation|try))?"
              r"(?![ \t]+(?:reply|response|answer|defen[cs]e|for[ \t]+(?:your[ \t]+opponent|the[ \t]+opponent|them|black|white)))")
"""The head of a best-move claim. "the best reply" is a reply, not the mover's best move, so it is not a head."""

BEST_BEFORE_RE = re.compile(
    rf"{_NOT_THEIRS}{_OWNER}(?:[Tt]he[ \t]+|[Tt]his[ \t]+)?(?:engine[’']s[ \t]+)?{_BEST_HEAD}[ \t]*"
    rf"(?P<particle>is|was|would[ \t]+(?:have[ \t]+)?been|would[ \t]+be|:)?[ \t]*"
    rf"(?:(?:still|clearly|simply|probably|actually|just)[ \t]+)?(?P<san>{_SAN})")

BEST_AFTER_RE = re.compile(
    rf"{_NOT_THEIRS}(?:(?:[Ff]or[ \t]+)?(?:(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?(?<![\w’'])"
    rf"(?P<owner>opponent(?:[’']s)?|you|[Yy]our|[Mm]y)[ \t]*,?[ \t]+)?"
    rf"(?<![-–])(?P<san>{_SAN})[ \t]+"
    r"(?:is|was|would[ \t]+(?:have[ \t]+)?been|would[ \t]+be|remains)[ \t]+(?:(?:still|clearly|simply|also|really)[ \t]+)?"
    r"(?:the[ \t]+)?(?:engine[’']s[ \t]+)?(?:best|strongest|top)(?:[ \t]+(?:move|choice|option|line|continuation))?"
    r"(?![ \t]+(?:reply|response|answer|defen[cs]e|for[ \t]+(?:your[ \t]+opponent|the[ \t]+opponent|them|black|white)))"
    r"(?=[ \t]*(?:[.!,;:)\]\n]|—|–|-[ \t]|$)|[ \t]+(?:here|now|in[ \t]+this|and|but|because|since|so|by|according))")
"""`Bb5 is the best move`, `For your opponent, Be2 was best`. Needs an end after the head ("Bb5 is the best way to ..."
is no claim). A token right after a hyphen is the tail of a longer one (`O-O` in `O-O-O`)."""

PLAYED_RE = re.compile(
    rf"(?<![\w’'])(?:(?:[Tt]he[ \t]+)?move[ \t]+)?(?:(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?"
    rf"(?P<owner>opponent|[Yy]ou|I|[Ww]e|[Yy]our|[Mm]y)(?:[’']s)?[ \t]+(?:(?:actually|just|then|really)[ \t]+)?"
    rf"(?P<su>played[ \t]+(?:(?:was|is)[ \t]+)?(?:the[ \t]+move[ \t]+)?|move(?:[ \t]+(?:was|is))?[ \t]*:?[ \t]+)"
    rf"(?<![-–])(?P<san>{_SAN})")
"""`you played Bc4`, `your move Bc4`. An owner is required: "the next move Bc4" says nothing about the played move."""

THREAT_RE = re.compile(
    rf"{_OWNER}(?:[Tt]he[ \t]+|[Aa][ \t]+)?(?:(?:main|real|big|immediate|biggest)[ \t]+)?threat[ \t]*"
    rf"(?P<particle>is|was|:|,|of)?[ \t]*(?:(?:still|now|really)[ \t]+)?(?P<san>{_SAN})")

OPPONENT_AFTER_RE = re.compile(
    rf"(?<![-–])(?P<san>{_SAN})[ \t]+(?:is|was|would[ \t]+be|remains)[ \t]+(?:(?:still|clearly|simply|also|really)[ \t]+)?"
    rf"(?:(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?(?<![\w’'])(?P<owner>opponent|[Yy]our|[Mm]y)(?:[’']s)?[ \t]+"
    r"(?:(?:best|strongest|top|main|only)[ \t]+)?(?:move|reply|response|answer|threat|idea|defen[cs]e|choice|try)\b")
"""The role named after the token ("Bg5 is your opponent's best reply"): only collected as the other side's move."""

PREVIOUS_RE = re.compile(
    rf"(?<![\w’'])(?:(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?(?P<owner>opponent|[Yy]ou|I|[Ww]e)[ \t]+"
    rf"(?:(?:just|already|(?:have|has|[’']ve)[ \t]+just|had[ \t]+just)[ \t]+)?"
    rf"(?:played|moved|pushed|went[ \t]+for|answered[ \t]+with)[ \t]+(?<![-–])(?P<san>{_SAN})")
"""Who is said to have already played a move ("you just played Nc6"); "if you play Nc6" is not past."""

NOT_AFTER_RE = re.compile(r"^[ \t]*(?:(?:is|was)[ \t]+not\b|isn[’']t\b|wasn[’']t\b)")

OBJECT_AFTER_RE = re.compile(r"^(?:[’']s)[ \t]")

SUBJECT_PARTICLES = ("is", "was")

BARE_AS_SQUARE_RE = re.compile(rf"^[ \t]*(?:-?[ \t]*squares?\b|-?[ \t]*files?\b|-?[ \t]*ranks?\b|diagonal\b|{_PIECE_WORD}\b)")
""""the best move is e5 square control": `e5` here is a square. After a bare coordinate this skips the role check."""

LATER_RE = re.compile(
    r"\b(?:after|then|next|later|following|followed[ \t]+by|once|if|when|would|could|in[ \t]+(?:that|the|this)[ \t]+line"
    r"|in[ \t]+reply|in[ \t]+response|on[ \t]+the[ \t]+next[ \t]+move)\b", re.IGNORECASE)
"""`After Bb5 a6, the best move is Ba4`: another position's best move, so the role is not checked."""

DISCOURSE_RE = re.compile(
    r"^[ \t]*(?:if[ \t]+(?:we|you)[ \t]+(?:sum[ \t]+(?:it[ \t]+)?up|summari[sz]e|look[ \t]+at[ \t]+it[ \t]+(?:this|that)[ \t]+way"
    r"|put[ \t]+it[ \t]+simply)|then[ \t]+again|in[ \t]+short|to[ \t]+sum[ \t]+up|in[ \t]+other[ \t]+words|simply[ \t]+put|put[ \t]+simply)[ \t]*,?",
    re.IGNORECASE)
"""Rephrasing markers at sentence start ("If we sum up,"), removed before other-position words are searched."""

OWNER_PIECE_RE = re.compile(
    rf"(?:(?<![\w’'])(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?(?<![\w’'])(?P<owner>opponent(?:[’']s)?|[Yy]our|[Mm]y|[Oo]ur)[ \t]+"
    rf"(?:(?P<sq1>[a-h][1-8])[ \t]*-?[ \t]*(?P<p1>{_PIECE_ALT})s?\b|(?P<p2>{_PIECE_ALT})s?[ \t]+(?:on|at)[ \t]+(?P<sq2>{_SQ}))")


# Piece names and material claims

NAME_AFTER_RE = re.compile(
    rf"^[ \t]*(?:{_PIECE_ALT})\b"
    r"|^(?:[’']s)?[ \t]+(?:is|was|remains|stays|sits|stands|looks|seems)[ \t]+(?:still[ \t]+|now[ \t]+|so[ \t]+)?"
    r"(?:stuck|trapped|pinned|blocked|passive|inactive|out[ \t]+of|doing|attacked|under|hanging|undefended|defended|tied"
    r"|locked|buried|cramped|restricted|the[ \t]+lea|your[ \t]+le|guarding|defending|protecting|covering|holding|watching"
    r"|sitting|standing|placed|on[ \t]+its|on[ \t]+the|in[ \t]+the)"
    r"|^[ \t]+(?:guards|defends|protects|covers|holds|watches|has[ \t]+no|can[’']t[ \t]+mo|cannot[ \t]+mo)")
"""Words right after a token that make it a name (`Rd1 is stuck`); only 12 characters are read, so phrases are cut."""

NAME_BEFORE_RE = re.compile(
    r"(?:stuck|trapped|pinned|passive|inactive|restricted|cramped|blocked|worst|bad|piece|pieces)"
    r"[ \t]*(?:is|was|are|:|,|being)?[ \t]*$", re.IGNORECASE)

_PLAY_VERB = (r"(?:play|plays|played|playing|go|goes|going|retreat|retreats|try|tries|choose|chose|consider|"
              r"push|pushes|answer|answers|reply|replies)")
"""Verbs that make the next token a move ("play Rd1"). Not "with": "with Rd1 defending" names the rook on d1."""

MOVE_CONTEXT_RE = re.compile(
    r"^(?:[!?]+|[ \t]+(?:next|first|immediately|right[ \t]+away|followed[ \t]+by|and[ \t]+then|instead|would[ \t]+(?:be|have)|"
    r"is[ \t]+(?:the[ \t]+)?(?:best|strongest|right|correct)[ \t]+move|wins|loses|threatens)\b)")
"""Words after a token that make it a move (`Rd1 next`, `Rd1!`), even when that piece already stands there."""

MOVE_BEFORE_RE = re.compile(
    rf"\b{_PLAY_VERB}[ \t]+(?:(?:the[ \t]+)?(?:move|idea)[ \t]+|(?:with[ \t]+)?)?$|\b(?:should|could|would|can|must)[ \t]+"
    rf"(?:have[ \t]+)?(?:played|play|gone[ \t]+for|tried)[ \t]+$|\binstead[ \t]*,?[ \t]*$|\b(?:after|then)[ \t]+$",
    re.IGNORECASE)
"""Words before a token that make it a move (`play Rd1`); English half of `MOVE_CONTEXT_RE`, read in 16 characters."""

CAPTURE_AFTER_RO_RE = re.compile(
    rf"^[ \t]+(?:(?:can|could|should|would|will|then|now)[ \t]+)?(?:takes|captures|grabs|take|capture|grab)\b"
    rf"(?=(?:[^.!?\n,;]{{0,24}}?(?<![0-9A-Za-z])(?P<sq>[a-h][1-8])(?![0-9A-Za-z]))?)"
    rf"(?:[ \t]+(?:on[ \t]+[a-h][1-8]\b|(?:(?:your[ \t]+opponent[’']s|the[ \t]+opponent[’']s|the|their|a|an)[ \t]+)?"
    rf"(?:[a-h][1-8][ \t]+)?(?P<piece>{_PIECE_ALT})(?:[ \t]+on[ \t]+[a-h][1-8])?\b|(?:a[ \t]+|the[ \t]+)?piece\b))?")
"""A capture said with a piece name (`Rd1 takes the knight on d5`), checked as the legal capture it describes."""

CAPTURE_ATTACHED_RE = re.compile(
    r"(?:[ \t]+(?:here|now|there|immediately|right[ \t]+away))?[ \t]*\([ \t]*"
    r"|(?:[ \t]+(?:here|now|there|immediately|right[ \t]+away))?[ \t]*(?:[,:—–-][ \t]*)?"
    r"(?:that[ \t]+is|namely|in[ \t]+other[ \t]+words|in[ \t]+short)[ \t]*,?[ \t]+"
    r"|[ \t]*:[ \t]*")
"""What may stand between a capture phrase and a SAN that is certainly its move: a bracket, "namely", "in other words"
or a colon. Any other SAN may be a compared capture ("Qa4 takes on b5, but Qxa7 is better")."""

CAPTURE_NOT_THIS_RE = re.compile(
    r"[ \t]*(?:(?:[’']s|is|was|would[ \t]+be|will[ \t]+be|looks|seems|may[ \t]+be|might[ \t]+be)[ \t]+)?"
    r"(?:(?:even|much|far|still|a[ \t]+lot|probably)[ \t]+)?(?:the[ \t]+)?"
    r"(?:better|stronger|best|preferable|instead|rather|later)\b"
    r"|[ \t]*(?:(?:is|was|would[ \t]+be)[ \t]+not\b|isn[’']t\b|doesn[’']t\b|won[’']t\b|fails\b)",
    re.IGNORECASE)
"""Words right after a SAN that make it a compared or postponed move, not the capture's ("Qxa7 is better")."""

PIECE_NAME_MISSING_TEXT = "{token}: there is no {piece} on {square}."

_SIDE = (r"(?<![\w’'])(?:opponent(?:[’']s)?|[Yy]ou|I|[Ww]e|White(?:[’']s)?|Black(?:[’']s)?)"
         r"(?![\w])(?![’'](?!(?:re|m|s|ve|ll|d)\b))")
"""A side word in a material claim ("you", "(your) opponent", "White"); a contraction ("you're") stays part of it.
"your " stays outside, so an opponent word starts with `OPPONENT` (`verify._material_side`). "they" is only in `SIDE_RE`."""

SIDE_RE = re.compile(rf"{_SIDE}|(?<![\w’'])(?:[Tt]hey|[Tt]heir|[Tt]hem|[Hh]e|[Ss]he|[Hh]is|[Hh]er|[Yy]our)(?![\w’'])")
"""Any side word in a sentence; a claim with no attached side but one of these is not checked."""

_BE = r"(?:is|are|was|were|am|[’']re|[’']s|[’']m|stays?|remains?)"
_LATER_BE = r"(?:will[ \t]+be|would[ \t]+be|would[ \t]+have[ \t]+been|end(?:s)?[ \t]+up|become(?:s)?|get(?:s)?|ha(?:s|ve)[ \t]+got)"
_FILL = r"(?:(?:still|now|already|currently|clearly|actually|exactly|just|only|even)[ \t]+)*"

MATERIAL_SIDE_BEFORE_RE = re.compile(
    rf"(?P<side>{_SIDE})[ \t]*(?:(?:{_BE}|{_LATER_BE}|have|has|had|still|now|already|currently|clearly|would|will|be|"
    r"been|in[ \t]+material|on[ \t]+material|material(?:-wise|[ \t]+wise)?)[ \t]*)*$")

COUNT_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                 "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
"""Spelled numbers in a material claim ("up two pawns", "an extra pawn"), lower case (`verify._count` lowers the word)."""

_NUM = r"(?:\d+|[Oo]ne|[Tt]wo|[Tt]hree|[Ff]our|[Ff]ive|[Ss]ix|[Ss]even|[Ee]ight|[Nn]ine|[Tt]en|[Ee]leven|[Tt]welve)"
_N = rf"(?:{_NUM}|[Aa]n?)"
"""A count; "a"/"an" is one only with a side word in front or in the "a pawn up" order (`NET_MATERIAL_RE`)."""
_UNIT = r"(?:points?|pawns?)"
_APPROX = r"(?:about|around|roughly|nearly|almost|approximately|close[ \t]+to)"


def _lead_a(n: str) -> str:
    return rf"(?:up|down|ahead|behind)[ \t]+(?:by[ \t]+)?(?:{_APPROX}[ \t]+)?{n}[ \t]+{_UNIT}"


_LEAD_A = _lead_a(_N)
_LEAD_A_NUM = _lead_a(_NUM)
"""`up 2 points`, `behind by a pawn`. Without a side word "a"/"an" is no count ("picks up a pawn"): `_LEAD_A_NUM`."""
_LEAD_B = rf"{_N}[ \t]+{_UNIT}[ \t]+(?:up|down|ahead|behind)(?![ \t]+(?:the|to|a|your|their|its)\b)"
_LEAD_C = rf"(?:up|down|ahead|behind)[ \t]+(?:in|on)[ \t]+material[ \t]+by[ \t]+(?:{_APPROX}[ \t]+)?{_N}[ \t]+{_UNIT}"
_MAT_TAIL = r"[ \t]+(?:of|in|on)[ \t]+material\b"
_MAT_PREFIX = (r"(?P<mat>(?<![\w’'])(?:(?:[Ii]n|[Oo]n)[ \t]+(?:terms[ \t]+of[ \t]+)?material|[Mm]aterial(?:-wise|[ \t]+wise)?)"
               r"[ \t]*[,:—–-]?[ \t]*)")

NET_MATERIAL_RE = re.compile(
    rf"{_MAT_PREFIX}?(?:(?P<side>{_SIDE})[ \t]*(?:{_BE}|(?P<later>{_LATER_BE}))[ \t]+{_FILL})?"
    rf"(?=[^.!?\n]*?(?<![\w.])(?P<n>{_N})[ \t]+{_UNIT}\b)(?=[^.!?\n]*?\b(?P<verb>up|down|ahead|behind)\b)"
    rf"(?<![\w.])(?:(?:(?(side){_LEAD_A}|{_LEAD_A_NUM})|{_LEAD_B})(?(mat)(?:{_MAT_TAIL})?|{_MAT_TAIL})|{_LEAD_C})\b")
"""A net material claim that says "material" (`you are up 2 points of material`). Groups: side, later, n, verb, mat
(n and verb come from look-aheads). Checked with no tolerance; without "material" it is a count claim."""

MORE_MATERIAL_RE = re.compile(
    rf"(?<![\d.\w])(?P<n>{_N})[ \t]+(?:{_UNIT}[ \t]+)?(?P<verb>more|fewer|less)[ \t]+(?:(?:{_UNIT})[ \t]+(?:of[ \t]+|in[ \t]+)?)?material\b")

EVEN_MATERIAL_RE = re.compile(
    rf"\b(?:(?:[Tt]he[ \t]+)?[Mm]aterial[ \t]+(?:(?:is|stays|remains|was)|(?P<later>will[ \t]+be|would[ \t]+be|becomes|gets|ends[ \t]+up))"
    rf"[ \t]+{_FILL}(?:completely[ \t]+|exactly[ \t]+|perfectly[ \t]+)?(?:equal|even|level|balanced|the[ \t]+same)"
    rf"|(?:[Ee]qual|[Ee]ven|[Ll]evel)[ \t]+material)\b")

MATERIAL_LATER_RE = re.compile(
    rf"{LATER_RE.pattern}|\b(?:afterwards?|will|’ll|'ll|eventually|in[ \t]+the[ \t]+end|at[ \t]+the[ \t]+end|by[ \t]+the[ \t]+end|by[ \t]+playing|playing"
    r"|with[ \t]+the[ \t]+(?:best[ \t]+move|move[ \t]+played|engine[’']s[ \t]+(?:first[ \t]+)?(?:choice|move|line))|line)\b",
    re.IGNORECASE)
"""Other-position words before a material claim (`LATER_RE` plus "afterwards", "will", "in the end", "line"): compared
with the boards along the engine lines."""

MATERIAL_NOW_RE = re.compile(
    r"\b(?:now|right[ \t]+now|currently|at[ \t]+the[ \t]+moment|at[ \t]+this[ \t]+point|as[ \t]+it[ \t]+stands|on[ \t]+the[ \t]+board"
    r"|in[ \t]+(?:this|the[ \t]+current)[ \t]+position|here)\b", re.IGNORECASE)
"""Words that tie a material claim to the board now ("currently", "in this position"): only the boards around the played
move count."""

MATERIAL_ACTION_RE = re.compile(
    r"\b(?:take|takes|took|taking|captur\w*|win|wins|won|winning|grab\w*|pick\w*[ \t]+up|recaptur\w*|regain\w*|remov\w*"
    r"|eliminat\w*|collect\w*|trade\w*|exchang\w*)\b", re.IGNORECASE)
"""Capture words before a material claim: a now word then does not narrow the boards (the capture may be the best move's)."""

MATERIAL_CHANGE_AFTER_RE = re.compile(r"^[ \t]*(?:after|once|when|if|in[ \t]+the[ \t]+end|at[ \t]+the[ \t]+end|by[ \t]+the[ \t]+end)\b",
                                      re.IGNORECASE)
"""A change word **after** a claim: "you are up 2 points after the trade" is about a later position."""

MATERIAL_HYPO_AFTER_RE = re.compile(r"^[ \t]*(?:to[ \t]+(?:win|hold|draw|be|stay)|in[ \t]+order)\b", re.IGNORECASE)

MATERIAL_HYPO_RE = re.compile(
    r"\b(?:need|needs|needed|should|must|have[ \t]+to|has[ \t]+to|in[ \t]+order[ \t]+to|to[ \t]+get|to[ \t]+stay|to[ \t]+be|unless"
    r"|whether|(?:see|check|ask|asks|wonder|know|tell)[ \t]+if)\b"
    r"|(?:\b(?:not|never|no[ \t]+longer|hardly|unclear|doubt\w*)\b|n[’']t\b|\bhard[ \t]+to[ \t]+(?:say|tell|claim)\b)"
    r"(?:(?![,;:—–()]|\b(?:and|but|so|because|since|while|whereas|although|though|yet|or)\b)[^\n])*$",
    re.IGNORECASE)
"""Before a claim in the same sentence: a goal or condition ("you need to be up 2 points"), an embedded question, or a
negation in the same clause, read up to the next clause break ("It isn't over, but White is 9 points ahead" stands)."""

MATERIAL_LOSS_RE = re.compile(
    r"\b(?:lose|loses|lost|losing|give[ \t]+up|gives[ \t]+up|gave[ \t]+up|giving[ \t]+up|sacrific\w*|sac|sacs|drop|drops|dropped"
    r"|hang|hangs|hung)\b", re.IGNORECASE)
"""A piece lost in the same sentence: the number may be the change ("you gave up a bishop, so you are 3 points behind")."""

MATERIAL_UP = ("up", "ahead", "more", "extra")
"""Material verbs that mean **ahead**. The others (`down`, `behind`, `fewer`, `less`) mean behind."""

_HAVE = r"(?:has|have|[’']s[ \t]+got|[’']ve[ \t]+got)"
_PAWN_WORDS = r"(?i:twelve|eleven|three|seven|eight|four|five|nine|one|two|six|ten|an|a)\b"
_COUNT_Q = (rf"(?:{_APPROX}[ \t]+)?(?:\d+[ \t]+points?|(?:\d+|{_PAWN_WORDS})[ \t]+pawns?)\b"
            r"(?:[ \t]+or[ \t]+so\b)?")
_COUNT_QM = (rf"(?:{_APPROX}[ \t]+)?(?:\d+|{_PAWN_WORDS})[ \t]+(?:(?:more|extra|fewer)[ \t]+(?:points?|pawns?)"
             r"|(?:points?|pawns?)[ \t]+(?:more|fewer|less))\b")

COUNT_MATERIAL_RE = re.compile(
    rf"(?P<side>{_SIDE})[ \t]*(?:(?P<have>{_HAVE})|{_BE})[ \t]+{_FILL}"
    rf"(?=(?:(?:up|down|ahead|behind)[ \t]+(?:by[ \t]+)?)?(?P<approx>{_APPROX}[ \t]+)?"
    rf"(?:(?P<n>\d+)[ \t]+(?:(?:more|extra|fewer)[ \t]+)?points?\b|(?P<pawns>\d+|{_PAWN_WORDS})[ \t]+"
    rf"(?:(?:more|extra|fewer)[ \t]+)?pawns?\b)(?:[ \t]+(?:up|down|ahead|behind|more|fewer|less)(?=[ \t]+or[ \t]+so\b))?"
    r"(?P<approx_after>[ \t]+or[ \t]+so\b)?)"
    r"(?=(?:(?!\b(?:up|down|ahead|behind|more|extra|fewer|less)\b)[^.!?\n,;])*\b"
    r"(?P<verb>up|down|ahead|behind|more|extra|fewer|less)\b)"
    rf"(?(have){_COUNT_QM}|(?:(?:up|down|ahead|behind)[ \t]+(?:by[ \t]+)?{_COUNT_Q}|{_COUNT_Q}[ \t]+(?:up|down|ahead|behind)"
    r"(?![ \t]+(?:the|to|a|your|their|its)\b)))"
    rf"(?!{_MAT_TAIL})")
"""A material claim without the word "material": side + count of points or pawns + up/down/ahead/behind or more/fewer.
A point count may mean the eval, so it is a mismatch only if it matches neither the material nor the board's eval
(|N - eval| < 1, `verify._count_evals`). Eval words, decimals, rough counts, wings, later and negated forms are skipped."""

COUNT_EVAL_RE = re.compile(
    r"\b(?:eval(?:uation|uated|s)?|engine(?:[’']s)?|computer|stockfish|scores?|scored|advantage|assessment"
    r"|win(?:ning)?[ \t]+(?:chances?|probability|odds)|probability|percent|positional(?:ly)?|position-wise|activity|active"
    r"|structur(?:e|al|ally)|development|initiative|space)\b|%",
    re.IGNORECASE)
"""Words in a count claim's sentence that make the number an eval or non-material lead ("positionally White is 2
points ahead"). "position" alone is not one: "in this position" is `MATERIAL_NOW_RE`'s."""

COUNT_WING_RE = re.compile(
    r"\b(?:queen[ \t-]?side|king[ \t-]?side|cent(?:er|re)|centrally|wings?|flanks?|majority|[a-h][ \t]?-?[ \t]?files?|files?)\b",
    re.IGNORECASE)
"""A wing or file in a pawn-count sentence: the count is that wing's, not the board's."""

PIECE_UNITS = {"knight": "knight", "knights": "knight", "bishop": "bishop", "bishops": "bishop", "rook": "rook",
               "rooks": "rook", "queen": "queen", "queens": "queen", "piece": "minor", "pieces": "minor",
               "minor piece": "minor", "minor pieces": "minor", "exchange": "exchange", "quality": "exchange"}
"""Unit word of a piece-unit claim -> unit key, lower case; "a piece" is a minor piece, "the exchange" a rook for a minor."""

PIECE_COUNT_WORDS = ("knight", "bishop", "rook", "queen", "piece", "exchange", "quality")

_PIECE_UNIT = r"(?:minor[ \t]+pieces?|knights?|bishops?|rooks?|queens?|pieces?|exchange|quality)"
_PIECE_N = rf"(?:(?:\d+|{_PAWN_WORDS})[ \t]+|the[ \t]+(?=(?:exchange|quality)\b))"
_PIECE_WHOLE = r"(?:(?:whole|full|clean|entire)[ \t]+)?"
_PIECE_Q = rf"{_PIECE_N}{_PIECE_WHOLE}{_PIECE_UNIT}\b(?![’'])"
_PIECE_QM = (rf"(?:\d+|{_PAWN_WORDS})[ \t]+(?:(?:more|extra|fewer)[ \t]+{_PIECE_UNIT}\b(?![’'])"
             rf"|{_PIECE_UNIT}[ \t]+(?:more|fewer|less)\b)")

PIECE_CONTEXT_RE = re.compile(
    r"\b(?:develop\w*|in[ \t]+play|attack\w*|defend\w*|defen[cs]e|aim\w*|around|near|nearby|active\w*|activity"
    r"|point(?:s|ed|ing)?[ \t]+at|target\w*|eyeing|worth[ \t]+of|feels?[ \t]+like|effectively|in[ \t]+effect|as[ \t]+if"
    r"|stuck|locked|trapped|passive|participat\w*|involved)\b", re.IGNORECASE)
"""Words in a piece-unit claim's sentence that make it about developed, attacking or defending pieces, not material
("three more pieces developed"): the claim is skipped. Only the claim's own clause counts (`CLAUSE_BREAK_RE`)."""

CLAUSE_BREAK_RE = re.compile(r"[,;:—–]|\b(?:but|so|because|since|while|although|though|whereas)\b", re.IGNORECASE)
"""What ends the clause of a piece-unit claim: punctuation and conjunctions ("and" is not one)."""

PIECE_COUNT_RE = re.compile(
    rf"(?P<side>{_SIDE})[ \t]*(?:(?P<have>{_HAVE})|{_BE})[ \t]+{_FILL}"
    rf"(?=(?:(?:up|down|ahead|behind)[ \t]+(?:by[ \t]+)?)?(?:(?P<n>\d+|{_PAWN_WORDS})[ \t]+|the[ \t]+(?=(?:exchange|quality)\b))"
    rf"(?:(?:more|extra|fewer)[ \t]+)?{_PIECE_WHOLE}(?P<unit>{_PIECE_UNIT})\b(?![’']))"
    r"(?=(?:(?!\b(?:up|down|ahead|behind|more|extra|fewer|less)\b)[^.!?\n,;])*\b"
    r"(?P<verb>(?P<up>up|ahead|more|extra)|down|behind|fewer|less)\b)"
    rf"(?(have){_PIECE_QM}|(?:(?:up|down|ahead|behind)[ \t]+(?:by[ \t]+)?{_PIECE_Q}|{_PIECE_Q}[ \t]+(?:up|down|ahead|behind)"
    r"(?![ \t]+(?:the|to|a|your|their|its)\b)))")
"""A material claim in piece units (like the Korean `PIECE_COUNT_RE`): side + count + piece unit + up/down or
more/fewer. Read two ways, either passes: one more of that piece (the exchange = one more rook, one fewer minor), or
that much material (knight/bishop 3, rook 5, queen 9, exchange 2). No eval tolerance; other skip rules as `COUNT_MATERIAL_RE`."""

MATERIAL_EVEN_EN = "material is equal"
MATERIAL_WHO_EN = {"viewer": ("you", "are"), "opponent": ("your opponent", "is"), "white": ("White", "is"),
                   "black": ("Black", "is")}
MATERIAL_NOW_EN = "‘{phrase}’ — in this position, {say}."
MATERIAL_SHOWN_EN = "‘{phrase}’ — on the board shown (after the move), {say}."
MATERIAL_LINE_EN = "‘{phrase}’ — the material is not like that anywhere in the engine's lines."


# Tactic and positional names

TACTIC_TERMS: tuple[tuple[str, re.Pattern, frozenset[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE), frozenset(motifs)) for label, pattern, motifs in (
        ("fork", r"\bfork(?:s|ed|ing)?\b", ("fork",)),
        # A double attack is a fact when the threat classifier says a first move hits two pieces.
        ("double attack", r"\bdouble[ \t]+attack(?:s|ed|ing)?\b", ("fork", "@double_attack")),
        ("pin", r"\b(?:pin|pins|pinned|pinning)\b", ("pin", "pinned_defender", "@pins")),
        ("skewer", r"\bskewer(?:s|ed|ing)?\b", ("skewer",)),
        ("discovered attack", r"\bdiscover(?:ed|y)\b", ("discovered_attack", "discovered_check")),
        ("double check", r"\bdouble[ \t-]+check\b", ("@double_check",)),
        ("overload", r"\boverload(?:s|ed|ing)?\b", ("overload",)),
        ("removing the defender", r"\b(?:remov(?:e|es|ed|ing)|removal[ \t]+of|eliminat(?:e|es|ed|ing))[ \t]+(?:the[ \t]+|a[ \t]+)?"
                                  r"(?:defender|guard)\b", ("removal_of_defender",)),
        ("back rank", r"\bback[ \t-]*rank\b", ("back_rank_mate",)),
        ("trapped piece", r"\btrapped[ \t]+(?:piece|bishop|knight|rook|queen)\b", ("trapped",)),
        # Never measured by this app, so naming one is always unsupported.
        ("x-ray", r"\bx-?ray\b", ()),
        ("desperado", r"\bdesperado\b", ()),
    ))
"""Tactic names in an answer -> the motifs that support them. `@pins` is a pin on the board now, `@double_check` the
double-check reason. Mate and hanging pieces are not here (`tactics.hanging`)."""

NEGATED_TACTIC_RE = re.compile(
    r"^[ \t]*(?:(?:is|was)[ \t]+not\b|isn[’']t\b|wasn[’']t\b|doesn[’']t\b|does[ \t]+not\b|won[’']t\b|will[ \t]+not\b|fails\b"
    r"|(?:is|was)[ \t]+(?:impossible|not[ \t]+possible))", re.IGNORECASE)
"""A negation right after a tactic name: "the fork doesn't work", "a pin is not possible"."""

POSITIONAL_TERMS: tuple[tuple[str, re.Pattern, frozenset[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE), frozenset(kinds)) for label, pattern, kinds in (
        ("weak pawn", r"\b(?:isolated|backward|weak)[ \t]+(?:[a-h][1-8][ \t]+|[a-h]-)?pawns?\b|\bisolani\b",
         ("weak_pawn",)),
        ("outpost", r"\boutposts?\b|\bhole\b|\bstrong[ \t]+squares?\b", ("outpost_piece",)),
        ("7th rank", r"\b(?:7th|seventh)[ \t]+rank\b", ("rook_seventh",)),
        # Broad sheet passed-pawn facts count as support too.
        ("passed pawn", r"\bpassed[ \t]+(?:[a-h][1-8][ \t]+|[a-h]-)?pawns?\b|\bpassers?\b", ("passed_pawn", "@passed")),
        ("weakness around the king",
         r"\b(?:pawn[ \t]+shield|king[’']?s?[ \t]+(?:shelter|cover|safety))[ \t]+(?:is[ \t]+|looks[ \t]+|was[ \t]+)?"
         r"(?:weak|broken|damaged|gone|bad|poor|compromised|shattered)|\bweak(?:ened)?[ \t]+king(?:side)?\b"
         r"|\bexposed[ \t]+king\b|\bking[ \t]+is[ \t]+(?:exposed|unsafe|weak)\b",
         ("king_shelter",)),
    ))
"""Weakness and key-square words -> the `positional.items` kinds that support them; `@passed` is the broad passed-pawn fact."""

NEGATED_POSITIONAL_RE = re.compile(
    r"^[ \t]*(?:(?:is|are|was|were)[ \t]+not\b|isn[’']t\b|aren[’']t\b|wasn[’']t\b|weren[’']t\b)", re.IGNORECASE)

KING_HOLE_RE = re.compile(r"\bking(?:[’']s|side)?\b[^.!?\n]{0,8}$", re.IGNORECASE)
""""the king has a hole": this hole is about the king's shelter, not an outpost (the shelter item supports it)."""


# Tone, numbers

UNJUDGED_META_RE = re.compile(
    r"^[ \t]*(?:or[ \t]+(?:not|a[ \t]+good[ \t]+move|good|bad)\b|(?:is|was)[ \t]+not[ \t]+(?:judged|graded)|isn[’']t[ \t]+(?:judged|graded))",
    re.IGNORECASE)
""""a mistake or not isn't judged" is a sentence about not judging, not a judgement."""

PERCENT_RES = (
    re.compile(r"(\d+(?:\.\d+)?)[ \t]*(?:(?:%|％|percent)[ \t]*(?:points?|pts?)|percentage[ \t]+points?)\b", re.IGNORECASE),
    re.compile(r"(?:win(?:ning)?[ \t]+(?:chances?|probability|odds|percentage)|chances?[ \t]+(?:to|of)[ \t]+win(?:ning)?)"
               r"[^.\n]{0,15}?(\d+(?:\.\d+)?)[ \t]*(?:%|％|percent)", re.IGNORECASE),
    re.compile(r"(\d+(?:\.\d+)?)[ \t]*(?:%|％|percent)[ \t]+(?:(?:less|worse|lower|down|drop|loss|fewer|more|better|higher|up|"
               r"chance|swing|advantage|edge)\b)", re.IGNORECASE),
    re.compile(r"(?:drop(?:s|ped)?|fall(?:s)?|fell|los(?:e|es|t|ing)|loss|decline[sd]?|swing|difference)"
               r"(?:[ \t]+(?:is|was|of|by))?[ \t]+(?:about[ \t]+|around[ \t]+|roughly[ \t]+|almost[ \t]+|nearly[ \t]+)?"
               r"(\d+(?:\.\d+)?)[ \t]*(?:%|％|percent)", re.IGNORECASE),
)
"""An evaluation said as a percentage (`61% points`, `a 30% drop`); the app has no win rates, so these are flagged."""

PAWN_LOSS_RE = re.compile(
    r"(?<![A-Za-z\d.])(\d+(?:\.\d+)?)(?:[ \t]*-?[ \t]*(?P<unit>points?|pawns?))?[ \t]*-?[ \t]*(?:drop|loss|decline|swing)\b",
    re.IGNORECASE)
"""A number before a change word (`a 1.5-point drop`); with a unit it may be material, so piece values are allowed too."""

LOSS_PAWN_RE = re.compile(
    r"\b(?:los(?:e|es|t|ing)|drop(?:s|ped|ping)?|cost(?:s|ing)?|fall(?:s|ing)?|fell|declin(?:e|es|ed|ing)|shed(?:s)?"
    r"|(?:the[ \t]+)?(?:drop|loss)[ \t]+(?:is|was|of))[ \t]+(?:(?:you|them|him|her|your[ \t]+opponent)[ \t]+)?(?:by[ \t]+|of[ \t]+)?"
    r"(?:(?:about|around|roughly|almost|nearly|over|"
    r"more[ \t]+than|less[ \t]+than|only|just)[ \t]+)?(\d+(?:\.\d+)?)(?!\d|\.\d)(?:[ \t]*(?P<unit>points?|pawns?)\b)?"
    r"(?![ \t]*(?:%|％|percent|moves?\b|squares?\b|times\b|pieces?\b|of[ \t]+(?:your|the|his|their)[ \t]+(?!material)))",
    re.IGNORECASE)
"""A change word before a number (`loses 1.5 points`, `drops by 0.6`); a full stop right after it ends the sentence."""

SIGNED_SCORE_RE = re.compile(r"(?<![\w.])([+\-\u2212])[ \t]?(\d+\.\d+)(?!\d|\.\d)")
"""A signed eval value: `+1.5`, `−0.8`; decimals only ("2-3 moves" is not one). Only a digit after the number stops it,
because an English sentence may end right after it ("+0.6.")."""


# Words the checks look for

OPPONENT = "opponent"
"""The start of the other side's word (`opponent`, `opponent's`). Every other owner word is the viewer."""

WHITE = "White"
BLACK = "Black"

MOVE_PARTICLES: tuple[str, ...] = ()
"""Empty: no English preposition after a square turns it into a pawn move (see `MOVE_VERB_RE`)."""

PLAYED_MARKERS = ("the move you played", "your move", "this move", "the move played", "This move", "Your move")
"""Words that point at the played move; a played-down blunder is looked for only after one (or the played SAN) in the
same sentence (`_minimized`)."""

SOFT_HONESTY = ("difference is small", "not state flatly")
"""In the sheet's honesty instruction (`honesty_text`, written by this pack's `core`): "the difference is small"."""

MATERIAL_WORD = "aterial"
"""Pre-filter for the claims that say "material": no first letter, so "Material" passes too."""

COUNT_WORDS = ("point", "pawn")

MORE_WORD = "material"
EVEN_WORDS = ("equal", "even", "level", "balanced", "same", "Equal", "Even", "Level")
"""Cheap pre-filter words for the count and material regexes."""

KING_HOLE_TERM = ("outpost", "hole")
"""(positional label, word): a "hole" next to the king is the king's shelter, not an outpost (`KING_HOLE_RE`)."""

COUNTERFACTUAL_HINTS = ("instead", "Instead", "what if", "What if", "what about", "What about", "how about",
                        "How about", "if I play", "If I play", "if I had played", "If I had played", "if I'd played",
                        "If I'd played", "had I played", "Had I played", "should I have played", "Should I have played",
                        "better to play", "rather than")
"""Words in a question that make a bare coordinate (`e4`) a move rather than a square (`api/chat`'s counterfactual)."""


# Issue wording (`detail`): one function per check

def illegal_move(token: str) -> str:
    return f"{token} can't be played in this position, and it isn't in the engine analysis."


def unsupported_move(token: str) -> str:
    return f"{token} isn't in the engine analysis."


def spoken_move(phrase: str, token: str) -> str:
    return f"‘{phrase}’ — {token} isn't in the engine analysis."


def piece_missing(square: str, piece_type: int) -> str:
    return f"There is no {PIECE_WORD_OF[piece_type]} on {square}."


def piece_name_missing(token: str, square: str, piece_type: int) -> str:
    return PIECE_NAME_MISSING_TEXT.format(token=token, square=square, piece=PIECE_WORD_OF[piece_type])


def not_owner(square: str, piece_type: int, mine: bool) -> str:
    whose = "yours" if mine else "your opponent's"
    return f"The {PIECE_WORD_OF[piece_type]} on {square} isn't {whose}."


def not_best(token: str, top: str) -> str:
    return f"{token} isn't the best move. The engine's best move is {top}."


def not_reply(token: str) -> str:
    return f"{token} isn't one of the replies the engine found."


def not_played(token: str, played: str) -> str:
    return f"{token} isn't the move that was played. The move played was {played}."


def not_threat(token: str) -> str:
    return f"{token} isn't a threat the engine found."


def _material_say(diff: int, who: str) -> str:
    """Material difference from `who`'s side -> text."""
    if diff == 0:
        return MATERIAL_EVEN_EN
    subject, be = MATERIAL_WHO_EN[who]
    n = abs(diff)
    return f"{subject} {be} {n} {'point' if n == 1 else 'points'} {'ahead' if diff > 0 else 'behind'}"


def material_now(phrase: str, diff: int, who: str) -> str:
    """A material claim that doesn't match this position. `diff` is the real difference from `who`'s side."""
    return MATERIAL_NOW_EN.format(phrase=phrase, say=_material_say(diff, who))


def material_shown(phrase: str, diff: int, who: str) -> str:
    """A claim tied to the board now that matches neither the board before nor after the move; `diff` is the shown board's."""
    return MATERIAL_SHOWN_EN.format(phrase=phrase, say=_material_say(diff, who))


COUNT_UNIT_EN = {"pawn": "pawn", "knight": "knight", "bishop": "bishop", "rook": "rook", "queen": "queen",
                 "minor": "minor piece"}
"""Unit names for the count wording (`count_now`, `count_shown`): a count claim is answered in its own unit."""

_HAVE_EN = {"viewer": ("you", "have"), "opponent": ("your opponent", "has"), "white": ("White", "has"),
            "black": ("Black", "has")}


def _count_say(diff: int, who: str, unit: str) -> str:
    name = COUNT_UNIT_EN[unit]
    if diff == 0:
        return f"both sides have the same number of {name}s"
    subject, have = _HAVE_EN[who]
    n = abs(diff)
    return f"{subject} {have} {n} {'more' if diff > 0 else 'fewer'} {name if n == 1 else name + 's'}"


def count_now(phrase: str, diff: int, who: str, unit: str) -> str:
    """A pawn or piece count claim that doesn't match this position, answered in the claim's own unit."""
    return MATERIAL_NOW_EN.format(phrase=phrase, say=_count_say(diff, who, unit))


def count_shown(phrase: str, diff: int, who: str, unit: str) -> str:
    """A count claim tied to the board now that matches neither board around the move. `diff` is the shown board's."""
    return MATERIAL_SHOWN_EN.format(phrase=phrase, say=_count_say(diff, who, unit))


def previous_owner(token: str, mine: bool) -> str:
    """The move that led to this board (`token`) is said to be the other side's. `mine`: the viewer played it."""
    if mine:
        return f"{token} wasn't your opponent's move: you just played it."
    return f"{token} wasn't your move: your opponent just played it."


def named_capture(phrase: str, sans: list[str]) -> str:
    return f"‘{phrase}’ — that capture ({', '.join(sans)}) isn't in the engine analysis."


def capture_disagrees(phrase: str, token: str, square: str, piece_type: int) -> str:
    """A capture and the square or piece it is said to take differ; `square`/`piece_type` are what the move takes."""
    return f"‘{phrase}’ — {token} takes the {PIECE_WORD_OF[piece_type]} on {square}."


def material_line(phrase: str) -> str:
    return MATERIAL_LINE_EN.format(phrase=phrase)


def tone_strong(label: str, word: str) -> str:
    """The grade is "small difference" but the answer used a strong word. `label` is the grade's name."""
    return f"The engine grades this as ‘{label}’, but the answer calls it ‘{word}’."


def tone_unjudged(word: str) -> str:
    return f"The answer says ‘{word}’, but the engine analysis gives this move no grade."


def tone_minimized(label: str, phrase: str) -> str:
    return f"The engine grades the move played as ‘{label}’, but the answer plays it down as ‘{phrase}’."


def percent(phrase: str) -> str:
    return f"{phrase}: win percentages aren't in the engine analysis."


def drop_unknown(said: float, near: float) -> str:
    return f"A drop of {said:g} isn't in the engine analysis. The closest value is {near:g}."


def score_unknown(phrase: str, near: float) -> str:
    return f"An eval of {phrase} isn't in the engine analysis. The closest value is {near:+g}."


def tactic_unsupported(label: str) -> str:
    return f"‘{label}’ isn't a tactic confirmed in the engine's lines."


def positional_unsupported(label: str) -> str:
    return f"‘{label}’ isn't a weakness or key square confirmed on this board."

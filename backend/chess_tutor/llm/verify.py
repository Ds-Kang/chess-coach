"""Hallucination checker: checks the LLM answer against the fact sheet and the board. Issue kinds:
illegal_move (SAN not legal here), unsupported_move (legal but not in the sheet; moves said in words count),
piece_mismatch (square + piece, ownership, capture targets), tone (strong words vs `honesty_text`; habit advice is exempt),
role_mismatch (best / played / opponent threat / previous move in the wrong role), number_mismatch (pawn scores; win
chance must not appear), unsupported_tactic, unsupported_positional (negations pass), material_mismatch.
The previous move (from the board's move stack, absent from the sheet) counts as supported.
Opponent-side moves the side to move could also play go into `opponent_moves`, so the screen offers no chip for them.
No regeneration: the LLM runs once and violations show as badges next to the template answer.
Check logic is language-independent; phrasing and issue texts come from the locale lexicon (`locales.lexicon`, `lex`).
A locale without a lexicon is `partial`: only `_verify_moves_only` runs and the result says `partial: true`.
Returns `{"ok", "issues": [{"kind", "detail", "token"}], "opponent_moves"?, "partial"?}`."""
from __future__ import annotations

import logging
import re
from typing import Any

import chess

from ..analysis.chessutil import PIECE_VALUE
from ..analysis.severity import DECIDED_PAWNS, THRESHOLDS
from ..locales import has_lexicon, lexicon, message
from ..locales.verify_tokens import SAN_RE

log = logging.getLogger(__name__)

BARE_SQUARE_RE = re.compile(r"^[a-h][1-8]$")
"""A bare square name like `e4`; if not a legal move it counts as a square mention, not a move."""

FIGURINES = str.maketrans({"♔": "K", "♕": "Q", "♖": "R", "♗": "B", "♘": "N", "♙": "",
                           "♚": "K", "♛": "Q", "♜": "R", "♝": "B", "♞": "N", "♟": "",
                           "\ufe0f": ""})
"""Figurine symbols to SAN letters. Otherwise `♘g5` reads as the bare square `g5` and skips the checks entirely."""


SAN_KEYS = {
    "san", "best_san", "played_san", "moves_san", "pv_san", "refutation_san",
    "line_san", "ok_moves", "opp_best_if_null", "what_best_prevents",
    "trades", "pawn_breaks", "castling",
}
"""Fact-sheet keys that hold moves. Values may be a string or a list of strings."""


def _norm(san: str) -> str:
    """Normalises for comparison: strips check and annotation marks and fixes the `0-0` notation."""
    token = san.strip().strip("().,\"'").rstrip("+#!?")
    token = token.replace("0-0-0", "O-O-O").replace("0-0", "O-O")
    return token


def extract_san(text: str) -> list[str]:
    """SAN candidates in the answer, in order of appearance, without duplicates."""
    seen: list[str] = []
    for match in SAN_RE.finditer(text or ""):
        token = match.group(1)
        if token not in seen:
            seen.append(token)
    return seen


def factsheet_moves(factsheet: dict) -> set[str]:
    """Every move the fact sheet actually holds as evidence (normalised SAN)."""
    out: set[str] = set()

    def add(value: Any) -> None:
        if isinstance(value, str) and value.strip():
            out.add(_norm(value))
        elif isinstance(value, (list, tuple)):
            for item in value:
                add(item)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in SAN_KEYS:
                    add(value)
                else:
                    walk(value)
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk(item)

    walk(factsheet or {})
    out.discard("")
    return out


def board_of(factsheet: dict) -> chess.Board | None:
    """The fact sheet's reference position (`context.fen`, not shown on screen but used for verification)."""
    fen = ((factsheet or {}).get("context") or {}).get("fen")
    if not fen:
        return None
    try:
        return chess.Board(fen)
    except ValueError:
        log.debug("Could not read the fact sheet's FEN: %r", fen)
        return None


def _reference_boards(factsheet: dict, board: chess.Board | None) -> list[chess.Board]:
    """Reference position + after the played move + after the best move. Answers mix the three positions, so matching
    any one passes (fewer false positives)."""
    if board is None:
        return []
    boards = [board]
    engine = (factsheet or {}).get("engine") or {}
    candidates = []
    played = engine.get("played") or {}
    if isinstance(played, dict):
        candidates.append(played.get("uci"))
    multipv = engine.get("multipv") or []
    if multipv and isinstance(multipv[0], dict):
        candidates.append(multipv[0].get("uci"))
    for uci in candidates:
        if not uci:
            continue
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            continue
        if move in board.legal_moves:
            nxt = board.copy(stack=False)
            nxt.push(move)
            boards.append(nxt)
    return boards


def _played_board(factsheet: dict, board: chess.Board | None) -> chess.Board | None:
    """The board after the played move, as the review screen shows it; None if there is no playable played move."""
    played = ((factsheet or {}).get("engine") or {}).get("played")
    uci = played.get("uci") if isinstance(played, dict) else None
    if board is None or not uci:
        return None
    try:
        move = chess.Move.from_uci(uci)
    except ValueError:
        return None
    if move not in board.legal_moves:
        return None
    nxt = board.copy(stack=False)
    nxt.push(move)
    return nxt


def _line_moves(factsheet: dict, board: chess.Board | None = None) -> list[list]:
    """Engine lines (UCI) from the reference position: the played move's PV, played move + refutation, each MultiPV PV.
    A SAN-only refutation (hand-written sheets) is converted when `board` is given; otherwise material claims after
    the line were matched against a one-move "line" and flagged correct statements."""
    engine = (factsheet or {}).get("engine") or {}
    played = engine.get("played") if isinstance(engine.get("played"), dict) else {}
    lines: list[list] = [played.get("pv_uci") or []]
    if played.get("uci"):
        refutation = played.get("refutation_uci") or _uci_of(board, played.get("refutation_san"), played["uci"])[1:]
        lines.append([played["uci"], *refutation])
    lines += [line.get("pv_uci") or [] for line in engine.get("multipv") or [] if isinstance(line, dict)]
    return [pv for pv in lines if pv]


def _uci_of(board: chess.Board | None, sans: Any, first_uci: str | None = None) -> list[str]:
    """SAN line to UCI (stops at an unplayable move). With `first_uci`, that move is played first and the line continues
    from there (a refutation line starts after the played move)."""
    if board is None or not sans or not isinstance(sans, (list, tuple)):
        return []
    line = board.copy(stack=False)
    out: list[str] = []
    try:
        if first_uci:
            move = chess.Move.from_uci(first_uci)
            if move not in line.legal_moves:
                return []
            line.push(move)
            out.append(first_uci)
        for san in sans:
            move = line.parse_san(str(san))
            line.push(move)
            out.append(move.uci())
    except ValueError:
        pass
    return out


def _walk_lines(factsheet: dict, board: chess.Board | None):
    """Follows the engine lines move by move, yielding (square -> piece dict, White's material difference); the dict is
    mutated, don't keep it. Cheap on purpose (verification stays under 20% of the time per answer): it edits the piece
    dict instead of `Board.push` and skips legality checks. Used only when `_reference_boards` is not enough."""
    if board is None:
        return
    start = _white_balance(board)
    for pv in _line_moves(factsheet, board):
        pieces = board.piece_map()
        turn = board.turn
        balance = start
        for uci in pv:
            try:
                move = chess.Move.from_uci(uci)
            except (TypeError, ValueError):
                break
            piece = pieces.get(move.from_square)
            if piece is None or piece.color != turn:
                break
            sign = 1 if turn == chess.WHITE else -1
            target = pieces.get(move.to_square)
            if piece.piece_type == chess.KING and (
                    (target is not None and target.color == turn and target.piece_type == chess.ROOK)
                    or abs(chess.square_file(move.to_square) - chess.square_file(move.from_square)) == 2):
                # castling (e1g1, or the king-takes-own-rook notation)
                kingside = chess.square_file(move.to_square) > chess.square_file(move.from_square)
                rank = chess.square_rank(move.from_square)
                rook_from = move.to_square if target is not None else chess.square(7 if kingside else 0, rank)
                del pieces[move.from_square]
                pieces.pop(rook_from, None)
                pieces[chess.square(6 if kingside else 2, rank)] = piece
                pieces[chess.square(5 if kingside else 3, rank)] = chess.Piece(chess.ROOK, turn)
            else:
                if target is not None and target.color == turn:
                    break                                # can't land on an own piece: the line doesn't fit the board
                if target is not None:
                    balance += sign * PIECE_VALUE[target.piece_type]
                elif piece.piece_type == chess.PAWN and \
                        chess.square_file(move.to_square) != chess.square_file(move.from_square):
                    balance += sign                      # en passant
                    pieces.pop(chess.square(chess.square_file(move.to_square),
                                            chess.square_rank(move.from_square)), None)
                del pieces[move.from_square]
                if move.promotion:
                    balance += sign * (PIECE_VALUE[move.promotion] - 1)
                    piece = chess.Piece(move.promotion, turn)
                pieces[move.to_square] = piece
            turn = not turn
            yield pieces, balance


def _piece_on(boards: list[chess.Board], piece_type: int, square: int) -> bool:
    return any((p := b.piece_at(square)) is not None and p.piece_type == piece_type for b in boards)


def _piece_on_lines(factsheet: dict, board: chess.Board | None, piece_type: int, square: int) -> bool:
    return any((p := pieces.get(square)) is not None and p.piece_type == piece_type
               for pieces, _balance in _walk_lines(factsheet, board))


def square_refs(text: str, lex: Any = None) -> set[str]:
    """Coordinates used as squares, not moves ("the f3 knight", "defending d3"); left in, the `d4` in "the d4 knight is
    shaky" would be flagged as a move not in the fact sheet. `lex` defaults to the active locale's."""
    lex = lex or lexicon()
    refs = {square for square, _piece in lex.SQUARE_PIECE_RE.findall(text or "")}
    refs |= set(lex.SQUARE_WORD_RE.findall(text or ""))
    for match in lex.SQUARE_PARTICLE_RE.finditer(text or ""):
        if match.group(2) in lex.MOVE_PARTICLES and lex.MOVE_VERB_RE.match(text[match.end():]):
            continue
        refs.add(match.group(1))
    return refs


def _piece_mentions(text: str, lex: Any) -> list[tuple[str, int]]:
    """List of (square name, piece type); only the "f3 knight" / "the knight on f3" forms."""
    found: list[tuple[str, int]] = []
    for square, piece in lex.SQUARE_PIECE_RE.findall(text or ""):
        pair = (square, lex.PIECE_WORDS[piece])
        if pair not in found:
            found.append(pair)
    return found


# Roles: even when the move is in the sheet, is it in that role

BEST_TIE = 0.05
"""Within this many pawns of MultiPV 1, calling a move "best" is not flagged."""


def _mover_is_viewer(factsheet: dict) -> bool:
    return ((factsheet or {}).get("context") or {}).get("mover_is_viewer", True) is not False


def _side(owner: str | None, factsheet: dict, default: str, lex: Any) -> str:
    """The side a claim points at, `mover` or `opponent`; "my/opponent's" is the viewer's, so it flips for the other
    side's move."""
    if not owner:
        return default
    viewer_is_mover = _mover_is_viewer(factsheet)
    if owner.startswith(lex.OPPONENT):
        return "opponent" if viewer_is_mover else "mover"
    return "mover" if viewer_is_mover else "opponent"


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _role_moves(factsheet: dict) -> tuple[set[str], str | None, set[str], str | None]:
    """(moves that may be called best, played move, opponent-side moves, MultiPV 1)."""
    engine = (factsheet or {}).get("engine") or {}
    judgement = engine.get("judgement") or {}
    lines = [line for line in engine.get("multipv") or [] if isinstance(line, dict) and line.get("san")]
    best: set[str] = set()
    top = None
    if lines:
        top = str(lines[0]["san"])
        best.add(_norm(top))
        for line in lines[1:]:
            if _num(lines[0].get("score")) and _num(line.get("score")) \
                    and abs(lines[0]["score"] - line["score"]) <= BEST_TIE:
                best.add(_norm(str(line["san"])))
    if isinstance(judgement.get("best_san"), str) and judgement["best_san"]:
        best.add(_norm(judgement["best_san"]))
        top = top or judgement["best_san"]

    played = engine.get("played") if isinstance(engine.get("played"), dict) else {}
    # The recommended move may be called best, and so may the played move when nothing beats it (`played_equal`: the
    # card says it is no different from the best move).
    recommended = engine.get("recommended") if isinstance(engine.get("recommended"), dict) else {}
    if isinstance(recommended.get("san"), str) and recommended["san"]:
        best.add(_norm(recommended["san"]))
    if engine.get("no_recommendation") in ("played_best", "played_equal") and isinstance(played.get("san"), str):
        best.add(_norm(played["san"]))
    played_san = played.get("san") or judgement.get("played_san")
    played_san = _norm(str(played_san)) if played_san else None

    # Opponent side: only the opponent's turns in threats, the refutation, each candidate line (they start with the
    # mover's move) and the counterfactual line (it starts with the opponent's).
    opp: set[str] = set()
    threats = (factsheet or {}).get("threats") or {}
    for value in threats.values():
        if isinstance(value, dict):
            opp |= {_norm(s) for s in (value.get("moves_san") or [])[0::2] if isinstance(s, str)}
    if isinstance(threats.get("what_best_prevents"), str):
        opp.add(_norm(threats["what_best_prevents"]))
    opp |= {_norm(s) for s in (played.get("refutation_san") or [])[0::2] if isinstance(s, str)}
    for line in lines:
        opp |= {_norm(s) for s in (line.get("pv_san") or [])[1::2] if isinstance(s, str)}
    counterfactual = (factsheet or {}).get("counterfactual") or {}
    if isinstance(counterfactual, dict):
        opp |= {_norm(s) for s in (counterfactual.get("line_san") or [])[0::2] if isinstance(s, str)}
    best.discard("")
    opp.discard("")
    return best, played_san, opp, top


def _clause_before(text: str, start: int) -> str:
    """The part of the same sentence before `start`."""
    cut = max(text.rfind(mark, 0, start) for mark in ".!?\n")
    return text[cut + 1:start]


def _later_clause(text: str, start: int, lex: Any) -> str:
    """The same sentence before `start` with discourse markers (`DISCOURSE_RE`) removed; words pointing at another
    position are looked for here."""
    return lex.DISCOURSE_RE.sub(" ", _clause_before(text, start))


def _is_question(text: str, end: int) -> bool:
    ends = [i for i in (text.find(mark, end) for mark in ".!?\n") if i >= 0]
    return bool(ends) and text[min(ends)] == "?"


def _claims(regex: re.Pattern, text: str, lex: Any, *, object_check: bool):
    """Role claim candidates; negations, objects, other positions and questions are left out."""
    for match in regex.finditer(text):
        rest = text[match.end():]
        if lex.NOT_AFTER_RE.match(rest):
            continue
        if BARE_SQUARE_RE.match(_norm(match.group("san"))) and lex.BARE_AS_SQUARE_RE.match(rest):
            continue
        if object_check and match.groupdict().get("particle") in lex.SUBJECT_PARTICLES \
                and lex.OBJECT_AFTER_RE.match(rest):
            continue
        if lex.LATER_RE.search(_later_clause(text, match.start(), lex)) or _is_question(text, match.end()):
            continue
        yield match


def _role_issues(text: str, factsheet: dict, reported: set[str], lex: Any,
                 opponent: set[str] | None = None, previous: "_Previous | None" = None) -> list[dict]:
    """Checks "the best is X" / "the played move X" / "the opponent's threat X" against their role in the fact sheet;
    only explicit phrasings, when in doubt don't flag. With `opponent`, collects the tokens called moves of the side not
    to move; with `previous`, checks who the answer says made the previous move (`role_mismatch`)."""
    if opponent is None:
        opponent = set()
    best, played, opp, top = _role_moves(factsheet)
    issues: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def flag(token: str, detail: str, role: str) -> None:
        if _norm(token) in reported or (_norm(token), role) in seen:
            return
        seen.add((_norm(token), role))
        issues.append(_issue("role_mismatch", detail, token))

    for regex, object_check in ((lex.BEST_BEFORE_RE, True), (lex.BEST_AFTER_RE, False)):
        for match in _claims(regex, text, lex, object_check=object_check):
            token = match.group("san")
            san = _norm(token)
            owner = match.groupdict().get("owner")
            if regex is lex.BEST_AFTER_RE and lex.OPPONENT in text[max(0, match.start() - 8):match.start()]:
                owner = lex.OPPONENT
            if _side(owner, factsheet, "mover", lex) == "mover":
                if best and san not in best:
                    flag(token, lex.not_best(token, str(top)), "best")
                continue
            opponent.add(san)
            if opp and san not in opp:
                flag(token, lex.not_reply(token), "best")

    previous_claims: set[int] = set()       # spots checked as previous-move claims; the played check skips them
    known = previous is not None and previous.known
    # Cheap filter: opponent moves are only collected with an "opponent" word or when the viewer is not the mover.
    collect = lex.OPPONENT in text or not _mover_is_viewer(factsheet)
    for regex in (lex.PREVIOUS_RE, lex.PLAYED_RE) if known else (lex.PREVIOUS_RE,) if collect else ():
        for match in _claims(regex, text, lex, object_check=False):
            token, owner = match.group("san"), match.group("owner")
            san = _norm(token)
            if not owner or match.start("san") in previous_claims:
                continue
            if not (known and previous.equals(san)):
                # Saying the opponent already played a move ("the opponent just played d4") makes it an opponent move
                # even on a board without a known previous move.
                if regex is lex.PREVIOUS_RE and _side(owner, factsheet, "mover", lex) != "mover":
                    opponent.add(san)
                continue
            previous_claims.add(match.start("san"))
            if played and san == played:
                continue            # same SAN as the played move — unclear which move is meant
            if _side(owner, factsheet, "mover", lex) == "mover":
                flag(token, lex.previous_owner(token, not _mover_is_viewer(factsheet)), "previous")
            else:
                opponent.add(san)

    # Role words after the token ("Bg5 is your opponent's best reply") only collect opponent moves; no role check.
    for match in lex.OPPONENT_AFTER_RE.finditer(text) if collect else ():
        if _side(match.group("owner"), factsheet, "opponent", lex) == "opponent":
            opponent.add(_norm(match.group("san")))

    for match in _claims(lex.PLAYED_RE, text, lex, object_check=False):
        if match.start("san") in previous_claims:
            continue
        token = match.group("san")
        if not match.group("su") and BARE_SQUARE_RE.match(_norm(token)):
            continue            # a square mention like "the f7 pawn left there"
        if _side(match.group("owner"), factsheet, "mover", lex) != "mover":
            opponent.add(_norm(token))
            continue            # the opponent's earlier move is not in the fact sheet; the SAN check handles it
        if played and _norm(token) != played:
            flag(token, lex.not_played(token, str(played)), "played")

    for match in _claims(lex.THREAT_RE, text, lex, object_check=True):
        token = match.group("san")
        if _side(match.group("owner"), factsheet, "opponent", lex) != "opponent":
            continue            # the fact sheet does not carry the mover's own threats separately
        opponent.add(_norm(token))
        if opp and _norm(token) not in opp:
            flag(token, lex.not_threat(token), "threat")
    return issues


def _viewer_color(factsheet: dict, board: chess.Board | None) -> bool | None:
    """The viewer's colour; without `viewer_color`, derived from the side to move and `mover_is_viewer`."""
    context = (factsheet or {}).get("context") or {}
    viewer = context.get("viewer_color")
    if viewer in ("white", "black"):
        return viewer == "white"
    mover = context.get("my_color")
    if mover in ("white", "black"):
        mover_color = mover == "white"
    elif board is not None:
        mover_color = board.turn
    else:
        return None
    return mover_color if _mover_is_viewer(factsheet) else not mover_color


def _owner_issues(text: str, factsheet: dict, boards: list[chess.Board], lex: Any = None) -> list[dict]:
    """"The opponent's f3 knight" when the f3 knight is the viewer's: `piece_mismatch`. A missing piece is left to the
    square + piece check."""
    viewer = _viewer_color(factsheet, boards[0] if boards else None)
    if viewer is None or not boards:
        return []
    lex = lex or lexicon()
    issues: list[dict] = []
    seen: set[tuple[str, int, bool]] = set()
    for match in lex.OWNER_PIECE_RE.finditer(text):
        square_name = match.group("sq1") or match.group("sq2")
        piece_type = lex.PIECE_WORDS[match.group("p1") or match.group("p2")]
        mine = not match.group("owner").startswith(lex.OPPONENT)
        key = (square_name, piece_type, mine)
        if key in seen:
            continue
        seen.add(key)
        want = viewer if mine else not viewer
        square = chess.parse_square(square_name)
        same = [p for p in (b.piece_at(square) for b in boards)
                if p is not None and p.piece_type == piece_type]
        if not same or any(p.color == want for p in same):
            continue
        issues.append(_issue("piece_mismatch", lex.not_owner(square_name, piece_type, mine), square_name))
    return issues


def _spoken_move_issues(text: str, factsheet: dict, board: chess.Board | None,
                        known: set[str], reported: set[str], lex: Any) -> list[dict]:
    """Moves said in words ("send the knight to c3") that are playable now but not in the fact sheet:
    `unsupported_move`. Matched by piece + destination only; engine-plan routes (`engine_plan.maneuvers`) count as
    support, and moves not playable now may describe a plan, so they are skipped."""
    if board is None:
        return []
    targets: set[tuple[str, str]] = set()
    for san in known:
        match = re.match(r"^([KQRBN])[a-h]?[1-8]?x?([a-h][1-8])", san)
        if match:
            targets.add((match.group(1), match.group(2)))
    plan = (factsheet or {}).get("engine_plan")
    maneuvers = plan.get("maneuvers") if isinstance(plan, dict) else None
    for entry in maneuvers or []:
        if isinstance(entry, dict):
            for square_name in (entry.get("route") or [])[1:]:
                targets.add((str(entry.get("piece") or "").upper(), square_name))

    issues: list[dict] = []
    for match in lex.PIECE_TO_RE.finditer(text):
        letter = chess.piece_symbol(lex.PIECE_WORDS[match.group(1)]).upper()
        if (letter, match.group(2)) in targets:
            continue
        try:
            move = board.parse_san(f"{letter}{match.group(2)}")
        except ValueError:
            continue            # not playable now (may be a plan) or ambiguous which piece
        token = board.san(move)
        if _norm(token) in reported:
            continue
        reported.add(_norm(token))
        issues.append(_issue("unsupported_move", lex.spoken_move(match.group(0), token), token))
    return issues


# Piece names ("Rd1") and material claims; as in `_role_issues`, when in doubt don't flag.

PIECE_NAME_RE = re.compile(r"^([KQRBN])([a-h][1-8])$")
"""Just piece letter + square (no capture or check mark): `Rd1` may be a move or the name "the rook on d1"."""


def _san_spans(text: str) -> dict[str, list[tuple[int, int]]]:
    """SAN candidate to its positions, built once so the answer is not rescanned per token."""
    spans: dict[str, list[tuple[int, int]]] = {}
    for match in SAN_RE.finditer(text or ""):
        spans.setdefault(match.group(1), []).append(match.span(1))
    return spans


def _piece_name_issue(text: str, token: str, spans: list[tuple[int, int]], factsheet: dict,
                      ref_boards: list[chess.Board], lex: Any) -> dict | bool | None:
    """Checks an unplayable `Rd1` as a piece name: `False` (`illegal_move`) if move words surround it or nothing makes it
    a name; `None` if that piece is on that square on a reference board or along the engine lines; else `piece_mismatch`.
    A playable `Rd1` is always read as a move."""
    match = PIECE_NAME_RE.match(token)
    if not match:
        return False
    if any(lex.MOVE_CONTEXT_RE.match(text[end:end + 24]) or lex.MOVE_BEFORE_RE.search(text[max(0, start - 16):start])
           for start, end in spans):
        return False
    piece_type = chess.Piece.from_symbol(match.group(1)).piece_type
    square = chess.parse_square(match.group(2))
    if _piece_on(ref_boards, piece_type, square) \
            or _piece_on_lines(factsheet, ref_boards[0] if ref_boards else None, piece_type, square):
        return None
    named = any(lex.NAME_AFTER_RE.match(text[end:end + 12])
                or lex.NAME_BEFORE_RE.search(text[max(0, start - 14):start])
                for start, end in spans)
    if not named:
        return False
    return _issue("piece_mismatch", lex.piece_name_missing(token, match.group(2), piece_type), token)


def _named_capture(text: str, token: str, spans: list[tuple[int, int]],
                   board: chess.Board | None, lex: Any, memo: dict | None = None) -> tuple[list[chess.Move], str] | None:
    """"Take the d5 knight with Rd1": if the unplayable `Rd1` names the side to move's rook and it has legal captures of
    the square/piece mentioned (all its captures if none is mentioned), returns (those moves, the phrase); else None
    (handled as a name). A SAN capture by that piece in the same sentence beats this guess (`_explicit_capture`)."""
    match = PIECE_NAME_RE.match(token)
    if board is None or not match:
        return None
    origin = chess.parse_square(match.group(2))
    piece = board.piece_at(origin)
    if piece is None or piece.color != board.turn or piece.symbol().upper() != match.group(1):
        return None
    for start, end in spans:
        capture = lex.CAPTURE_AFTER_RO_RE.match(text[end:end + 24])
        if not capture:
            continue
        if _explicit_capture(text, token, start, end, capture, board, lex, memo) is not None:
            return None
        target = chess.parse_square(capture.group("sq")) if capture.group("sq") else None
        kind = lex.PIECE_WORDS[capture.group("piece")] if capture.group("piece") else None
        moves = [move for move in board.generate_legal_captures(from_mask=chess.BB_SQUARES[origin])
                 if (target is None or move.to_square == target)
                 and (kind is None or ((p := board.piece_at(move.to_square)) is not None and p.piece_type == kind))]
        if moves:
            return moves, token + capture.group(0)
    return None


def _capture_disagreement(board: chess.Board, move: chess.Move, capture: re.Match, lex: Any):
    """If the capture phrase ("takes the b7 pawn") differs from what the move really takes, returns (taken square,
    piece); None if it matches; `False` if the piece mentioned is not on the square mentioned (the square + piece check
    reports that)."""
    if board.is_en_passant(move):
        taken = chess.square(chess.square_file(move.to_square), chess.square_rank(move.from_square))
        kind, allowed = chess.PAWN, {move.to_square, taken}
    else:
        victim = board.piece_at(move.to_square)
        if victim is None:
            return None
        taken, kind, allowed = move.to_square, victim.piece_type, {move.to_square}
    said_square = chess.parse_square(capture.group("sq")) if capture.group("sq") else None
    said_kind = lex.PIECE_WORDS[capture.group("piece")] if capture.group("piece") else None
    if said_square is not None and said_kind is not None:
        there = board.piece_at(said_square)
        if there is None or there.piece_type != said_kind:
            return False            # "the b7 knight": the square + piece check reports it
    if (said_square is not None and said_square not in allowed) or (said_kind is not None and said_kind != kind):
        return taken, kind
    return None


def _explicit_capture(text: str, token: str, start: int, end: int, capture: re.Match,
                      board: chess.Board | None, lex: Any, memo: dict | None = None) -> str | None:
    """For a capture phrase after a piece name (`Qa4`): the capture SAN of the same piece in the sentence that matches it
    or is certainly attached to it (`CAPTURE_ATTACHED_RE`, e.g. "(Qxb7)"), else None. SANs marked as compared or
    deferred (`CAPTURE_NOT_THIS_RE`) never count. Memoised per answer in `memo`."""
    if memo is not None and (token, start) in memo:
        return memo[(token, start)]
    found = _find_explicit_capture(text, token, start, end, capture, board, lex)
    if memo is not None:
        memo[(token, start)] = found
    return found


_SAN_DEST_RE = re.compile(r"([a-h][1-8])(?:=[QRBN])?[+#]?$")


def _may_capture_there(board: chess.Board, san: str, capture: re.Match, lex: Any) -> bool:
    """Could the capture SAN (`Qxa7`) take the square/piece mentioned? A cheap filter before parsing the move."""
    dest = _SAN_DEST_RE.search(san)
    if dest is None:
        return False
    square = chess.parse_square(dest.group(1))
    if capture.group("sq") and chess.parse_square(capture.group("sq")) != square:
        return False
    victim = board.piece_at(square)
    return not capture.group("piece") or (victim is not None
                                          and victim.piece_type == lex.PIECE_WORDS[capture.group("piece")])


def _find_explicit_capture(text: str, token: str, start: int, end: int, capture: re.Match,
                           board: chess.Board | None, lex: Any) -> str | None:
    s, e = _sentence_span(text, start, end)
    phrase_end = end + capture.end()
    origin = chess.parse_square(token[1:3]) if PIECE_NAME_RE.match(token) else None
    attached = None
    for match in SAN_RE.finditer(text, s, e):
        san = match.group(1)
        if san == token or san[0] != token[0] or "x" not in san:
            continue
        if lex.CAPTURE_NOT_THIS_RE.match(text, match.end(1)):
            continue                # "than Qxa7", "Qxa7 later": a compared or deferred move
        if board is not None and origin is not None and _may_capture_there(board, san, capture, lex):
            try:
                move = board.parse_san(san)
            except ValueError:
                move = None
            if move is not None and move.from_square == origin \
                    and _capture_disagreement(board, move, capture, lex) is None:
                return san
        if attached is None and match.start(1) >= phrase_end \
                and lex.CAPTURE_ATTACHED_RE.fullmatch(text, phrase_end, match.start(1)):
            attached = san
    return attached


def _capture_issues(text: str, spans: dict[str, list[tuple[int, int]]], board: chess.Board | None,
                    lex: Any, memo: dict | None = None) -> list[dict]:
    """Does a capture (SAN) match the square/piece it is said to take ("Qxa7 takes the b7 pawn")? If not,
    `piece_mismatch`. Also compares a capture phrase after a piece name with the SAN attached to it (`_explicit_capture`).
    Skipped: SANs not playable now, a wrong piece on the named square (square + piece check), phrases with no target."""
    if board is None:
        return []
    issues: list[dict] = []
    for token, places in spans.items():
        name = PIECE_NAME_RE.match(token)
        if "x" not in token and not name:
            continue
        for start, end in places:
            capture = lex.CAPTURE_AFTER_RO_RE.match(text[end:end + 24])
            if not capture or not (capture.group("sq") or capture.group("piece")):
                continue
            san = token if not name else _explicit_capture(text, token, start, end, capture, board, lex, memo)
            if san is None:
                continue
            try:
                move = board.parse_san(san)
            except ValueError:
                continue
            if name and move.from_square != chess.parse_square(name.group(2)):
                continue
            wrong = _capture_disagreement(board, move, capture, lex)
            if wrong:
                taken, kind = wrong
                issues.append(_issue("piece_mismatch",
                                     lex.capture_disagrees(token + capture.group(0), san, chess.square_name(taken),
                                                           kind), san))
                break
    return issues


def _previous_move(board: chess.Board | None) -> str | None:
    """The move that led to this position (normalised SAN); known only when the board has a move stack (chat passes one
    from the game start). The fact sheet lacks it (`context.fen` has no stack)."""
    if board is None or not board.move_stack:
        return None
    before = board.copy(stack=1)
    move = before.pop()
    try:
        return _norm(before.san(move))
    except (AssertionError, ValueError):
        return None


class _Previous:
    """Computes the previous move only when first asked; most answers never ask."""

    def __init__(self, board: chess.Board | None) -> None:
        self._board = board if board is not None and board.move_stack else None
        self._san: str | None = None
        self._done = self._board is None

    @property
    def known(self) -> bool:
        """The board has a move stack (the previous move can be known)."""
        return self._board is not None

    def equals(self, normalized: str) -> bool:
        if self._board is not None and not normalized.startswith("O-O") \
                and chess.square_name(self._board.peek().to_square) not in normalized:
            return False            # different destination: no need to build the SAN
        if not self._done:
            self._san, self._done = _previous_move(self._board), True
        return self._san is not None and normalized == self._san


def _white_balance(board: chess.Board) -> int:
    """White material minus Black material, counted from bitboards (called per answer, so kept cheap)."""
    black, white = board.occupied_co
    total = 0
    for mask, value in ((board.pawns, PIECE_VALUE[chess.PAWN]), (board.knights, PIECE_VALUE[chess.KNIGHT]),
                        (board.bishops, PIECE_VALUE[chess.BISHOP]), (board.rooks, PIECE_VALUE[chess.ROOK]),
                        (board.queens, PIECE_VALUE[chess.QUEEN])):
        total += value * (chess.popcount(mask & white) - chess.popcount(mask & black))
    return total


class _LineBalances:
    """Material differences (White's view) along the engine lines, followed lazily (stops once a value matches)."""

    def __init__(self, factsheet: dict, board: chess.Board) -> None:
        self.known = bool(_line_moves(factsheet, board))
        self._walk = (balance for _pieces, balance in _walk_lines(factsheet, board))
        self._seen: set[int] = set()

    def __contains__(self, value: int) -> bool:
        if value in self._seen:
            return True
        for balance in self._walk:
            self._seen.add(balance)
            if balance == value:
                return True
        return False


def _count(token: str, lex: Any) -> int:
    """The count in a material claim: a digit or a lexicon number word (`COUNT_NUMBERS`, looked up lowercased)."""
    return int(token) if token.isdigit() else lex.COUNT_NUMBERS[token.lower()]


def _decimal_point(text: str, i: int) -> bool:
    """Is `text[i]` a dot between digits (`+2.3`)? Otherwise "the eval is +2.3, White is 2 points up" would be cut at
    `+2.`."""
    return text[i] == "." and 0 < i < len(text) - 1 and text[i - 1].isdigit() and text[i + 1].isdigit()


def _sentence_span(text: str, start: int, end: int) -> tuple[int, int]:
    """(start, end) of the sentence containing `start`..`end`; sentences end at `.!?` or a newline, not at a decimal point."""
    cut = start
    while True:
        cut = max(text.rfind(mark, 0, cut) for mark in ".!?\n")
        if cut < 0 or not _decimal_point(text, cut):
            break
    stop = end
    while True:
        ends = [i for i in (text.find(mark, stop) for mark in ".!?\n") if i >= 0]
        stop = min(ends) if ends else len(text)
        if stop == len(text) or not _decimal_point(text, stop):
            break
        stop += 1
    return cut + 1, stop


def _clause_of(text: str, start: int, end: int, match: re.Match, lex: Any) -> str:
    """The clause containing the claim `match` within the sentence, between `CLAUSE_BREAK_RE` breaks."""
    cut = start
    for brk in lex.CLAUSE_BREAK_RE.finditer(text, start, match.start()):
        cut = brk.end()
    after = lex.CLAUSE_BREAK_RE.search(text, match.end(), end)
    return text[cut:after.start() if after else end]


def _material_claims(text: str, lex: Any):
    """Yields (start, end, phrase, side word, claimed difference from that side's view, "equal" claim, about after a
    line, form). Form is None for "material" claims, "points"/"pawns" for claims without that word (`COUNT_MATERIAL_RE`),
    or a unit key for `PIECE_COUNT_RE` claims (the difference is then a count). Claims about the eval are skipped."""
    if lex.MATERIAL_WORD in text:
        for match in lex.NET_MATERIAL_RE.finditer(text):
            sign = 1 if match.group("verb") in lex.MATERIAL_UP else -1
            yield (match.start(), match.end(), match.group(0), match.group("side"), sign * _count(match.group("n"), lex),
                   False, bool(match.group("later")), None)
        for match in lex.MORE_MATERIAL_RE.finditer(text) if lex.MORE_WORD in text else ():
            sign = 1 if match.group("verb") in lex.MATERIAL_UP else -1
            yield match.start(), match.end(), match.group(0), None, sign * _count(match.group("n"), lex), False, False, None
        for match in lex.EVEN_MATERIAL_RE.finditer(text) if any(w in text for w in lex.EVEN_WORDS) else ():
            yield match.start(), match.end(), match.group(0), None, 0, True, bool(match.group("later")), None
    for match in lex.COUNT_MATERIAL_RE.finditer(text) if any(w in text for w in lex.COUNT_WORDS) else ():
        if match.group("approx") or match.group("approx_after"):
            continue                # an approximate score is an eval value
        start, end = _sentence_span(text, match.start(), match.end())
        sentence = text[start:end]
        if lex.COUNT_EVAL_RE.search(sentence) or lex.SIGNED_SCORE_RE.search(sentence):
            continue                # about the eval: the number check handles it
        pawns = match.group("pawns")
        if pawns and lex.COUNT_WING_RE.search(sentence):
            continue                # pawn count on a wing or file ("White has one more pawn on the queenside")
        n = _count(pawns, lex) if pawns else int(match.group("n"))
        sign = 1 if match.group("verb") in lex.MATERIAL_UP else -1
        yield (match.start(), match.end(), match.group(0), match.group("side"), sign * n, False, False,
               "pawns" if pawns else "points")
    for match in lex.PIECE_COUNT_RE.finditer(text) if any(w in text for w in lex.PIECE_COUNT_WORDS) else ():
        start, end = _sentence_span(text, match.start(), match.end())
        sentence = text[start:end]
        if lex.COUNT_EVAL_RE.search(sentence) or lex.SIGNED_SCORE_RE.search(sentence) \
                or lex.COUNT_WING_RE.search(sentence) or lex.PIECE_CONTEXT_RE.search(_clause_of(text, start, end, match, lex)):
            continue                # eval, wing/file, or pieces in development/attack/defence
        unit = lex.PIECE_UNITS[" ".join(match.group("unit").lower().split())]
        n = _count(match.group("n"), lex) if match.group("n") else 1
        sign = 1 if match.group("up") else -1
        yield match.start(), match.end(), match.group(0), match.group("side"), sign * n, False, False, unit


def _material_side(side_word: str | None, viewer: bool | None, lex: Any) -> tuple[bool, str] | None:
    """Side word to (colour, side key); no side word means the viewer, None if the viewer is unknown."""
    word = (side_word or "").strip()
    if word.startswith(lex.WHITE):
        return chess.WHITE, "white"
    if word.startswith(lex.BLACK):
        return chess.BLACK, "black"
    if viewer is None:
        return None
    if word.startswith(lex.OPPONENT):
        return (not viewer), "opponent"
    return viewer, "viewer"


COUNT_EVAL_TOLERANCE = 1.0
"""A points claim without "material" matches the eval if |claimed points - eval| < 1 (pawns)."""


def _count_evals(factsheet: dict, board: chess.Board, *, lines: bool) -> list[float]:
    """Engine evals (White's view, pawns) a points claim without "material" is compared with: the board before the played
    move (`score_before`, MultiPV 1), after it (`score_after`, `played.score`), and with `lines` the other MultiPV
    lines. Sheet scores are from the side to move, so they are converted."""
    engine = (factsheet or {}).get("engine") or {}
    judgement = engine.get("judgement") or {}
    played = engine.get("played") if isinstance(engine.get("played"), dict) else {}
    multipv = [line for line in engine.get("multipv") or [] if isinstance(line, dict)]
    values = [judgement.get("score_before"), judgement.get("score_after"), played.get("score")]
    values += [line.get("score") for line in (multipv if lines else multipv[:1])]
    sign = 1.0 if board.turn == chess.WHITE else -1.0
    return [sign * float(value) for value in values if _num(value)]


def _white_pawns(board: chess.Board) -> int:
    """White pawns minus Black pawns."""
    return chess.popcount(board.pawns & board.occupied_co[chess.WHITE]) - \
        chess.popcount(board.pawns & board.occupied_co[chess.BLACK])


PIECE_UNIT_VALUE = {"knight": 3, "bishop": 3, "rook": 5, "queen": 9, "minor": 3, "exchange": 2}
"""Piece-unit claim unit to its material value (the exchange is rook minus minor piece)."""


def _white_count(board: chess.Board, mask: int) -> int:
    return chess.popcount(mask & board.occupied_co[chess.WHITE]) - chess.popcount(mask & board.occupied_co[chess.BLACK])


def _pieces_differ(board: chess.Board) -> bool:
    """Do the sides' pieces (not pawns) differ? If not, the material reading of a piece-unit claim is unused: with Black
    three pawns up, "Black is a knight up" matches the material (-3) but is false."""
    return any(_white_count(board, mask) for mask in (board.knights, board.bishops, board.rooks, board.queens))


def _unit_diffs(board: chess.Board, unit: str) -> list[int]:
    """Count differences (White's view) in the claim's unit, every reading that could be right: that piece's count; for
    `minor` ("a piece") the minors and all pieces but king and pawns; for `exchange` the rook difference, only when it
    is the negative of the minors'."""
    if unit == "pawn":
        return [_white_pawns(board)]
    minors = _white_count(board, board.knights | board.bishops)
    if unit == "minor":
        return [minors, _white_count(board, board.knights | board.bishops | board.rooks | board.queens)]
    if unit == "exchange":
        rooks = _white_count(board, board.rooks)
        return [rooks] if rooks == -minors else []
    mask = {"knight": board.knights, "bishop": board.bishops, "rook": board.rooks, "queen": board.queens}[unit]
    return [_white_count(board, mask)]


def _material_issues(text: str, factsheet: dict, ref_boards: list[chess.Board], lex: Any,
                     previous: "_Previous | None" = None) -> list[dict]:
    """Do material claims match the board (`material_mismatch`)? No tolerance; when in doubt, don't flag. A claim passes
    on any reference board (`_reference_boards`), or along the engine lines when it names another position; a "now" word
    ties it to the board before/after the played move. Count and points claims also pass on a count difference or eval."""
    if not ref_boards or (lex.MATERIAL_WORD not in text and not any(w in text for w in lex.COUNT_WORDS)
                          and not any(w in text for w in lex.PIECE_COUNT_WORDS)):
        return []
    claims = sorted(_material_claims(text, lex))
    if not claims:
        return []
    white: list[int] = []     # material difference (White's view) of the reference boards, computed on first use
    present: list[int] = []   # material difference before/after the played move, computed at the first "now" word
    present_boards: list[chess.Board] = []
    lines: list[_LineBalances] = []
    viewer = _viewer_color(factsheet, ref_boards[0])
    issues: list[dict] = []
    seen: list[tuple[int, int]] = []
    evals: list[float] | None = None
    for start, end, phrase, side_word, said, even, later, form in claims:
        pawns = form == "pawns"
        value = PIECE_UNIT_VALUE.get(form or "")
        counted = pawns or value is not None          # count claims: try both the count and the material reading
        unit = "pawn" if pawns else form if value is not None and form != "exchange" else None
        if any(start < e and s < end for s, e in seen):
            continue
        seen.append((start, end))
        clause = _later_clause(text, start, lex)
        after = text[end:end + 8]
        if _is_question(text, end) or lex.MATERIAL_HYPO_AFTER_RE.match(after) \
                or lex.MATERIAL_HYPO_RE.search(clause) or lex.MATERIAL_LOSS_RE.search(clause):
            continue
        if even:
            side = (viewer, "viewer") if viewer is not None else (chess.WHITE, "white")   # 0: any side
        else:
            if not side_word:
                attached = lex.MATERIAL_SIDE_BEFORE_RE.search(text[max(0, start - 24):start])
                if attached:
                    side_word = attached.group("side")
                elif lex.SIDE_RE.search(clause):
                    continue        # a side word exists but it is unclear whether it belongs to this claim
            side = _material_side(side_word, viewer, lex)
            if side is None:
                continue
        color, who = side
        said_white = said if color == chess.WHITE else -said
        points_white = said_white * value if value is not None else said_white    # material reading (knight = 3)
        if not white:
            white.extend(_white_balance(b) for b in ref_boards)
        later = later or bool(lex.MATERIAL_CHANGE_AFTER_RE.match(after) or lex.MATERIAL_LATER_RE.search(clause))
        now_only = not later and lex.MATERIAL_NOW_RE.search(clause + phrase) \
            and all(previous is not None and previous.equals(_norm(m.group(1))) for m in SAN_RE.finditer(clause)) \
            and not lex.MATERIAL_ACTION_RE.search(clause)
        if now_only and not present:
            shown = _played_board(factsheet, ref_boards[0])
            present_boards.extend([ref_boards[0]] + ([shown] if shown is not None else []))
            present.extend(_white_balance(b) for b in present_boards)
        balances, judged = (present, present_boards) if now_only else (white, ref_boards)
        if value is None and points_white in balances:
                continue            # matches a reference board (these lie on the engine lines too)
        if value is not None and any(points_white == balance and _pieces_differ(b) for b, balance in zip(judged, balances)):
                continue            # a material reading ("a knight" = 3) only counts where the pieces differ
        if counted and not later and any(said_white in _unit_diffs(b, "pawn" if pawns else form)
                                         for b in (present_boards if now_only else ref_boards)):
                continue            # matches as a count difference ("Black has one more pawn")
        if form == "points" and not later:
            if evals is None:
                evals = _count_evals(factsheet, ref_boards[0], lines=False)
            if any(abs(said_white - value) < COUNT_EVAL_TOLERANCE for value in evals):
                continue            # points without "material" may be the eval — it matches that board's engine eval
        phrase = phrase.strip()
        if now_only and len(present) > 1:
            if unit is not None:       # answer in the claim's unit (count)
                actual = _unit_diffs(present_boards[1], unit)[0]
                detail = lex.count_shown(phrase, actual if color == chess.WHITE else -actual, who, unit)
            else:
                actual = present[1] if color == chess.WHITE else -present[1]
                detail = lex.material_shown(phrase, actual, who)
        elif later:
            if not lines:
                lines.append(_LineBalances(factsheet, ref_boards[0]))
            if not lines[0].known or counted or said_white in lines[0]:
                continue            # no known lines, or it matches a board on them (counts are not checked on lines)
            if form == "points" and any(abs(said_white - value) < COUNT_EVAL_TOLERANCE
                            for value in _count_evals(factsheet, ref_boards[0], lines=True)):
                continue            # points without "material" match an engine line's eval
            detail = lex.material_line(phrase)
        else:
            if unit is not None:
                actual = _unit_diffs(ref_boards[0], unit)[0]
                detail = lex.count_now(phrase, actual if color == chess.WHITE else -actual, who, unit)
            else:
                actual = white[0] if color == chess.WHITE else -white[0]
                detail = lex.material_now(phrase, actual, who)
        issues.append(_issue("material_mismatch", detail, phrase))
    return issues


def _issue(kind: str, detail: str, token: str | None = None) -> dict:
    return {"kind": kind, "detail": detail, "token": token}


def _supported_tactics(factsheet: dict) -> set[str]:
    tactics = (factsheet or {}).get("tactics") or {}
    out: set[str] = set()
    for which in ("refutation", "missed"):
        item = tactics.get(which)
        if isinstance(item, dict) and item.get("motif") and item.get("motif") != "none":
            out.add(item["motif"])
            if item.get("reason_key") == "double_check":
                out.add("@double_check")
    if tactics.get("pins"):
        out.add("@pins")
    threats = (factsheet or {}).get("threats") or {}
    if any(isinstance(t, dict) and t.get("kind") in ("fork", "double_attack") for t in threats.values()):
        out.add("@double_attack")
    return out


def _tactic_issues(text: str, factsheet: dict, lex: Any) -> list[dict]:
    """Tactic names not in the fact sheet (system prompt item 10), once per name; names negated right after are skipped."""
    supported = _supported_tactics(factsheet)
    issues: list[dict] = []
    for label, pattern, motifs in lex.TACTIC_TERMS:
        if motifs & supported:
            continue
        for match in pattern.finditer(text):
            after = text[match.end():match.end() + 24]
            if lex.NEGATED_AFTER_RE.match(after) or lex.NEGATED_TACTIC_RE.match(after) \
                    or _negated_before(text, match.start(), lex):
                continue
            issues.append(_issue("unsupported_tactic", lex.tactic_unsupported(label), match.group(0)))
            break
    return issues


def _supported_positional(factsheet: dict) -> set[str]:
    sheet = factsheet or {}
    out = {item.get("kind") for item in ((sheet.get("positional") or {}).get("items") or [])
           if isinstance(item, dict)}
    pawns = ((sheet.get("features") or {}).get("now") or {}).get("pawns") or {}
    if any((pawns.get("passed") or {}).get(c) for c in ("white", "black")):
        out.add("@passed")
    for row in ((sheet.get("features") or {}).get("delta") or []):
        if isinstance(row, dict) and row.get("feature") == "passed_pawns" and any(
                ((row.get(k) or {}).get("count") or 0) > 0 for k in ("best_data", "played_data")):
            out.add("@passed")
    out.discard(None)
    return out


def _positional_issues(text: str, factsheet: dict, lex: Any) -> list[dict]:
    """Weakness/outpost words not in `positional.items` (`unsupported_positional`), once per word; skipped when negated
    right after."""
    supported = _supported_positional(factsheet)
    issues: list[dict] = []
    for label, pattern, kinds in lex.POSITIONAL_TERMS:
        if kinds & supported:
            continue
        for match in pattern.finditer(text):
            after = text[match.end():match.end() + 24]
            if lex.NEGATED_POSITIONAL_RE.match(after) or lex.NEGATED_AFTER_RE.match(after) \
                    or lex.NEGATED_TACTIC_RE.match(after) or _negated_before(text, match.start(), lex):
                continue
            if ((label, match.group(0)) == lex.KING_HOLE_TERM
                    and lex.KING_HOLE_RE.search(text[max(0, match.start() - 12):match.start()])):
                continue        # "holes around the king" is checked as "weakness around the king" instead
            issues.append(_issue("unsupported_positional", lex.positional_unsupported(label), match.group(0)))
            break
    return issues


def _tone_issues(text: str, factsheet: dict, lex: Any) -> list[dict]:
    judgement = ((factsheet or {}).get("engine") or {}).get("judgement") or {}
    if not judgement:
        return []
    honesty = judgement.get("honesty_text") or ""
    label = judgement.get("label")
    near = bool(judgement.get("near_threshold"))
    issues: list[dict] = []
    # Habit advice with a strong word ("blunder check") is not a judgement; strong words inside it are skipped.
    advice = _Spans(lex.STRONG_ADVICE_RE, text)

    soft = near or label == "ok" or any(marker in honesty for marker in lex.SOFT_HONESTY)
    if soft:
        for word in lex.STRONG_WORDS:
            if _asserted(text, word, lex, skip=advice):
                issues.append(_issue("tone", lex.tone_strong(judgement.get("label_text") or label, word), word))
                break
    if label == "unjudged":
        for word in lex.UNJUDGED_WORDS:
            if _asserted(text, word, lex, meta_ok=True, skip=advice):
                issues.append(_issue("tone", lex.tone_unjudged(word), word))
                break
    if label in ("mistake", "blunder") and not near:
        phrase = _minimized(text, factsheet, lex)
        if phrase:
            issues.append(_issue("tone", lex.tone_minimized(judgement.get("label_text") or label, phrase), phrase))
    return issues


def _negated_before(text: str, start: int, lex: Any) -> bool:
    """Negation right before the word (`NEGATED_BEFORE_RE`, previous 24 characters): English negates first ("not a
    blunder"); the Korean lexicon's pattern matches nothing (`NEGATED_AFTER_RE`)."""
    return bool(lex.NEGATED_BEFORE_RE.search(text[max(0, start - 24):start]))


class _Spans:
    """Spans a regex matched in the answer, computed on first use (most answers have no strong words)."""

    def __init__(self, regex: re.Pattern, text: str) -> None:
        self._regex, self._text = regex, text
        self._spans: list[tuple[int, int]] | None = None

    def covers(self, index: int) -> bool:
        if self._spans is None:
            self._spans = [m.span() for m in self._regex.finditer(self._text)]
        return any(s <= index < e for s, e in self._spans)


def _asserted(text: str, word: str, lex: Any, *, meta_ok: bool = False, skip: _Spans | None = None) -> bool:
    """Is `word` used at least once without negation ("It is not a blunder" is not)? Words inside `skip` (habit-advice
    spans) do not count."""
    start = text.find(word)
    while start >= 0:
        rest = text[start + len(word):]
        if skip is not None and skip.covers(start):
            pass
        elif not lex.NEGATED_AFTER_RE.match(rest) and not _negated_before(text, start, lex) \
                and not (meta_ok and lex.UNJUDGED_META_RE.match(rest)):
            return True
        start = text.find(word, start + len(word))
    return False


def _minimized(text: str, factsheet: dict, lex: Any) -> str | None:
    """For a blunder or mistake, did the answer call the played move "a fine move" or "a small difference"? Only phrases
    after a mention of the played move in the same sentence count; another move in between changes the subject."""
    engine = (factsheet or {}).get("engine") or {}
    played = (engine.get("played") or {}).get("san") if isinstance(engine.get("played"), dict) else None
    played = _norm(str(played or (engine.get("judgement") or {}).get("played_san") or ""))
    markers = [m for m in (played, *lex.PLAYED_MARKERS) if m]
    for sentence in re.split(r"[.!?\n]", text):
        for match in lex.MINIMIZING_RE.finditer(sentence):
            before = sentence[:match.start()]
            hits = [(before.rfind(m), m) for m in markers if m in before]
            if not hits:
                continue
            pos, marker = max(hits)
            between = before[pos + len(marker):]
            if any(_norm(tok) != played for tok in extract_san(between)):
                continue
            rest = sentence[match.end():]
            if lex.NEGATED_AFTER_RE.match(rest) or lex.CONTRAST_AFTER_RE.match(rest):
                continue
            return match.group(0)
    return None


TOLERANCE = 0.2
"""Pawns tolerance for decimal values; lets rounding (1.53 → "1.5") and noise (σ=0.1) pass."""

TOLERANCE_INT = 0.5
"""Tolerance for values rounded to an integer ("about 2 points")."""


def _score_values(factsheet: dict) -> tuple[list[float], list[float], list[float]]:
    """(changes, eval values, material values), all in pawns. Changes: drop, threat gain, counterfactual differences,
    the 0.5 threshold. Eval values: scores before/after, MultiPV, played, counterfactual, the decided cutoff, both points
    of view. Material values only for changes stated with a unit. No MultiPV differences (the model must not subtract)."""
    sheet = factsheet or {}
    engine = sheet.get("engine") or {}
    judgement = engine.get("judgement") or {}
    delta: list[float] = [THRESHOLDS[-1][0]]
    level: list[float] = [DECIDED_PAWNS]
    material_values: list[float] = [float(v) for v in PIECE_VALUE.values() if v]

    if _num(judgement.get("drop")):
        delta.append(abs(float(judgement["drop"])))
    for threat in (sheet.get("threats") or {}).values():
        if isinstance(threat, dict) and _num(threat.get("gain")):
            delta.append(abs(float(threat["gain"])))
    counterfactual = sheet.get("counterfactual") or {}
    if isinstance(counterfactual, dict):
        for key in ("vs_best", "vs_played"):
            if _num(counterfactual.get(key)):
                delta.append(abs(float(counterfactual[key])))
        if _num(counterfactual.get("score")):
            level.append(float(counterfactual["score"]))
    material = (((sheet.get("features") or {}).get("now") or {}).get("material") or {})
    if isinstance(material, dict) and _num(material.get("diff")):
        material_values.append(abs(float(material["diff"])))

    for key in ("score_before", "score_after"):
        if _num(judgement.get(key)):
            level.append(float(judgement[key]))
    lines = [line for line in engine.get("multipv") or [] if isinstance(line, dict)]
    played = engine.get("played")
    for line in [*lines, played if isinstance(played, dict) else {}]:
        if _num(line.get("score")):
            level.append(float(line["score"]))
    level += [-value for value in level]                     # opponent's point of view
    return delta, level, material_values


def _legality(base: chess.Board | None, token: str) -> bool | None:
    """Whether `token` is a legal SAN on `base`; None without a board."""
    if base is None:
        return None
    try:
        base.parse_san(token)
    except ValueError:
        return False
    return True


def _close(said: float, token: str, allowed: list[float]) -> bool:
    tol = TOLERANCE if "." in token else TOLERANCE_INT
    return any(abs(said - ok) <= tol + 1e-9 for ok in allowed)


def _number_issues(text: str, factsheet: dict, lex: Any = None) -> list[dict]:
    """Checks eval numbers against the sheet's pawn values (a raw win-chance drop of 0.6118 can be misread as "drops 61
    percentage points"). Percentages are `number_mismatch`; change claims ("drops 1.5") match only changes, signed values
    (`+1.5`) match evals (both points of view). Tolerance 0.2 for decimals, 0.5 for integers."""
    lex = lex or lexicon()
    issues: list[dict] = []
    flagged: set[int] = set()
    for regex in lex.PERCENT_RES:
        for match in regex.finditer(text):
            if match.start(1) in flagged:
                continue
            flagged.add(match.start(1))
            issues.append(_issue("number_mismatch", lex.percent(match.group(0).strip()), match.group(0).strip()))
    delta, level, material_values = _score_values(factsheet)
    has_engine = bool(((factsheet or {}).get("engine") or {}).get("judgement")
                      or ((factsheet or {}).get("engine") or {}).get("multipv"))
    if not has_engine:
        return issues
    seen: set[int] = set()
    for regex in (lex.PAWN_LOSS_RE, lex.LOSS_PAWN_RE):
        for match in regex.finditer(text):
            if match.start(1) in seen:
                continue
            seen.add(match.start(1))
            token = match.group(1)
            said = float(token)
            allowed = delta + (material_values if match.groupdict().get("unit") else [])
            if _close(said, token, allowed):
                continue
            near = min(allowed, key=lambda ok: abs(said - ok))
            issues.append(_issue("number_mismatch", lex.drop_unknown(said, near), match.group(0)))
    for match in lex.SIGNED_SCORE_RE.finditer(text):
        sign = -1.0 if match.group(1) in "-\u2212" else 1.0
        token = match.group(2)
        said = sign * float(token)
        if _close(said, token, level):
            continue
        near = min(level, key=lambda ok: abs(said - ok))
        issues.append(_issue("number_mismatch", lex.score_unknown(match.group(0), near), match.group(0)))
    return issues


def verify(text: str, factsheet: dict, *, board: chess.Board | None = None, locale: str | None = None) -> dict:
    """Verifies one answer; the result has the shape of `event: verification` in the contract. Without `board` the
    sheet's `context.fen` is used; with neither, legality is skipped. `locale` picks the lexicon; a pack without one
    runs only the move checks and adds `partial`."""
    if not has_lexicon(locale):
        return _verify_moves_only(text, factsheet, board=board, locale=locale)
    lex = lexicon(locale)
    answer = (text or "").translate(FIGURINES)
    issues: list[dict] = []
    base = board or board_of(factsheet)
    known = factsheet_moves(factsheet)
    previous = _Previous(board)
    locations = square_refs(answer, lex)
    boards = _reference_boards(factsheet, base)
    spans = _san_spans(answer)
    named: set[tuple[str, int]] = set()     # (square, piece) checked as a name, so "Rd1 rook" is not checked twice
    explicit: dict = {}                     # `_explicit_capture` results for this answer

    for token in spans:
        normalized = _norm(token)
        if normalized in locations:
            continue            # "the d4 knight", "the e4 square": a square name, not a move

        # A move the fact sheet holds passes, and this must come first: from the second move of a line (pv_san) on, moves
        # are illegal here, so checking legality first would flag an answer quoting the best line. The previous move
        # ("the opponent just played Bxc6") is supported too.
        if normalized in known or previous.equals(normalized):
            continue

        legal = _legality(base, token)

        if BARE_SQUARE_RE.match(normalized) and legal is not True:
            continue
        if legal is False:
            # "take the d5 knight with Rd1": a capture said through a piece name is checked as that legal move.
            capture = _named_capture(answer, token, spans[token], base, lex, explicit)
            if capture is not None:
                moves, phrase = capture
                sans = [base.san(move) for move in moves]
                if not any(_norm(san) in known for san in sans):
                    issues.append(_issue("unsupported_move", lex.named_capture(phrase, sans),
                                         sans[0] if len(sans) == 1 else token))
                continue
            # "the most passive piece is Rd1": an unplayable piece letter + square is first checked as a piece name.
            name_issue = _piece_name_issue(answer, token, spans[token], factsheet, boards, lex)
            if name_issue is None or name_issue:
                letter, square_name = PIECE_NAME_RE.match(token).groups()
                named.add((square_name, chess.Piece.from_symbol(letter).piece_type))
                if name_issue:
                    issues.append(name_issue)
                continue
            issues.append(_issue("illegal_move", lex.illegal_move(token), token))
            continue
        issues.append(_issue("unsupported_move", lex.unsupported_move(token), token))

    issues.extend(_capture_issues(answer, spans, base, lex, explicit))
    reported = {_norm(issue["token"]) for issue in issues if issue.get("token")}
    issues.extend(_spoken_move_issues(answer, factsheet, base, known, reported, lex))
    opponent: set[str] = set()
    issues.extend(_role_issues(answer, factsheet, reported, lex, opponent, previous))

    if boards:
        for square_name, piece_type in _piece_mentions(answer, lex):
            if (square_name, piece_type) in named:
                continue        # "the Rd1 rook": already checked as the name `Rd1` (including boards on the lines)
            square = chess.parse_square(square_name)
            pieces = [b.piece_at(square) for b in boards]
            if any(p is not None and p.piece_type == piece_type for p in pieces):
                continue
            issues.append(_issue("piece_mismatch", lex.piece_missing(square_name, piece_type), square_name))
        issues.extend(_owner_issues(answer, factsheet, boards, lex))
        issues.extend(_material_issues(answer, factsheet, boards, lex, previous))

    issues.extend(_tone_issues(answer, factsheet, lex))
    issues.extend(_number_issues(answer, factsheet, lex))
    issues.extend(_tactic_issues(answer, factsheet, lex))
    issues.extend(_positional_issues(answer, factsheet, lex))
    result: dict = {"ok": not issues, "issues": issues}
    playable = _playable_opponent_moves(opponent, base)
    if playable:
        result["opponent_moves"] = playable
    return result


def _playable_opponent_moves(tokens: set[str], board: chess.Board | None) -> list[str]:
    """Of the tokens the answer calls moves of the side not to move, those the side to move can play here (normalised
    SAN, sorted): the screen makes no SAN chips of them, since a click would play the opponent's move as the user's."""
    if board is None or not tokens:
        return []
    out = []
    for token in tokens:
        try:
            board.parse_san(token)
        except ValueError:
            continue
        out.append(token)
    return sorted(out)


def _verify_moves_only(text: str, factsheet: dict, *, board: chess.Board | None, locale: str | None) -> dict:
    """Verification for a locale without a lexicon (`partial`): moves in the sheet pass first, bare squares and unplayable
    piece letter + square tokens are skipped (telling them apart needs reading), the rest is `illegal_move` or
    `unsupported_move`."""
    answer = (text or "").translate(FIGURINES)
    base = board or board_of(factsheet)
    known = factsheet_moves(factsheet)
    previous = _Previous(board)
    issues: list[dict] = []
    for token in _san_spans(answer):
        normalized = _norm(token)
        if normalized in known or BARE_SQUARE_RE.match(normalized) or previous.equals(normalized):
            continue
        legal = _legality(base, token)
        if legal is False:
            if PIECE_NAME_RE.match(normalized):
                continue
            issues.append(_issue("illegal_move", message("chat.verify.illegal_move", locale, token=token), token))
        else:
            issues.append(_issue("unsupported_move", message("chat.verify.unsupported_move", locale, token=token),
                                 token))
    return {"ok": not issues, "issues": issues, "partial": True}


__all__ = ["verify", "extract_san", "factsheet_moves", "board_of", "square_refs", "SAN_RE"]

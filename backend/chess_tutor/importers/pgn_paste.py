"""Import one pasted PGN game (no network). Finished games only (`Result "*"` is refused); only the first game is
stored, re-exported by python-chess; a main line with an illegal move is refused, naming the blocking move. Text before
the score is skipped by the same rule as the frontend's `lib/pgnPaste.ts` (`tests/test_pgn_paste_parity.py`). Plain-FEN
variants are accepted with `analyzable=0`; an unexpected `ValueError` is `empty`, never English text."""
from __future__ import annotations

import calendar
import hashlib
import io
import logging
import re
from typing import Any, Mapping

import chess
import chess.pgn

from ..db import init_db, write
from ..locales import message
from .model import (
    INSERT_GAME_SQL,
    Game,
    detect_my_color,
    guess_time_class,
    opening_family,
    opening_name,
    result_from_tag,
    termination_from_text,
)
from .openings import node_family
from .pgnio import plies_from_node

log = logging.getLogger(__name__)

SOURCE = "pgn"


class PgnError(ValueError):
    """Why a pasted PGN cannot be accepted: the screen message's key and parameters (`error.pgn_invalid.*`); `str()`
    is the sentence from the active locale pack."""

    def __init__(self, key: str, **params: Any) -> None:
        super().__init__(key)
        self.key = key
        self.params = params

    def __str__(self) -> str:
        return message(self.key, **self.params)


# Variant tag values treated as standard chess. Everything else gets analyzable=0.
_STANDARD_VARIANTS = {"", "standard", "chess", "normal", "from position"}

# Text before the moves: same rule as `pgnLineKind` in the frontend's `lib/pgnPaste.ts`.
_SAN_TOKEN = re.compile(r"(?:[NBRQK]?[a-h]?[1-8]?[-x]?[a-h][1-8](?:=?[NBRQ])?|[PNBRQK]?@[a-h][1-8]|[O0]-[O0](?:-[O0])?)")
"""One move (SAN), after the move number and trailing `+#!?` and punctuation are stripped; the whole word must match."""
_MOVE_NUMBER = re.compile(r"^\d+\.+")
_MOVE_NUMBER_ONLY = re.compile(r"\(*\d+\.+")
_RESULT_TOKENS = frozenset({"1-0", "0-1", "1/2-1/2"})
_BOM = chr(0xFEFF)
_VARIANT_NAME_MAX = 30


def pgn_line_kind(line: str) -> str:
    """Kind of one line when separating text before the moves: `"blank"`, `"prose"` (no PGN word), `"pgn"` (starts with
    PGN) or `"mixed"`. A PGN word is a whole move or result mark after stripping `(`, the move number and trailing
    punctuation ("1.e4" and "Nf3," match, "a1200" does not); `*` is not a result; lines starting `[` or `{` are PGN."""
    text = line.strip().lstrip("\ufeff").strip()
    if not text:
        return "blank"
    if text[0] in "[{":
        return "pgn"
    words = text.split()
    hits = [_is_pgn_word(word) for word in words]
    if not any(hits) and "{" not in text:
        return "prose"
    first = next((hit for word, hit in zip(words, hits) if not _MOVE_NUMBER_ONLY.fullmatch(word)), False)
    return "pgn" if first else "mixed"


def _is_pgn_word(word: str) -> bool:
    token = _MOVE_NUMBER.sub("", word.lstrip("(")).rstrip("+#!?.,;:)")
    return token in _RESULT_TOKENS or _SAN_TOKEN.fullmatch(token) is not None


def _skip_leading_prose(body: str) -> str:
    """Drops text pasted before the moves (the same string if nothing is dropped, so stored `source_id`s still match).
    1. No result mark before the first tag line: cut at that tag line whatever the line kinds; otherwise python-chess
       would swallow the tags into the text and import a one-move game nobody pasted.
    2. A result mark first (a tagged second game after `1 e4 ... 1-0`): skip only blank and `prose` lines and cut at
       the first `pgn` line; a `mixed` line first leaves the text alone, since dropping real moves would import a
       different game."""
    lines = body.split("\n")
    cut = _tag_cut(lines)
    if cut is not None:
        return body if cut == 0 else "\n".join(lines[cut:]).strip()
    for index, line in enumerate(lines):
        kind = pgn_line_kind(line)
        if kind == "pgn":
            return body if index == 0 else "\n".join(lines[index:]).strip()
        if kind == "mixed":
            return body
    return body


def _tag_cut(lines: list[str]) -> int | None:
    """Index of the first tag line outside comments; None if a result mark comes before it or there is no tag line. A
    `*` starting a line with more text is a bullet, not a result."""
    in_comment = False
    for index, line in enumerate(lines):
        if not in_comment and line.strip().lstrip(_BOM).strip().startswith("["):
            return index
        outside, in_comment = _outside_comments(line, in_comment)
        words = outside.split()
        for position, word in enumerate(words):
            if word.rstrip(".,;:!?)") in _RESULT_TOKENS:
                return None
            if word == "*" and not (position == 0 and len(words) > 1):
                return None
    return None


def _outside_comments(line: str, in_comment: bool) -> tuple[str, bool]:
    """The line's text outside comments (`{…}`, and `;` to the end of the line), and whether a `{` comment is still
    open at the end of the line."""
    out: list[str] = []
    for ch in line:
        if in_comment:
            if ch == "}":
                in_comment = False
                out.append(" ")
        elif ch == "{":
            in_comment = True
            out.append(" ")
        elif ch == ";":
            break
        else:
            out.append(ch)
    return "".join(out), in_comment


def paste_body(text: str) -> str:
    """The body handed to python-chess: stripped, line breaks unified to `\\n` first (python-chess splits only at
    `\\n`, so a bare-CR paste would be one line to it but several to the leading-text cut), leading text dropped.
    `_dedup_text` normalises the same way, so `source_id` is unchanged."""
    return _skip_leading_prose(text.strip().replace("\r\n", "\n").replace("\r", "\n"))


def _variant_label(name: str) -> str:
    """The tag's variant name as put into a message; tag values can be any text, so long ones are cut."""
    return name if len(name) <= _VARIANT_NAME_MAX else name[:_VARIANT_NAME_MAX] + "…"


def _unsupported_variant(headers: chess.pgn.Headers) -> str | None:
    """The name to show if the variant cannot be imported, else None: the tag value for a name python-chess does not
    know, its main alias for a variant that does not fit a plain FEN (crazyhouse, three-check)."""
    name = (headers.get("Variant") or "").strip()
    if name.lower() in _STANDARD_VARIANTS:
        return None
    try:
        board_cls = headers.variant()
    except ValueError:
        return _variant_label(name)
    try:
        chess.Board(board_cls.starting_fen)
    except ValueError:
        return board_cls.aliases[0]
    return None


def _int_or_none(value: str | None) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _epoch(headers: Mapping[str, str]) -> int | None:
    """UTC date and time tags to epoch seconds; None if unreadable."""
    for date_key, time_key in (("UTCDate", "UTCTime"), ("EndDate", "EndTime"), ("Date", "StartTime")):
        date = (headers.get(date_key) or "").strip()
        if not date or "?" in date:
            continue
        clock = (headers.get(time_key) or "00:00:00").strip()
        if "?" in clock:
            clock = "00:00:00"
        try:
            y, m, d = (int(part) for part in date.replace("-", ".").split("."))
            parts = [int(part) for part in clock.split(":")]
            while len(parts) < 3:
                parts.append(0)
            return calendar.timegm((y, m, d, parts[0], parts[1], parts[2], 0, 0, 0))
        except (ValueError, TypeError):
            continue
    return None


class _MainlineErrorBuilder(chess.pgn.GameBuilder):
    """Records whether the main line broke (`mainline_broken`) and the first blocked move (`first_bad`: position
    before it, SAN); errors in side lines alone are not rejected, but they leave the board wrong at `)`, so the first
    blocked move is the real cause. `saw_pgn` is whether any trace of PGN was read (tag, move-like token, result mark),
    so "hello world" is `not_pgn`, not an unfinished game; NAGs and comments do not count."""

    def begin_game(self) -> None:
        super().begin_game()
        self.first_bad: tuple[chess.Board, str] | None = None
        self.mainline_broken = False
        self.saw_pgn = False
        self.result_tag = False

    def visit_header(self, tagname: str, tagvalue: str) -> None:
        self.saw_pgn = True
        if tagname == "Result":
            self.result_tag = True
        super().visit_header(tagname, tagvalue)

    def visit_result(self, result: str) -> None:
        self.saw_pgn = True
        super().visit_result(result)

    def parse_san(self, board: chess.Board, san: str) -> chess.Move:
        self.saw_pgn = True
        try:
            return super().parse_san(board, san)
        except ValueError:
            if self.first_bad is None:
                self.first_bad = (board.copy(stack=False), san)
            # Inside a side line `variation_stack` has two or more entries.
            if len(self.variation_stack) == 1:
                self.mainline_broken = True
            raise


_IMPOSSIBLE_START = (chess.STATUS_EMPTY | chess.STATUS_NO_WHITE_KING | chess.STATUS_NO_BLACK_KING
                     | chess.STATUS_TOO_MANY_KINGS | chess.STATUS_PAWNS_ON_BACKRANK | chess.STATUS_OPPOSITE_CHECK)
"""States not accepted as a standard start position (no king or several, pawns on the back rank, the side not to move
in check). Other `is_valid()` failures are accepted: they are common slips in hand-written FENs."""


def _bad_start(headers: chess.pgn.Headers) -> bool:
    """True if there is a `[FEN]` tag that cannot be a start position. python-chess skips the whole body on an
    unreadable FEN, which would be misreported as "no moves"; the status check applies to standard chess only (horde
    has no king)."""
    fen = headers.get("FEN")
    if fen is None:
        return False
    try:
        board_cls = headers.variant()
    except ValueError:   # unknown variant: read with the standard board, like python-chess
        board_cls = chess.Board
    try:
        board = board_cls(fen, chess960=headers.is_chess960())
    except ValueError:
        return True
    variant = (headers.get("Variant") or "").strip().lower()
    return variant in _STANDARD_VARIANTS and bool(board.status() & _IMPOSSIBLE_START)


def _bad_move_error(board: chess.Board, san: str) -> PgnError:
    """An error saying where it got stuck (`12... Qh6`); only number, side and SAN are passed, the pack formats."""
    return PgnError("error.pgn_invalid.bad_move", move_number=board.fullmove_number,
                    color="white" if board.turn == chess.WHITE else "black", san=san)


def _dedup_text(body: str) -> str:
    """Normalisation for duplicate detection (`source_id`): removes only the BOM, CRLF/CR line breaks and trailing
    spaces, so a body in the usual LF shape keeps its stored id."""
    text = body.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()


def board_draw_reason(board: chess.Board) -> str | None:
    """The draw reason the final board shows by itself: insufficient material, then fifty moves, then threefold
    repetition (needs the board's move stack). None otherwise (it may have been an agreement)."""
    if board.is_insufficient_material():
        return "draw_insufficient"
    if board.can_claim_fifty_moves():
        return "draw_50move"
    if board.is_repetition(3):
        return "draw_repetition"
    return None


def _termination_from_board(board: chess.Board, result: str) -> str | None:
    """The reason when the final position tells it, else None."""
    if board.is_checkmate():
        return "checkmate"
    if result == "1/2-1/2":
        if board.is_stalemate():
            return "draw_stalemate"
        return board_draw_reason(board)
    return None


def parse_pgn(text: str) -> Game:
    """PGN text to `Game`, without writing to the DB (for validation and preview)."""
    if not text or not text.strip():
        raise PgnError("error.pgn_invalid.empty")

    body = paste_body(text)
    builder = _MainlineErrorBuilder()
    try:
        node_game = chess.pgn.read_game(io.StringIO(body), Visitor=lambda: builder)
    except Exception as exc:  # noqa: BLE001
        log.warning("Unexpected error while reading a pasted PGN.", exc_info=True)
        raise PgnError("error.pgn_invalid.empty") from exc
    if node_game is None:
        raise PgnError("error.pgn_invalid.empty")
    if not builder.saw_pgn:
        raise PgnError("error.pgn_invalid.not_pgn")

    headers = node_game.headers
    variant_name = _unsupported_variant(headers)
    if variant_name is not None:
        raise PgnError("error.pgn_invalid.variant", variant=variant_name)
    # With an unreadable FEN python-chess skips the body (result mark included), so this check comes first.
    if _bad_start(headers):
        raise PgnError("error.pgn_invalid.bad_fen")
    broken = builder.mainline_broken and builder.first_bad is not None
    # Without a result tag, a blocked main line also hides the final result mark, so report the blocked move rather
    # than "in progress".
    if broken and not builder.result_tag:
        raise _bad_move_error(*builder.first_bad)
    result_tag = (headers.get("Result") or "*").strip()
    if result_tag == "*":
        raise PgnError("error.pgn_invalid.unfinished")
    if broken:
        raise _bad_move_error(*builder.first_bad)

    try:
        return _game_from(node_game, body)
    except PgnError:
        raise
    except ValueError as exc:
        # No raw English exception text on screen; unsupported variants were filtered above, so report "could not read".
        log.warning("Unexpected error while reading a pasted PGN.", exc_info=True)
        raise PgnError("error.pgn_invalid.empty") from exc


def _game_from(node_game: chess.pgn.Game, body: str) -> Game:
    """The first game read, as `Game`. Blocked-move and result checks are already done."""
    headers = node_game.headers
    result_tag = (headers.get("Result") or "*").strip()
    plies = plies_from_node(node_game)
    if not plies:
        raise PgnError("error.pgn_invalid.no_moves")
    if node_game.errors:
        log.warning("The PGN had %d errors (side lines, headers). The main line was read to the end.",
                    len(node_game.errors))

    white_name = (headers.get("White") or "").strip() or None
    black_name = (headers.get("Black") or "").strip() or None
    my_color = detect_my_color(white_name, black_name)

    # From my view; White's view if the game is not mine.
    result = result_from_tag(result_tag, my_color or "white")

    final_board = chess.Board(plies[-1].fen_after)
    termination = termination_from_text(headers.get("Termination"))
    if termination is None:
        termination = _termination_from_board(final_board, result_tag)

    variant = (headers.get("Variant") or "").strip().lower()
    analyzable = 1 if variant in _STANDARD_VARIANTS else 0

    event = (headers.get("Event") or "").lower()
    rated = 1 if ("rated" in event and "unrated" not in event) else 0

    time_control = (headers.get("TimeControl") or "").strip() or None
    eco_url = headers.get("ECOUrl")
    source_id = hashlib.sha256(_dedup_text(body).encode("utf-8")).hexdigest()[:16]

    return Game(
        id=f"{SOURCE}:{source_id}",
        source=SOURCE,
        source_id=source_id,
        url=(headers.get("Link") or headers.get("Site") or "").strip() or None,
        end_time=_epoch(headers),
        time_class=guess_time_class(time_control),
        time_control=time_control,
        rated=rated,
        white_name=white_name,
        white_rating=_int_or_none(headers.get("WhiteElo")),
        black_name=black_name,
        black_rating=_int_or_none(headers.get("BlackElo")),
        my_color=my_color,
        result=result,
        termination=termination,
        eco=(headers.get("ECO") or "").strip() or None,
        opening_family=opening_family(eco_url) or node_family(node_game),
        opening_name=opening_name(eco_url) or (headers.get("Opening") or "").strip(),
        plies=len(plies),
        pgn=str(node_game),
        analyzable=analyzable,
        moves=plies,
    )


def import_pgn(text: str) -> Game:
    """Imports a PGN into `games` and returns the `Game`. Pasting the same body twice keeps one row (same
    `(source, source_id)`)."""
    game = parse_pgn(text)
    init_db()
    with write() as conn:
        conn.execute(INSERT_GAME_SQL, game.to_row())
    return game


def import_pgn_response(text: str) -> dict[str, Any]:
    """The body `POST /api/games/import/pgn` returns."""
    game = import_pgn(text)
    return {"game_id": game.id, "plies": game.plies}

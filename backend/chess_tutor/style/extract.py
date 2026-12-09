"""One game → playstyle features (`extract_game(row)`). **No engine, network or DB writes; deterministic.**

My side (`me`) and the opponent in the same game are measured the same way (the opponent is a rating-matched
baseline). Definitions and thresholds: `docs/PLAYSTYLE.md`, `rules.py`.
"""
from __future__ import annotations

from typing import Any, Mapping

import chess

from ..analysis import book as bookmod
from ..analysis.chessutil import captured_square, color_name
from ..analysis.see import SWAP_VALUE as _SWAP_VALUE
from ..analysis.see import VALUE as _VALUE
from ..analysis.see import best_see_capture, capture_net, immediate_gain, mate_in_one, material, swap
from ..importers.pgnio import plies_of, start_board_of
from ..importers.model import parse_time_control
from . import rules

STYLE_FEATURES_VERSION = 4
"""Bump when a definition changes; the indexer recomputes older rows."""

EVENT_KINDS = ("hang", "material_loss", "missed_capture", "missed_mate1", "allowed_mate1",
               "kingside_pawn_push", "uncastled_open_center")

SUBTYPES = ("moved_into_attack", "ignored_threat", "other")

SUBTYPE_KINDS = SUBTYPES[:2]

EXAMPLE_KINDS = EVENT_KINDS + SUBTYPE_KINDS
"""Values accepted by `GET /api/style/examples?kind=`."""

PHASES = ("opening", "middlegame", "endgame")

_MATED = 99
"""Net gain of a capture that mates at once."""


def piece_count(board: chess.Board) -> int:
    return chess.popcount(board.knights | board.bishops | board.rooks | board.queens)


def phase_index(board: chess.Board) -> int:
    """0 opening, 1 middlegame, 2 endgame."""
    if piece_count(board) <= rules.ENDGAME_PIECES:
        return 2
    return 0 if board.ply() < rules.OPENING_PLIES else 1


def best_capture_net(board: chess.Board, *, mate_guard: bool = False) -> tuple[int | None, chess.Move | None]:
    """Largest (won − the opponent's best SEE capture afterwards) over legal captures, and its move; (None, None)
    without captures. A mating capture returns `_MATED` at once; ties go to the first generated.

    `mate_guard` scores a capture allowing mate in one as −99. It is costly, so only flagged moves use it.
    """
    best: int | None = None
    best_move: chess.Move | None = None
    for move in board.generate_legal_captures():
        gain = immediate_gain(board, move)
        after = board.copy(stack=False)
        after.push(move)
        if after.is_check() and after.is_checkmate():
            return _MATED, move
        if mate_guard and mate_in_one(after) is not None:
            net = -_MATED
        else:
            net = gain - best_see_capture(after)
        if best is None or net > best:
            best, best_move = net, move
    return best, best_move


def move_net(board: chess.Board, move: chess.Move) -> int:
    """Static net gain of one move: won right away − the opponent's SEE threat after it (99 for mate)."""
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return _MATED
    gain = immediate_gain(board, move)
    if after.is_stalemate():
        return gain
    return gain - best_see_capture(after)


def loss_avoidable(board: chess.Board, played: chess.Move) -> bool:
    """Whether a legal move other than the played one has a net gain above `HANG_NET`."""
    return any(move != played and move_net(board, move) > rules.HANG_NET for move in board.legal_moves)


def mate_avoidable(board: chess.Board, played: chess.Move) -> bool:
    """Whether a legal move other than the played one does not allow mate in one (or mates itself)."""
    for move in board.legal_moves:
        if move == played:
            continue
        after = board.copy(stack=False)
        after.push(move)
        if after.is_checkmate() or mate_in_one(after) is None:
            return True
    return False


def forces_mate_in_two(board: chess.Board, played: chess.Move) -> bool:
    """Whether `played` forces mate in two (mate in one follows every reply); true too if `played` mates."""
    after = board.copy(stack=False)
    after.push(played)
    if after.is_checkmate():
        return True
    replies = list(after.legal_moves)
    if not replies:
        return False
    for reply in replies:
        after.push(reply)
        mated = mate_in_one(after) is not None
        after.pop()
        if not mated:
            return False
    return True


def _sustained(mats: list[int], predicate) -> int | None:
    """Index of the first position where `predicate` holds for `SUSTAINED_PLIES` consecutive positions, else None."""
    run = rules.SUSTAINED_PLIES
    for i in range(len(mats) - run + 1):
        if all(predicate(m) for m in mats[i:i + run]):
            return i
    return None


def _new_side() -> dict[str, Any]:
    return {
        "moves": 0, "clock_moves": 0,
        "hang": 0, "material_loss": 0, "missed_capture": 0,
        "mate1_chances": 0, "missed_mate1": 0, "allowed_mate1": 0,
        # Unavoidable cases (every legal move gives the same result): counted apart, not in metrics.
        "hang_unavoidable": 0, "material_loss_unavoidable": 0, "allowed_mate1_forced": 0,
        # Subtypes, decided-game missed captures (outside metrics), the two habits (None when not measurable).
        "hang_subtypes": dict.fromkeys(SUBTYPES, 0), "material_loss_subtypes": dict.fromkeys(SUBTYPES, 0),
        "missed_capture_decided": 0, "kingside_push": None, "open_center": None,
        "tt": None, "castle": None, "opening_clock_share": None,
        "seconds": {phase: [] for phase in PHASES},
        "events": {kind: [] for kind in EVENT_KINDS},
    }


def _event(ply: int, fen_before: str, played: chess.Move, better: chess.Move | None) -> dict:
    return {"ply": ply, "fen_before": fen_before, "played_uci": played.uci(),
            "better_uci": better.uci() if better is not None else None}


def _moved_squares(board: chess.Board, move: chess.Move) -> set[chess.Square]:
    """Squares the move puts pieces on (board before the move); king and rook targets for castling."""
    if board.is_castling(move):
        rank = chess.square_rank(move.from_square)
        kingside = board.is_kingside_castling(move)
        return {chess.square(6 if kingside else 2, rank), chess.square(5 if kingside else 3, rank)}
    return {move.to_square}


def threat_capture(after: chess.Board, moved: set[chess.Square]) -> chess.Move | None:
    """The side to move's best SEE capture after the move, or None. Ties: a `moved` square, the more valuable piece,
    the lower square, the cheaper attacker."""
    best_key: tuple | None = None
    best: chess.Move | None = None
    for move in after.generate_legal_captures():
        square = captured_square(after, move)
        value = _VALUE[after.piece_type_at(square)]
        key = (capture_net(after, move), square in moved, value, -square,
               -_SWAP_VALUE[after.piece_type_at(move.from_square)])
        if best_key is None or key > best_key:
            best_key, best = key, move
    return best


def _lost_fields(lost: chess.Square | None, attacker: chess.Square | None) -> dict:
    """Event squares: the lost (or about to be lost) piece and the opponent piece capturing or targeting it."""
    return {"lost_square": chess.square_name(lost) if lost is not None else None,
            "attacker_square": chess.square_name(attacker) if attacker is not None else None}


def subtype_of(before: chess.Board, played: chess.Move, lost: chess.Square | None) -> str:
    """Square `lost` of the lost piece → subtype (`docs/PLAYSTYLE.md`). `before` is the board before the move, without
    a move stack."""
    if lost is None:
        return "other"
    if lost in _moved_squares(before, played):
        return "moved_into_attack"
    mover = before.turn
    if before.color_at(lost) == mover:
        board = before.copy(stack=False)                # swap mutates the board briefly; keep ours intact
        if swap(board, lost, not mover) >= rules.EN_PRISE_NET:
            return "ignored_threat"
    return "other"


def extract_game(row: Mapping[str, Any]) -> dict:
    """One `games` row → `features_json` dict. Accepts only my games (with `my_color`)."""
    my_color = row.get("my_color")
    if my_color not in ("white", "black"):
        raise ValueError("No features for games where my colour is unknown")
    me = chess.WHITE if my_color == "white" else chess.BLACK
    plies = plies_of(row)
    start = start_board_of(row)
    base, inc = parse_time_control(row.get("time_control"))
    standard = bookmod.is_standard_board(start)

    sides = {me: _new_side(), not me: _new_side()}
    board = start.copy(stack=False)
    mats = [material(board, me)]
    # A run of consecutive hanging moves counts once: at its first avoidable move, else as `hang_unavoidable`.
    in_run = {chess.WHITE: False, chess.BLACK: False}
    run_counted = {chess.WHITE: False, chess.BLACK: False}
    pending_loss: list[tuple[int, chess.Color, str, chess.Move, chess.Board]] = []   # judged two plies later
    # Habit state: index after short castling, the first f/g pawn push, the measurement after my 12th move.
    castle_index: dict[chess.Color, int] = {}
    push_event: dict[chess.Color, dict] = {}
    center_at: dict[chess.Color, tuple[int, bool, dict]] = {}

    in_book = True
    book_plies = 0
    book_left_by: str | None = None
    book_named: dict | None = None

    mate_here = mate_in_one(board)
    for item in plies:
        try:
            move = chess.Move.from_uci(item.uci)
        except ValueError:
            break
        if move not in board.legal_moves:
            break                                    # stored moves are broken
        side = board.turn
        stats = sides[side]
        ply = item.ply
        fen_before = board.fen()
        phase = phase_index(board)
        gain = immediate_gain(board, move)
        best_net, best_move = best_capture_net(board)
        mate_available = mate_here
        castle_side = None
        if board.is_castling(move):
            castle_side = "K" if board.is_kingside_castling(move) else "Q"
        balance_before = (1 if side == me else -1) * mats[-1]

        before = board.copy(stack=False)
        board.push(move)
        mate_played = board.is_checkmate()
        if mate_played or board.is_stalemate():
            threat = 0
            mate_here = None
        else:
            threat = best_see_capture(board)
            mate_here = mate_in_one(board)
        mats.append(material(board, me))

        if in_book:
            hit = bookmod.book_move(before, board, standard_start=standard)
            if hit is not None:
                book_plies = ply
                if hit.get("name"):
                    book_named = hit
            else:
                in_book = False
                book_left_by = "me" if side == me else "opp"

        stats["moves"] += 1
        net = gain - threat
        hang = net <= rules.HANG_NET and not mate_played and not forces_mate_in_two(before, move)
        if hang:
            if not in_run[side]:
                in_run[side], run_counted[side] = True, False
            if not run_counted[side] and loss_avoidable(before, move):
                run_counted[side] = True
                stats["hang"] += 1
                threat = threat_capture(board, _moved_squares(before, move))
                lost = None if threat is None else captured_square(board, threat)
                sub = subtype_of(before, move, lost)
                stats["hang_subtypes"][sub] += 1
                stats["events"]["hang"].append({**_event(ply, fen_before, move, None), "subtype": sub,
                                                **_lost_fields(lost, threat.from_square if threat else None)})
        elif in_run[side]:
            if not run_counted[side]:
                stats["hang_unavoidable"] += 1
            in_run[side] = False
        if (best_net is not None and best_net >= rules.CAPTURE_NET
                and best_net - net >= rules.CAPTURE_MARGIN and not mate_played):
            # Re-measure with the mate guard on flagged moves only (costly).
            best_net, best_move = best_capture_net(before, mate_guard=True)
            if (best_net is not None and best_net >= rules.CAPTURE_NET
                    and best_net - net >= rules.CAPTURE_MARGIN and not forces_mate_in_two(before, move)):
                if balance_before >= rules.CAPTURE_DECIDED:
                    stats["missed_capture_decided"] += 1
                else:
                    stats["missed_capture"] += 1
                    stats["events"]["missed_capture"].append(_event(ply, fen_before, move, best_move))
        if mate_available is not None:
            stats["mate1_chances"] += 1
            if not mate_played:
                stats["missed_mate1"] += 1
                stats["events"]["missed_mate1"].append(_event(ply, fen_before, move, mate_available))
        if mate_here is not None:
            if mate_avoidable(before, move):
                stats["allowed_mate1"] += 1
                stats["events"]["allowed_mate1"].append(_event(ply, fen_before, move, None))
            else:
                stats["allowed_mate1_forced"] += 1
        pending_loss.append((ply, side, fen_before, move, before))

        if castle_side is not None and stats["castle"] is None:
            stats["castle"] = {"ply": ply, "side": castle_side}
            if castle_side == "K":
                castle_index[side] = len(mats) - 1

        index = len(mats) - 1
        if (side in castle_index and side not in push_event
                and index <= castle_index[side] + 2 * rules.KINGSIDE_PUSH_MOVES
                and before.piece_type_at(move.from_square) == chess.PAWN
                and chess.square_file(move.from_square) in (5, 6)
                and not before.is_capture(move) and before.pieces_mask(chess.QUEEN, not side)):
            push_event[side] = _event(ply, fen_before, move, None)
        if stats["moves"] == rules.OPEN_CENTER_MOVE:
            pawns = board.pieces_mask(chess.PAWN, side)
            king = board.king(side)
            flag = (stats["castle"] is None
                    and king is not None and chess.square_file(king) in rules.OPEN_CENTER_KING_FILES
                    and (not pawns & chess.BB_FILE_D or not pawns & chess.BB_FILE_E)
                    and bool(board.pieces_mask(chess.QUEEN, not side)))
            center_at[side] = (index, flag, _event(ply, fen_before, move, None))

        if item.clock_s is not None:
            stats["clock_moves"] += 1
            if base and stats["tt"] is None and item.clock_s < rules.TIME_TROUBLE_SHARE * base:
                sign = 1 if side == me else -1
                stats["tt"] = {"ply": ply, "balance": sign * mats[-1]}
        if item.spent_s is not None:
            stats["seconds"][PHASES[phase]].append(item.spent_s)

    for color in (chess.WHITE, chess.BLACK):            # runs lasting to the end
        if in_run[color] and not run_counted[color]:
            sides[color]["hang_unavoidable"] += 1

    # Material loss: material after my next move (ply p+2, or the last position) − before this move (p−1).
    last = len(mats) - 1
    for i, (ply, side, fen_before, move, pre) in enumerate(pending_loss):
        sign = 1 if side == me else -1
        swing = sign * mats[min(ply + 2, last)] - sign * mats[ply - 1]
        if swing <= rules.MATERIAL_LOSS and not forces_mate_in_two(pre, move):
            stats = sides[side]
            if not loss_avoidable(pre, move):
                stats["material_loss_unavoidable"] += 1
                continue
            stats["material_loss"] += 1
            # The lost piece is the one the opponent captures on the next ply (`other` if no capture).
            lost = attacker = None
            if i + 1 < len(pending_loss):
                reply, reply_board = pending_loss[i + 1][3], pending_loss[i + 1][4]
                if reply_board.is_capture(reply):
                    lost, attacker = captured_square(reply_board, reply), reply.from_square
            sub = subtype_of(pre, move, lost)
            stats["material_loss_subtypes"][sub] += 1
            stats["events"]["material_loss"].append({**_event(ply, fen_before, move, None), "subtype": sub,
                                                     **_lost_fields(lost, attacker)})

    # Habits get a value only in measurable games.
    for color, stats in sides.items():
        sign = 1 if color == me else -1
        start_index = castle_index.get(color)
        if start_index is not None and last >= start_index + 2 * rules.KINGSIDE_PUSH_MOVES:
            event = push_event.get(color)
            stats["kingside_push"] = {"flag": event is not None, "ply": event["ply"] if event else None}
            if event is not None:
                stats["events"]["kingside_pawn_push"].append(event)
        if color in center_at and last >= center_at[color][0] + 2:
            index, flag, event = center_at[color]
            drop = sign * mats[min(index + 2 * rules.HABIT_LOSS_MOVES, last)] - sign * mats[index]
            stats["open_center"] = {"flag": flag, "loss": drop <= rules.HABIT_LOSS}
            if flag:
                stats["events"]["uncastled_open_center"].append(event)

    for color, stats in sides.items():
        stats["opening_clock_share"] = _opening_clock_share(plies, color, base)

    my_rating = row.get("white_rating") if me == chess.WHITE else row.get("black_rating")
    opp_rating = row.get("black_rating") if me == chess.WHITE else row.get("white_rating")
    family = None
    if book_named is not None and book_named.get("name"):
        family = book_named["name"].split(":", 1)[0].strip()
    return {
        "version": STYLE_FEATURES_VERSION,
        "my_color": my_color,
        "standard": standard,
        "plies": len(mats) - 1,
        "time_control": row.get("time_control"),
        "base": base,
        "inc": inc,
        "result": row.get("result"),
        "termination": row.get("termination"),
        "my_rating": my_rating,
        "opp_rating": opp_rating,
        "end_phase": PHASES[phase_index(board)],
        "final_balance": mats[-1],
        "lead_index": _sustained(mats, lambda m: m >= rules.SUSTAINED_LEAD),
        "deficit_index": _sustained(mats, lambda m: m <= -rules.SUSTAINED_LEAD),
        "book": {
            "plies": book_plies,
            "left_by": book_left_by,
            "eco": book_named.get("eco") if book_named else None,
            "name": book_named.get("name") if book_named else None,
            "family": family,
        },
        "sides": {"me": sides[me], "opp": sides[not me]},
    }


def _opening_clock_share(plies, color: chess.Color, base: int | None) -> float | None:
    """Time spent on the first `OPENING_CLOCK_MOVES` moves ÷ base time; None with too few moves or no clock."""
    if not base:
        return None
    name = color_name(color)
    spent = [item.spent_s for item in plies if item.side == name][:rules.OPENING_CLOCK_MOVES]
    if len(spent) < rules.OPENING_CLOCK_MOVES or any(s is None for s in spent):
        return None
    return round(sum(spent) / base, 4)


__all__ = [
    "STYLE_FEATURES_VERSION", "EVENT_KINDS", "SUBTYPES", "SUBTYPE_KINDS", "EXAMPLE_KINDS", "PHASES", "extract_game",
    "piece_count", "phase_index", "best_capture_net", "threat_capture", "subtype_of",
]

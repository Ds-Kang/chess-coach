"""Tactical motifs: explain an engine line as something that already happened (no engine, deterministic;
`docs/TACTICS.md`). A motif is named only when it wins material or mates within the line (the "explains" rule):
1. Window: first 8 plies; a motif starts on the attacker's ply 0, 2 or 4 (`WINDOW`, `MOTIF_PLIES`).
2. Gain: settled material at the window end (`_window_end`) minus `baseline_material`; needs >= 2 (`MIN_GAIN`), a mate
   within 5 plies, or an engine mate in 3.
3. Realisation: the target must fall to a clean capture (SEE >= 2, no recapture or pay-back) inside the line.
4. Name: mate > one hanging piece explaining G-1 > earliest realised motif (`PRIORITY`) > loose material, promotion,
   distant mate; else abstain (`material_unexplained`, `no_material`).
Precision: en prise uses the first legal capture; a piece that arrived within the line is not "hanging"; trades
(`_traded_back`, `_trade_before`, `_owed_recapture`) and targets hanging from the start are excluded; a pinned defender
needs all defenders pinned; overload needs a forced defender move."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

import chess

from .chessutil import color_name, pass_turn, replay
from .see import SWAP_VALUE, best_see_capture, capture_net, material, mate_in_one, swap

WINDOW = 8

MOTIF_PLIES = 6

MIN_GAIN = 2
"""One pawn is exchange noise and gets no motif name."""

NEAR_MATE_PLIES = 5
"""A mate within this many plies outranks everything; a distant one ranks after e.g. a hanging queen."""

ENGINE_MATE_MOVES = 3
"""A mate the engine sees within this many moves counts even when the PV is cut."""

VAL = SWAP_VALUE
"""King 100, so it is the "more valuable piece" in forks and skewers."""

_SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)

PRIORITY = ("fork", "discovered_check", "discovered_attack", "skewer", "pinned_defender", "pin",
            "removal_of_defender", "overload", "trapped", "hanging",
            "threatens_mate", "loose_material", "promotion", "mate_far")
"""Order among earliest-realised motifs; the last four are "minor" (picked only when nothing else applies)."""

_MINOR = ("threatens_mate", "loose_material", "promotion", "mate_far")

_TARGETED = ("fork", "discovered_check", "discovered_attack", "skewer", "pin", "trapped")
"""Motifs whose realisation follows the target piece, not the square (`_followed_hits`)."""

MOTIFS = ("fork", "discovered_check", "discovered_attack", "pin", "skewer", "pinned_defender",
          "removal_of_defender", "overload", "recapture_allows_mate", "trapped", "hanging",
          "loose_material", "promotion", "threatens_mate", "mate", "back_rank_mate")
"""Motif names in the fact sheet; an abstention is `"none"`."""

ABSTAIN_WHY = ("no_material", "material_unexplained")

@dataclass
class _Found:
    """One candidate motif; `order` orders it, `start` is the attacker ply where it started."""

    kind: str
    order: int
    start: int
    key: int | None                    # ply of the key move (arrow on the board)
    targets: list[int]                 # one of these squares must be captured to realise it
    marks: list[int] = field(default_factory=list)   # squares to display (targets if empty)
    piece: int | None = None
    net: int = 0
    static: bool = False
    reason: str = ""
    extra: dict = field(default_factory=dict)


def _letter(piece_type: int | None) -> str | None:
    return chess.piece_symbol(piece_type).upper() if piece_type else None


def _swap_on(board: chess.Board, square: int, side: bool) -> int:
    """SEE of `side` capturing on `square`, ignoring pins."""
    if board.piece_at(square) is None:
        return 0
    return swap(board.copy(stack=False), square, side)


def en_prise(board: chess.Board, square: int, side: bool) -> int:
    """Best net gain of `side` capturing on `square` with a legal first capture, so a pinned attacker does not make a
    piece hang. If `side` is not to move the turn is passed; `swap` (ignores pins) only when that board is illegal."""
    target = board.piece_at(square)
    if target is None or target.color == side:
        return 0
    probe = board.copy(stack=False)
    if probe.turn != side:
        if probe.is_check():
            return _swap_on(board, square, side)
        probe = pass_turn(probe)
    best = 0
    for move in probe.generate_legal_captures(to_mask=chess.BB_SQUARES[square]):
        after = probe.copy(stack=False)
        after.push(move)
        net = VAL[target.piece_type] - swap(after, square, after.turn)
        if move.promotion:
            net += VAL[move.promotion] - 1
        best = max(best, net)
    return best


def resolved(board: chess.Board, attacker: bool) -> int:
    """Material plus a one-ply SEE stand-pat (what the side to move can win now)."""
    value = material(board, attacker)
    if board.is_checkmate() or board.is_stalemate():
        return value
    best = best_see_capture(board.copy(stack=False))
    return value + best if board.turn == attacker else value - best


def _pinner(board: chess.Board, color: bool, square: int) -> int | None:
    if not board.is_pinned(color, square):
        return None
    ray = board.pin(color, square)
    for s in chess.SquareSet(ray & board.occupied_co[not color]):
        if board.piece_type_at(s) in _SLIDERS:
            return s
    return None


# Static detection for one move (board = just before the move, mover to move)

def fork(board: chess.Board, move: chess.Move) -> _Found | None:
    """The moved piece attacks 2+ of: the king, more valuable pieces, pieces it wins for 2+ by SEE (no pawns).
    `extra["unsafe"]`: the forker can be taken at a profit, so only what the forker itself wins realises the fork."""
    after = board.copy(stack=False)
    after.push(move)
    mover = after.piece_at(move.to_square)
    if mover is None:
        return None
    color = mover.color
    targets = []
    for t in after.attacks(move.to_square):
        p = after.piece_at(t)
        if p is None or p.color == color:
            continue
        if p.piece_type == chess.KING or (p.piece_type != chess.PAWN and (
                VAL[p.piece_type] > VAL[mover.piece_type] or _swap_on(after, t, color) >= MIN_GAIN)):
            targets.append(t)
    if len(targets) < 2:
        return None
    return _Found("fork", 0, 0, None, targets, piece=move.to_square, reason="fork",
                  extra={"unsafe": en_prise(after, move.to_square, not color) >= 1})


def discovered(board: chess.Board, move: chess.Move) -> _Found | None:
    """Vacating a square opens a slider line onto a new valuable target. Onto the king it is a discovered check, also
    realised by a piece the moved piece attacks."""
    color = board.turn
    after = board.copy(stack=False)
    after.push(move)
    best: _Found | None = None
    for s in chess.SquareSet(board.occupied_co[color] & (board.bishops | board.rooks | board.queens)):
        if s == move.from_square:
            continue
        before_att = board.attacks(s)
        for t in after.attacks(s):
            if t in before_att or not (chess.between(s, t) & chess.BB_SQUARES[move.from_square]):
                continue
            p = after.piece_at(t)
            if p is None or p.color == color:
                continue
            slider = after.piece_type_at(s)
            if not (p.piece_type == chess.KING or (p.piece_type != chess.PAWN and VAL[p.piece_type] >= 3 and (
                    VAL[p.piece_type] > VAL[slider] or _swap_on(after, t, color) >= MIN_GAIN))):
                continue
            check = p.piece_type == chess.KING
            if best is not None and not (check and best.kind != "discovered_check"):
                continue
            extra = [x for x in after.attacks(move.to_square)
                     if after.piece_at(x) is not None and after.piece_at(x).color != color]
            double = check and after.is_check() and len(after.checkers()) > 1
            best = _Found("discovered_check" if check else "discovered_attack", 0, 0, None, [t] + extra,
                          piece=s, reason="double_check" if double else ("discovered_check" if check
                                                                        else "discovered_attack"),
                          extra={"moved": move.to_square, "line_target": t})
    return best


def line_pieces(board: chess.Board, victim: bool) -> list[_Found]:
    """Pins and skewers against `victim`: slider S attacks P with `victim`'s X behind it. Absolute pin: X is the king.
    Relative pin: X > P and X >= S (pawns are never pinned). Skewer: P > X (or P is the king), X not a pawn, P >= S.
    """
    out: list[_Found] = []
    for s in chess.SquareSet(board.occupied_co[not victim] & (board.bishops | board.rooks | board.queens)):
        sval = VAL[board.piece_type_at(s)]
        for p in board.attacks(s):
            pp = board.piece_at(p)
            if pp is None or pp.color != victim:
                continue
            probe = board.copy(stack=False)
            probe.remove_piece_at(p)
            for x in probe.attacks(s):
                if not (chess.between(s, x) & chess.BB_SQUARES[p]):
                    continue
                xp = probe.piece_at(x)
                if xp is None or xp.color != victim:
                    continue
                if pp.piece_type not in (chess.KING, chess.PAWN) and xp.piece_type == chess.KING:
                    out.append(_Found("pin", 0, 0, None, [p], marks=[p, x], piece=s, reason="pin_absolute",
                                      extra={"pinned": p, "behind": x}))
                elif (pp.piece_type not in (chess.KING, chess.PAWN) and VAL[xp.piece_type] > VAL[pp.piece_type]
                      and VAL[xp.piece_type] >= sval):
                    out.append(_Found("pin", 0, 0, None, [p, x], marks=[p, x], piece=s, reason="pin_relative",
                                      extra={"pinned": p, "behind": x}))
                elif (VAL[pp.piece_type] > VAL[xp.piece_type] and xp.piece_type != chess.PAWN
                      and (VAL[pp.piece_type] >= sval or pp.piece_type == chess.KING)):
                    out.append(_Found("skewer", 0, 0, None, [x], marks=[p, x], piece=s, reason="skewer",
                                      extra={"front": p, "behind": x}))
    return out


def _line_key(found: _Found) -> tuple:
    return found.kind, found.piece, found.extra.get("pinned", found.extra.get("front"))


def new_line_motifs(board: chess.Board, move: chess.Move) -> list[_Found]:
    """Pins and skewers against the opponent that the move created."""
    victim = not board.turn
    before = {_line_key(f) for f in line_pieces(board, victim)}
    after = board.copy(stack=False)
    after.push(move)
    return [f for f in line_pieces(after, victim) if _line_key(f) not in before]


def trapped(board: chess.Board, attacker: bool) -> list[_Found]:
    """A defender piece worth 3+ that hangs for 2+ by SEE and loses 2+ with every move. Skipped in check or when
    pinned (it cannot move for another reason)."""
    out: list[_Found] = []
    if board.turn == attacker or board.is_check():
        return out
    defender = not attacker
    for x in chess.SquareSet(board.occupied_co[defender] & ~board.pawns & ~board.kings):
        if board.is_pinned(defender, x) or en_prise(board, x, attacker) < MIN_GAIN:
            continue
        escape = False
        for m in board.legal_moves:
            if m.from_square != x:
                continue
            probe = board.copy(stack=False)
            gain = VAL[probe.piece_type_at(m.to_square)] if probe.piece_at(m.to_square) else 0
            probe.push(m)
            if gain - swap(probe, m.to_square, attacker) > -MIN_GAIN:
                escape = True
                break
        if not escape:
            out.append(_Found("trapped", 0, 0, None, [x], reason="trapped"))
    return out


def is_back_rank_mate(before: chess.Board, move: chess.Move) -> bool:
    """The king is mated on its back rank by a rook/queen check, every square in front (attacked or not) holds its own
    piece, and pushing one of those pawns one square would have avoided mate (luft). Otherwise it is plain mate."""
    after = before.copy(stack=False)
    after.push(move)
    if not after.is_checkmate():
        return False
    mated = after.turn
    king = after.king(mated)
    back = 0 if mated == chess.WHITE else 7
    if king is None or chess.square_rank(king) != back:
        return False
    if not any(after.piece_type_at(c) in (chess.ROOK, chess.QUEEN) and chess.square_rank(c) == back
               for c in after.checkers()):
        return False
    step = 8 if mated == chess.WHITE else -8
    front = [chess.square(f, back) + step
             for f in range(max(0, chess.square_file(king) - 1), min(7, chess.square_file(king) + 1) + 1)]
    if any(after.piece_at(sq) is None or after.piece_at(sq).color != mated for sq in front):
        return False
    for sq in front:
        if before.piece_type_at(sq) != chess.PAWN or before.piece_at(sq + step) is not None:
            continue
        probe = before.copy(stack=False)
        probe.set_piece_at(sq + step, probe.remove_piece_at(sq))
        if move in probe.legal_moves:
            probe.push(move)
            if not probe.is_checkmate():
                return True
    return False


def mate_in_line(board: chess.Board, moves: Sequence[chess.Move]) -> _Found | None:
    """The mate motif if the attacker mates within the line; a back-rank mate luft would have prevented is named so."""
    probe = board.copy(stack=False)
    attacker = board.turn
    for i, move in enumerate(moves):
        if move not in probe.legal_moves:
            return None
        before = probe.copy(stack=False)
        probe.push(move)
        if probe.is_checkmate():
            if probe.turn == attacker:
                return None
            king = probe.king(probe.turn)
            kind = "back_rank_mate" if is_back_rank_mate(before, move) else "mate"
            # Mate in 1 points at the mating piece; longer lines leave it empty (it may not be there yet).
            piece = moves[0].from_square if i == 0 else None
            return _Found(kind, 0, 0, 0, [king], marks=[king], piece=piece, reason=kind, extra={"plies": i + 1})
    return None


# Explaining a line

def _recapture_allows_mate(board: chess.Board, square: int) -> bool:
    """A recapture on `square` exists and after every recapture the opponent has mate in 1."""
    recaptures = [r for r in board.legal_moves if r.to_square == square]
    if not recaptures:
        return False
    for r in recaptures:
        probe = board.copy(stack=False)
        probe.push(r)
        if mate_in_one(probe) is None:
            return False
    return True


def _trade_before(idx: int, moves: list[chess.Move], boards: list[chess.Board]) -> bool:
    """Did the defender's move just before the attacker's capture (ply `idx`) win as much elsewhere (SEE net >= this
    capture's net - 1)? Then this capture pays back a trade (mirror of `_traded_back`). A defender capture of a piece
    the attacker entered with by capturing (Bxf6 gxf6) stays part of the attacker's exchange."""
    k = idx - 1
    if k < 0 or not boards[k].is_capture(moves[k]):
        return False
    square = moves[k].to_square
    for j in range(k - 1, -1, -1):
        if moves[j].to_square == square:
            if j % 2 == idx % 2 and boards[j].is_capture(moves[j]):
                return False                         # recapture of a piece the attacker entered with by capturing
            break
    return capture_net(boards[k], moves[k]) >= capture_net(boards[idx], moves[idx]) - 1


def _owed_recapture(before_played: chess.Board | None, played_uci: str | None,
                    moves: list[chess.Move], boards: list[chess.Board]) -> int | None:
    """Ply of the recapture ending a trade the played move started (refutation lines), else None: the played move
    captured at least its own value, the attacker could recapture at a profit (SEE >= 1) and the first move touching
    that square is that capture. That piece is not a "hanging piece" and the capture is not clean."""
    if before_played is None or not played_uci:
        return None
    try:
        played = chess.Move.from_uci(played_uci)
    except ValueError:
        return None
    if played not in before_played.legal_moves or not before_played.is_capture(played):
        return None
    mover = before_played.piece_type_at(played.from_square)
    taken = chess.PAWN if before_played.is_en_passant(played) else before_played.piece_type_at(played.to_square)
    square = played.to_square
    if (mover is None or taken is None or VAL[taken] < VAL[mover]
            or en_prise(boards[0], square, boards[0].turn) < 1):
        return None
    for j, move in enumerate(moves):
        if move.to_square == square or move.from_square == square:
            return j if j % 2 == 0 and boards[j].is_capture(move) and move.to_square == square else None
    return None


def _flight(square: int, first: int, last: int, moves: list[chess.Move], boards: list[chess.Board],
            parity: int = 1) -> tuple[int | None, list[int], int]:
    """Follow the piece on `square` from ply `first` until before `last`: (its square, plies it moved on, value it
    captured). `parity` is its side's ply parity (defender 1, attacker 0). Square None when it was captured or lost
    track of (e.g. after castling)."""
    pos: int | None = square
    path: list[int] = []
    took = 0
    for j in range(first, min(last, len(moves))):
        move = moves[j]
        if move.to_square == pos and (j % 2 != parity or move.from_square != pos):
            return None, path, took
        if j % 2 == parity and move.from_square == pos:
            if boards[j].is_capture(move):
                took += 1 if boards[j].is_en_passant(move) else VAL[boards[j].piece_type_at(move.to_square)]
            pos = move.to_square
            path.append(j)
    return pos, path, took


def _last_arrival(square: int, before: int, moves: list[chess.Move]) -> int | None:
    for j in range(min(before, len(moves)) - 1, -1, -1):
        if moves[j].to_square == square:
            return j
    return None


def _paid_back(idx: int, moves: list[chess.Move], boards: list[chess.Board]) -> bool:
    """Does the defender's move right after ply `idx` win as much back elsewhere (same test as `_traded_back`)?"""
    k = idx + 1
    if k >= len(moves) or not boards[k].is_capture(moves[k]) or moves[k].to_square == moves[idx].to_square:
        return False
    return capture_net(boards[k], moves[k]) >= capture_net(boards[idx], moves[idx]) - 1


def _won_by_itself(start: int, idx: int, moves: list[chess.Move], boards: list[chess.Board], side: bool) -> bool:
    """The stretch from `start` to the capture on `idx` earns 2+ by itself and is not immediately paid back."""
    net = capture_net(boards[idx], moves[idx])
    return (material(boards[idx], side) + net - material(boards[start], side) >= MIN_GAIN
            and not _paid_back(idx, moves, boards))


def _followed_hits(f: _Found, caps: list[int], moves: list[chess.Move], boards: list[chess.Board],
                   clean: dict[int, bool], side: bool) -> list[tuple[int, int]]:
    """[(ply, captured type)] for a motif's target piece captured where the square rule misses it: it moved once and
    the very next attacking move cleanly takes it (a pin needs the pinned piece to move along the line), or it entered
    by capturing and was not hanging on arrival. Needs a clean capture earning 2+ by itself (`_won_by_itself`)."""
    out: list[tuple[int, int]] = []
    for t in f.targets:
        ray = None
        if f.kind == "pin":
            ray = 0
            if t == f.extra.get("pinned") and f.piece is not None:
                ray = chess.between(f.piece, f.extra["behind"]) | chess.BB_SQUARES[f.piece]
        for idx in caps:
            if idx <= f.order:
                continue
            pos, path, took = _flight(t, f.order, idx, moves, boards)
            if pos is None:
                break
            if moves[idx].to_square != pos:
                continue
            if path:
                if (path != [idx - 1] or capture_net(boards[idx], moves[idx]) - took < MIN_GAIN
                        or (ray is not None and not ray & chess.BB_SQUARES[pos])):
                    break
            else:
                j = _last_arrival(t, f.order, moves)
                if (j is None or j % 2 != 1 or not boards[j].is_capture(moves[j])
                        or en_prise(boards[j + 1], t, side) >= MIN_GAIN):
                    break                              # the square rule handles it, or an exchange hanging on entry
            if not clean.get(idx) or not _won_by_itself(f.order, idx, moves, boards, side):
                break
            # The very piece that hung that much from the start: hanging piece explains it (`hung_at_start`).
            first = boards[0].piece_at(t)
            if (first is not None and first.color != side
                    and not any(m.to_square == t or m.from_square == t for m in moves[:f.order])
                    and en_prise(boards[0], t, side) >= capture_net(boards[idx], moves[idx])):
                break
            taken = boards[idx].piece_type_at(pos)
            if taken is not None:
                out.append((idx, taken))
            break
    return out


def _by_forker(f: _Found, idx: int, moves: list[chess.Move], boards: list[chess.Board]) -> bool:
    if f.piece is None:
        return False
    pos = _flight(f.piece, f.order + 1, idx, moves, boards, 0)[0]
    return pos is not None and moves[idx].from_square == pos


def _pinned_off_line(board: chess.Board, color: bool, square: int, target: int) -> bool:
    return board.is_pinned(color, square) and not (board.pin(color, square) & chess.BB_SQUARES[target])


def baseline_material(board: chess.Board, attacker: bool, before_played: chess.Board | None = None,
                      played_uci: str | None = None) -> int:
    """Baseline for the gain (attacker's view): the start material for a plain line; for a refutation line the material
    just before the played move minus the played move's own SEE net, so an exchange the mover started (Nxc6 Kxc6) is 0
    and not a "hanging piece"."""
    if before_played is None:
        return material(board, attacker)
    base = material(before_played, attacker)
    if played_uci:
        try:
            played = chess.Move.from_uci(played_uci)
        except ValueError:
            return base
        if played in before_played.legal_moves and (before_played.is_capture(played) or played.promotion):
            base -= max(0, capture_net(before_played, played))
    return base


def line_gain(board: chess.Board, line_uci: Sequence[str], *, pending: bool = False) -> int | None:
    """Material the side to move gains in the first window (+ SEE stand-pat) minus the start; None for an empty line.
    `factsheet.tactics_section` compares two lines with it. `pending` also counts a good capture left to the side to
    move at the end (`resolved`), so a PV cut inside an exchange (Nxe4 Nxe4, dxe4 not shown) is not a loss."""
    boards, moves, _, _ = replay(board, line_uci)
    if not moves:
        return None
    end = boards[_window_end(moves, boards)]
    value = resolved(end, board.turn) if pending else settled_material(end, board.turn)
    return value - material(board, board.turn)


SETTLE_PLIES = 4
"""Extra plies followed to finish an exchange in progress at the window end."""


def _window_end(moves: list[chess.Move], boards: list[chess.Board]) -> int:
    """Index where the gain is measured: the window end, extended through captures actually in the PV (at most
    `SETTLE_PLIES`) so an exchange (Bxb5 Qxb5) is not counted by half."""
    end = min(WINDOW, len(moves))
    limit = min(len(moves), end + SETTLE_PLIES)
    while end < limit and boards[end].is_capture(moves[end]):
        end += 1
    return end


def settled_material(board: chess.Board, attacker: bool) -> int:
    """Conservative: the smaller of real material and the one-ply SEE stand-pat, so captures the attacker has not
    played yet do not inflate the gain (a PV cut to 2 plies by a hash hit once produced a false "loses the knight")."""
    return min(material(board, attacker), resolved(board, attacker))


def _abstain(why: str, gain: int, plies: int, exchanged: bool = False) -> dict:
    """`exchanged`: the window had a capture (with level material the screen says it was a trade)."""
    return {"motif": "none", "why": why, "gain": gain, "line_plies": plies, "exchanged": exchanged}


def explain_line(board: chess.Board, line_uci: Sequence[str], attacker: bool | None = None, *,
                 mate_in: int | None = None, before_played: chess.Board | None = None,
                 played_uci: str | None = None) -> dict | None:
    """Explain one line with one motif (module docstring); None for an empty line. `before_played`/`played_uci`
    (refutation lines) set the baseline and the hanging sub-kind; `mate_in` is the engine's mate distance for the
    attacker (moves). Returns the `tactics.refutation`/`missed` dict, or `{motif: "none", why, ...}` on abstention."""
    side = board.turn
    if attacker is not None and attacker != side:
        raise ValueError("The attacker must be the side starting the line (the side to move)")
    boards, moves, _, _ = replay(board, line_uci)
    if not moves:
        return None
    victim = not side
    plies = len(moves)
    window = min(WINDOW, plies)
    start_material = baseline_material(board, side, before_played, played_uci)
    gain = settled_material(boards[_window_end(moves, boards)], side) - start_material
    exchanged = any(boards[i].is_capture(moves[i]) for i in range(window))

    # Attacker captures: square → (first ply, captured piece, move). Only captures in the line count.
    captures: dict[int, tuple[int, int | None, chess.Move]] = {}
    for i in range(0, window, 2):
        if boards[i].is_capture(moves[i]):
            taken = chess.PAWN if boards[i].is_en_passant(moves[i]) else boards[i].piece_type_at(moves[i].to_square)
            captures.setdefault(moves[i].to_square, (i, taken, moves[i]))
    # Recapture ending a trade the played move started (`_owed_recapture`); an intermediate "hanging piece" bigger than
    # the gain is not used as the name (below).
    owed = _owed_recapture(before_played, played_uci, moves, boards)
    intermezzo = owed is not None and owed >= 2

    found: list[_Found] = []

    mate = mate_in_line(board, moves)
    if mate is not None:
        if mate.extra["plies"] > NEAR_MATE_PLIES:
            mate.kind, mate.reason = "mate_far", "mate_far"
        found.append(mate)
    elif mate_in is not None and mate_in > 0:
        kind = "mate_engine" if mate_in <= ENGINE_MATE_MOVES else "mate_far"
        king = boards[0].king(victim)
        found.append(_Found(kind, 0, 0, 0, [], marks=[king] if king is not None else [], reason=kind,
                            extra={"mate_in": mate_in}))

    for i in range(0, window, 2):
        if moves[i].promotion:
            found.append(_Found("promotion", i, i, i, [moves[i].to_square], piece=moves[i].to_square,
                                reason="promotion"))
            break

    # Pieces hanging from the start.
    for t in chess.SquareSet(board.occupied_co[victim] & ~board.kings):
        net = en_prise(board, t, side)
        if net >= MIN_GAIN:
            found.append(_Found("hanging", 0, 0, None, [t], net=net, static=True, reason="hanging",
                                extra={"value": VAL[board.piece_type_at(t)]}))

    # Pins present on each attacker turn.
    seen_pins: set[tuple] = set()
    for i in range(0, min(window, MOTIF_PLIES) + 1, 2):
        if i > plies:
            break
        for f in line_pieces(boards[i], victim):
            if f.kind == "pin" and (f.piece, f.extra["pinned"]) not in seen_pins:
                seen_pins.add((f.piece, f.extra["pinned"]))
                f.order = f.start = i
                f.key = i if i < plies else None
                found.append(f)

    loose: list[tuple[int, int, int]] = []          # (ply, net, square), each a small capture
    for i in range(0, min(window, MOTIF_PLIES), 2):
        b, m = boards[i], moves[i]
        here: list[_Found] = []
        is_capture = b.is_capture(m)
        net = capture_net(b, m) if is_capture else 0
        # A capture right after the defender won similar value elsewhere is a pay-back and realises no name; small
        # captures skip this gate (the loose-material condition below filters them).
        traded = is_capture and (i == owed or _trade_before(i, moves, boards))
        if is_capture and net >= 1:
            loose.append((i, net, m.to_square))
        if is_capture and not traded:
            aft = boards[i + 1]
            defenders = list(aft.attackers(victim, m.to_square))
            taken = b.piece_type_at(m.to_square)
            cap_val = VAL[taken] if taken else 1
            if (net < MIN_GAIN and cap_val >= MIN_GAIN and defenders and
                    all(_pinned_off_line(aft, victim, d, m.to_square) for d in defenders)):
                here.append(_Found("pinned_defender", i, i, i, [m.to_square], marks=[m.to_square] + defenders,
                                   piece=_pinner(aft, victim, defenders[0]), net=cap_val, reason="pinned_defender"))
            if net < MIN_GAIN and _recapture_allows_mate(aft, m.to_square):
                here.append(_Found("recapture_allows_mate", i, i, i, [m.to_square], piece=m.from_square,
                                   reason="recapture_allows_mate"))
            # A piece that came to that square within the line (an exchange's last recapture, a forced square) is not
            # a "hanging piece".
            arrived = any(moves[j].to_square == m.to_square for j in range(1, i, 2))
            # "Hanging" means free to take when the line started (SEE >= 2 on the first ply), not capturable only later;
            # the sub-kind (`hanging_sub`) is attached to that same piece.
            start_piece = board.piece_at(m.to_square)
            en_prise_at_start = (start_piece is not None and taken is not None
                                 and start_piece.piece_type == taken and start_piece.color == victim
                                 and en_prise(board, m.to_square, side) >= MIN_GAIN)
            if net >= MIN_GAIN and not arrived and en_prise_at_start:
                here.append(_Found("hanging", i, i, i, [m.to_square], piece=m.from_square, net=net,
                                   reason="hanging"))
        f = fork(b, m)
        if f:
            here.append(f)
        d = discovered(b, m)
        if d:
            here.append(d)
        here.extend(new_line_motifs(b, m))
        here.extend(trapped(boards[i + 1], side))
        nb = boards[i + 1]
        if not is_capture and not nb.is_check() and not nb.is_game_over():
            threat = mate_in_one(pass_turn(nb))
            if threat is not None:
                # Mark the targeted king, not the empty square the mating move goes to.
                king = nb.king(victim)
                here.append(_Found("threatens_mate", i, i, i, [], marks=[king] if king is not None else [],
                                   piece=m.to_square, reason="threatens_mate",
                                   extra={"mate_move": threat.uci()}))
        if is_capture and not traded and net >= MIN_GAIN and i >= 2:
            t = m.to_square
            prev = boards[i - 2]
            # A target that came to the square within two plies is a one-square exchange, not removal/overload.
            settled = all(moves[j].to_square != t for j in (i - 2, i - 1))
            # A target winnable for 2+ before the defender was removed or lured was not guarded by it: hanging piece.
            guarded = settled and en_prise(prev, t, side) < MIN_GAIN
            if guarded and prev.piece_at(t) is not None and prev.piece_at(t).color == victim:
                for dsq in prev.attackers(victim, t):
                    if dsq in b.attackers(victim, t) or _pinned_off_line(prev, victim, dsq, t):
                        continue                  # still guards, or pinned and never guarded it
                    if moves[i - 2].to_square == dsq and prev.is_capture(moves[i - 2]):
                        # Capturing the defender to capturing the target must earn 2+ by itself (a queen trade plus two
                        # later pawns is not "removal of the defender").
                        if material(boards[i + 1], side) - material(prev, side) < MIN_GAIN:
                            continue
                        here.append(_Found("removal_of_defender", i, i - 2, i - 2, [t, dsq], marks=[t, dsq],
                                           piece=moves[i - 2].from_square, reason="removal_of_defender"))
                    elif (moves[i - 1].from_square == dsq
                          and (boards[i - 1].is_check() or boards[i - 1].is_capture(moves[i - 1]))):
                        # The defender left its post by force (recapture or check reply); simply leaving is not overload.
                        piece = moves[i - 2].from_square if moves[i - 2].to_square == m.from_square else m.from_square
                        here.append(_Found("overload", i, i - 2, i - 2, [t, dsq], marks=[t, moves[i - 1].to_square],
                                           piece=piece, reason="overload", extra={"defender_from": dsq}))
            # Pinned defender: all defenders are pinned; with another one free to recapture the pin is irrelevant.
            pinned = [dsq for dsq in b.attackers(victim, t) if _pinned_off_line(b, victim, dsq, t)]
            if pinned and len(pinned) == len(b.attackers(victim, t)):
                here.append(_Found("pinned_defender", i, i, i, [t], marks=[t] + pinned,
                                   piece=_pinner(b, victim, pinned[0]), net=net, reason="pinned_defender"))
        for item in here:
            item.order = i
            if item.kind == "trapped" and item.piece is None:
                item.piece = m.to_square
            if item.kind not in ("removal_of_defender", "overload"):
                item.start = i
                if item.key is None:
                    item.key = i
            found.append(item)

    # Realisation. A clean capture has SEE net >= 2 and is not a recapture of a piece the defender entered with by
    # capturing, a pay-back (`_trade_before`) or the trade recapture (`owed`). A motif is realised only when its target
    # falls to one.
    caps = [i for i in range(0, window, 2) if boards[i].is_capture(moves[i])]
    clean = {i: i != owed and capture_net(boards[i], moves[i]) >= MIN_GAIN and not _trade_before(i, moves, boards)
             for i in caps}
    clean_at: dict[int, int] = {}
    for sq, (idx, _taken, mv) in captures.items():
        landed = any(moves[j].to_square == sq and boards[j].is_capture(moves[j]) for j in range(1, min(idx, plies), 2))
        if not landed and clean[idx]:
            clean_at[sq] = idx
    # A piece hanging that much from the start (same square and piece) is explained by "hanging piece", even if a fork,
    # pin or similar won it.
    hung_at_start = {sq for sq, idx in clean_at.items()
                     if (p := board.piece_at(sq)) is not None and p.color == victim
                     and captures[sq][1] == p.piece_type
                     and en_prise(board, sq, side) >= capture_net(boards[idx], captures[sq][2])}
    realised: list[_Found] = []
    for f in found:
        if f.kind in ("mate", "back_rank_mate", "mate_engine", "mate_far"):
            realised.append(f)
            continue
        if gain < MIN_GAIN:
            continue
        if f.kind in ("removal_of_defender", "overload", "pinned_defender", "promotion", "recapture_allows_mate"):
            realised.append(f)
            continue
        if f.kind == "threatens_mate":
            # A mate threat explains material only through a capture it produced: the threatening piece captures
            # cleanly, or a defender that moved (or captured in) to stop it is cleanly taken.
            if _threat_paid_off(f, moves, clean_at, window, _parry_taken(f, caps, moves, boards, clean, side)):
                realised.append(f)
            continue
        if f.kind == "hanging" and not f.static:
            f.extra["traded"] = _traded_back(f, moves, boards, captures)
            realised.append(f)
            continue
        floor = f.order + (0 if f.static else 1)
        hits = [idx for sq, idx in clean_at.items()
                if idx >= floor and sq in f.targets and (f.static or sq not in hung_at_start)]
        if f.kind in _TARGETED:
            # Realisation follows the piece: escaped targets, desperados, targets that entered by capturing.
            caught = _followed_hits(f, caps, moves, boards, clean, side)
            f.extra["caught"] = caught
            hits += [idx for idx, _ in caught]
        if f.kind == "fork" and f.extra.get("unsafe"):
            # An unsafe forker (takeable at a profit) realises the fork only through what it won itself.
            hits = [idx for idx in hits if _by_forker(f, idx, moves, boards)]
            f.extra["caught"] = [(idx, typ) for idx, typ in f.extra.get("caught", []) if idx in hits]
        if hits:
            f.extra["hit"] = min(hits)                # tie-break: first ply that won a target
            if f.kind == "hanging":
                f.extra["traded"] = _traded_back(f, moves, boards, captures)
            realised.append(f)
    if intermezzo:
        # The SEE of a capture inserted before the owed recapture ignores that recapture; if the inserted piece is
        # lost later (net > gain + 1) it is not used as the "hanging" name.
        realised = [f for f in realised if not (f.kind == "hanging" and f.extra.get("hit", f.order) < owed
                                                and f.net > gain + 1)]
    # Loose material: first capture per square only (its SEE already counted the exchange there); the small captures
    # must explain almost all of the gain, none may earn 2+ itself, and those on plies 0, 2, 4 alone must reach 2.
    picks: list[tuple[int, int, int]] = []
    for item in loose:
        if all(item[2] != sq for _, _, sq in picks):
            picks.append(item)
    total = sum(n for _, n, _ in picks)
    grabs: dict[int, int] = {}
    for i in range(0, window, 2):
        if not boards[i].is_capture(moves[i]):
            continue
        if i >= 1 and boards[i - 1].is_capture(moves[i - 1]) and moves[i - 1].to_square == moves[i].to_square:
            continue                                  # retaking the defender's capturing piece (Rxd1+ Kxd1) is no grab
        grabs.setdefault(moves[i].to_square, capture_net(boards[i], moves[i]))
    small = sum(n for n in grabs.values() if n >= 1)
    if (gain >= MIN_GAIN and total >= MIN_GAIN and not any(n >= MIN_GAIN for _, n, _ in loose)
            and all(n < MIN_GAIN for n in grabs.values()) and small >= gain - 1):
        realised.append(_Found("loose_material", picks[0][0], picks[0][0], picks[0][0],
                               [sq for _, _, sq in picks], piece=moves[picks[0][0]].from_square,
                               reason="loose_material"))

    primary = _choose(realised, gain, side)
    if primary is None:
        return _abstain("material_unexplained" if gain >= MIN_GAIN else "no_material", gain, plies, exchanged)
    return _public(primary, moves, boards, captures, gain, plies, before_played, played_uci, owed=owed)


def _parry_taken(f: _Found, caps: list[int], moves: list[chess.Move], boards: list[chess.Board],
                 clean: dict[int, bool], side: bool) -> set[int]:
    """Ply where a defender that came in by capturing to stop the mate threat at `f.order` is cleanly captured there.
    Needs `_won_by_itself` (equal exchanges are not the threat's gain); void once the piece leaves the square."""
    i = f.order
    if i + 1 >= len(moves) or not boards[i + 1].is_capture(moves[i + 1]):
        return set()
    square = moves[i + 1].to_square
    for idx in caps:
        if idx <= i + 1:
            continue
        if _flight(square, i + 2, idx, moves, boards)[0] != square:
            return set()
        if moves[idx].to_square == square:
            return {idx} if clean.get(idx) and _won_by_itself(i, idx, moves, boards, side) else set()
    return set()


def _threat_paid_off(f: _Found, moves: list[chess.Move], clean_at: dict[int, int], window: int,
                     parry_taken: Iterable[int] = ()) -> bool:
    """After a mate threat, is there a clean capture by the threatening piece or of a defender that moved to stop it?
    `parry_taken`: extra clean plies outside the square rule (`_parry_taken`)."""
    i = f.order
    parry = moves[i + 1].to_square if i + 1 < len(moves) else None
    square = moves[i].to_square
    extra = set(parry_taken)
    for j in range(i + 2, window, 2):
        move = moves[j]
        clean = clean_at.get(move.to_square) == j or j in extra
        if clean and (move.from_square == square or move.to_square == parry):
            return True
        if move.from_square == square:
            square = move.to_square
    return False


def _traded_back(f: _Found, moves: list[chess.Move], boards: list[chess.Board],
                 captures: dict[int, tuple[int, int | None, chess.Move]]) -> bool:
    """Does the defender's move right after the hanging piece is taken win back as much elsewhere (SEE net >= its net
    - 1)? A recapture on the same square is already in SEE; a counter-capture elsewhere (Rxd2 Nxe8) is not, or a rook
    trade would be called a "hanging rook"."""
    hit = captures.get(f.targets[0])
    if hit is None:
        return False
    k = hit[0] + 1
    if k >= len(moves) or not boards[k].is_capture(moves[k]) or moves[k].to_square == f.targets[0]:
        return False
    return capture_net(boards[k], moves[k]) >= f.net - 1


def _tie(f: _Found, side: bool) -> tuple:
    """Order among candidates of the same ply and kind: more valuable piece, won first (`hit`), attacker-relative target
    square (raw square indices picked different pieces in the colour-flipped position)."""
    target = f.targets[0] if f.targets else (f.marks[0] if f.marks else 0)
    relative = target if side == chess.WHITE else chess.square_mirror(target)
    return -f.extra.get("value", 0), f.extra.get("hit", f.order), relative


def _choose(realised: list[_Found], gain: int, side: bool = chess.WHITE) -> _Found | None:
    """One realised motif (module docstring, rule 4); a hanging piece won back by a counter-capture is dropped.
    `side` is the attacker (keeps ties colour-symmetric)."""
    for kind in ("back_rank_mate", "mate", "mate_engine"):
        hit = next((f for f in realised if f.kind == kind), None)
        if hit is not None:
            return hit
    realised = [f for f in realised if not (f.kind == "hanging" and f.extra.get("traded"))]
    # Simplest explanation: one piece hanging from the start explains (almost) all of the gain.
    hang = [f for f in realised if f.kind == "hanging" and f.order == 0 and f.net >= gain - 1]
    if hang:
        hang.sort(key=lambda f: (f.order, -f.net, *_tie(f, side)))
        primary = hang[0]
        refine = [f for f in realised if f.kind in ("recapture_allows_mate", "pinned_defender")
                  and primary.targets[0] in f.targets]
        return refine[0] if refine else primary
    rest = [f for f in realised if f.kind in PRIORITY]
    if rest:
        rest.sort(key=lambda f: (f.kind in _MINOR, f.order, PRIORITY.index(f.kind), *_tie(f, side)))
        return rest[0]
    return next((f for f in realised if f.kind in ("recapture_allows_mate", "pinned_defender")), None)


def _public(f: _Found, moves: list[chess.Move], boards: list[chess.Board],
            captures: dict[int, tuple[int, int | None, chess.Move]], gain: int, plies: int,
            before_played: chess.Board | None, played_uci: str | None, *, owed: int | None = None) -> dict:
    """Internal candidate → fact-sheet shape; `owed` (the trade's recapture) is not a "lost piece"."""
    kind = {"mate_engine": "mate", "mate_far": "mate"}.get(f.kind, f.kind)
    key = f.key
    key_move = moves[key] if key is not None and key < len(moves) else None
    if f.kind == "hanging" and f.static:
        # Hanging from the start: the key move is the one that takes it (for a cut line, the SEE capture at the end).
        hit = captures.get(f.targets[0])
        key, key_move = (hit[0], hit[2]) if hit is not None else (None, None)
        if key_move is not None:
            f.piece = key_move.from_square
    if key_move is None:
        key = None
    marks = list(dict.fromkeys(f.marks or f.targets))
    look = boards[key] if key is not None else boards[0]
    after_key = None
    if key_move is not None:
        after_key = look.copy(stack=False)
        after_key.push(key_move)

    def piece_at(square: int) -> str | None:
        p = look.piece_at(square) or (after_key.piece_at(square) if after_key is not None else None)
        return p.symbol() if p is not None else None

    # The most valuable captured target (the screen's "loses the queen"); `owed` is excluded, escaped targets included.
    captured = None
    hits = [captures.get(sq) for sq in f.targets] + [(idx, typ, None) for idx, typ in f.extra.get("caught", [])]
    for hit in hits:
        if hit is None or hit[1] is None or hit[0] < f.start or hit[0] == owed:
            continue
        if captured is None or VAL[hit[1]] > VAL[captured]:
            captured = hit[1]
    if f.kind in ("mate", "back_rank_mate", "mate_engine", "mate_far"):
        captured = None
    out = {
        "motif": kind,
        "reason_key": f.reason or f.kind,
        "piece_square": chess.square_name(f.piece) if f.piece is not None else None,
        "target_squares": [chess.square_name(s) for s in marks],
        "target_pieces": [piece_at(s) for s in marks],
        "line_plies": plies,
        "gain": gain,
        "start_ply": f.start,
        "key_ply": key,
        "move_uci": key_move.uci() if key_move is not None else None,
        "move_san": look.san(key_move) if key_move is not None else None,
        "pre_uci": [m.uci() for m in moves[:key]] if key is not None else [],
        "captured": _letter(captured),
    }
    if f.piece is not None:
        out["piece"] = piece_at(f.piece)
    if kind in ("mate", "back_rank_mate"):
        # Mark the king as it stands just before the key move (the mated square may be empty then).
        king = look.king(not boards[0].turn)
        if king is not None:
            out["target_squares"], out["target_pieces"] = [chess.square_name(king)], [look.piece_at(king).symbol()]
        if "mate_in" in f.extra:
            out["mate_in"] = f.extra["mate_in"]
        elif "plies" in f.extra:
            out["mate_in"] = (f.extra["plies"] + 1) // 2
    if f.kind == "discovered_attack" or f.kind == "discovered_check":
        out["moved_square"] = chess.square_name(f.extra["moved"])
    # The sub-kind is said only for hanging pieces that stood on that square since the played move; a motif without
    # `targets` (a mate threat) needs the guard.
    if kind == "hanging" and f.targets and before_played is not None and played_uci:
        moved_in = key is not None and any(m.to_square == f.targets[0] for m in moves[:key])
        sub = None if moved_in else hanging_sub(before_played, played_uci, f.targets[0])
        if sub is not None:
            out["sub"] = sub
            out["reason_key"] = f"hanging_{sub}"
    return out


def hanging_sub(before_played: chess.Board, played_uci: str, target: int) -> str | None:
    """Sub-kind from the position before the played move: `moved_into_attack`; `ignored_threat` (winnable for 2+ even
    before the move, which wins over a guard the moved piece left); `defender_moved_away`; `line_opened`; else None.
    """
    try:
        played = chess.Move.from_uci(played_uci)
    except ValueError:
        return None
    if played.to_square == target:
        return "moved_into_attack"
    mover = before_played.turn
    piece = before_played.piece_at(target)
    if piece is None or piece.color != mover or played not in before_played.legal_moves:
        return None
    if en_prise(before_played, target, not mover) >= MIN_GAIN:
        return "ignored_threat"
    if target in before_played.attacks(played.from_square):
        return "defender_moved_away"
    after = before_played.copy(stack=False)
    after.push(played)
    for s in after.attackers(not mover, target):
        if chess.between(s, target) & chess.BB_SQUARES[played.from_square]:
            return "line_opened"
    return None


# Static facts of one position (no line)

def pins_on_board(board: chess.Board) -> list[dict]:
    """Absolute pins and relative pins in front of a more valuable piece (no skewers or pawn pins): a static fact,
    not a claim that the pin wins anything."""
    out = []
    for victim in (chess.WHITE, chess.BLACK):
        for f in line_pieces(board, victim):
            if f.kind != "pin":
                continue
            pinned, behind = f.extra["pinned"], f.extra["behind"]
            out.append({
                "pinned_color": color_name(victim),
                "absolute": f.reason == "pin_absolute",
                "pinner_square": chess.square_name(f.piece),
                "pinner_piece": board.piece_at(f.piece).symbol(),
                "pinned_square": chess.square_name(pinned),
                "pinned_piece": board.piece_at(pinned).symbol(),
                "behind_square": chess.square_name(behind),
                "behind_piece": board.piece_at(behind).symbol(),
            })
    return out


def mate_threats(board: chess.Board) -> list[dict]:
    """Exact mates in 1 for both sides; `to_move` False means "if you pass once, the opponent mates with this move"
    (skipped in check)."""
    out = []
    probe = board.copy(stack=False)
    move = mate_in_one(probe)
    if move is not None:
        out.append({"color": color_name(board.turn), "to_move": True,
                    "san": board.san(move), "uci": move.uci()})
    if not board.is_check() and not board.is_game_over():
        passed = pass_turn(board)
        move = mate_in_one(passed)
        if move is not None:
            out.append({"color": color_name(passed.turn), "to_move": False,
                        "san": passed.san(move), "uci": move.uci()})
    return out


__all__ = [
    "WINDOW", "MOTIF_PLIES", "MIN_GAIN", "MOTIFS", "ABSTAIN_WHY", "PRIORITY",
    "explain_line", "line_gain", "baseline_material", "hanging_sub", "pins_on_board", "mate_threats",
    "en_prise", "capture_net", "resolved",
    "fork", "discovered", "line_pieces", "new_line_motifs", "trapped", "mate_in_line",
]

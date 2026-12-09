"""Position features: python-chess only, deterministic (no engine, no randomness), so they can be cached.
Mostly heuristic (no SEE, no real mobility); results say so (`"heuristic": True`, `castled` from the move stack, None
when unknown). Engine-confirmed and rule-counted facts must never be mixed in the fact sheet."""
from __future__ import annotations

from typing import Any

import chess

from .chessutil import PIECE_VALUE, color_name, material_points
from .positional import is_backward, is_passed


def _text():
    """The locale pack's core-text hook (`locales.core_text`); it fills the human-readable fields."""
    from ..locales import core_text
    return core_text()

# Max target squares per piece (centre of an empty board); denominator of `worst_piece`.
MAX_MOBILITY = {chess.KNIGHT: 8, chess.BISHOP: 13, chess.ROOK: 14, chess.QUEEN: 27}

HOME_MINORS = {
    chess.WHITE: {chess.B1, chess.C1, chess.F1, chess.G1},
    chess.BLACK: {chess.B8, chess.C8, chess.F8, chess.G8},
}
CASTLED_STATES = (True, False, None)
"""None means "unknown", never guessed from the king's square (`_castled_from_stack`)."""


def _name(square: int) -> str:
    return chess.square_name(square)


def _piece_label(board: chess.Board, square: int) -> str:
    """`Nc6` form: users may not read SAN."""
    piece = board.piece_at(square)
    if piece is None:
        return _name(square)
    return piece.symbol().upper() + _name(square) if piece.piece_type != chess.PAWN else _name(square)


# Material

def material_diff(board: chess.Board, my_color: bool) -> dict:
    """`diff` is from my point of view (positive = I am ahead)."""
    text = _text()
    points = {}
    counts: dict[str, dict[str, int]] = {}
    for color in (chess.WHITE, chess.BLACK):
        key = color_name(color)
        counts[key] = {text.piece(pt): len(board.pieces(pt, color)) for pt in PIECE_VALUE if pt != chess.KING}
        points[key] = material_points(board, color)
    mine = points[color_name(my_color)]
    theirs = points[color_name(not my_color)]
    diff = mine - theirs
    summary = "equal" if diff == 0 else f"{diff:+d}"
    return {"white_points": points["white"], "black_points": points["black"],
            "diff": diff, "summary": summary, "text": text.material(diff), "counts": counts}


def bishop_pair(board: chess.Board) -> dict:
    out = {}
    for color in (chess.WHITE, chess.BLACK):
        squares = board.pieces(chess.BISHOP, color)
        light = any(chess.BB_LIGHT_SQUARES & chess.BB_SQUARES[s] for s in squares)
        dark = any(chess.BB_DARK_SQUARES & chess.BB_SQUARES[s] for s in squares)
        out[color_name(color)] = bool(light and dark)
    return out


# Pawn structure

def _pawns_by_file(board: chess.Board, color: bool) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    for sq in board.pieces(chess.PAWN, color):
        out.setdefault(chess.square_file(sq), []).append(chess.square_rank(sq))
    return out


def _holes(board: chess.Board, color: bool, own_files: dict[int, list[int]]) -> list[str]:
    """Squares own pawns can never guard (own three ranks only)."""
    ranks = (2, 3, 4) if color == chess.WHITE else (5, 4, 3)
    out = []
    for rank in ranks:
        for file_ in range(8):
            sq = chess.square(file_, rank)
            piece = board.piece_at(sq)
            if piece is not None and piece.piece_type == chess.PAWN and piece.color == color:
                continue
            coverable = False
            for f in (file_ - 1, file_ + 1):
                for r in own_files.get(f, []):
                    if (r < rank) if color == chess.WHITE else (r > rank):
                        coverable = True
            if not coverable:
                out.append(_name(sq))
    return out


def pawn_structure(board: chess.Board) -> dict:
    result: dict[str, Any] = {
        "isolated": {}, "doubled": {}, "backward": {}, "passed": {},
        "holes": {}, "half_open": {}, "open_files": [], "islands": {},
    }
    files_by_color = {c: _pawns_by_file(board, c) for c in (chess.WHITE, chess.BLACK)}
    for color in (chess.WHITE, chess.BLACK):
        key = color_name(color)
        own = files_by_color[color]
        isolated, doubled, backward, passed = [], [], [], []
        for sq in sorted(board.pieces(chess.PAWN, color)):
            f = chess.square_file(sq)
            if not own.get(f - 1) and not own.get(f + 1):
                isolated.append(_name(sq))
            if len(own.get(f, [])) > 1:
                doubled.append(_name(sq))
            if is_passed(board, sq, color):
                passed.append(_name(sq))
            elif is_backward(board, sq, color):
                backward.append(_name(sq))
        occupied_files = sorted(own.keys())
        islands = 0
        prev = -10
        for f in occupied_files:
            if f != prev + 1:
                islands += 1
            prev = f
        result["isolated"][key] = isolated
        result["doubled"][key] = doubled
        result["backward"][key] = backward
        result["passed"][key] = passed
        result["holes"][key] = _holes(board, color, own)
        result["islands"][key] = islands

    white_files = files_by_color[chess.WHITE]
    black_files = files_by_color[chess.BLACK]
    result["open_files"] = [chess.FILE_NAMES[f] for f in range(8)
                            if not white_files.get(f) and not black_files.get(f)]
    result["half_open"]["white"] = [chess.FILE_NAMES[f] for f in range(8)
                                    if not white_files.get(f) and black_files.get(f)]
    result["half_open"]["black"] = [chess.FILE_NAMES[f] for f in range(8)
                                    if not black_files.get(f) and white_files.get(f)]
    return result


# King safety

def _king_zone(king_square: int) -> list[int]:
    f, r = chess.square_file(king_square), chess.square_rank(king_square)
    zone = []
    for df in (-1, 0, 1):
        for dr in (-1, 0, 1):
            nf, nr = f + df, r + dr
            if 0 <= nf <= 7 and 0 <= nr <= 7:
                zone.append(chess.square(nf, nr))
    return zone


def _castled_from_stack(board: chess.Board) -> dict[bool, bool | None]:
    """Per colour: True if the stack has a castling move; False if it had castling rights at the stack's start
    (so it never castled); None otherwise (a FEN-only king on g1 may have walked there)."""
    probe = board.root()
    out: dict[bool, bool | None] = {c: (False if probe.has_castling_rights(c) else None)
                                    for c in (chess.WHITE, chess.BLACK)}
    for move in board.move_stack:
        if probe.is_castling(move):
            out[probe.turn] = True
        probe.push(move)
    return out


def king_safety(board: chess.Board) -> dict:
    out: dict[str, Any] = {}
    text = _text()
    history = _castled_from_stack(board)
    for color in (chess.WHITE, chess.BLACK):
        key = color_name(color)
        ksq = board.king(color)
        if ksq is None:
            out[key] = {"king_square": None, "castled": None, "castled_text": text.castled(None),
                        "castled_basis": None,
                        "attackers_in_zone": None, "attacker_squares": [],
                        "pawn_shield": [], "zone": [], "heuristic": True}
            continue
        zone = _king_zone(ksq)
        attackers: set[int] = set()
        for sq in zone:
            attackers |= set(board.attackers(not color, sq))
        step = 1 if color == chess.WHITE else -1
        shield = []
        kf, kr = chess.square_file(ksq), chess.square_rank(ksq)
        for df in (-1, 0, 1):
            for d in (1, 2):
                nf, nr = kf + df, kr + step * d
                if 0 <= nf <= 7 and 0 <= nr <= 7:
                    piece = board.piece_at(chess.square(nf, nr))
                    if piece is not None and piece.piece_type == chess.PAWN and piece.color == color:
                        shield.append(_name(chess.square(nf, nr)))
        # Never guess "castled" from the king's square (it may have walked to g1); without a stack answer, "not castled"
        # only on the home square.
        home = chess.E1 if color == chess.WHITE else chess.E8
        castled: bool | None = history[color]
        basis: str | None = "move_stack"
        if castled is None:
            castled, basis = (False, "king_home") if ksq == home else (None, None)
        out[key] = {
            "king_square": _name(ksq),
            "castled": castled,
            "castled_text": text.castled(castled),
            "castled_basis": basis,
            "attackers_in_zone": len(attackers),
            "attacker_squares": sorted(_name(s) for s in attackers),
            "pawn_shield": shield,
            "zone": [_name(s) for s in zone],
            "heuristic": True,
        }
    return out


# Space / development

def space(board: chess.Board) -> dict:
    """Squares each side controls in the opponent's half (four ranks), each counted once."""
    out = {}
    for color in (chess.WHITE, chess.BLACK):
        target_ranks = range(4, 8) if color == chess.WHITE else range(0, 4)
        wanted = {chess.square(f, r) for f in range(8) for r in target_ranks}
        controlled: set[int] = set()
        for sq in chess.SQUARES:
            piece = board.piece_at(sq)
            if piece is None or piece.color != color:
                continue
            controlled |= set(board.attacks(sq)) & wanted
        out[color_name(color)] = len(controlled)
    return out


def development(board: chess.Board) -> dict:
    """Minors off their starting squares + castling (0-5)."""
    safety = king_safety(board)
    text = _text()
    out: dict[str, Any] = {"detail": {}}
    for color in (chess.WHITE, chess.BLACK):
        key = color_name(color)
        home = HOME_MINORS[color]
        minors = list(board.pieces(chess.KNIGHT, color)) + list(board.pieces(chess.BISHOP, color))
        moved = [sq for sq in minors if sq not in home]
        undeveloped = [_name(sq) for sq in sorted(minors) if sq in home]
        castled = safety[key].get("castled")
        out[key] = len(moved) + (1 if castled is True else 0)
        out["detail"][key] = {"minors_developed": len(moved), "undeveloped": undeveloped,
                              "castled": castled, "castled_text": text.castled(castled)}
    return out


# Hanging piece / worst piece

def _pinned_to_more(board: chess.Board, color: bool, from_sq: int, to_sq: int) -> bool:
    """Would capturing on `to_sq` leave the line of an enemy slider with a more valuable piece of `color` (not the
    king) behind `from_sq`? Taking the pinner itself or moving along the line keeps it covered."""
    piece = board.piece_at(from_sq)
    if piece is None:
        return False
    for slider in board.attackers(not color, from_sq):
        if board.piece_type_at(slider) not in (chess.BISHOP, chess.ROOK, chess.QUEEN):
            continue
        ray = chess.ray(slider, from_sq)
        probe = board.copy(stack=False)
        probe.remove_piece_at(from_sq)
        for behind in probe.attacks(slider) & ray:
            back = board.piece_at(behind)
            if (back is None or back.color != color or back.piece_type == chess.KING
                    or not chess.between(slider, behind) & chess.BB_SQUARES[from_sq]):
                continue
            # The relative-pin rule of `motifs.line_pieces`: the piece behind is worth more than the pinned one and at
            # least the slider.
            value = PIECE_VALUE[back.piece_type]
            if value > PIECE_VALUE[piece.piece_type] and value >= PIECE_VALUE[board.piece_type_at(slider)]:
                if to_sq != slider and not chess.between(slider, behind) & chess.BB_SQUARES[to_sq]:
                    return True
    return False


def _can_take(board: chess.Board, color: bool, from_sq: int, to_sq: int) -> bool:
    """Can the piece really capture on `to_sq`? A pinned piece cannot leave the pin line (Nxe4 by an Nd2 pinned by
    Bb4); for the side to move legality is checked directly. A piece pinned to a more valuable one (a knight in front
    of its queen) does not count either."""
    if _pinned_to_more(board, color, from_sq, to_sq):
        return False
    if board.turn == color:
        piece = board.piece_at(from_sq)
        promotion = (chess.QUEEN if piece is not None and piece.piece_type == chess.PAWN
                     and chess.square_rank(to_sq) in (0, 7) else None)
        return board.is_legal(chess.Move(from_sq, to_sq, promotion=promotion))
    return to_sq in board.pin(color, from_sq)


def hanging(board: chess.Board, color: bool | None = None) -> list[dict]:
    """Pieces with an attacker and no defender (no SEE: a cheap piece taking a defended one is not caught). Only
    attackers that can really capture count (`_can_take`)."""
    colors = (chess.WHITE, chess.BLACK) if color is None else (color,)
    text = _text()
    out = []
    for c in colors:
        for sq in chess.SQUARES:
            piece = board.piece_at(sq)
            if piece is None or piece.color != c or piece.piece_type == chess.KING:
                continue
            attackers = [a for a in board.attackers(not c, sq) if _can_take(board, not c, a, sq)]
            if not attackers:
                continue
            defenders = board.attackers(c, sq)
            if defenders:
                continue
            out.append({
                "square": _name(sq),
                "piece": text.piece(piece.piece_type),
                "piece_en": chess.piece_name(piece.piece_type),
                "label": _piece_label(board, sq),
                "color": color_name(c),
                "value": PIECE_VALUE[piece.piece_type],
                "attackers": sorted(_name(a) for a in attackers),
                "defenders": [],
                "method": "attacked_undefended",
            })
    out.sort(key=lambda h: -h["value"])
    return out


def worst_piece(board: chess.Board, color: bool) -> dict | None:
    """The minor or major piece with the lowest reachable squares ÷ theoretical maximum; a heuristic (no safe
    mobility), hence `"heuristic": True`."""
    worst = None
    text = _text()
    for piece_type in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        for sq in board.pieces(piece_type, color):
            moves = board.attacks(sq) & ~board.occupied_co[color]
            mobility = chess.popcount(int(moves))
            activity = mobility / MAX_MOBILITY[piece_type]
            blockers = [_name(s) for s in board.attacks(sq)
                        if board.piece_at(s) is not None and board.piece_at(s).color == color]
            entry = {
                "piece": _piece_label(board, sq),
                "square": _name(sq),
                "type": chess.piece_name(piece_type),
                "type_text": text.piece(piece_type),
                "mobility": mobility,
                "max_mobility": MAX_MOBILITY[piece_type],
                "activity": round(activity, 3),
                "blocked_by_own": blockers,
                "heuristic": True,
                "method": "attacks_minus_own_occupancy / theoretical_max",
                "reason": text.worst_reason(mobility, MAX_MOBILITY[piece_type], blockers),
            }
            if worst is None or activity < worst["activity"]:
                worst = entry
    return worst


# Putting it together

def phase_of(board: chess.Board, ply: int | None = None) -> str:
    """By the number of minor + major pieces (same rule as `scripts/testset/pick_positions.py`)."""
    majors_minors = sum(len(board.pieces(pt, c))
                        for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
                        for c in (chess.WHITE, chess.BLACK))
    if ply is None:
        ply = (board.fullmove_number - 1) * 2 + (0 if board.turn == chess.WHITE else 1)
    if majors_minors <= 6:
        return "endgame"
    if majors_minors <= 10 or ply > 24:
        return "middlegame"
    return "opening"


def features_now(board: chess.Board, my_color: bool, *, ply: int | None = None) -> dict:
    return {
        "my_color": color_name(my_color),
        "side_to_move": color_name(board.turn),
        "phase": phase_of(board, ply),
        "material": material_diff(board, my_color),
        "bishop_pair": bishop_pair(board),
        "pawns": pawn_structure(board),
        "king_safety": king_safety(board),
        "space": space(board),
        "development": development(board),
        "worst_piece": {"white": worst_piece(board, chess.WHITE),
                        "black": worst_piece(board, chess.BLACK)},
        "hanging": hanging(board),
    }


# delta: "best / played" pairs

def _mine(node: dict | None, my_color_key: str, default=None):
    if not isinstance(node, dict):
        return default
    return node.get(my_color_key, default)


def _extract(f: dict) -> dict[str, tuple[float, dict]]:
    """{item id: (comparison number, structured value)}, from the mover's view. No text here: the locale pack builds
    it (`core_text().delta_value`)."""
    me = f.get("my_color", "white")
    out: dict[str, tuple[float, dict]] = {}

    material = f.get("material") or {}
    out["material"] = (float(material.get("diff", 0)), {"diff": material.get("diff", 0)})

    pair = f.get("bishop_pair") or {}
    mine_pair = bool(pair.get(me))
    out["bishop_pair"] = (1.0 if mine_pair else 0.0, {"has": mine_pair})

    # No "pawn weaknesses" item: it counted something in 75% of positions, disagreed with `positional.py` and reads
    # as cause (`docs/POSITIONAL.md`).
    pawns = f.get("pawns") or {}
    passed = len(_mine(pawns.get("passed"), me, []) or [])
    out["passed_pawns"] = (float(passed), {"count": passed})

    safety = f.get("king_safety") or {}
    mine_ks = safety.get(me) or {}
    attackers = mine_ks.get("attackers_in_zone") or 0
    castled = mine_ks.get("castled")
    out["king_safety"] = (float(-attackers + (1 if castled is True else 0)),
                          {"attackers": attackers, "castled": castled})

    dev = f.get("development") or {}
    out["development"] = (float(dev.get(me) or 0), {"score": dev.get(me, 0)})
    return out


DELTA_FEATURES = ("material", "bishop_pair", "passed_pawns", "king_safety", "development")
"""Item keys of the best / played table, in fill order. Space, the least active piece and hanging pieces at the end of
a line are left out: on the audit corpus their differences were spread the same on bad moves as on moves that lost
nothing, so they never explained a move."""

DELTA_MIN = {"material": 1, "bishop_pair": 1, "passed_pawns": 1, "king_safety": 2, "development": 2}
"""Smallest difference that makes a row. King safety (pieces aimed at the king's squares) and development (0-5) move
by one with almost any move: a difference of 1 showed up on 36% / 37% of the moves that lost nothing, a difference of 2
on 3% / 4% of them."""

# Row weights (order of the rows kept).
DELTA_WEIGHT = {"material": 5.0, "king_safety": 3.0, "bishop_pair": 2.5, "passed_pawns": 1.5, "development": 1.0}


def _difference(key: str, best: tuple[float, dict], played: tuple[float, dict]) -> float:
    if key == "king_safety":
        return abs(best[1]["attackers"] - played[1]["attackers"])
    return abs(best[0] - played[0])


def delta(before_line: dict | None, after_line: dict | None, *, limit: int = 4) -> list[dict]:
    """The "best / played" table. `before_line`/`after_line` are `features_now` at the (quiet) end of the best / played
    line; `[]` when either is missing. Only rows whose difference reaches `DELTA_MIN`. `best`/`played` are mover-view
    texts with structured `*_data`, so the text can be re-rendered for the viewer."""
    if not before_line or not after_line:
        return []
    best = _extract(before_line)
    played = _extract(after_line)
    text = _text()
    rows = []
    for key in DELTA_FEATURES:
        if key not in best or key not in played:
            continue
        gap = _difference(key, best[key], played[key])
        if gap < DELTA_MIN[key]:
            continue
        b_data, p_data = best[key][1], played[key][1]
        rows.append((gap * DELTA_WEIGHT[key], {
            "feature": key,
            "feature_text": text.feature(key),
            "best": text.delta_value(key, b_data),
            "played": text.delta_value(key, p_data),
            "best_data": b_data,
            "played_data": p_data,
            "changed": True,
        }))
    rows.sort(key=lambda r: -r[0])
    return [row for _, row in rows[:limit]]


__all__ = [
    "PIECE_VALUE", "MAX_MOBILITY", "DELTA_FEATURES", "CASTLED_STATES",
    "material_diff", "bishop_pair", "pawn_structure", "king_safety", "space",
    "development", "hanging", "worst_piece", "phase_of", "features_now",
    "delta",
]

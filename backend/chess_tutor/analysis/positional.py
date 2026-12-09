"""Weaknesses and key squares of the current board, both sides, same rules (no engine). S = the side with the weakness
(`color`), E = the other; `rr` = rank from S's back rank. Items describe the board, never a move creating a weakness
(that would only repeat the engine-mistake baseline). Kinds and rules: `docs/POSITIONAL.md`; shape:
`docs/WEBAPP_CONTRACT.md`.
"""
from __future__ import annotations

from typing import Any

import chess

from .chessutil import color_name
from .see import VALUE as SEE_VALUE
from .see import material, swap
from .severity import DECIDED_PAWNS

KINDS = ("king_shelter", "passed_pawn", "outpost_piece", "weak_pawn", "rook_seventh")

PRIORITY = {kind: i for i, kind in enumerate(KINDS)}

MAX_ITEMS = 2

MINOR_NAMES = {chess.KNIGHT: "knight", chess.BISHOP: "bishop"}
HEAVY_NAMES = {chess.ROOK: "rook", chess.QUEEN: "queen"}


def rr(square: chess.Square, color: chess.Color) -> int:
    """Rank counted from `color`'s back rank (0 = back rank, 7 = the opponent's back rank)."""
    rank = chess.square_rank(square)
    return rank if color == chess.WHITE else 7 - rank


def _pawn_ranks(board: chess.Board, color: chess.Color) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    for sq in board.pieces(chess.PAWN, color):
        out.setdefault(chess.square_file(sq), []).append(rr(sq, color))
    return out


def is_passed(board: chess.Board, square: chess.Square, color: chess.Color) -> bool:
    f, mine = chess.square_file(square), rr(square, color)
    for enemy in board.pieces(chess.PAWN, not color):
        if abs(chess.square_file(enemy) - f) <= 1 and rr(enemy, color) > mine:
            return False
    return True


def is_backward(board: chess.Board, square: chess.Square, color: chess.Color) -> bool:
    """Backward pawn. With no own pawn on an adjacent file it is isolated, not backward."""
    f, mine = chess.square_file(square), rr(square, color)
    adjacent = [rr(p, color) for p in board.pieces(chess.PAWN, color) if abs(chess.square_file(p) - f) == 1]
    if not adjacent or any(a <= mine for a in adjacent):
        return False
    stop = square + (8 if color == chess.WHITE else -8)
    return 0 <= stop < 64 and bool(board.attackers_mask(not color, stop) & board.pieces_mask(chess.PAWN, not color))


def is_hole_for(board: chess.Board, square: chess.Square, beneficiary: chess.Color,
                owner_ranks: dict[int, list[int]] | None = None) -> bool:
    """Hole for `beneficiary`: no opponent pawn on it and none can ever attack it by advancing."""
    owner = not beneficiary
    piece = board.piece_at(square)
    if piece is not None and piece.piece_type == chess.PAWN and piece.color == owner:
        return False
    ranks = owner_ranks if owner_ranks is not None else _pawn_ranks(board, owner)
    f, rank_s = chess.square_file(square), rr(square, owner)
    return not any(r < rank_s for af in (f - 1, f + 1) for r in ranks.get(af, []))


def _light(square: chess.Square) -> bool:
    return bool(chess.BB_LIGHT_SQUARES & chess.BB_SQUARES[square])


def _relative_square(square: chess.Square, color: chess.Color) -> int:
    """Square index from that side's view, so ordering by it is colour-symmetric."""
    return square if color == chess.WHITE else chess.square_mirror(square)


def _weak_pawns(board: chess.Board, side: chess.Color) -> list[dict]:
    enemy = not side
    own = _pawn_ranks(board, side)
    enemy_heavy = board.pieces_mask(chess.ROOK, enemy) | board.pieces_mask(chess.QUEEN, enemy)
    out = []
    for sq in sorted(board.pieces(chess.PAWN, side)):
        if is_passed(board, sq, side):
            continue
        f, r = chess.square_file(sq), rr(sq, side)
        isolated = not own.get(f - 1) and not own.get(f + 1)
        doubled = len(own.get(f, [])) > 1
        if not (isolated or is_backward(board, sq, side)):
            continue
        unopposed = not any(chess.square_file(e) == f and rr(e, side) > r for e in board.pieces(chess.PAWN, enemy))
        if not (unopposed or (isolated and doubled)):
            continue
        attackers = board.attackers_mask(enemy, sq)
        if not attackers:
            continue
        # Only a rook or queen attacking directly along the file counts (a rook behind its own pawn does not).
        on_file = list(chess.scan_forward(attackers & enemy_heavy & chess.BB_FILES[f]))
        # With two, rook first, then the closer one, so flipped colours pick the same piece.
        heavy_sq = min(on_file, key=lambda h: (board.piece_type_at(h), abs(chess.square_rank(h) - chess.square_rank(sq)),
                                               rr(h, side)), default=None)
        out.append({
            "kind": "weak_pawn", "color": side, "square": sq,
            "type": "isolated" if isolated else "backward",
            "doubled": doubled,
            "attackers": chess.popcount(attackers),
            "defenders": chess.popcount(board.attackers_mask(side, sq)),
            "heavy_file": chess.FILE_NAMES[f] if heavy_sq is not None else None,
            "heavy_piece": HEAVY_NAMES[board.piece_type_at(heavy_sq)] if heavy_sq is not None else None,
            "heavy_square": heavy_sq,
        })
    return out


def _king_shelter(board: chess.Board, side: chess.Color) -> dict | None:
    enemy = not side
    king = board.king(side)
    if king is None or not board.pieces_mask(chess.QUEEN, enemy):
        return None
    kf, kr = chess.square_file(king), rr(king, side)
    if kr > 1 or kf in (3, 4, 5):
        return None
    own_pawns = list(board.pieces(chess.PAWN, side))
    all_pawns = board.pieces_mask(chess.PAWN, chess.WHITE) | board.pieces_mask(chess.PAWN, chess.BLACK)
    enemy_heavy = list(board.pieces(chess.ROOK, enemy)) + list(board.pieces(chess.QUEEN, enemy))
    damaged = 0
    heavy_files: list[dict] = []
    for f in (kf - 1, kf, kf + 1):
        if not 0 <= f <= 7:
            continue
        # King file: the shield is in front of the king; adjacent files count the king's rank too (Kh7 + g7).
        ranks = [rr(p, side) for p in own_pawns if chess.square_file(p) == f
                 and (rr(p, side) > kr if f == kf else rr(p, side) >= kr)]
        if any(1 <= r <= kr + 2 for r in ranks):
            continue
        damaged += 1
        if ranks:
            continue
        # No pawn of either side may stand between the rook/queen and the king's rank. Closest first (colour-symmetric).
        for hsq in sorted((h for h in enemy_heavy if chess.square_file(h) == f),
                          key=lambda h: (abs(chess.square_rank(h) - chess.square_rank(king)),
                                         board.piece_type_at(h), rr(h, side))):
            lo, hi = sorted((chess.square_rank(hsq), chess.square_rank(king)))
            if not any(all_pawns & chess.BB_SQUARES[chess.square(f, r)] for r in range(lo + 1, hi)):
                heavy_files.append({"file": chess.FILE_NAMES[f], "piece": HEAVY_NAMES[board.piece_type_at(hsq)],
                                    "square": hsq})
                break
    # Fianchetto colour hole: the g2/g7 (b2/b7) pawn has left, no own bishop of that colour, the opponent has one.
    home = chess.square(6 if kf >= 6 else 1, 1 if side == chess.WHITE else 6)
    colour = None
    if board.piece_at(home) != chess.Piece(chess.PAWN, side):
        light = _light(home)
        mine = any(_light(b) == light for b in board.pieces(chess.BISHOP, side))
        theirs = any(_light(b) == light for b in board.pieces(chess.BISHOP, enemy))
        if not mine and theirs:
            colour = "light" if light else "dark"
    if damaged < 2 and not heavy_files and colour is None:
        return None
    # Strongest file first (card and board marks use only the first): king file, queen, closer, file order.
    heavy_files.sort(key=lambda h: (h["file"] != chess.FILE_NAMES[kf], h["piece"] != "queen",
                                    abs(chess.square_rank(h["square"]) - chess.square_rank(king)), h["file"]))
    return {"kind": "king_shelter", "color": side, "square": king, "damaged": damaged,
            "files": [h["file"] for h in heavy_files], "heavy": heavy_files, "colour": colour}


def _passed_pawns(board: chess.Board, side: chess.Color) -> list[dict]:
    enemy = not side
    out = []
    for sq in sorted(board.pieces(chess.PAWN, enemy)):
        r = rr(sq, enemy)
        if r >= 5 and is_passed(board, sq, enemy):
            out.append({"kind": "passed_pawn", "color": side, "square": sq, "to_go": 7 - r})
    return out


def _outposts(board: chess.Board, side: chess.Color) -> list[dict]:
    enemy = not side
    own = _pawn_ranks(board, side)
    enemy_pawns = board.pieces_mask(chess.PAWN, enemy)
    out = []
    for piece_type in (chess.KNIGHT, chess.BISHOP):
        for sq in sorted(board.pieces(piece_type, enemy)):
            r, f = rr(sq, enemy), chess.square_file(sq)
            if r not in (3, 4, 5) or not 1 <= f <= 6:
                continue
            if not is_hole_for(board, sq, enemy, own):
                continue
            if not board.attackers_mask(enemy, sq) & enemy_pawns:
                continue
            out.append({"kind": "outpost_piece", "color": side, "square": sq,
                        "piece": MINOR_NAMES[piece_type], "rank": r + 1})
    return out


def _rooks_on_seventh(board: chess.Board, side: chess.Color) -> list[dict]:
    enemy = not side
    king = board.king(side)
    king_back = king is not None and rr(king, side) == 0
    out = []
    for sq in sorted(board.pieces(chess.ROOK, enemy)):
        if rr(sq, enemy) != 6:
            continue
        on_rank = sorted(p for p in board.pieces(chess.PAWN, side) if chess.square_rank(p) == chess.square_rank(sq))
        if not (king_back or on_rank):
            continue
        out.append({"kind": "rook_seventh", "color": side, "square": sq, "pawns_on_rank": len(on_rank),
                    "pawn_squares": on_rank, "king_back": king_back})
    return out


ASSET_KINDS = ("passed_pawn", "outpost_piece", "rook_seventh")
"""Kinds where an opponent piece benefits; not praised when that piece is about to be lost."""


def _can_win_now(board: chess.Board, square: chess.Square) -> bool:
    """Can the side to move win the piece on `square` now: a legal capture with (captured value - SEE recapture
    exchange) >= 2 (>= 1 for a pawn)."""
    target = board.piece_at(square)
    if target is None or target.color == board.turn:
        return False
    need = 1 if target.piece_type == chess.PAWN else 2
    for move in board.generate_legal_captures(to_mask=chess.BB_SQUARES[square]):
        after = board.copy(stack=False)
        after.push(move)
        if SEE_VALUE[target.piece_type] - swap(after, square, after.turn) >= need:
            return True
    return False


def detect(board: chess.Board) -> list[dict]:
    """All items of both sides before selection; [] on a finished board. Asset kinds are dropped when the side to move
    can win that piece now, so the card never calls a hanging rook an invader."""
    if board.is_game_over(claim_draw=False):
        return []
    items: list[dict] = []
    for side in (chess.WHITE, chess.BLACK):
        shelter = _king_shelter(board, side)
        if shelter:
            items.append(shelter)
        items += _passed_pawns(board, side)
        items += _outposts(board, side)
        items += _weak_pawns(board, side)
        items += _rooks_on_seventh(board, side)
    return [it for it in items
            if not (it["kind"] in ASSET_KINDS and it["color"] == board.turn and _can_win_now(board, it["square"]))]


def _advance(item: dict) -> int:
    """"More advanced piece": the outpost piece's rank; for a passed pawn, fewer squares left to promotion."""
    if item["kind"] == "outpost_piece":
        return item["rank"]
    if item["kind"] == "passed_pawn":
        return 7 - item["to_go"]
    return 0


def select(items: list[dict], *, decided: bool, viewer: chess.Color) -> list[dict]:
    """Items to show: none when decided; by KINDS order, viewer's own first; at most MAX_ITEMS, one weak pawn per side."""
    if decided:
        return []
    ranked = sorted(items, key=lambda it: (PRIORITY[it["kind"]], it["color"] != viewer,
                                           -it.get("attackers", 0), -_advance(it),
                                           _relative_square(it["square"], it["color"])))
    out: list[dict] = []
    weak_seen: set[bool] = set()
    for it in ranked:
        if it["kind"] == "weak_pawn":
            if it["color"] in weak_seen:
                continue
            weak_seen.add(it["color"])
        out.append(it)
        if len(out) == MAX_ITEMS:
            break
    return out


def is_decided(board: chess.Board, score: float | None) -> bool:
    """|eval| >= DECIDED_PAWNS (mate included); without an eval, |material diff|."""
    if isinstance(score, (int, float)):
        return abs(score) >= DECIDED_PAWNS
    return abs(material(board, chess.WHITE)) >= DECIDED_PAWNS


def _public(item: dict, viewer: chess.Color) -> dict:
    """Fact-sheet shape: squares by name; `color` plus the viewer-relative `owner`."""
    out: dict[str, Any] = {"kind": item["kind"], "owner": "me" if item["color"] == viewer else "opponent",
                           "color": color_name(item["color"]), "square": chess.square_name(item["square"])}
    kind = item["kind"]
    if kind == "weak_pawn":
        out.update({"type": item["type"], "doubled": item["doubled"], "attackers": item["attackers"],
                    "defenders": item["defenders"], "heavy_file": item["heavy_file"],
                    "heavy_piece": item["heavy_piece"],
                    "heavy_square": (chess.square_name(item["heavy_square"])
                                     if item["heavy_square"] is not None else None)})
    elif kind == "king_shelter":
        out.update({"damaged": item["damaged"], "files": list(item["files"]),
                    "heavy": [{"file": h["file"], "piece": h["piece"], "square": chess.square_name(h["square"])}
                              for h in item["heavy"]],
                    "colour": item["colour"]})
    elif kind == "passed_pawn":
        out["to_go"] = item["to_go"]
    elif kind == "outpost_piece":
        out.update({"piece": item["piece"], "rank": item["rank"]})
    elif kind == "rook_seventh":
        out.update({"pawns_on_rank": item["pawns_on_rank"],
                    "pawn_squares": [chess.square_name(s) for s in item["pawn_squares"]],
                    "king_back": item["king_back"]})
    return out


def positional_section(board: chess.Board, viewer: chess.Color, *, score: float | None = None,
                       basis: str = "after_played") -> dict:
    """The fact sheet's `positional` block. `score` (either side's view, only its absolute value is used) decides
    "decided"; without it material does. `basis`: "after_played" or "before"."""
    decided = is_decided(board, score)
    items = [_public(it, viewer) for it in select(detect(board), decided=decided, viewer=viewer)]
    return {"basis": basis, "viewer": color_name(viewer), "decided": decided,
            "game_over": board.is_game_over(claim_draw=False), "items": items, "none": not items}


__all__ = ["KINDS", "PRIORITY", "MAX_ITEMS", "rr", "is_passed", "is_backward", "is_hole_for", "detect", "select",
           "is_decided", "positional_section"]

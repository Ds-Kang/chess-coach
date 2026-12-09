"""Threat probe: what the opponent is trying to do now. Before my move: a null move (the opponent's best reply if I
pass); after my move: plain MultiPV 1 (a null move there would measure my threat). `gain` = score now - score after
passing; both must come from the same budget, so the fact sheet unrolls existing PVs with `threat_from_pv`
(`after_played` gain is exactly `judgement.drop`, `after_best` is 0). A line is a threat only when it is concrete
(`Threat.concrete`): it mates, or its first move captures, checks or attacks a piece and the line wins material that the
evaluation confirms; an evaluation gain alone (the free tempo of a pass, mostly in the opening) is not. `gain` is capped
at the scale's 10 points."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

import chess

from .cache import Analysis, analyse_cached
from .chessutil import PIECE_NAME_EN, PIECE_VALUE, pass_turn, pv_strings
from .engine_loop import Budget, EnginePool
from .motifs import ENGINE_MATE_MOVES, line_gain
from .severity import INACCURACY_PAWNS, MISTAKE_PAWNS, PAWN_CLAMP

THREAT_KINDS = ("capture", "mate", "fork", "infiltrate", "other")

THREAT_MIN_GAIN = INACCURACY_PAWNS
"""Losing less than this is not a threat (the judgement's inaccuracy threshold)."""

THREAT_PLIES = 4

THREAT_MIN_MATERIAL = PIECE_VALUE[chess.PAWN]
"""Material (pawns) the line must win, still won at the end of its window (`motifs.line_gain` with `pending`)."""

THREAT_MATERIAL_LOSS = MISTAKE_PAWNS
"""Eval loss that confirms won material: below a mistake the material is compensated or comes back."""


@dataclass(frozen=True)
class Threat:
    """One threat; `moves_san[0]` is the threat move, the rest shows why. `moves_uci` draws the arrows."""

    moves_san: list[str]
    moves_uci: list[str]
    gain: float
    kind: str
    targets: list[str] = field(default_factory=list)
    captured_piece: str | None = None
    probe: str = "null_move"
    from_square: str | None = None
    to_square: str | None = None
    material: int | None = None        # the threatening side's material gain on the line (`motifs.line_gain`)
    mate_in: int | None = None         # the engine's mate distance for the threatening side (moves)
    active: bool = True                # the threat move captures, checks, promotes or attacks a piece (castling never)

    @property
    def mates(self) -> bool:
        """The line mates within the shown plies, or the engine mates within `ENGINE_MATE_MOVES`."""
        return self.kind == "mate" or (self.mate_in is not None and 0 < self.mate_in <= ENGINE_MATE_MOVES)

    @property
    def concrete(self) -> bool:
        """The line `mates`, or the threat move is `active` and the line wins at least `THREAT_MIN_MATERIAL` that the
        evaluation loss confirms (`THREAT_MATERIAL_LOSS`)."""
        if self.mates:
            return True
        return (self.active and self.material is not None and self.material >= THREAT_MIN_MATERIAL
                and self.gain >= THREAT_MATERIAL_LOSS)

    @property
    def first_san(self) -> str | None:
        return self.moves_san[0] if self.moves_san else None

    @property
    def first_uci(self) -> str | None:
        return self.moves_uci[0] if self.moves_uci else None

    def to_dict(self) -> dict:
        return {
            "opp_best_if_null": list(self.moves_san),   # same as moves_san; the established field name
            "moves_san": list(self.moves_san),
            "moves_uci": list(self.moves_uci),
            "gain": round(self.gain, 2),
            "kind": self.kind,
            "targets": list(self.targets),
            "captured_piece": self.captured_piece,
            "probe": self.probe,
            "from": self.from_square,
            "to": self.to_square,
            "material": self.material,
            "concrete": self.concrete,
        }


def same_threat(a: Threat | None, b: Threat | None) -> bool:
    """Do two probes point at the same threat: the same move, or the same kind going to the same square or hitting
    exactly the same targets (one overlapping target is not enough)."""
    if a is None or b is None:
        return False
    if a.first_uci and a.first_uci == b.first_uci:
        return True
    if a.kind != b.kind:
        return False
    if a.to_square and a.to_square == b.to_square:
        return True
    return bool(a.targets) and set(a.targets) == set(b.targets)


def classify_threat(board: chess.Board, pv: Sequence[chess.Move]) -> tuple[str, list[str], str | None]:
    """Kind, target squares and captured piece of the threat move `pv[0]`; `board` is the position just before it."""
    if not pv:
        return "other", [], None
    move = pv[0]
    if move not in board.legal_moves:
        return "other", [], None

    captured = None
    if board.is_capture(move):
        victim = board.piece_at(move.to_square)
        if victim is None and board.is_en_passant(move):
            captured = PIECE_NAME_EN[chess.PAWN]
        elif victim is not None:
            captured = PIECE_NAME_EN[victim.piece_type]

    after = board.copy(stack=False)
    after.push(move)

    # Mate first, only when the threatened side is mated within the line (not the threatening side).
    threatened = not board.turn
    probe = after.copy(stack=False)
    for nxt in list(pv)[1:THREAT_PLIES]:
        if probe.is_checkmate() or nxt not in probe.legal_moves:
            break
        probe.push(nxt)
    if probe.is_checkmate() and probe.turn == threatened:
        return "mate", [chess.square_name(move.to_square)], captured

    mover = after.piece_at(move.to_square)
    targets: list[str] = []
    if mover is not None:
        for sq in after.attacks(move.to_square):
            piece = after.piece_at(sq)
            if piece is not None and piece.color != mover.color and piece.piece_type != chess.PAWN:
                targets.append(chess.square_name(sq))
    if captured is not None:
        return "capture", [chess.square_name(move.to_square)] + targets, captured

    # Fork: the moved piece attacks two or more enemy pieces worth at least as much as it (or the king).
    forked = []
    if mover is not None:
        for sq in after.attacks(move.to_square):
            piece = after.piece_at(sq)
            if piece is None or piece.color == mover.color:
                continue
            if piece.piece_type == chess.KING or PIECE_VALUE[piece.piece_type] >= PIECE_VALUE[mover.piece_type]:
                forked.append(chess.square_name(sq))
    if len(forked) >= 2:
        return "fork", forked, captured

    # Infiltration: a rook, queen or knight reaches the last two ranks of the opponent's camp.
    if mover is not None and mover.piece_type in (chess.ROOK, chess.QUEEN, chess.KNIGHT):
        rank = chess.square_rank(move.to_square)
        deep = rank >= 6 if mover.color == chess.WHITE else rank <= 1
        if deep:
            return "infiltrate", targets or [chess.square_name(move.to_square)], captured

    return "other", targets, captured


def threatener_mate(mate: int | None) -> int | None:
    """The threatening side's mate distance from a score in the threatened side's view (`Line.mate`), else None."""
    return -mate if mate is not None and mate < 0 else None


def _threat_from_analysis(board: chess.Board,
                          analysis: Analysis,
                          gain: float,
                          probe: str,
                          plies: int) -> Threat | None:
    best = analysis.best
    if best is None or not best.pv_uci:
        return None
    return threat_from_pv(board, best.pv_uci, gain, probe=probe, plies=plies, mate_in=threatener_mate(best.mate))


def threat_from_pv(board: chess.Board,
                   pv_uci: Sequence[str],
                   gain: float,
                   *,
                   probe: str = "opponent_best",
                   plies: int = THREAT_PLIES,
                   mate_in: int | None = None) -> Threat | None:
    """Unroll a threat from an existing engine line (no search); `pv_uci[0]` is the threat move and `board` has the
    threatening side to move. `mate_in`: the engine's mate distance for the threatening side (`threatener_mate`)."""
    try:
        pv = [chess.Move.from_uci(u) for u in pv_uci]
    except ValueError:
        return None
    if not pv:
        return None
    sans, ucis = pv_strings(board, pv, plies)
    if not sans:
        return None
    kind, targets, captured = classify_threat(board, pv)
    first = pv[0]
    attacked = [t for t in targets if t != chess.square_name(first.to_square)]
    active = not board.is_castling(first) and (board.is_capture(first) or board.gives_check(first)
                                               or first.promotion is not None or kind == "fork" or bool(attacked))
    return Threat(
        moves_san=sans, moves_uci=ucis, gain=round(min(gain, PAWN_CLAMP), 2), kind=kind,
        targets=targets, captured_piece=captured, probe=probe,
        from_square=chess.square_name(pv[0].from_square),
        to_square=chess.square_name(pv[0].to_square),
        material=line_gain(board, pv_uci, pending=True), mate_in=mate_in, active=active,
    )


def null_move_board(board: chess.Board) -> chess.Board | None:
    """A board with only the side to move switched; None in check or with no legal move. Rebuilt from the FEN so the
    null move is not left on the stack (UCI cannot send it)."""
    if board.is_check():
        return None
    nb = pass_turn(board)
    if not any(nb.legal_moves):
        return None
    return nb


async def null_move_threat(pool: EnginePool,
                           board: chess.Board,
                           budget: Budget,
                           *,
                           my_color: bool | None = None,
                           baseline_score: float | None = None,
                           min_gain: float = 0.0,
                           conn=None,
                           plies: int = THREAT_PLIES,
                           timeout: float | None = None) -> Threat | None:
    """What the opponent does if I pass once (`board`: me to move). None in check, with no legal move after the pass, or
    if `gain < min_gain`. `baseline_score` must be measured with the same `budget` (measured here if omitted)."""
    if board.is_check():
        return None
    color = board.turn if my_color is None else my_color

    nb = null_move_board(board)
    if nb is None:
        return None

    if baseline_score is None:
        base = await analyse_cached(pool, board, budget, color, conn=conn, timeout=timeout)
        if base.score is None:
            return None
        baseline_score = base.score

    after_pass = await analyse_cached(pool, nb, budget, color, conn=conn, timeout=timeout)
    if after_pass.score is None:
        return None

    gain = round(baseline_score - after_pass.score, 2)
    if gain < min_gain:
        return None
    return _threat_from_analysis(nb, after_pass, gain, "null_move", plies)


__all__ = [
    "Threat", "THREAT_KINDS", "THREAT_PLIES", "THREAT_MIN_GAIN", "THREAT_MIN_MATERIAL", "THREAT_MATERIAL_LOSS",
    "PIECE_NAME_EN", "null_move_board", "null_move_threat", "threat_from_pv", "threatener_mate",
    "classify_threat", "same_threat",
]

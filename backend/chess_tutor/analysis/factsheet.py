"""Fact sheet assembly (`factsheet/v1.5`). Scores are in pawns; arrays are never `null`; sections not computed
are `null` with their id in `coverage.not_computed` (the UI tells "none" from "not measured", and the LLM may only say
what is in the sheet). All engine calls go through `cache.analyse_cached()`."""
from __future__ import annotations

import asyncio
import time
from typing import Any, Sequence

import chess

from ..locales import core_text
from . import features as F
from . import motifs as MOT
from . import positional as POS
from .book import book_move, starts_standard
from .cache import Analysis, Line, analyse_cached, pos_key
from .chessutil import captured_square, color_name, moves_from_uci, walk
from .engine_loop import BUDGETS, Budget, EnginePool
from .gamefacts import MOVER, Terminal, allows_forced_draw, binds_allowed_draw_cap, board_terminal, capped_value
from .recommend import Recommendation, explanation_line, judged_recommendation, stale_flags
from .see import best_see_capture, capture_net, material
from .severity import BAD_LABELS, Judgement, judge_lines, ok_move_threshold
from .threats import THREAT_MIN_GAIN, Threat, null_move_threat, same_threat, threat_from_pv, threatener_mate

SCHEMA = "factsheet/v1.5"

DELTA_PLIES = 4

QUIET_MAX_PLIES = 12
"""Furthest ply a line is followed to reach a quiet position (`walk_quiet`)."""

PLAN_PLIES = 10

# Sections not computed in this scope (`docs/WEBAPP_CONTRACT.md` section 5).
NOT_COMPUTED = (
    "principles",
    "notes",
    "context.structure_types",
    "context.opening.wikibooks_key",
    # No static fork list (mostly false signals); forks appear in `tactics.refutation`/`missed` when they win material.
    "tactics.forks_available",
    "depth_width.detected_at_depth",
    "features.after_best_line.advanced",
    "features.after_played_line.advanced",
)


# Section builders

def engine_plan(board_before: chess.Board, best_pv: Sequence[chess.Move], my_color: bool) -> dict:
    """My plan in the best line, no engine calls: `maneuvers` (a piece moved 2+ times; drawn as blue dashed
    polylines), `trades` (I capture, the opponent recaptures there), `pawn_breaks`, `castling`."""
    probe = board_before.copy(stack=False)
    routes: dict[int, dict] = {}
    finished: list[dict] = []
    maneuvers: list[dict] = []
    trades: list[str] = []
    breaks: list[str] = []
    castling: str | None = None

    moves = list(best_pv)[:PLAN_PLIES]
    for i, move in enumerate(moves):
        if move not in probe.legal_moves:
            break
        mover = probe.piece_at(move.from_square)
        san = probe.san(move)
        is_mine = probe.turn == my_color
        is_capture = probe.is_capture(move)

        if is_mine and mover is not None:
            if mover.piece_type == chess.PAWN and (
                    is_capture or bool(probe.attackers(not my_color, move.to_square)
                                       & probe.pieces(chess.PAWN, not my_color))):
                breaks.append(san)
            if probe.is_castling(move) and castling is None:
                castling = san
            entry = routes.pop(move.from_square, None)
            if entry is None:
                entry = {"piece": mover.symbol().upper(), "route": [chess.square_name(move.from_square)]}
            entry["route"].append(chess.square_name(move.to_square))
            if move.promotion:
                # A promotion starts a new route for the new piece.
                finished.append(entry)
                entry = {"piece": chess.piece_symbol(move.promotion).upper(),
                         "route": [chess.square_name(move.to_square)]}
            routes[move.to_square] = entry
            if is_capture and i + 1 < len(moves):
                nxt = moves[i + 1]
                if nxt.to_square == move.to_square:
                    trades.append(san)
        probe.push(move)

    for entry in finished + list(routes.values()):
        if len(entry["route"]) >= 3:
            maneuvers.append(entry)
    return {"maneuvers": maneuvers, "trades": trades, "pawn_breaks": breaks, "castling": castling}


def _quiet(board: chess.Board, next_move: chess.Move | None) -> bool:
    """No exchange or check in progress: the side to move is not in check and the line's next move is not a capture or
    a promotion. Where the line ends (`next_move` None) the side to move must have no capture that wins material, so a
    line cut right after Qxd3 (cxd3 not in it) is not quiet."""
    if board.is_check():
        return False
    if next_move is None:
        return best_see_capture(board) == 0
    return not (board.is_capture(next_move) or next_move.promotion)


def walk_quiet(board: chess.Board, moves: Sequence[chess.Move], plies: int,
               limit: int = QUIET_MAX_PLIES) -> tuple[chess.Board, int, bool]:
    """`chessutil.walk` that goes on past `plies` until the line reaches a quiet position (`_quiet`), at most `limit`
    plies, so a comparison never stops between a capture and its recapture. The flag says whether it got there."""
    probe, followed = walk(board, moves, plies)
    rest = list(moves)
    while True:
        move = rest[followed] if followed < len(rest) and rest[followed] in probe.legal_moves else None
        if _quiet(probe, move):
            return probe, followed, True
        if move is None or followed >= limit:
            return probe, followed, False
        probe.push(move)
        followed += 1


def revealed_depth(board_before: chess.Board,
                   played_move: chess.Move,
                   refutation: Sequence[chess.Move],
                   my_color: bool) -> int | None:
    """Refutation ply (1 = the opponent's reply) from which the mover stays 1+ point below the material before the move
    until the line's quiet end (`walk_quiet` from that ply), else None: a recapture that only finishes the played move's
    own exchange is not a loss."""
    if played_move not in board_before.legal_moves:
        return None
    start = material(board_before, my_color)
    probe = board_before.copy(stack=False)
    probe.push(played_move)
    line = list(refutation)[:QUIET_MAX_PLIES]
    deficits: list[bool] = []
    for i, move in enumerate(line):
        if move not in probe.legal_moves:
            break
        probe.push(move)
        nxt = line[i + 1] if i + 1 < len(line) else None
        quiet = _quiet(probe, nxt)
        value = material(probe, my_color)
        if nxt is None or nxt not in probe.legal_moves:
            # The line ends here: what the side to move can still take back counts in the mover's favour.
            value = max(value, MOT.resolved(probe, my_color))
        deficits.append(value - start <= -1)
        if quiet and i + 1 >= DELTA_PLIES:
            break
    if not deficits or not deficits[-1]:
        return None
    first = len(deficits)
    while first > 1 and deficits[first - 2]:
        first -= 1
    return first


def _judged_bad(judgement: Judgement | None) -> bool:
    """A move that lost something: a bad label outside the best set."""
    return judgement is not None and judgement.label in BAD_LABELS and not judgement.in_best_set


def depth_width_section(base: Analysis,
                        board_before: chess.Board,
                        played_move: chess.Move | None,
                        refutation: Sequence[chess.Move],
                        my_color: bool,
                        judgement: Judgement | None) -> dict:
    """Width (number of decent moves) and revealed depth (bad moves only: nothing is lost otherwise)."""
    lines = base.multipv
    best_score = lines[0].score if lines else None
    width = 0
    if best_score is not None:
        floor = ok_move_threshold(best_score)
        width = sum(1 for line in lines if line.score >= floor)

    board_after_played = None
    if played_move is not None and played_move in board_before.legal_moves:
        board_after_played = board_before.copy(stack=False)
        board_after_played.push(played_move)

    forcing = False
    if board_after_played is not None and refutation:
        first = refutation[0]
        if first in board_after_played.legal_moves:
            forcing = bool(board_after_played.is_capture(first) or board_after_played.gives_check(first))

    revealed = None
    if board_after_played is not None and refutation and _judged_bad(judgement):
        revealed = revealed_depth(board_before, played_move, refutation, my_color)

    if judgement is not None and judgement.label in BAD_LABELS:
        klass = "tactical" if revealed is not None else "quiet"
    else:
        klass = "acceptable"

    return {
        "detected_at_depth": None,
        "revealed_depth_plies": revealed,
        "width_ok_moves": width,
        "refutation_forcing": forcing,
        "class": klass,
    }


def _played_entry(board_before: chess.Board,
                  played_move: chess.Move | None,
                  base: Analysis,
                  after_played: Analysis | None,
                  my_color: bool,
                  draw_rule: str | None = None,
                  cap_sides: Sequence[str] = ()) -> dict | None:
    """The played-move field. With `cap_sides` the evaluation fields carry the judgement's draw cap
    (`gamefacts.capped_value`)."""
    if played_move is None:
        return None
    if played_move not in board_before.legal_moves:
        return None
    san = board_before.san(played_move)
    rank = None
    for line in base.multipv:
        if line.uci == played_move.uci():
            rank = line.rank
            break
    entry: dict[str, Any] = {"san": san, "uci": played_move.uci(), "rank": rank,
                             "cp": None, "mate": None, "score": None,
                             "pv_san": [], "pv_uci": []}
    if rank is not None:
        line = base.multipv[rank - 1]
        entry.update({"cp": line.cp, "mate": line.mate, "score": round(line.score, 2),
                      "pv_san": list(line.pv_san), "pv_uci": list(line.pv_uci)})
    if after_played is not None and after_played.best is not None:
        best = after_played.best
        # The position after the move is the played move's evaluation (MultiPV 1).
        entry.update({"cp": best.cp, "mate": best.mate, "score": round(best.score, 2)})
        entry["refutation_san"] = list(best.pv_san)
        entry["refutation_uci"] = list(best.pv_uci)
    entry.setdefault("refutation_san", [])
    entry.setdefault("refutation_uci", [])
    if after_played is None:
        # A game-ending move has no engine evaluation; use the terminal score.
        board_after = board_before.copy(stack=False)
        board_after.push(played_move)
        terminal = board_terminal(board_after, draw_rule=draw_rule)
        if terminal is not None:
            entry.update({"cp": None, "mate": terminal.mate, "score": terminal.score_for(my_color)})
    elif cap_sides:
        # A draw the opponent can claim: keep the refutation line, align only the evaluation with the judgement.
        score, mate = capped_value(entry["score"] if entry["score"] is not None else 0.0, entry["mate"], cap_sides)
        if (score, mate) != (entry["score"], entry["mate"]):
            entry.update({"cp": None, "mate": mate, "score": score})
    return entry


def _ends_game(terminal: Terminal) -> dict:
    """`engine.played.ends_game`: how the played move ended the game."""
    winner = terminal.winner
    return {"kind": terminal.kind, "winner": None if winner is None else color_name(winner)}


def counterfactual_section(board_before: chess.Board,
                           move: chess.Move,
                           analysis_after: Analysis,
                           base: Analysis,
                           played_score: float | None = None) -> dict:
    """The answer to "what about X instead?" (pawns, mover's view)."""
    san = board_before.san(move) if move in board_before.legal_moves else move.uci()
    best = analysis_after.best
    score = best.score if best is not None else None
    best_score = base.score
    return {
        "move": {"san": san, "uci": move.uci()},
        "score": None if score is None else round(score, 2),
        "mate": best.mate if best is not None else None,
        "line_san": list(best.pv_san) if best else [],
        "line_uci": list(best.pv_uci) if best else [],
        "vs_best": None if (score is None or best_score is None) else round(best_score - score, 2),
        "vs_played": None if (score is None or played_score is None) else round(played_score - score, 2),
        "cached": bool(analysis_after.cached),
    }


TACTIC_LABELS = BAD_LABELS
"""Only bad judgements get refutation and missed tactics: decent, withheld and best-set moves are not at fault."""


def _mover_mate_in(line: Line | None, attacker_is_mover: bool) -> int | None:
    """`Line.mate` (mover's view) → the attacker's positive mate distance, None when the attacker is not mating."""
    if line is None or line.mate is None:
        return None
    value = line.mate if attacker_is_mover else -line.mate
    return value if value > 0 else None


def _motif_targets(motif: dict) -> dict[str, str]:
    return {sq: piece for sq, piece in zip(motif.get("target_squares") or [], motif.get("target_pieces") or [])
            if piece and piece.upper() != "K"}


def _best_line_loses_target(board_before: chess.Board, best_pv: Sequence[str], ref: dict) -> bool:
    """Does the opponent capture the refutation's target (same square and piece) within the best line? Kings ignored."""
    targets = _motif_targets(ref)
    if not targets:
        return False
    probe = board_before.copy(stack=False)
    for i, move in enumerate(moves_from_uci(best_pv)):
        if move not in probe.legal_moves:
            break
        if i % 2 == 1 and probe.is_capture(move):
            taken = probe.piece_at(move.to_square)
            name = chess.square_name(move.to_square)
            if taken is not None and targets.get(name) == taken.symbol():
                return True
        probe.push(move)
    return False


def _played_line_takes_target(board_before: chess.Board, played_move: chess.Move, refutation_pv: Sequence[str],
                              missed: dict) -> bool:
    """Did the played move already take the missed motif's target? A capture on a target square counts (any piece);
    else the mover must take the same piece on the same square within `motifs.WINDOW`. Kings ignored."""
    targets = _motif_targets(missed)
    if not targets:
        return False
    if board_before.is_capture(played_move):
        if chess.square_name(captured_square(board_before, played_move)) in targets:
            return True
    probe = board_before.copy(stack=False)
    for i, move in enumerate([played_move, *moves_from_uci(refutation_pv)]):
        if i >= MOT.WINDOW or move not in probe.legal_moves:
            break
        if i % 2 == 0 and probe.is_capture(move) and not probe.is_en_passant(move):
            taken = probe.piece_at(move.to_square)
            if taken is not None and targets.get(chess.square_name(move.to_square)) == taken.symbol():
                return True
        probe.push(move)
    return False


def review_hanging(board_before: chess.Board, played_move: chess.Move | None) -> list[dict]:
    """`tactics.hanging`: attacked and undefended pieces on the board the review shows, after the played move (the
    current board without one); none on a finished board. The piece that just captured is left out while the capture
    is an even or better trade (Bxf6 with gxf6 to come): the exchange is still going on, nothing hangs."""
    if played_move is None or played_move not in board_before.legal_moves:
        return [] if board_terminal(board_before) is not None else F.hanging(board_before)
    after = board_before.copy(stack=False)
    after.push(played_move)
    if board_terminal(after) is not None:
        return []
    items = F.hanging(after)
    if board_before.is_capture(played_move) and capture_net(board_before, played_move) >= 0:
        moved = chess.square_name(played_move.to_square)
        items = [h for h in items if h["square"] != moved]
    return items


FIRST_LINE = object()
"""Default of `tactics_section(best_line=...)`: MultiPV 1."""


def tactics_section(board_before: chess.Board,
                    my_color: bool,
                    base: Analysis,
                    played_move: chess.Move | None,
                    after_played: Analysis | None,
                    judgement: Judgement | None,
                    hanging: list,
                    best_line: Any = FIRST_LINE) -> dict:
    """No engine calls. `refutation`/`missed` are measured only for bad judgements outside the best set (else None);
    `pins` and `mate_threats` come from the current board. `best_line` defaults to MultiPV 1, which `style/deep.py`
    rows rely on (bump `STYLE_DEEP_VERSION` to change it)."""
    mover = color_name(my_color)
    pins = [{**pin, "against": "mover" if pin["pinned_color"] == mover else "opponent"}
            for pin in MOT.pins_on_board(board_before)]
    threats = [{**t, "by": "mover" if t["color"] == mover else "opponent"} for t in MOT.mate_threats(board_before)]
    out: dict[str, Any] = {"hanging": hanging, "refutation": None, "missed": None, "pins": pins,
                           "mate_threats": threats, "forks_available": None}

    if played_move is None or played_move not in board_before.legal_moves or judgement is None:
        return out
    if judgement.label not in TACTIC_LABELS or judgement.in_best_set:
        return out
    lines = base.multipv
    best = (lines[0] if lines else None) if best_line is FIRST_LINE else best_line
    best_pv = list(best.pv_uci) if best is not None else []
    board_after = board_before.copy(stack=False)
    board_after.push(played_move)
    reply = after_played.best if after_played is not None else None
    refutation_pv = list(reply.pv_uci) if reply is not None else []

    # Material gain of best vs played + refutation over the same window: a gap below 2 is not this move's fault.
    # Truncated PVs are not compared (the window can end mid-trade); their verdict stands without a gate.
    full = len(best_pv) >= MOT.WINDOW and 1 + len(refutation_pv) >= MOT.WINDOW
    best_gain = MOT.line_gain(board_before, best_pv) if full else None
    played_gain = MOT.line_gain(board_before, [played_move.uci(), *refutation_pv]) if full else None
    gap = None if best_gain is None or played_gain is None else best_gain - played_gain

    if refutation_pv:
        ref = MOT.explain_line(board_after, refutation_pv, mate_in=_mover_mate_in(reply, False),
                               before_played=board_before, played_uci=played_move.uci())
        if (ref is not None and ref["motif"] not in ("none", "mate", "back_rank_mate")
                and gap is not None and gap < MOT.MIN_GAIN):
            ref = {"motif": "none", "why": "not_the_difference", "gain": ref["gain"],
                   "line_plies": ref["line_plies"], "material_gap": gap}
        elif (ref is not None and ref["motif"] not in ("none", "mate", "back_rank_mate") and gap is None
              and best_pv and _best_line_loses_target(board_before, best_pv, ref)):
            # Even without a material comparison, losing the same piece on the same square in the best line clears it.
            ref = {"motif": "none", "why": "not_the_difference", "gain": ref["gain"],
                   "line_plies": ref["line_plies"], "lost_in_best_line": True}
        out["refutation"] = ref

    if best is not None and best_pv and best.uci != played_move.uci():
        missed = MOT.explain_line(board_before, best_pv, mate_in=_mover_mate_in(best, True))
        if (missed is not None and missed["motif"] not in ("none", "mate", "back_rank_mate")
                and gap is not None and gap < MOT.MIN_GAIN):
            missed = {"motif": "none", "why": "also_won_by_played", "gain": missed["gain"],
                      "line_plies": missed["line_plies"], "material_gap": gap}
        elif (missed is not None and missed["motif"] not in ("none", "mate", "back_rank_mate")
              and _played_line_takes_target(board_before, played_move, refutation_pv, missed)):
            missed = {"motif": "none", "why": "same_capture_played", "gain": missed["gain"],
                      "line_plies": missed["line_plies"]}
        out["missed"] = missed
    return out


def in_book_run(board_before: chess.Board) -> bool:
    """Whether every move before this one, from the start of the board's move stack, was a book move: the game is
    still in the run of theory moves the badge marks (`book.book_run`), not back in the book by another move order."""
    standard = starts_standard(board_before)
    probe = board_before.root()
    for move in board_before.move_stack:
        before = probe.copy(stack=False)
        probe.push(move)
        if book_move(before, probe, standard_start=standard) is None:
            return False
    return True


def _draw_allowing(board_before: chess.Board, lines: Sequence[Line], depth: int = 0) -> list[str]:
    """UCIs of MultiPV moves after which the opponent can claim a draw, also through up to `depth` replies of ours that
    are the only legal move (`gamefacts.allows_forced_draw`); repetition is visible only through `board_before`'s move
    stack."""
    out: list[str] = []
    for line in lines:
        try:
            move = chess.Move.from_uci(line.uci)
        except (TypeError, ValueError):
            continue
        if allows_forced_draw(board_before, move, depth):
            out.append(line.uci)
    return out


def recommendation_for(board_before: chess.Board, lines: Sequence[Line], played_move: chess.Move | None,
                       judgement: Judgement | None, draw_depth: int = 0) -> tuple[Recommendation, list[dict], list[str]]:
    """The recommended move, decent alternatives and draw-allowing moves (`recommend`). A game ply's sheet is the
    position before the move, so never finished; only free-analysis and variation boards can be."""
    capped = judgement is not None and judgement.allowed_draw is not None
    blocked = _draw_allowing(board_before, lines, draw_depth) if capped else []
    played_uci = played_move.uci() if played_move is not None and played_move in board_before.legal_moves else None
    rec, alts = judged_recommendation(lines, judgement.to_dict() if judgement is not None else None,
                                      played_uci=played_uci, blocked=blocked,
                                      terminal=board_terminal(board_before) is not None)
    return rec, alts, blocked


def _positional_block(board_before: chess.Board, board_after_played: chess.Board | None, my_color: bool,
                      viewer_color: Any, base: Analysis, after_played: Analysis | None,
                      draw_rule: str | None = None, cap_sides: Sequence[str] = ()) -> dict:
    """The board examined is the one the review board shows: after the played move if any, else the current one.
    `owner` is relative to the game owner (`viewer_color`), else the mover. The decided gate uses that board's
    evaluation (finished boards: ±10/0 as in the judgement), else material."""
    viewer = (viewer_color == "white") if viewer_color in ("white", "black") else my_color
    if board_after_played is not None:
        score = None
        if after_played is not None and after_played.best is not None:
            score = after_played.score
            if cap_sides:
                score = capped_value(score, None, cap_sides)[0]      # draw cap, as in the judgement
        else:
            terminal = board_terminal(board_after_played, draw_rule=draw_rule)
            score = None if terminal is None else terminal.score_for(my_color)
        return POS.positional_section(board_after_played, viewer, score=score, basis="after_played")
    score = base.score if base.multipv else None
    return POS.positional_section(board_before, viewer, score=score, basis="before")


# Main builder

def build_factsheet(*,
                    board_before: chess.Board,
                    my_color: bool,
                    base: Analysis,
                    played_move: chess.Move | None = None,
                    after_played: Analysis | None = None,
                    judgement: Judgement | None = None,
                    threats: dict[str, Threat | None] | None = None,
                    context: dict | None = None,
                    counterfactual: dict | None = None,
                    delta_plies: int = DELTA_PLIES,
                    budget: Budget | None = None) -> dict:
    """No engine calls; assembles `Analysis` results. `threats` is `{"before_my_move"|"after_best"|"after_played":
    Threat|None}`."""
    not_computed = list(NOT_COMPUTED)
    lines: list[Line] = base.multipv
    ctx = dict(context or {})
    # The "best line" (comparison, plan, missed tactics) is the recommended move's line, else the played move's if
    # nothing is better, else none (draw spots).
    rec, alts, blocked = recommendation_for(board_before, lines, played_move, judgement,
                                            int(ctx.get("allowed_draw_depth") or 0))
    best_line = explanation_line(lines, rec, played_move.uci() if played_move is not None else None)

    best_pv = moves_from_uci(best_line.pv_uci) if best_line else []
    played_pv: list[chess.Move] = []
    if played_move is not None:
        played_pv = [played_move]
        if after_played is not None and after_played.best is not None:
            played_pv += moves_from_uci(after_played.best.pv_uci)

    board_best, plies_best, quiet_best = walk_quiet(board_before, best_pv, delta_plies)
    board_played, plies_played, quiet_played = walk_quiet(board_before, played_pv, delta_plies)
    board_after_played = None
    if played_move is not None and played_move in board_before.legal_moves:
        board_after_played = board_before.copy(stack=False)
        board_after_played.push(played_move)
    # A claimed draw on the game's last move (`api/deps.node_from_row`) finishes the position: 0.0, like stalemate.
    draw_rule = ctx.get("claimed_draw")
    # The played move ended the game: the sheet keeps the result and the judgement, not facts about play going on.
    ended = (board_terminal(board_after_played, draw_rule=draw_rule)
             if board_after_played is not None else None)
    if ended is not None:
        alts = []
        threats = {}

    now = F.features_now(board_before, my_color)

    after_best_line = None
    if plies_best >= 1:
        after_best_line = F.features_now(board_best, my_color)
        after_best_line["advanced"] = None
    else:
        not_computed.append("features.after_best_line")

    after_played_line = None
    if plies_played >= 1:
        after_played_line = F.features_now(board_played, my_color)
        after_played_line["advanced"] = None
    else:
        not_computed.append("features.after_played_line")

    # Only a move that lost something has a difference to explain, and only two quiet positions can be compared. A line
    # that mates decides the comparison: material and position at its quiet point say nothing then.
    finished = board_terminal(board_after_played) if board_after_played is not None else None
    mating = ((best_line is not None and best_line.mate is not None)
              or (after_played is not None and after_played.best is not None and after_played.best.mate is not None)
              or (finished is not None and finished.mate == 0))
    delta_rows: list[dict] = []
    if (ended is None and _judged_bad(judgement) and not mating and quiet_best and quiet_played
            and after_best_line and after_played_line):
        delta_rows = F.delta(after_best_line, after_played_line)
    else:
        not_computed.append("features.delta")

    # An allowed draw capped the after-move score at 0.0; the evaluation fields carry the same caps as the judgement.
    capped = judgement is not None and judgement.allowed_draw is not None
    cap_sides = tuple(dict.fromkeys([*(ctx.get("cap_after") or ()), *((MOVER,) if capped else ())]))
    played = _played_entry(board_before, played_move, base, after_played, my_color, draw_rule, cap_sides)
    if played is not None and ended is not None:
        played["ends_game"] = _ends_game(ended)
    refutation = moves_from_uci(played["refutation_uci"]) if played else []

    engine_section = {
        "id": "stockfish",
        "engine_id": base.engine_id,
        "budget": base.budget,
        "budget_key": base.budget_key,
        "limit": ({"nodes": budget.nodes, "depth": budget.depth,
                   "time_s": budget.time_s, "multipv": budget.multipv}
                  if budget is not None else
                  {"nodes": None, "depth": base.depth, "time_s": None, "multipv": len(lines)}),
        "depth": base.depth,
        "seldepth": base.seldepth,
        "nodes": base.nodes,
        "time_ms": base.time_ms,
        "exact": bool(base.exact),
        "cached": bool(base.cached),
        "multipv": [{**line.to_dict(), **({"stale": True} if old else {})}
                    for line, old in zip(lines, stale_flags(lines))],
        "played": played,
        "judgement": judgement.to_dict() if judgement is not None else None,
        # The only move the screen calls "best" (None with `no_recommendation`); `alternatives` are "also fine".
        "recommended": rec.to_dict(),
        "no_recommendation": rec.none_reason,
        "alternatives": alts,
    }
    if judgement is None:
        not_computed.append("engine.judgement")
    elif engine_section["judgement"].get("book") is not None:
        # The book rule grades by position (transpositions count); the screen calls it theory only within the run.
        engine_section["judgement"]["book_run"] = in_book_run(board_before)
    if capped:
        # MultiPV moves that allow the same draw; the recommendation and alternatives already exclude them.
        engine_section["draw_allowing"] = blocked

    # Threats reported as fact:
    # - `before_my_move`: only when passing once loses THREAT_MIN_GAIN or more and the line is concrete (it mates or
    #   wins material, `Threat.concrete`), else None. A free tempo is not a threat. When the mover can win material
    #   now (a recapture, a piece left hanging), the pass gives that up too, so the threat must mate or win more.
    # - `what_best_prevents`: the opponent's best reply after the best move is a different threat that loses less.
    # - `still_there_after_played`: the same threat after the played move, and it really loses THREAT_MIN_GAIN or more.
    threats = threats or {}
    before_threat = threats.get("before_my_move")
    if before_threat is not None and (
            before_threat.gain < THREAT_MIN_GAIN or not before_threat.concrete
            or (not before_threat.mates
                and (before_threat.material or 0) <= best_see_capture(board_before.copy(stack=False)))):
        before_threat = None
    after_best_threat = threats.get("after_best")
    after_played_threat = threats.get("after_played")
    what_best_prevents = None
    # A best move with the threat's own SAN (h5 against ...h5) would read as stopping itself.
    if (before_threat is not None and after_best_threat is not None
            and not same_threat(before_threat, after_best_threat)
            and after_best_threat.gain < THREAT_MIN_GAIN
            and before_threat.first_san != (best_line.san if best_line else None)):
        what_best_prevents = before_threat.first_san
    still_there = bool(same_threat(before_threat, after_played_threat)
                       and after_played_threat.gain >= THREAT_MIN_GAIN)
    threats_section = {
        "before_my_move": before_threat.to_dict() if before_threat else None,
        "after_best": after_best_threat.to_dict() if after_best_threat else None,
        "after_played": after_played_threat.to_dict() if after_played_threat else None,
        "what_best_prevents": what_best_prevents,
        "still_there_after_played": still_there,
    }
    for key in ("before_my_move", "after_best", "after_played"):
        if key not in threats:
            not_computed.append(f"threats.{key}")

    # A draw-allowing move's drop comes from the repetition claim, so its after-move line is not its refutation.
    tactics = tactics_section(board_before, my_color, base, played_move, None if capped else after_played,
                              judgement, review_hanging(board_before, played_move), best_line=best_line)
    tactics["hanging_basis"] = "after_played" if board_after_played is not None else "before"
    if ended is not None:
        tactics.update(hanging=[], pins=[], mate_threats=[])
    for key in ("refutation", "missed"):
        if tactics[key] is None:
            not_computed.append(f"tactics.{key}")

    positional = _positional_block(board_before, board_after_played, my_color, ctx.get("viewer_color"),
                                   base, after_played, draw_rule, cap_sides)
    if ended is not None:
        positional = {**positional, "game_over": True, "items": [], "none": True}
    depth_width = depth_width_section(base, board_before, played_move, refutation, my_color, judgement)
    if ended is not None:
        depth_width.update(revealed_depth_plies=None, width_ok_moves=None, refutation_forcing=False)

    opening = dict(ctx.get("opening") or {})
    opening.setdefault("eco", None)
    opening.setdefault("name", None)
    opening["wikibooks_key"] = None
    context_section = {
        "game_id": ctx.get("game_id"),
        "ply": ctx.get("ply"),
        "my_color": color_name(my_color),
        "side_to_move": color_name(board_before.turn),
        "fen": board_before.fen(),          # never shown on screen (no FEN outside /dev)
        "pos_key": pos_key(board_before),
        "phase": ctx.get("phase") or now["phase"],
        "opening": opening,
        "structure_types": None,
        "clock": ctx.get("clock") or {"my_remaining_s": None, "spent_on_move_s": None,
                                      "time_class": ctx.get("time_class")},
        "url": ctx.get("url"),
        # `my_color` is the side making the move, not the screen's person (a Black owner viewing a White move would
        # read "my move e4"); the locale's `render.py` picks the person from `viewer_color`. Outside a game: None/True.
        "viewer_color": ctx.get("viewer_color"),
        "mover_is_viewer": ctx.get("mover_is_viewer", True),
        # Unknown owner colour: screen text says "evaluation for White" instead of "my evaluation".
        "viewer_known": ctx.get("viewer_known", True),
    }

    sheet = {
        "schema": SCHEMA,
        "context": context_section,
        "engine": engine_section,
        "threats": threats_section,
        "depth_width": depth_width,
        "features": {
            "now": now,
            "after_best_line": after_best_line,
            "after_played_line": after_played_line,
            "delta": delta_rows,
            "delta_info": {
                # `delta` stays an array; the followed length goes here.
                "plies_followed": {"best": plies_best, "played": plies_played},
                "quiet": {"best": quiet_best, "played": quiet_played},
                "requested_plies": delta_plies,
                "basis": core_text().delta_basis(),       # developer note
            },
        },
        "tactics": tactics,
        "positional": positional,
        "principles": None,
        "engine_plan": engine_plan(board_before, best_pv if ended is None else [], my_color),
        "notes": None,
        "counterfactual": counterfactual,
        "coverage": {
            "schema": SCHEMA,
            "not_computed": sorted(set(not_computed)),
            "engine_id": base.engine_id,
            "budget_key": base.budget_key,
            "exact": bool(base.exact),
            "generated_at": int(time.time()),
        },
    }
    if counterfactual is None:
        sheet["coverage"]["not_computed"] = sorted(set(sheet["coverage"]["not_computed"]) | {"counterfactual"})
    return sheet


# Entry point that also runs the engine

async def build_factsheet_async(pool: EnginePool,
                                board_before: chess.Board,
                                my_color: bool,
                                *,
                                played_move: chess.Move | None = None,
                                budget: Budget | None = None,
                                threat_budget: Budget | None = None,
                                context: dict | None = None,
                                conn=None,
                                with_threats: bool = True,
                                counterfactual_move: chess.Move | None = None,
                                delta_plies: int = DELTA_PLIES,
                                overlap_threats: bool = True) -> dict:
    """Fact sheet including the searches (all through the cache): base, after the played move (none if it ended the
    game), the null-move threat probe, optional counterfactual. Threats after the best/played move unfold existing PVs,
    so the `after_played` gain is exactly `judgement.drop`. After-played and the probe overlap only with an idle
    engine."""
    budget = budget or BUDGETS["chat"]
    threat_budget = threat_budget or BUDGETS["threat"]

    base = await analyse_cached(pool, board_before, budget, my_color, conn=conn)
    best_line = base.best
    score_before = base.score
    mate_before = best_line.mate if best_line else None
    # Draw caps of a game ended by a draw rule (`GameFacts.judge_rules`, through `api/deps.node_from_row`).
    cap_before = tuple((context or {}).get("cap_before") or ())
    cap_after = tuple((context or {}).get("cap_after") or ())
    if score_before is not None and cap_before:
        score_before, mate_before = capped_value(score_before, mate_before, cap_before)

    after_played = None
    board_after_played = None
    score_after = None
    mate_after = None
    judgement = None
    search_after_played = False
    # `claimed_draw` (last move) and `allowed_draw` (the move before) come from `api/deps.node_from_row`.
    draw_rule = (context or {}).get("claimed_draw")
    allowed_draw = (context or {}).get("allowed_draw")
    capped = False
    ended = False
    if played_move is not None and played_move in board_before.legal_moves:
        board_after_played = board_before.copy(stack=False)
        board_after_played.push(played_move)
        # A game-ending move has no engine PV or evaluation: mate ±10 / draw 0, as in `jobs/runner.py` (a claimed draw
        # too, with no search).
        terminal = board_terminal(board_after_played, draw_rule=draw_rule)
        score_after = None if terminal is None else terminal.score_for(my_color)
        mate_after = None if terminal is None else terminal.mate
        search_after_played = terminal is None
        ended = terminal is not None

    # The after-played search and the null-move probe are independent, so with an idle engine they start together
    # (same budgets and keys). Without one they run in order, so a queued probe does not jump ahead of the next move's
    # live stream (`_engine_free`).
    searches: dict[str, Any] = {}
    if search_after_played:
        searches["after_played"] = lambda: analyse_cached(
            pool, board_after_played, budget, my_color, conn=conn)
    if with_threats and not ended:
        searches["before_my_move"] = lambda: null_move_threat(
            pool, board_before, threat_budget, my_color=my_color,
            min_gain=THREAT_MIN_GAIN, conn=conn)
    found = await _run_searches(searches, together=overlap_threats and _engine_free(pool))

    if search_after_played:
        after_played = found["after_played"]
        score_after = after_played.score
        mate_after = after_played.best.mate if after_played.best is not None else None
        sides = set(cap_after) | ({MOVER} if allowed_draw else set())
        # A draw the opponent can claim: min(engine, 0.0) for the capped side, as in the base pass.
        capped = bool(allowed_draw) and binds_allowed_draw_cap(score_after)
        if sides:
            score_after, mate_after = capped_value(score_after, mate_after, sides)
    if board_after_played is not None and score_before is not None and score_after is not None:
        judgement = judge_lines(
            score_before, score_after, base.multipv,
            played_uci=played_move.uci(), played_san=board_before.san(played_move),
            mate_before=mate_before, mate_after=mate_after,
            # Opening theory moves have no inaccuracy threshold; the stack root is the game start.
            book=book_move(board_before, board_after_played, standard_start=starts_standard(board_before)),
            # A forced last move is judged like any other move (it made no choice).
            draw_rule=None if (context or {}).get("claim_forced") else draw_rule,
            allowed_draw=allowed_draw if capped else None,
        )

    threats: dict[str, Threat | None] = {}
    if with_threats and not ended:
        threats["before_my_move"] = found["before_my_move"]
        # "After the best move" uses the explanation line; not measured without one (draw spots).
        rec, _alts, _blocked = recommendation_for(board_before, base.multipv, played_move, judgement,
                                                  int((context or {}).get("allowed_draw_depth") or 0))
        explain = explanation_line(base.multipv, rec, played_move.uci() if played_move is not None else None)
        if explain is not None and score_before is not None:
            board_best = board_before.copy(stack=False)
            best_move = chess.Move.from_uci(explain.uci)
            if best_move in board_best.legal_moves:
                board_best.push(best_move)
                if board_terminal(board_best) is not None:
                    threats["after_best"] = None
                elif len(explain.pv_uci) >= 2:
                    # The second move is the opponent's best reply; for the top line the gain is 0.
                    threats["after_best"] = threat_from_pv(
                        board_best, explain.pv_uci[1:], score_before - explain.score,
                        mate_in=threatener_mate(explain.mate))
                # A one-move PV has no reply: left unset, so coverage records "not measured".
        if board_after_played is not None and score_before is not None:
            if board_terminal(board_after_played, draw_rule=draw_rule) is not None:
                threats["after_played"] = None
            elif after_played is not None and after_played.best is not None and after_played.score is not None:
                threats["after_played"] = threat_from_pv(
                    board_after_played, after_played.best.pv_uci, score_before - after_played.score,
                    mate_in=threatener_mate(after_played.best.mate))

    counterfactual = None
    if counterfactual_move is not None and counterfactual_move in board_before.legal_moves:
        probe = board_before.copy(stack=False)
        probe.push(counterfactual_move)
        cf_analysis = await analyse_cached(pool, probe, budget, my_color, conn=conn)
        counterfactual = counterfactual_section(
            board_before, counterfactual_move, cf_analysis, base,
            played_score=score_after)

    return build_factsheet(
        board_before=board_before, my_color=my_color, base=base,
        played_move=played_move, after_played=after_played, judgement=judgement,
        threats=threats, context=context, counterfactual=counterfactual,
        delta_plies=delta_plies, budget=budget,
    )


def _engine_free(pool: Any) -> bool:
    """Would a lease get an engine now? The chat pool shares its engines with the live stream; with both busy, queueing
    the probe would jump ahead of the next move's stream. `available` is read from another thread (a hint); a pool
    without `stats()` counts as idle."""
    stats = getattr(pool, "stats", None)
    if stats is None:
        return True
    try:
        return stats().available > 0
    except Exception:  # noqa: BLE001 - only a hint; overlap if it cannot be read
        return True


async def _run_searches(searches: dict[str, Any], *, together: bool) -> dict[str, Any]:
    """`{name: factory}` → `{name: result}`, concurrently with `together`. On failure or cancellation the rest are
    cancelled and awaited before raising, so no search keeps an engine or flight slot (route cancel relies on it)."""
    if not together or len(searches) < 2:
        return {name: await make() for name, make in searches.items()}
    tasks = {name: asyncio.ensure_future(make()) for name, make in searches.items()}
    try:
        await asyncio.gather(*tasks.values())
    except BaseException:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
        raise
    return {name: task.result() for name, task in tasks.items()}


__all__ = [
    "SCHEMA", "NOT_COMPUTED", "DELTA_PLIES", "PLAN_PLIES", "TACTIC_LABELS",
    "build_factsheet", "build_factsheet_async", "tactics_section",
    "engine_plan", "revealed_depth", "depth_width_section", "counterfactual_section",
]

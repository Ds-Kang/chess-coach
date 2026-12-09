"""Game facts: the one place that decides, per ply 0..n, whether the game ended and the value there
(`docs/INVARIANTS.md` L1, G3). Scores are pawns from the view in the name (`*_white`, `score_for(color)`); mate +-10,
draw 0.0. Effective value: a finished position is its result; when the last move ended in a claimed draw, the positions
from a side's last free choice to n-1 are capped at `min(engine, 0.0)` for that side (the draw cap); else the engine
value. A forced move (the only legal move) is never a choice: the cap of the side that allowed the draw starts at its
last move before the claim that had another legal move, and a forced claiming move caps the claimer the same way."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

import chess

from .chessutil import claimed_draw_rule, color_name, is_standard_start, replay
from .severity import PAWN_CLAMP

_BOARD_KINDS = {
    chess.Termination.CHECKMATE: "checkmate",
    chess.Termination.STALEMATE: "stalemate",
    chess.Termination.INSUFFICIENT_MATERIAL: "insufficient_material",
    chess.Termination.FIVEFOLD_REPETITION: "fivefold",
    chess.Termination.SEVENTYFIVE_MOVES: "seventyfive",
}

_CLAIMED_KINDS = {"repetition": "threefold", "fifty": "fifty"}

_KIND_RULE = {"fivefold": "repetition", "threefold": "repetition", "seventyfive": "fifty", "fifty": "fifty"}


@dataclass(frozen=True)
class Terminal:
    """`winner` None means a draw."""

    kind: str
    winner: chess.Color | None = None

    @property
    def draw_rule(self) -> str | None:
        return _KIND_RULE.get(self.kind)

    @property
    def mate(self) -> int | None:
        """`0` for mate on the board, else None; unsigned (the score says who won)."""
        return 0 if self.kind == "checkmate" else None

    def score_for(self, color: chess.Color) -> float:
        if self.winner is None:
            return 0.0
        return PAWN_CLAMP if self.winner == color else -PAWN_CLAMP

    @property
    def score_white(self) -> float:
        return self.score_for(chess.WHITE)

    @property
    def result(self) -> str:
        if self.winner is None:
            return "1/2-1/2"
        return "1-0" if self.winner == chess.WHITE else "0-1"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "winner": None if self.winner is None else color_name(self.winner),
                "result": self.result, "score_white": self.score_white, "mate": self.mate,
                "draw_rule": self.draw_rule}


def board_terminal(board: chess.Board, *, draw_rule: str | None = None) -> Terminal | None:
    """Is this board finished? Answers without the game record (variations, free-analysis FENs, engine lines); only
    `draw_rule` (from the game facts) adds a claimed draw. Game positions use `GameFacts.terminal_at`."""
    outcome = board.outcome(claim_draw=False)
    if outcome is not None:
        return Terminal(_BOARD_KINDS.get(outcome.termination, outcome.termination.name.lower()), outcome.winner)
    if draw_rule in _CLAIMED_KINDS:
        return Terminal(_CLAIMED_KINDS[draw_rule])
    return None


def allows_draw_claim(board: chess.Board, move: chess.Move) -> bool:
    """Does `move` let the opponent claim a draw (`can_claim_draw`)? False for an illegal move. Repetition is visible
    only through `board`'s move stack."""
    return allows_forced_draw(board, move)


def is_forced(board: chess.Board) -> bool:
    """Only one legal move: playing it is no choice."""
    return board.legal_moves.count() == 1


def allows_forced_draw(board: chess.Board, move: chess.Move, depth: int = 0) -> bool:
    """Does `move` let the opponent claim a draw, right away or after up to `depth` replies of ours that are each the
    only legal move? False for an illegal move. Repetition is visible only through `board`'s move stack."""
    if move not in board.legal_moves:
        return False
    probe = board.copy()
    probe.push(move)
    if probe.can_claim_draw():
        return True
    if depth <= 0:
        return False
    for reply in list(probe.legal_moves):
        probe.push(reply)
        ours = list(probe.legal_moves)
        found = len(ours) == 1 and allows_forced_draw(probe, ours[0], depth - 1)
        probe.pop()
        if found:
            return True
    return False


def allowed_draw_cap(score: float, mate: int | None) -> tuple[float, int | None]:
    """`min(score, 0.0)` for the side that allowed a claimed draw, in that side's view; a capped value (winning mates
    too) becomes `(0.0, None)`."""
    if score > 0.0:
        return 0.0, None
    return score, mate


def binds_allowed_draw_cap(score: float | None) -> bool:
    """True when `allowed_draw_cap` would change the value (score above 0)."""
    return score is not None and score > 0.0


def _flip_mate(mate: int | None) -> int | None:
    return None if mate is None else (mate if mate == 0 else -mate)


MOVER = "mover"
OPPONENT = "opponent"


def capped_value(score: float, mate: int | None, sides: Iterable[str]) -> tuple[float, int | None]:
    """`(score, mate)` in the mover's view with the draw cap of each side in `sides` (`"mover"` / `"opponent"`)
    applied; both sides capped is 0.0."""
    sides = set(sides)
    if MOVER in sides:
        score, mate = allowed_draw_cap(score, mate)
    if OPPONENT in sides:
        flipped, flipped_mate = allowed_draw_cap(-score, _flip_mate(mate))
        score, mate = -flipped + 0.0, _flip_mate(flipped_mate)
    return score, mate


@dataclass(frozen=True)
class GameFacts:
    """From `game_facts(row)`; `boards[k]` is the position after k moves."""

    boards: tuple[chess.Board, ...]
    """n+1 stackless boards (`chessutil.replay_plies`)."""
    moves: tuple[chess.Move, ...]
    complete: bool
    """False if the replay broke midway; the last ply is then not treated as finished."""
    final: Terminal | None
    caps: tuple[tuple[chess.Color, int], ...] = ()
    """`(side, first ply)` of each draw cap, the allowing side first; every cap runs to ply n-1 (`_draw_caps`)."""
    claimed: bool = False
    """The last move made the draw by choice (it was not the only legal move), so the claimed-draw rule judges it."""
    _board_terminals: dict[int, Terminal | None] = field(default_factory=dict, compare=False, repr=False)

    @property
    def n(self) -> int:
        return len(self.moves)

    @property
    def draw_rule(self) -> str | None:
        """`"repetition"`/`"fifty"` when the last move ended the game in such a draw."""
        return self.final.draw_rule if self.final is not None else None

    @property
    def draw_cap_ply(self) -> int | None:
        """First ply of the allowing side's draw cap: its last move before the claim that had another legal move (n−1
        unless that move was forced; 0 for a one-move game or when none was free)."""
        side = self.draw_cap_side
        return next((start for cap_side, start in self.caps if cap_side == side), None)

    @property
    def draw_cap_side(self) -> chess.Color | None:
        """The side that allowed the claimed draw: the opponent of the one who played the last move."""
        if not self.draw_rule or self.n < 1:
            return None
        return not self.boards[self.n - 1].turn

    def capped_sides(self, k: int) -> tuple[chess.Color, ...]:
        """Sides whose value at position k is capped at 0.0 (each cap covers its first ply to n-1)."""
        if k >= self.n or not self.draw_rule:
            return ()
        return tuple(side for side, start in self.caps if start <= k)

    @staticmethod
    def _relative(sides: Iterable[chess.Color], mover: chess.Color) -> tuple[str, ...]:
        return tuple(MOVER if side == mover else OPPONENT for side in sides)

    def draw_depth(self, ply: int) -> int:
        """At a cap's first ply: how many moves of that side between it and the draw were forced."""
        mover = self.mover(ply)
        last = self.n if mover == self.mover(self.n) else self.n - 1
        return max(0, (last - ply) // 2)

    def mover(self, ply: int) -> chess.Color:
        return self.boards[ply - 1].turn

    def terminal_at(self, k: int) -> Terminal | None:
        """Only the last ply knows claimed draws and fivefold repetition."""
        if k == self.n and self.final is not None:
            return self.final
        if k not in self._board_terminals:
            self._board_terminals[k] = board_terminal(self.boards[k])
        return self._board_terminals[k]

    def is_terminal(self, k: int) -> bool:
        return self.terminal_at(k) is not None

    def judge_rules(self, ply: int) -> dict[str, Any]:
        """Keywords for `runner.judge_played`: `draw_rule` for the last move (the game ended in that draw),
        `claim_forced` when that move was the only legal one (judged like any move, not by the claimed-draw rule),
        `allowed_draw` at the first ply of the mover's draw cap, and the sides (`"mover"`/`"opponent"`) whose cap
        applies to the score before (`cap_before`) and after (`cap_after`) the move. A move that claimed the draw by
        choice keeps the engine's score before it (the claimed-draw rule reads it)."""
        rule = self.draw_rule
        if not 1 <= ply <= self.n:
            return {"draw_rule": None, "claim_forced": False, "allowed_draw": None, "cap_before": (),
                    "cap_after": ()}
        mover = self.mover(ply)
        last = ply == self.n
        return {"draw_rule": rule if last else None,
                "claim_forced": bool(last and rule and not self.claimed),
                "allowed_draw": rule if (mover, ply) in self.caps else None,
                "cap_before": () if last and self.claimed else self._relative(self.capped_sides(ply - 1), mover),
                "cap_after": self._relative(self.capped_sides(ply), mover)}

    def effective_white(self, k: int, score_white: float | None,
                        mate_white: int | None = None) -> tuple[float, int | None] | None:
        """`(score, mate)` in pawns from White's view; None without an engine evaluation unless finished."""
        terminal = self.terminal_at(k)
        if terminal is not None:
            return terminal.score_white, terminal.mate
        if score_white is None:
            return None
        sides = self.capped_sides(k)
        if sides:
            return capped_value(score_white, mate_white, self._relative(sides, chess.WHITE))
        return score_white, mate_white

    def effective_for(self, k: int, color: chess.Color, score: float | None,
                      mate: int | None = None) -> tuple[float, int | None] | None:
        """`effective_white` from `color`'s view, in and out."""
        if color == chess.WHITE:
            return self.effective_white(k, score, mate)
        out = self.effective_white(k, None if score is None else -score, _flip_mate(mate))
        if out is None:
            return None
        return -out[0] + 0.0, _flip_mate(out[1])

    def to_dict(self, claimer_before: float | None = None) -> dict:
        """`facts` of `GET /games/{id}`, White's view. `claimer_before` (ply n's stored before-move score, claimer's
        view) adds `capped` and `score_white` to `draw_cap`, as in the startup rejudge; without it both are absent."""
        caps = [{"ply": start, "until": self.n - 1, "side": color_name(side), "rule": self.draw_rule}
                for side, start in self.caps]
        cap = caps[0] if caps else None
        if cap is not None and claimer_before is not None and self.claimed and cap["ply"] == self.n - 1:
            # Only a one-ply cap is read from ply n's before-move score (the claimer's engine view).
            capped = binds_allowed_draw_cap(-float(claimer_before))
            cap["capped"] = capped
            if capped:
                cap["score_white"] = 0.0
        return {"plies": self.n, "complete": self.complete,
                "final": None if self.final is None else {"ply": self.n, **self.final.to_dict()},
                "draw_cap": cap, "draw_caps": caps}


def game_facts(row: dict, plies: Iterable[Any] | None = None, start: chess.Board | None = None) -> GameFacts:
    """Game row → `GameFacts`; no engine or DB. `plies` and `start` are read from the row when omitted."""
    if plies is None or start is None:
        from ..importers import plies_of, start_board_of     # here to avoid a cycle with the import layer
        plies = plies_of(row) if plies is None else plies
        start = start_board_of(row) if start is None else start
    history_complete = is_standard_start(start)
    boards, moves, board, complete = replay(start, (item.uci for item in plies))
    final = None
    if complete and moves:
        rule = claimed_draw_rule(row.get("result"), row.get("termination"), board, history_complete=history_complete)
        final = board_terminal(board, draw_rule=rule)
    caps, claimed = _draw_caps(boards, final)
    return GameFacts(boards=tuple(boards), moves=tuple(moves), complete=complete, final=final, caps=caps,
                     claimed=claimed)


def _choice_ply(boards: list[chess.Board], ply: int) -> int:
    """`ply`, or the same side's ply two earlier while the move there was the only legal one; 0 when none was free."""
    while ply >= 1 and is_forced(boards[ply - 1]):
        ply -= 2
    return max(ply, 0)


def _draw_caps(boards: list[chess.Board], final: Terminal | None) -> tuple[tuple[tuple[chess.Color, int], ...], bool]:
    """`(caps, claimed)` for a game ended by a draw rule, else `((), False)`. The allowing side (the mover at n-1) is
    capped from its last free move; when the last move was forced, the claimer is capped from its last free move too
    instead of being judged by the claimed-draw rule."""
    n = len(boards) - 1
    if final is None or final.draw_rule is None or n < 1:
        return (), False
    claim = _choice_ply(boards, n)
    caps = [(not boards[n - 1].turn, _choice_ply(boards, n - 1))]
    if claim != n:
        caps.append((boards[n - 1].turn, claim))
    return tuple(caps), claim == n


__all__ = ["Terminal", "GameFacts", "game_facts", "board_terminal", "allowed_draw_cap",
           "allows_draw_claim", "allows_forced_draw", "capped_value", "is_forced", "MOVER", "OPPONENT",
           "binds_allowed_draw_cap"]

"""Fact sheet → line plans for the review card and the coach FACTS. Builds no sentences.

The locale pack (`locales/<tag>/render.py`) turns the plans into sentences.
- Sentence: `{"key", "params"}`; `SENTENCES` is the contract (`docs/I18N.md`). Params are JSON-safe: squares, SAN,
  counts, raw pawn scores, piece kinds (`"knight"`), sides (`"me"`/`"opponent"`).
- Line plan: sentence + `kind` + `squares` + `moves`, decided here so they are the same in any language.
- Sides are the viewer's. `mover` made the judged move; the sheet's `my_color` is the mover, switched once here.
- Plans hold no Korean; the sheet's Korean fields (`label_text`, `feature_text`, ...) are not read.
- Imports neither `locales/` nor `llm/` (`tests/test_card_select.py`), and only engine-free helpers (0.2 s promise).
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Sequence

import chess

from ..analysis.chessutil import PIECE_VALUE, pass_turn
from ..analysis.motifs import MOTIFS
from ..analysis.positional import ASSET_KINDS as POSITIONAL_ASSET_KINDS
from ..analysis.positional import KINDS as POSITIONAL_KINDS
from ..analysis.recommend import judged_recommendation, stale_flags
from ..analysis.severity import (
    BAD_LABELS,
    BEST_SET_NAMES,
    INACCURACY_PAWNS,
    tenths,
    draw_outcome,
    best_set_sans,
    in_best_set,
)

ME = "me"
OPPONENT = "opponent"
SIDES = (ME, OPPONENT)

THREAT_MIN_GAIN = INACCURACY_PAWNS
"""Minimum eval loss (pawns) to call something a threat; same as `analysis.threats.THREAT_MIN_GAIN`."""

_MOTIF_SET = frozenset(MOTIFS)

MOTIF_SEMANTIC = {"pin": "pin", "skewer": "pin", "pinned_defender": "pin"}
"""Motif → palette `semantic` key of the board arrow (`shared/viz_palette.json`); others use the role colour."""

PRINCIPLE_MOTIFS = ("hanging_moved_into_attack", "hanging_ignored_threat", "hanging_defender_moved_away",
                    "hanging_line_opened", "fork", "skewer", "pin", "pinned_defender", "overload", "back_rank_mate")
"""Refutation motifs that get a principle line; anything not listed falls through to other facts."""

_PRINCIPLE_SET = frozenset(PRINCIPLE_MOTIFS)

POSITIONAL_MIN_PLIES = 8
"""Only lines covering the whole window (8 plies = 4 moves) may say "nothing within 4 moves"; not cut PVs."""

DEEPER_DROP = 2.0
"""At or above this drop (blunder), say "the reason lies in a deeper line" instead of "the engine rates it worse"."""

CLAIM_MIN_DROP = 1.5
"""Minimum eval drop for the material tail ("— loses the queen"); below it material does not explain the result."""

POSITIONAL_MAX = 2

PIECE_VALUES = {chess.piece_name(pt): v for pt, v in PIECE_VALUE.items() if pt != chess.KING}
"""Piece values for the material tail. King and unknown pieces are 0."""

_NAMED_PIECES = {"knight": "knight", "bishop": "bishop", "rook": "rook", "queen": "queen"}
"""Pieces that weakness and key-square items name; any other value counts as unknown."""

_SHELTER_COLOURS = {"light": "light", "dark": "dark"}


# Sentence keys and params: the contract (`docs/I18N.md`); packs have one renderer per key.

SENTENCES: dict[str, tuple[str, ...]] = {
    # Honesty. `score`/`mate`: pre-move eval from the viewer's side (None if absent).
    "honesty.losing": ("score", "mate", "viewer_known"),
    "honesty.winning": ("leader", "score", "mate", "viewer_known"),
    "honesty.best_set": (),
    "honesty.near_book": ("low", "high", "drop", "bad"),
    "honesty.near": ("low", "high", "drop"),
    "honesty.near_same": ("drop",),
    "honesty.negative_drop": (),
    "honesty.small": ("drop",),
    "honesty.drop": ("label", "drop"),
    # Last move ended the game with a claimed draw. `outcome`: what that draw was for the mover (`draw_outcome`).
    "honesty.claimed_draw": ("rule", "who", "outcome", "score", "mate", "viewer_known"),
    # Move allowing the opponent's claimed draw. `who` is the mover.
    "honesty.allowed_draw": ("rule", "who", "score", "mate", "viewer_known"),
    "judgement.unjudged": ("mover", "san"),
    "judgement.winning": ("mover", "san"),
    "judgement.book": ("mover", "san", "opening"),
    "judgement.best_set": ("mover", "san", "engine_best", "noise"),
    "judgement.near": ("mover", "san", "drop", "low", "high", "opening"),
    "judgement.book_bad": ("mover", "san", "label", "badge", "drop", "opening"),
    "judgement.plain": ("mover", "san", "label", "badge", "drop"),
    "judgement.pending": ("mover", "san"),
    "why": ("parts",),
    "why.book_bad": ("san", "mover", "opening", "drop"),
    "why.book": ("san", "mover", "opening"),
    "why.book_engine_best": (),
    "why.book_engine_first": ("best",),
    "why.claimed_draw": ("san", "mover", "rule", "outcome"),
    "why.game_over": ("san", "mover", "kind"),
    "why.claimed_draw_avoid": ("mover", "best"),
    "why.allowed_draw": ("san", "mover", "rule", "drop"),
    "why.engine_best": ("san", "mover"),
    "why.also_good": ("names",),
    "why.prevented": ("mover", "threat"),
    "why.defused": ("mover", "threat"),
    "why.old_threat": (),
    "why.reply_clause": ("san", "mover", "reply", "clause"),
    "why.reply": ("san", "mover", "reply"),
    "why.many_good": ("mover", "names"),
    "why.best": ("mover", "best"),
    "why.in_best_set": ("san", "mover"),
    "why.ok_many": ("san", "mover", "names"),
    "why.ok": ("san", "mover", "best"),
    # Refutation motif sentences (the opponent refutes the played `san` with `move`)
    "refutation.moved_into_attack": ("san", "mover", "move", "target", "tail"),
    "refutation.ignored_threat": ("san", "mover", "move", "target", "tail"),
    "refutation.defender_moved_away": ("san", "mover", "move", "target", "tail"),
    "refutation.line_opened": ("san", "mover", "move", "target", "tail"),
    "refutation.motif": ("san", "mover", "pre", "body", "tail"),
    # Motif description (refutation body). `actor` is the side playing the key move; None mid-line.
    "motif_body.fork": ("actor", "move", "targets"),
    "motif_body.discovered_check": ("actor", "move", "double", "piece"),
    "motif_body.discovered_attack": ("actor", "move", "piece", "target"),
    "motif_body.pin": ("actor", "move", "piece", "target", "absolute", "behind"),
    "motif_body.pin_existing": ("actor", "move", "piece", "target", "absolute", "behind"),
    "motif_body.skewer": ("actor", "move", "front", "back"),
    "motif_body.pinned_defender": ("actor", "move", "guarded", "defender"),
    "motif_body.removal_of_defender": ("actor", "move", "guarded", "defender"),
    "motif_body.overload": ("actor", "move", "target"),
    "motif_body.recapture_allows_mate": ("actor", "move", "target"),
    "motif_body.trapped": ("actor", "move", "target"),
    "motif_body.hanging": ("actor", "move", "target"),
    "motif_body.loose_material": ("actor", "move"),
    "motif_body.promotion": ("actor", "move"),
    "motif_body.threatens_mate": ("actor", "move"),
    "motif_body.mate": ("actor", "move", "back_rank", "mate_in"),
    "motif_body.named": ("actor", "move", "motif"),
    "tail.lose_piece": ("mover", "piece"),
    "tail.lose_material": ("mover", "gain"),
    "tail.net_loss": ("mover", "gain"),
    "missed.single": ("mover", "best", "motif", "move", "later", "gain"),
    "missed.among_many": ("mover", "names", "best", "motif", "move", "later", "gain"),
    "gain.piece": ("piece",),
    "gain.material": ("gain",),
    # Threat target (noun phrase) and the "why" predicate
    "threat_what.capture": ("taken", "others"),
    "threat_what.fork": ("targets",),
    "threat_what.attack": ("targets",),
    "threat_clause.mate": (),
    "threat_clause.capture": ("actor", "taken", "others"),
    "threat_clause.fork": ("actor", "targets"),
    "threat_clause.attack": ("actor", "targets"),
    # Bad move with no material change (the cause is not asserted)
    "note.quiet": ("exchanged", "deeper"),
    "motif.line": ("which", "name", "actor", "move"),
    "positional.weak_pawn": ("owner", "square", "type", "attackers", "defenders", "heavy", "file"),
    "positional.king_shelter": ("owner", "square", "reasons", "queen_note"),
    "positional.passed_pawn": ("owner", "square", "to_go"),
    "positional.outpost_piece": ("owner", "square", "piece"),
    "positional.rook_seventh": ("owner", "square", "pawns"),
    "shelter.open_file": ("owner", "file", "piece"),
    "shelter.damaged": ("owner", "count"),
    "shelter.colour": ("owner", "colour", "file"),
    # Best move, alternatives, threats, hanging pieces, facts of the current board
    "best.played": ("mover", "best", "pv"),
    "best.first_in_set": ("mover", "best", "pv"),
    "best.best": ("mover", "best", "pv"),
    "alternatives": ("moves",),
    "threat": ("mover", "threat", "what", "kind", "targets", "gain"),
    "threat_prevented.played": ("mover", "played", "threat"),
    "threat_prevented.best": ("prevents",),
    "threat_defused": ("mover", "played", "threat"),
    "threat_allowed": ("mover", "threat"),
    "threat_after": ("mover", "reply", "what", "kind", "gain"),
    "hanging": ("side", "piece", "square", "attackers"),
    "mate_threat.now": ("mover", "move"),
    "mate_threat.if_pass": ("mover", "move"),
    "pin": ("pinned", "pinner", "behind"),
    "feature.worst_piece": ("mover", "piece_label", "mobility", "blockers"),
    "feature.king": ("mover", "square", "castled", "attackers"),
    "feature.material": ("diff",),
    # Best vs played comparison; each value is a `delta_value.*` sentence.
    "delta": ("feature", "first_in_set", "best", "played"),
    "delta_value.material": ("diff",),
    "delta_value.bishop_pair": ("side", "has"),
    "delta_value.passed_pawns": ("side", "count"),
    "delta_value.king_safety": ("side", "count"),
    "delta_value.development": ("side", "score"),
    "plan.maneuver": ("mover", "piece", "symbol", "route"),
    # `count` is 1 (the only decent move) or None (not said); `moves`: when a bad move's loss shows as material, or None.
    "width": ("count", "moves"),
    "conclusion.best_only": ("best",),
    "conclusion.unseen": (),
    "conclusion.no_judgement": ("san", "mover"),
    # A decided position: who is ahead. `leader` is a side (viewer's point of view), `score`/`mate` as in honesty.
    "conclusion.decided": ("leader", "score", "mate", "viewer_known"),
    "conclusion.book": ("san", "mover", "opening"),
    "conclusion.book_bad": ("san", "mover", "label", "drop"),
    "conclusion.engine_best": ("san", "mover"),
    "conclusion.best_set": ("san", "mover"),
    "conclusion.ok_negative": ("san", "mover"),
    "conclusion.ok": ("san", "mover", "drop"),
    "conclusion.bad": ("san", "mover", "label", "drop"),
    "conclusion.claimed_draw": ("san", "mover", "outcome", "drop"),
    "conclusion.game_over": ("san", "mover", "kind"),
    "conclusion.allowed_draw": ("san", "mover", "label", "drop"),
    "evidence.best": ("mover", "best", "pv", "first_in_set"),
    "evidence.threat": ("mover", "threat", "what", "kind", "gain"),
    "evidence.threat_allowed": ("mover", "threat"),
    "evidence.threat_after": ("mover", "reply", "gain"),
    "evidence.prevented": ("prevents",),
    "evidence.hanging": ("mover", "piece", "square"),
    "evidence.revealed": ("moves",),
    "evidence.width": ("count",),
    "evidence.worst_piece": ("mover", "piece_label"),
    "principle.threat_first": (),
    "principle.motif": ("motif",),
    "principle.no_free_material": (),
    "principle.forcing_first": (),
    "principle.single_move": (),
    "principle.allowed_draw": ("rule",),
    "principle.quiet_worst_piece": (),
    # Only an allowed draw has something specific to look at next; any other move gets no "next" line.
    "next.allowed_draw": ("mover", "rule"),
}
"""Sentence key → parameter names. Keys never change; changing one changes every pack."""

LINE_KINDS = ("honesty", "judgement", "why", "motif", "motif_missed", "positional", "best", "alternatives",
              "threat", "threat_prevented", "threat_defused", "threat_allowed", "threat_after",
              "hanging", "mate_threat", "pin", "feature", "delta", "plan", "width")
"""`kind` of fact-panel lines (`docs/WEBAPP_CONTRACT.md`)."""


def sentence(key: str, **params: Any) -> dict:
    """One sentence plan. Parameter order follows `SENTENCES[key]` (callers pass them in that order)."""
    return {"key": key, "params": params}


def line(kind: str, plan: dict, squares: list, moves: list) -> dict:
    return {"kind": kind, "key": plan["key"], "params": plan["params"], "squares": squares, "moves": moves}


# --- Sheet reading helpers ---

def get(node: Any, *path, default=None):
    """`node[path[0]][path[1]]…`. `default` if something along the way is not a dict or the value is None."""
    cur = node
    for key in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(key)
    return default if cur is None else cur


def viewer_moves(factsheet) -> bool:
    """Whether the viewer played the judged move (`context.mover_is_viewer`; yes if absent)."""
    return bool(get(factsheet, "context", "mover_is_viewer", default=True))


def mover_side(factsheet) -> str:
    return ME if viewer_moves(factsheet) else OPPONENT


def other_side(side: str) -> str:
    return OPPONENT if side == ME else ME


def viewer_known(factsheet) -> bool:
    """Whether the game owner's colour is known; if not, the viewer is White (`api/deps`)."""
    return get(factsheet, "context", "viewer_known", default=True) is not False


def negate(value: Any) -> Any:
    return -value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def squares_of(uci: str | None) -> list[str]:
    if not uci or len(uci) < 4:
        return []
    return [uci[0:2], uci[2:4]]


def move(san: str | None, uci: str | None, role: str) -> dict:
    return {"san": san or "", "uci": uci or "", "role": role}


def piece_of_letter(letter: Any) -> str | None:
    try:
        return chess.piece_name(chess.Piece.from_symbol(str(letter)).piece_type)
    except ValueError:
        return None


def piece_value(piece: str | None) -> int:
    return PIECE_VALUES.get(piece, 0) if piece else 0


def target(side: str, piece: str | None, square: str) -> dict:
    return {"side": side, "piece": piece, "square": square}


def side_of_letter(factsheet, letter: Any) -> str:
    """Piece letter (uppercase = White) → side relative to the viewer; the fact sheet's `my_color` is the mover."""
    mover_white = get(factsheet, "context", "my_color", default="white") == "white"
    is_white = isinstance(letter, str) and letter.isupper()
    return mover_side(factsheet) if is_white == mover_white else other_side(mover_side(factsheet))


def _my_hanging(factsheet) -> list[dict]:
    my_color = get(factsheet, "context", "my_color", default="white")
    return [h for h in (get(factsheet, "tactics", "hanging", default=[]) or []) if h.get("color") == my_color]


def move_lost(factsheet) -> bool:
    """A bad move outside the best set: only such a move has a loss to explain."""
    return get(factsheet, "engine", "judgement", "label") in BAD_LABELS and not played_in_best_set(factsheet)


def revealed_moves(factsheet) -> int | None:
    """Full moves until a bad move's loss shows up as material (`depth_width.revealed_depth_plies`), else None."""
    plies = get(factsheet, "depth_width", "revealed_depth_plies")
    return moves_of_plies(plies) if plies and move_lost(factsheet) else None


def gave_away(factsheet) -> bool:
    """Did the move give a piece away for nothing? A bad move whose refutation starts by taking one of the mover's
    hanging pieces and leaves the mover down material (`revealed_moves`)."""
    if revealed_moves(factsheet) is None:
        return False
    reply = (get(factsheet, "engine", "played", "refutation_uci", default=[]) or [None])[0]
    taken = squares_of(reply)[1:2] if reply else []
    return any(h.get("square") in taken for h in _my_hanging(factsheet))


def hanging_piece(item: dict) -> str | None:
    """Piece type of a hanging piece: the sheet's `piece_en`, else read from `label` ("Ne4"; a pawn is just "e4")."""
    name = item.get("piece_en")
    if name in PIECE_VALUES or name == "king":
        return name
    label = item.get("label")
    if isinstance(label, str) and label:
        if label in chess.SQUARE_NAMES:
            return "pawn"
        if label[0] in "NBRQK" and label[1:] in chess.SQUARE_NAMES:
            return piece_of_letter(label[0])
    return None


def drop_visible(drop: Any) -> bool:
    """Whether the drop is above 0 as displayed (0.1 steps); negative or 0.0 means "no drop"."""
    if not isinstance(drop, (int, float)):
        return False
    return not (drop < 0 or tenths(drop) == 0)


def moves_of_plies(plies: Any) -> int:
    return max(1, (int(plies) + 1) // 2)


# --- Judgement: decided positions, book moves, best set ---

def _judgement(factsheet) -> dict:
    return get(factsheet, "engine", "judgement", default=None) or {}


def claimed_draw(factsheet) -> str | None:
    """The rule if the judged move ended the game with a claimed draw (`judgement.draw`), else None."""
    rule = _judgement(factsheet).get("draw")
    return rule if rule in ("repetition", "fifty") else None


_GAME_OVER_KINDS = {"checkmate": "checkmate", "stalemate": "stalemate", "insufficient_material": "insufficient_material",
                    "threefold": "repetition", "fivefold": "repetition", "fifty": "fifty", "seventyfive": "fifty"}


def game_over(factsheet) -> str | None:
    """How the judged move ended the game (`engine.played.ends_game`): `checkmate`, `stalemate`,
    `insufficient_material`, `repetition` or `fifty`; None when play went on. Sheets without the field read a claimed
    draw or a mate on the board from the judgement."""
    played = get(factsheet, "engine", "played", default=None) or {}
    ends = played.get("ends_game") if isinstance(played, dict) else None
    if isinstance(ends, dict) and ends.get("kind") in _GAME_OVER_KINDS:
        return _GAME_OVER_KINDS[ends["kind"]]
    judgement = _judgement(factsheet)
    if judgement.get("draw") in ("repetition", "fifty"):
        return judgement["draw"]
    score = judgement.get("score_after")
    if judgement.get("mate_after") == 0 and isinstance(score, (int, float)) and score > 0:
        return "checkmate"
    return None


def allowed_draw(factsheet) -> str | None:
    """The rule if the opponent claimed a draw after the judged move (`judgement.allowed_draw`), else None."""
    rule = _judgement(factsheet).get("allowed_draw")
    return rule if rule in ("repetition", "fifty") else None


def _recommendation(factsheet) -> tuple[Any, Any, Any]:
    """`(engine.recommended, engine.no_recommendation, engine.alternatives)`; sheets without those fields get
    `recommend.judged_recommendation` computed here."""
    engine = get(factsheet, "engine", default=None) or {}
    if not isinstance(engine, dict):
        return None, None, []
    if "recommended" in engine or "no_recommendation" in engine:
        return engine.get("recommended"), engine.get("no_recommendation"), engine.get("alternatives")
    lines = [row for row in engine.get("multipv") or [] if isinstance(row, dict)]
    played = engine.get("played") if isinstance(engine.get("played"), dict) else {}
    judgement = engine.get("judgement") if isinstance(engine.get("judgement"), dict) else None
    rec, alts = judged_recommendation(lines, judgement, played_uci=played.get("uci"),
                                      blocked=[u for u in engine.get("draw_allowing") or [] if isinstance(u, str)])
    return rec.to_dict(), rec.none_reason, alts


def recommended(factsheet) -> dict | None:
    """The move the screen recommends as "best" (`engine.recommended`: `{uci, san, score, mate, pv_san, pv_uci, reason}`),
    or None. The card never reads MultiPV 1 directly (`analysis/recommend.py`)."""
    rec = _recommendation(factsheet)[0]
    return rec if isinstance(rec, dict) and rec.get("san") and rec.get("uci") else None


def stale_sans(factsheet) -> set[str]:
    """SANs of stale lines (`recommend.stale_flags`); the card never calls these moves good."""
    rows = [row for row in get(factsheet, "engine", "multipv", default=[]) or [] if isinstance(row, dict)]
    return {row.get("san") for row, old in zip(rows, stale_flags(rows)) if old and row.get("san")}


def no_recommendation(factsheet) -> str | None:
    """The reason when there is no recommended move (`engine.no_recommendation`: `played_best`, `played_equal`,
    `saved_draw`, `no_better`, `terminal`, `no_lines`). None when there is one."""
    reason = _recommendation(factsheet)[1]
    return reason if isinstance(reason, str) else None


def alternatives_of(factsheet) -> list[dict]:
    """Moves to call "that move is fine too" (`engine.alternatives`)."""
    rows = _recommendation(factsheet)[2] or []
    return [row for row in rows if isinstance(row, dict) and row.get("san") and row.get("uci")]


def played_is_top(factsheet) -> bool:
    """No move is better than the played one (`played_best`, `played_equal`)."""
    return no_recommendation(factsheet) in ("played_best", "played_equal")


def explanation_uci(factsheet) -> str | None:
    """First move of the sheet's "best line" (`recommend.explanation_line`): the recommended move, or the played move
    if it is on top, else None."""
    rec = recommended(factsheet)
    if rec is not None:
        return rec["uci"]
    if played_is_top(factsheet):
        return get(factsheet, "engine", "played", "uci", default=None)
    return None


def blind_top_line(factsheet) -> bool:
    """Whether the sheet's "best line" is no reference for this move (no recommended move and the played move is not on
    top, or a draw point recommended a move other than line 1). Plans and width built from it are not mentioned,
    because the engine is blind to the game history."""
    rec = recommended(factsheet)
    if rec is not None:
        return rec.get("reason") != "top"
    return not played_is_top(factsheet)


def _draw_outcome(judgement: dict) -> str:
    return draw_outcome(float(judgement.get("score_before") or 0.0))


def decided_kind(judgement: dict | None) -> str | None:
    """Kind of a decided-position judgement (`severity.decided_state`): `"winning"`/`"losing"`/None. Sheets without
    `decided` treat `unjudged` as `"losing"`."""
    judgement = judgement or {}
    kind = judgement.get("decided")
    if kind in ("winning", "losing"):
        return kind
    return "losing" if judgement.get("label") == "unjudged" else None


def book_of(factsheet) -> dict | None:
    """The book rule's `judgement.book` (grading counts transpositions); the coach reads this one."""
    book = _judgement(factsheet).get("book")
    return book if isinstance(book, dict) else None


def book_shown(factsheet) -> dict | None:
    """`book_of` while the game is still in the run of theory moves from the start (`judgement.book_run`, absent in
    older sheets), else None: the card calls a move theory only where the move list's badge does."""
    book = book_of(factsheet)
    return book if book is not None and _judgement(factsheet).get("book_run") is not False else None


def book_ok(factsheet) -> bool:
    return book_shown(factsheet) is not None and _judgement(factsheet).get("label") == "ok"


def opening_name(book: dict) -> str:
    return str(book.get("name") or book.get("eco") or "")


def played_is_best(factsheet) -> bool:
    return no_recommendation(factsheet) == "played_best"


def played_in_best_set(factsheet) -> bool:
    """The sheet's `judgement.in_best_set`, or the same rule applied here when it is absent."""
    judgement = _judgement(factsheet)
    if "in_best_set" in judgement:
        return bool(judgement.get("in_best_set"))
    drop = judgement.get("drop")
    played = get(factsheet, "engine", "played", default=None) or {}
    if not isinstance(drop, (int, float)) or not played:
        return False
    return in_best_set(float(drop), label=judgement.get("label") or "", decided=decided_kind(judgement),
                       played_rank=1 if played_is_best(factsheet) else played.get("rank"),
                       played_san=played.get("san"), best_set=best_set_names(factsheet, limit=None),
                       mate_before=judgement.get("mate_before"), mate_after=judgement.get("mate_after"))


def best_set_names(factsheet, limit: int | None = BEST_SET_NAMES) -> list[str]:
    """SANs of the best set (line 1 first), up to `limit`: `judgement.best_set`, or `severity.best_set_sans` when absent."""
    names = _judgement(factsheet).get("best_set")
    if not isinstance(names, list):
        rows = [row if isinstance(row, dict) else {} for row in get(factsheet, "engine", "multipv", default=[]) or []]
        scores = [row.get("score") if isinstance(row.get("score"), (int, float)) else None for row in rows]
        names = best_set_sans([SimpleNamespace(san=row.get("san"), score=score, mate=row.get("mate"))
                               for row, score in zip(rows, scores)])
    names = [n for n in names if isinstance(n, str) and n]
    return names if limit is None else names[:limit]


def near(factsheet) -> bool:
    """Whether to talk about being near a threshold. Moves in the best set get no boundary talk."""
    return bool(_judgement(factsheet).get("near_threshold")) and not played_in_best_set(factsheet)


def viewer_score(factsheet, judgement: dict) -> tuple[Any, Any] | None:
    score = judgement.get("score_before")
    if not isinstance(score, (int, float)):
        return None
    mate = judgement.get("mate_before")
    if not viewer_moves(factsheet):
        score, mate = -score, negate(mate)
    return score, (mate if isinstance(mate, int) else None)


def honesty_plan(factsheet) -> dict | None:
    """The screen's honesty sentence (viewer's point of view), or None without a judgement."""
    judgement = _judgement(factsheet)
    label = judgement.get("label")
    if not label:
        return None
    kind = decided_kind(judgement)
    score = viewer_score(factsheet, judgement)
    score, mate = score if score is not None else (None, None)
    known = viewer_known(factsheet)
    rule = claimed_draw(factsheet)
    if rule is not None:
        return sentence("honesty.claimed_draw", rule=rule, who=mover_side(factsheet),
                        outcome=_draw_outcome(judgement),
                        score=score, mate=mate, viewer_known=known)
    allowed = allowed_draw(factsheet)
    if allowed is not None:
        return sentence("honesty.allowed_draw", rule=allowed, who=mover_side(factsheet),
                        score=score, mate=mate, viewer_known=known)
    if kind == "losing":
        return sentence("honesty.losing", score=score, mate=mate, viewer_known=known)
    if kind == "winning":
        # Number, sign and subject must point at the same side (the viewer's).
        return sentence("honesty.winning", leader=mover_side(factsheet), score=score, mate=mate, viewer_known=known)
    if played_in_best_set(factsheet):
        # No numbers: a small difference is noise between two searches.
        return sentence("honesty.best_set")
    drop = judgement.get("drop")
    if judgement.get("near_threshold"):
        band = judgement.get("label_band") or [label, label]
        low, high = band[0], band[-1]
        if low != high and book_shown(factsheet) is not None:
            # A theory move judged decent shows no drop number.
            return sentence("honesty.near_book", low=low, high=high, drop=drop, bad=label in BAD_LABELS)
        if low != high:
            return sentence("honesty.near", low=low, high=high, drop=drop)
        return sentence("honesty.near_same", drop=drop)
    if isinstance(drop, (int, float)) and drop < 0:
        return sentence("honesty.negative_drop")
    if isinstance(drop, (int, float)) and drop < THREAT_MIN_GAIN:
        return sentence("honesty.small", drop=drop)
    return sentence("honesty.drop", label=label, drop=drop)


# --- Threats: the sheet carries only squares (`targets`); the piece on each is read from `context.fen` (no engine) ---
# before_my_move = null move, after_played = + played move, after_best = + best move. Without a FEN or with an
# illegal threat move, no piece is named and the threat kind is used instead.

def before_threat(factsheet) -> dict | None:
    """The threat just before my move, only when it loses enough to be called a threat (THREAT_MIN_GAIN)."""
    before = get(factsheet, "threats", "before_my_move", default=None)
    if not isinstance(before, dict) or not before.get("moves_san"):
        return None
    if (before.get("gain") or 0.0) < THREAT_MIN_GAIN:
        return None
    return before


def threat_after(factsheet) -> dict | None:
    """The opponent's best reply after the played move when it is itself a threat: it loses THREAT_MIN_GAIN or more
    and the sheet found its line concrete (it mates or wins material)."""
    after = get(factsheet, "threats", "after_played", default=None)
    if not isinstance(after, dict) or not after.get("moves_san"):
        return None
    if (after.get("gain") or 0.0) < THREAT_MIN_GAIN or not after.get("concrete"):
        return None
    return after


def _base_board(factsheet) -> chess.Board | None:
    fen = get(factsheet, "context", "fen", default=None)
    if not isinstance(fen, str) or not fen:
        return None
    try:
        return chess.Board(fen)
    except ValueError:
        return None


def _pushed(board: chess.Board | None, uci: Any) -> chess.Board | None:
    if board is None or not isinstance(uci, str):
        return None
    try:
        mv = chess.Move.from_uci(uci)
    except ValueError:
        return None
    if mv not in board.legal_moves:
        return None
    out = board.copy(stack=False)
    out.push(mv)
    return out


def threat_board(factsheet, which: str) -> chess.Board | None:
    """The position just before the threat move of `threats.<which>`, or None if it cannot be built."""
    board = _base_board(factsheet)
    if board is None:
        return None
    if which == "before_my_move":
        if board.is_check():
            return None
        return pass_turn(board)
    if which == "after_played":
        return _pushed(board, get(factsheet, "engine", "played", "uci", default=None))
    if which == "after_best":
        return _pushed(board, explanation_uci(factsheet))      # the fact sheet's "best line"
    return None


def threat_pieces(factsheet, which: str, threat: dict) -> tuple[str, list[dict]] | None:
    """(piece type making the threat move, [targeted pieces `target`...]), or None if unreadable.

    Targets are the pieces on the squares after the threat move, except a capture's destination, which uses the
    captured piece. A non-capture destination (mate, infiltration) is dropped.
    """
    board = threat_board(factsheet, which)
    uci = (threat.get("moves_uci") or [None])[0]
    after = _pushed(board, uci)
    if board is None or after is None:
        return None
    mv = chess.Move.from_uci(uci)
    # The attacker is the piece on the destination after the move (the new queen for a promotion).
    actor = after.piece_at(mv.to_square)
    if actor is None:
        return None
    # In all three positions the threatening side (the mover's opponent) is to move.
    mover = not board.turn
    victims: list[dict] = []
    for name in threat.get("targets") or []:
        try:
            square = chess.parse_square(name)
        except ValueError:
            continue
        if square == mv.to_square:
            if not board.is_capture(mv) or board.is_en_passant(mv):
                continue
            piece = board.piece_at(square)
        else:
            piece = after.piece_at(square)
        if piece is None or piece.color == actor.color:
            continue
        side = mover_side(factsheet) if piece.color == mover else other_side(mover_side(factsheet))
        victims.append(target(side, chess.piece_name(piece.piece_type), name))
    return chess.piece_name(actor.piece_type), victims


def split_capture(threat: dict, victims: list[dict]) -> tuple[list[dict], list[dict]]:
    to_sq = (threat.get("moves_uci") or [""])[0][2:4]
    taken = [v for v in victims if v["square"] == to_sq] if threat.get("kind") == "capture" else []
    return taken, [v for v in victims if v not in taken]


def threat_what_plan(factsheet, which: str, threat: dict) -> dict | None:
    """What the threat targets; None for mate or unknown targets (the pack uses the threat kind)."""
    if threat.get("kind") == "mate":
        return None
    read = threat_pieces(factsheet, which, threat)
    if not read or not read[1]:
        return None
    victims = read[1]
    taken, others = split_capture(threat, victims)
    if taken:
        return sentence("threat_what.capture", taken=taken, others=others)
    if threat.get("kind") == "fork" and len(victims) >= 2:
        return sentence("threat_what.fork", targets=victims)
    return sentence("threat_what.attack", targets=victims)


def threat_clause_plan(factsheet, which: str, threat: dict) -> dict | None:
    """Plan for the predicate of the "why" sentence (what the piece targets), or None when facts are missing."""
    if threat.get("kind") == "mate":
        return sentence("threat_clause.mate")
    read = threat_pieces(factsheet, which, threat)
    if not read or not read[1]:
        return None
    actor, victims = read
    taken, others = split_capture(threat, victims)
    if taken:
        return sentence("threat_clause.capture", actor=actor, taken=taken, others=others)
    if threat.get("kind") == "fork" and len(victims) >= 2:
        return sentence("threat_clause.fork", actor=actor, targets=victims)
    return sentence("threat_clause.attack", actor=actor, targets=victims)


def threat_squares(factsheet, which: str, threat: dict) -> list[str]:
    read = threat_pieces(factsheet, which, threat)
    victims = [v["square"] for v in read[1]] if read else []
    return squares_of((threat.get("moves_uci") or [None])[0]) + victims


def prevented_by_played(factsheet) -> str | None:
    """When played = best: `"prevented"` (the reply is not the threat move), `"defused"` (same move, too little gain)
    or None. Reads only `threats.after_played`, as the board arrows do, so the screen cannot contradict itself
    (same rule as `preventedThreats` in `board/viz.ts`)."""
    before = before_threat(factsheet)
    after = get(factsheet, "threats", "after_played", default=None)
    if not before or not isinstance(after, dict) or not after.get("moves_uci"):
        return None
    # The played move with the threat's own SAN (h5 against ...h5) would read as stopping itself.
    if (before.get("moves_san") or [None])[0] == get(factsheet, "engine", "played", "san", default=None):
        return None
    if get(factsheet, "threats", "still_there_after_played", default=False):
        return None
    if (after.get("gain") or 0.0) >= THREAT_MIN_GAIN:
        return None
    same_move = after["moves_uci"][0][:4] == (before.get("moves_uci") or [""])[0][:4]
    return "defused" if same_move else "prevented"


# --- Tactical motifs ---
# `tactics.refutation`/`missed` name a motif only when the line wins material or mates; the card does not judge anew.
# On an abstention (`motif: "none"`) tactics are not mentioned (a quiet bad move gets `positional_note_plan`).

def motif_of(factsheet, which: str) -> dict | None:
    """The confirmed motif of `tactics.<which>`. None for abstentions, old sheets and unknown names."""
    item = get(factsheet, "tactics", which, default=None)
    if not isinstance(item, dict) or item.get("motif") not in _MOTIF_SET:
        return None
    return item


def is_known_motif(name: Any) -> bool:
    return name in _MOTIF_SET


def principle_key(motif: dict) -> str | None:
    """Principle key for a refutation motif (`PRINCIPLE_MOTIFS`): the sub-kind (`reason_key`) first, else the motif."""
    for key in (motif.get("reason_key") or "", motif.get("motif") or ""):
        if key in _PRINCIPLE_SET:
            return key
    return None


def _drop(factsheet) -> float | None:
    drop = get(factsheet, "engine", "judgement", "drop", default=None)
    return float(drop) if isinstance(drop, (int, float)) else None


def quiet_line(item: Any) -> bool:
    """An abstaining line where material did not move against the mover (`no_material`, gain ≤ 0, whole window seen).
    `style/deep_aggregate` counts "quiet mistakes" with this too."""
    return (isinstance(item, dict) and item.get("motif") == "none" and item.get("why") == "no_material"
            and isinstance(item.get("gain"), (int, float)) and item["gain"] <= 0
            and (item.get("line_plies") or 0) >= POSITIONAL_MIN_PLIES)


def positional_note_plan(factsheet) -> dict | None:
    """Sentence plan for a bad move where material did not move, or None. Needs a quiet refutation covering the
    window (8 plies), and no missed tactic. The cause is not asserted."""
    ref = get(factsheet, "tactics", "refutation", default=None)
    missed = get(factsheet, "tactics", "missed", default=None)
    label = get(factsheet, "engine", "judgement", "label", default=None)
    if label not in BAD_LABELS or played_in_best_set(factsheet) or not quiet_line(ref):
        return None
    if missed is not None and not quiet_line(missed):
        return None
    drop = _drop(factsheet)
    return sentence("note.quiet", exchanged=bool(ref.get("exchanged")),
                    deeper=drop is not None and drop >= DEEPER_DROP)


def claim_ok(factsheet) -> bool:
    drop = _drop(factsheet)
    return drop is not None and drop >= CLAIM_MIN_DROP


def motif_targets(factsheet, motif: dict) -> list[dict]:
    out = []
    for square, letter in zip(motif.get("target_squares") or [], motif.get("target_pieces") or []):
        if letter:
            out.append(target(side_of_letter(factsheet, letter), piece_of_letter(letter), square))
    return out


def motif_squares(motif: dict) -> list[str]:
    return [s for s in [motif.get("piece_square"), *(motif.get("target_squares") or [])] if s]


def _material_claim(factsheet, motif: dict) -> tuple[str, Any] | None:
    """The material a motif may be credited with: `("piece", piece)`, `("material", gain)`, or None for mate, a small
    drop or too little gain."""
    kind = motif.get("motif")
    if kind in ("mate", "back_rank_mate") or not claim_ok(factsheet):
        return None
    captured, gain = motif.get("captured"), motif.get("gain")
    # Loose material takes several pieces; the total beats the most valuable one.
    if captured and kind != "loose_material":
        piece = piece_of_letter(captured)
        # If much of the piece came back, say material, not the piece.
        if isinstance(gain, int) and piece_value(piece) <= gain + 1:
            return "piece", piece
    if isinstance(gain, int) and gain >= 2:
        return "material", gain
    return None


def _loss_tail(factsheet, motif: dict) -> dict | None:
    """Material tail of the refutation sentence (the mover loses), or None for mate or a small drop."""
    claim = _material_claim(factsheet, motif)
    if claim is None:
        return None
    if claim[0] == "piece":
        return sentence("tail.lose_piece", mover=mover_side(factsheet), piece=claim[1])
    return sentence("tail.lose_material", mover=mover_side(factsheet), gain=claim[1])


def _hang_tail(factsheet, motif: dict) -> dict | None:
    """Tail of the hanging-piece sentence: the net material lost when something came back, None when the captured
    piece is the loss."""
    captured, gain = motif.get("captured"), motif.get("gain")
    value = piece_value(piece_of_letter(captured)) if captured else 0
    if isinstance(gain, int) and gain >= 2 and value > gain + 1 and claim_ok(factsheet):
        return sentence("tail.net_loss", mover=mover_side(factsheet), gain=gain)
    return None


def motif_body_plan(factsheet, motif: dict, actor: str | None) -> dict:
    """Motif description plan. `actor` is the side playing the key move (None mid-line) and owns the motif's piece."""
    kind = motif.get("motif")
    reason = motif.get("reason_key") or kind
    san = motif.get("move_san")
    targets = motif_targets(factsheet, motif)
    victims = [t for t in targets if t["piece"] != "king"] or targets
    piece = motif.get("piece")
    piece_sq = motif.get("piece_square") or ""
    piece_at = {"piece": piece_of_letter(piece), "square": piece_sq} if piece else None
    first = victims[0] if victims else None

    if kind == "fork" and len(targets) >= 2:
        return sentence("motif_body.fork", actor=actor, move=san, targets=targets)
    if kind == "discovered_check":
        return sentence("motif_body.discovered_check", actor=actor, move=san, double=reason == "double_check",
                        piece=piece_at)
    if kind == "discovered_attack" and first:
        return sentence("motif_body.discovered_attack", actor=actor, move=san, piece=piece_at, target=first)
    if kind == "pin" and first and piece_at:
        behind = targets[1] if len(targets) >= 2 else None
        # A key move to the pinning piece's square creates the pin; otherwise it exploits an existing one.
        key = ("motif_body.pin" if (motif.get("move_uci") or "")[2:4] == piece_sq else "motif_body.pin_existing")
        return sentence(key, actor=actor, move=san, piece=piece_at, target=first,
                        absolute=reason == "pin_absolute", behind=behind)
    if kind == "skewer" and len(targets) >= 2:
        return sentence("motif_body.skewer", actor=actor, move=san, front=targets[0], back=targets[1])
    if kind == "pinned_defender" and len(targets) >= 2:
        return sentence("motif_body.pinned_defender", actor=actor, move=san, guarded=targets[0], defender=targets[1])
    if kind == "removal_of_defender" and len(targets) >= 2:
        return sentence("motif_body.removal_of_defender", actor=actor, move=san, guarded=targets[0],
                        defender=targets[1])
    if kind in ("overload", "recapture_allows_mate", "trapped", "hanging") and first:
        return sentence(f"motif_body.{kind}", actor=actor, move=san, target=first)
    if kind in ("loose_material", "promotion", "threatens_mate"):
        return sentence(f"motif_body.{kind}", actor=actor, move=san)
    if kind in ("mate", "back_rank_mate"):
        return sentence("motif_body.mate", actor=actor, move=san, back_rank=kind == "back_rank_mate",
                        mate_in=motif.get("mate_in"))
    return sentence("motif_body.named", actor=actor, move=san, motif=kind)


def refutation_plan(factsheet, ref: dict, played_san: str) -> dict:
    """One-sentence plan for a refutation motif; a hanging piece is split by sub-kind."""
    mover = mover_side(factsheet)
    san = ref.get("move_san") or ""
    targets = motif_targets(factsheet, ref)
    first = targets[0] if targets else None
    sub = ref.get("sub") if ref.get("motif") == "hanging" and first and san else None
    if sub in ("moved_into_attack", "ignored_threat", "defender_moved_away", "line_opened"):
        return sentence(f"refutation.{sub}", san=played_san, mover=mover, move=san, target=first,
                        tail=_hang_tail(factsheet, ref))
    pre = bool(ref.get("pre_uci"))
    tail = _hang_tail(factsheet, ref) if ref.get("motif") == "hanging" else _loss_tail(factsheet, ref)
    # The refuting side is the mover's opponent; a mid-line key move names no side.
    return sentence("refutation.motif", san=played_san, mover=mover, pre=pre,
                    body=motif_body_plan(factsheet, ref, None if pre else other_side(mover)), tail=tail)


def missed_plan(factsheet, missed: dict, names: list[str], best: str) -> dict:
    """Missed-tactic plan: the motif in the best move and the material it could win; `names` if the best set has 2+."""
    key = missed.get("move_san")
    claim = _material_claim(factsheet, missed)
    if claim is None:
        gain = None
    elif claim[0] == "piece":
        gain = sentence("gain.piece", piece=claim[1])
    else:
        gain = sentence("gain.material", gain=claim[1])
    later = bool(key and missed.get("pre_uci"))
    if len(names) >= 2:
        return sentence("missed.among_many", mover=mover_side(factsheet), names=list(names), best=best,
                        motif=missed["motif"], move=key, later=later, gain=gain)
    return sentence("missed.single", mover=mover_side(factsheet), best=best, motif=missed["motif"], move=key,
                    later=later, gain=gain)


def motif_sentence_plan(factsheet, which: str) -> dict | None:
    """The `tactics.<which>` motif as one sentence, as on screen; the coach FACTS carry the same."""
    item = motif_of(factsheet, which)
    played = get(factsheet, "engine", "played", default=None) or {}
    if item is None or not played.get("san"):
        return None
    if which == "refutation":
        return refutation_plan(factsheet, item, played["san"])
    rec = recommended(factsheet)
    if rec is None:
        return None
    return missed_plan(factsheet, item, [], rec["san"])


def motif_line_plans(factsheet) -> list[dict]:
    """Tactic lines (`kind: motif`, `motif_missed`) of the summary card. Their `motif` field drives the board scene:
    `base` (after the move for a refutation, before it for a missed tactic), `pre_uci`, key move, squares and the
    palette `semantic` key. `name` is the label key (`double_check` for a double check)."""
    out = []
    label = get(factsheet, "engine", "judgement", "label", default=None)
    if label not in BAD_LABELS or played_in_best_set(factsheet):
        return out
    viewer = viewer_moves(factsheet)
    for which, kind, base in (("refutation", "motif", "after"), ("missed", "motif_missed", "before")):
        item = motif_of(factsheet, which)
        if item is None:
            continue
        name = item["motif"]
        if item["motif"] == "discovered_check" and item.get("reason_key") == "double_check":
            name = "double_check"
        # Same as the board arrow label: name plus the side playing that move (`viz.motifScene`).
        actor = other_side(mover_side(factsheet)) if which == "refutation" else mover_side(factsheet)
        san = item.get("move_san")
        # The glyph uses the board arrows' roles (viewer's move = best, opponent's = threat, pin family = pin).
        attacker_is_viewer = (which == "missed") == viewer
        semantic = MOTIF_SEMANTIC.get(item["motif"], "best" if attacker_is_viewer else "threat")
        moves = ([move(san, item.get("move_uci"), "threat" if which == "refutation" else "best")]
                 if item.get("move_uci") else [])
        plan = line(kind, sentence("motif.line", which=which, name=name, actor=actor, move=san),
                    motif_squares(item), moves)
        plan["motif"] = {"which": which, "key": item["motif"], "name": name, "semantic": semantic, "base": base,
                         "pre_uci": list(item.get("pre_uci") or []), "move_uci": item.get("move_uci"),
                         "move_san": san, "piece_square": item.get("piece_square"),
                         "target_squares": list(item.get("target_squares") or [])}
        out.append(plan)
    return out


def pin_line_plans(factsheet) -> list[dict]:
    """Pins on the current board (detail list): a static geometric fact, so it never says "wins with a pin"."""
    out = []
    for pin in (get(factsheet, "tactics", "pins", default=[]) or [])[:2]:
        if not isinstance(pin, dict):
            continue
        pinned = target(side_of_letter(factsheet, pin.get("pinned_piece")), piece_of_letter(pin.get("pinned_piece")),
                        pin.get("pinned_square") or "")
        pinner = target(side_of_letter(factsheet, pin.get("pinner_piece")), piece_of_letter(pin.get("pinner_piece")),
                        pin.get("pinner_square") or "")
        behind = "king" if pin.get("absolute") else piece_of_letter(pin.get("behind_piece"))
        out.append(line("pin", sentence("pin", pinned=pinned, pinner=pinner, behind=behind),
                        [pin.get("pinner_square"), pin.get("pinned_square"), pin.get("behind_square")], []))
    return out


def mate_threat_line_plans(factsheet) -> list[dict]:
    out = []
    for item in get(factsheet, "tactics", "mate_threats", default=[]) or []:
        if not isinstance(item, dict) or not item.get("san"):
            continue
        san = item["san"]
        if item.get("to_move"):
            plan = sentence("mate_threat.now", mover=mover_side(factsheet), move=san)
            moves = [move(san, item.get("uci"), "best")]
        else:
            plan = sentence("mate_threat.if_pass", mover=mover_side(factsheet), move=san)
            moves = [move(san, item.get("uci"), "threat")]
        out.append(line("mate_threat", plan, squares_of(item.get("uci")), moves))
    return out


# --- Weaknesses and key squares (the sheet's `positional` block) ---
# Facts about the current board only, with no advice and no link to this move (`docs/POSITIONAL.md`). `owner` is
# already relative to the viewer.

def positional_items(factsheet) -> list[dict]:
    items = get(factsheet, "positional", "items", default=[]) or []
    out = [it for it in items if isinstance(it, dict) and it.get("kind") in POSITIONAL_KINDS
           and it.get("owner") in ("me", "opponent") and it.get("square")]
    return out[:POSITIONAL_MAX]


def positional_sentence_plan(item: dict) -> dict | None:
    """Sentence plan for one item, or None for an unknown kind or a king-shelter item with no reason."""
    owner = ME if item.get("owner") == "me" else OPPONENT
    kind, sq = item.get("kind"), str(item.get("square") or "")
    if kind == "weak_pawn":
        return sentence("positional.weak_pawn", owner=owner, square=sq,
                        type="backward" if item.get("type") == "backward" else "isolated",
                        attackers=int(item.get("attackers") or 0), defenders=int(item.get("defenders") or 0),
                        heavy=_NAMED_PIECES.get(item.get("heavy_piece") or ""), file=item.get("heavy_file"))
    if kind == "king_shelter":
        # At most two reasons: open file (the strongest; the fact sheet puts it first), damaged shield, colour hole.
        reasons = []
        named_queen = False
        heavy = (item.get("heavy") or [None])[0]
        if heavy:
            piece = _NAMED_PIECES.get(heavy.get("piece") or "", "rook")
            named_queen = piece == "queen"
            reasons.append(sentence("shelter.open_file", owner=owner, file=heavy.get("file"), piece=piece))
        damaged = int(item.get("damaged") or 0)
        if damaged >= 2:
            reasons.append(sentence("shelter.damaged", owner=owner, count=damaged))
        colour = _SHELTER_COLOURS.get(item.get("colour") or "")
        if colour:
            # No square name (no pawn is on it any more); only the bishop file (g or b).
            reasons.append(sentence("shelter.colour", owner=owner, colour=colour,
                                    file="g" if sq[:1] in ("g", "h") else "b"))
        if not reasons:
            return None
        # Do not repeat the queen if a reason already named it.
        return sentence("positional.king_shelter", owner=owner, square=sq, reasons=reasons[:2],
                        queen_note=not named_queen)
    if kind == "passed_pawn":
        return sentence("positional.passed_pawn", owner=owner, square=sq, to_go=int(item.get("to_go") or 0))
    if kind == "outpost_piece":
        return sentence("positional.outpost_piece", owner=owner, square=sq,
                        piece=_NAMED_PIECES.get(item.get("piece") or ""))
    if kind == "rook_seventh":
        return sentence("positional.rook_seventh", owner=owner, square=sq,
                        pawns=int(item.get("pawns_on_rank") or 0))
    return None


def _file_segment(top: str, king: str) -> list[str]:
    lo, hi = sorted((int(top[1]), int(king[1])))
    return [f"{top[0]}{r}" for r in range(lo, hi + 1)]


def positional_marks(item: dict) -> list[dict]:
    """Board marks, drawn only while pointing at the line; `mark` is a palette `squares` key (`weak_point`,
    `key_square`, `passed_path`, `open_file`)."""
    kind, sq = item.get("kind"), str(item.get("square") or "")
    marks: list[dict] = []
    if kind in ("weak_pawn", "king_shelter"):
        marks.append({"square": sq, "mark": "weak_point"})
    if kind == "king_shelter":
        for heavy in (item.get("heavy") or [])[:1]:          # only the one file the sentence names
            if heavy.get("square"):
                marks += [{"square": s, "mark": "open_file"} for s in _file_segment(heavy["square"], sq) if s != sq]
    elif kind == "passed_pawn":
        marks.append({"square": sq, "mark": "passed_path", "part": "pawn"})
        # The pawn's owner is opposite the weak side (`color`): Black's weakness means a White pawn going up.
        step = 1 if item.get("color") == "black" else -1
        rank = int(sq[1])
        for _ in range(int(item.get("to_go") or 0)):
            rank += step
            if 1 <= rank <= 8:
                marks.append({"square": f"{sq[0]}{rank}", "mark": "passed_path", "part": "path"})
    elif kind == "outpost_piece":
        marks.append({"square": sq, "mark": "key_square"})
    elif kind == "rook_seventh":
        marks.append({"square": sq, "mark": "key_square"})
        marks += [{"square": s, "mark": "weak_point"} for s in item.get("pawn_squares") or []]
    return marks


def positional_line_plans(factsheet) -> list[dict]:
    """The card's "weaknesses and key squares" lines (`kind: positional`, at most 2). The glyph is `best` when it
    favours the viewer, else `threat`; `tag` is `weakness` or `strength` (asset kinds), so my passed pawn is never
    "the opponent's weakness"."""
    out = []
    basis = get(factsheet, "positional", "basis", default=None)
    for item in positional_items(factsheet):
        plan = positional_sentence_plan(item)
        if not plan:
            continue
        favours = ME if item["owner"] == OPPONENT else OPPONENT
        if item["kind"] in POSITIONAL_ASSET_KINDS:
            tag, tag_side = "strength", favours
        else:
            tag, tag_side = "weakness", ME if item["owner"] == ME else OPPONENT
        marks = positional_marks(item)
        row = line("positional", plan,
                   list(dict.fromkeys(m["square"] for m in marks if m["mark"] != "open_file")), [])
        row["positional"] = {"key": item["kind"], "owner": item["owner"], "favours": favours, "tag": tag,
                             "tag_side": tag_side, "semantic": "best" if favours == ME else "threat",
                             "basis": basis, "marks": marks}
        out.append(row)
    return out


# --- The "why" line ---

def _draw_why(parts: list[dict], played: dict, mover, best: dict | None, *, avoid: bool) -> dict:
    """The "why" line of a draw ending: `parts` holds the draw sentence; with `avoid`, a move that plays on is added."""
    moves = [move(played["san"], played.get("uci"), "played")]
    if avoid and best is not None:
        parts.append(sentence("why.claimed_draw_avoid", mover=mover, best=best["san"]))
        moves.append(move(best["san"], best.get("uci"), "best"))
    return line("why", sentence("why", parts=parts), [], [m for m in moves if m.get("uci")])


def why_plan(factsheet) -> dict | None:
    """The summary card's "why" line (`kind: why`, several sentences), or None; says only what the fact sheet has.
    Bad move: refutation motif or best reply, then the missed tactic or best move. Played = best: that plus the fate of
    the pre-move threat (a bad judgement is told as is). Decent, book and best-set moves: that fact plus the best move.
    It states the move's facts and never the judging rules (decided-position relief, noise, what a search missed); the
    coach gets those through `judgement.honesty_text`."""
    judgement = get(factsheet, "engine", "judgement", default=None)
    played = get(factsheet, "engine", "played", default=None)
    best = recommended(factsheet)              # without it, nothing is called "best"
    if not judgement or not played or not played.get("san"):
        return None
    label = judgement.get("label")
    mover = mover_side(factsheet)
    played_san = played["san"]
    squares: list[str] = []
    moves: list[dict] = []
    parts: list[dict] = []
    # Stale lines (shallower than line 1) are not called good; the judgement's own set is unchanged.
    stale = stale_sans(factsheet)
    names = [n for n in best_set_names(factsheet) if n not in stale]
    others = [n for n in names if n != played_san][:BEST_SET_NAMES - 1]
    in_set = played_in_best_set(factsheet)
    book = book_shown(factsheet)

    rule = claimed_draw(factsheet)
    if rule is not None:
        # The game ended there, so no refutation or threat; if a win was drawn, name a move to play on.
        outcome = _draw_outcome(judgement)
        parts.append(sentence("why.claimed_draw", san=played_san, mover=mover, rule=rule, outcome=outcome))
        return _draw_why(parts, played, mover, best, avoid=outcome == "gave_up")

    over = game_over(factsheet)
    if over is not None:
        # The game ended with this move: the result, and for a bad move the move that kept the game going.
        parts.append(sentence("why.game_over", san=played_san, mover=mover, kind=over))
        moves.append(move(played_san, played.get("uci"), "played"))
        if label in BAD_LABELS and best and best.get("san"):
            parts.append(sentence("why.best", mover=mover, best=best["san"]))
            moves.append(move(best["san"], best.get("uci"), "best"))
        return line("why", sentence("why", parts=parts), [], [m for m in moves if m.get("uci")])

    allowed = allowed_draw(factsheet)
    if allowed is not None:
        # The drop came from the draw, not a refutation line; name a move that does not allow it, if any (`best` is
        # neither the played nor a draw-allowing move, so it is better than the draw).
        parts.append(sentence("why.allowed_draw", san=played_san, mover=mover, rule=allowed,
                              drop=judgement.get("drop")))
        return _draw_why(parts, played, mover, best, avoid=True)

    if book is not None and label in BAD_LABELS:
        # A theory move that still loses over a point (a bad opening or trap): say that first.
        parts.append(sentence("why.book_bad", san=played_san, mover=mover, opening=opening_name(book),
                              drop=judgement.get("drop")))

    if book is not None and label == "ok":
        # A known opening move; the engine's first choice is only an extra.
        parts.append(sentence("why.book", san=played_san, mover=mover, opening=opening_name(book)))
        if played_is_best(factsheet):
            parts.append(sentence("why.book_engine_best"))
            moves.append(move(played_san, played.get("uci"), "played"))
        elif best and best.get("san"):
            parts.append(sentence("why.book_engine_first", best=best["san"]))
            moves.append(move(best["san"], best.get("uci"), "best"))
    elif played_is_best(factsheet) and label in BAD_LABELS and not in_set:
        parts.append(sentence("why.engine_best", san=played_san, mover=mover))
        moves.append(move(played_san, played.get("uci"), "played"))
    elif played_is_best(factsheet) and label != "unjudged":
        parts.append(sentence("why.engine_best", san=played_san, mover=mover))
        if in_set and others:
            parts.append(sentence("why.also_good", names=others))
        moves.append(move(played_san, played.get("uci"), "played"))
        before = before_threat(factsheet) or {}
        threat_san = (before.get("moves_san") or [""])[0]
        status = prevented_by_played(factsheet)
        if status == "prevented":
            parts.append(sentence("why.prevented", mover=mover, threat=threat_san))
        elif status == "defused":
            parts.append(sentence("why.defused", mover=mover, threat=threat_san))
            moves.append(move(threat_san, (before.get("moves_uci") or [""])[0], "threat"))
    elif label in BAD_LABELS:
        after = get(factsheet, "threats", "after_played", default=None)
        ref = motif_of(factsheet, "refutation")
        if ref is not None:
            # A confirmed motif is more precise than the threat classification ("the move targets ...").
            parts.append(refutation_plan(factsheet, ref, played_san))
            if (get(factsheet, "threats", "still_there_after_played", default=False)
                    and ref.get("sub") != "ignored_threat"):
                parts.append(sentence("why.old_threat"))
            squares += motif_squares(ref)
            # Arrows must be playable on the current board: for a mid-line key move draw the first reply; the tactic
            # line draws the key move itself.
            if ref.get("move_uci") and not ref.get("pre_uci"):
                moves.append(move(ref.get("move_san"), ref.get("move_uci"), "threat"))
            elif played.get("refutation_uci"):
                moves.append(move((played.get("refutation_san") or [None])[0], played["refutation_uci"][0], "threat"))
        elif isinstance(after, dict) and after.get("moves_san") and after.get("moves_uci"):
            reply_san, reply_uci = after["moves_san"][0], after["moves_uci"][0]
            clause = threat_clause_plan(factsheet, "after_played", after)
            if clause:
                parts.append(sentence("why.reply_clause", san=played_san, mover=mover, reply=reply_san, clause=clause))
            else:
                parts.append(sentence("why.reply", san=played_san, mover=mover, reply=reply_san))
            if get(factsheet, "threats", "still_there_after_played", default=False):
                parts.append(sentence("why.old_threat"))
            squares += threat_squares(factsheet, "after_played", after)
            moves.append(move(reply_san, reply_uci, "threat"))
        if best and best.get("san"):
            missed = motif_of(factsheet, "missed")
            if missed is not None:
                parts.append(missed_plan(factsheet, missed, names, best["san"]))
            elif len(names) >= 2:
                parts.append(sentence("why.many_good", mover=mover, names=names))
            else:
                parts.append(sentence("why.best", mover=mover, best=best["san"]))
            moves.append(move(best["san"], best.get("uci"), "best"))
    elif in_set and (best is not None or played_is_top(factsheet)):
        # In the set but not line 1: "the best is X" would read as if it were not best. This comes first even when
        # winning; with nothing better than the played move (`played_equal`) there is no arrow.
        parts.append(sentence("why.in_best_set", san=played_san, mover=mover))
        if others:
            parts.append(sentence("why.also_good", names=others))
        if best is not None:
            moves.append(move(best["san"], best.get("uci"), "best"))
    elif label == "ok" and best and best.get("san"):
        # A move in an already won position is `ok` too and is told the same way.
        if len(names) >= 2:
            parts.append(sentence("why.ok_many", san=played_san, mover=mover, names=names))
        else:
            parts.append(sentence("why.ok", san=played_san, mover=mover, best=best["san"]))
        moves.append(move(best["san"], best.get("uci"), "best"))

    if not parts:
        return None
    return line("why", sentence("why", parts=parts), [s for s in dict.fromkeys(squares) if s],
                [m for m in moves if m.get("uci")])


def why_reply_san(factsheet) -> str | None:
    """The opponent's reply that the "why" line of a bad move names (the refutation motif's key move, or the best reply
    after the move), so no other line repeats it; None when the why names no reply. Follows `why_plan`'s branches."""
    label = _judgement(factsheet).get("label")
    if (label not in BAD_LABELS or claimed_draw(factsheet) or allowed_draw(factsheet)
            or played_is_best(factsheet)):
        return None
    ref = motif_of(factsheet, "refutation")
    if ref is not None:
        return None if ref.get("pre_uci") else ref.get("move_san")
    after = get(factsheet, "threats", "after_played", default=None)
    if isinstance(after, dict) and after.get("moves_san") and after.get("moves_uci"):
        return after["moves_san"][0]
    return None


def why_names_threat_fate(factsheet) -> bool:
    """Whether the "why" line already says what became of the pre-move threat (`why.prevented`/`why.defused`: the
    engine's best move, not a bad one). Follows `why_plan`'s branches."""
    label = _judgement(factsheet).get("label")
    if claimed_draw(factsheet) or allowed_draw(factsheet) or book_ok(factsheet) or label == "unjudged":
        return False
    if not played_is_best(factsheet) or (label in BAD_LABELS and not played_in_best_set(factsheet)):
        return False
    return prevented_by_played(factsheet) is not None


def allows_mate(factsheet) -> bool:
    """Whether the judged bad move lets the opponent mate: the eval after it is a mate against the mover, or the best
    reply heads for mate."""
    judgement = _judgement(factsheet)
    if judgement.get("label") not in BAD_LABELS or played_in_best_set(factsheet):
        return False
    mate = judgement.get("mate_after")
    if isinstance(mate, int) and not isinstance(mate, bool) and mate < 0:
        return True
    return get(factsheet, "threats", "after_played", "kind", default=None) == "mate"


# --- Fact panel ---

STUCK_MAX_SQUARES = 2
"""The least active piece is named only with at most this many squares to go to. Over 603 positions of 12 public games
the mover's least active piece had 0–2 squares in 280 (265 of them on their starting square) and 3 or more in the
rest, up to a queen with 24: past 2 squares the piece is not stuck, only the least mobile one."""

_START_SQUARES = {"knight": ("b1", "g1", "b8", "g8"), "bishop": ("c1", "f1", "c8", "f8"),
                  "rook": ("a1", "h1", "a8", "h8"), "queen": ("d1", "d8")}


def stuck_piece(factsheet) -> dict | None:
    """The mover's least active piece (`features.now.worst_piece`) when it is really stuck, else None: at most
    `STUCK_MAX_SQUARES` squares, and not a piece that has simply not moved yet. A knight or bishop still at home after
    the opening counts; a rook or queen at home does not (they wait there until lines open), nor anything at home in the
    opening (that is development, not a stuck piece)."""
    my_color = get(factsheet, "context", "my_color", default="white")
    worst = (get(factsheet, "features", "now", "worst_piece", default={}) or {}).get(my_color)
    if not isinstance(worst, dict) or not worst.get("piece"):
        return None
    mobility = worst.get("mobility")
    if not isinstance(mobility, int) or isinstance(mobility, bool) or mobility > STUCK_MAX_SQUARES:
        return None
    kind = worst.get("type")
    if worst.get("square") in _START_SQUARES.get(kind, ()):
        phase = get(factsheet, "context", "phase", default=None) or get(factsheet, "features", "now", "phase")
        if kind not in ("knight", "bishop") or phase in (None, "opening"):
            return None
    return worst


def plan_routes(factsheet) -> list[dict]:
    """The mover's manoeuvres in the best line (`engine_plan.maneuvers`) worth naming: `{maneuver, route}`. A route that
    comes back to a square it left (Rh2 → h1 → h2) is a shuffle, not a plan."""
    if blind_top_line(factsheet):
        return []
    out = []
    for man in get(factsheet, "engine_plan", "maneuvers", default=[]) or []:
        route = [sq for sq in (man.get("route") or []) if isinstance(sq, str)] if isinstance(man, dict) else []
        if len(route) >= 2 and len(set(route)) == len(route):
            out.append({"maneuver": man, "route": route})
    return out


def only_move_count(width: Any) -> int | None:
    """`depth_width.width_ok_moves` as the card says it: 1 when it is the only decent move, else None. A larger count is
    capped by the engine's three lines, and the decent moves themselves are on the alternatives line."""
    return 1 if width == 1 else None


def _viewer_diff(factsheet, diff: Any) -> Any:
    """Material diff: mover's side → viewer's side."""
    if not isinstance(diff, (int, float)):
        return None
    return diff if viewer_moves(factsheet) else -diff


def delta_value_plan(factsheet, feature: str, data: dict) -> dict | None:
    """Sentence plan for one delta cell (structured value `data`, mover's side), or None if nothing can be said."""
    side = mover_side(factsheet)
    if feature == "material":
        diff = _viewer_diff(factsheet, data.get("diff") or 0)
        if not isinstance(diff, (int, float)):
            return None
        return sentence("delta_value.material", diff=int(diff))
    if feature == "bishop_pair":
        return sentence("delta_value.bishop_pair", side=side, has=bool(data.get("has")))
    if feature == "passed_pawns":
        return sentence("delta_value.passed_pawns", side=side, count=data.get("count") or 0)
    if feature == "king_safety":
        count = data.get("attackers")
        if not isinstance(count, int):
            return None
        return sentence("delta_value.king_safety", side=side, count=count)
    if feature == "development":
        score = data.get("score")
        if score is None:
            return None
        return sentence("delta_value.development", side=side, score=score)
    return None


def _same_value(a: dict, b: dict) -> bool:
    """Whether two value plans say the same on screen (compared by text, so 3 and 3.0 differ)."""
    return repr(a) == repr(b)


def delta_rows(factsheet) -> list[dict]:
    """Best vs played comparison rows (`delta` sentences): changed features whose two values can be said and differ.
    Only for a move that lost something (`move_lost`); a move as good as the best has no difference to explain."""
    if recommended(factsheet) is None or blind_top_line(factsheet) or not move_lost(factsheet):
        return []                              # no "best" to compare, or nothing lost
    rows = []
    in_set = played_in_best_set(factsheet)
    for row in get(factsheet, "features", "delta", default=[]) or []:
        if not row.get("changed"):
            continue
        best, played = row.get("best_data"), row.get("played_data")
        if not isinstance(best, dict) or not isinstance(played, dict):
            continue
        feature = row.get("feature") or ""
        pair = (delta_value_plan(factsheet, feature, best), delta_value_plan(factsheet, feature, played))
        if pair[0] is None or pair[1] is None or _same_value(pair[0], pair[1]):
            continue
        rows.append(sentence("delta", feature=feature, first_in_set=in_set,
                             best=pair[0], played=pair[1]))
    return rows


def fact_line_plans(factsheet: dict) -> list[dict]:
    """Line plans of the fact panel, in order: `{kind, key, params, squares[], moves[]}` (+ `motif`, `positional`).
    Near a threshold (search noise σ≈0.03) or in a decided position the honesty line is first."""
    lines: list[dict] = []
    judgement = get(factsheet, "engine", "judgement", default=None)
    played = get(factsheet, "engine", "played", default=None)
    mover = mover_side(factsheet)

    # 0) Honesty: first when near a threshold, in a decided position, or after a claimed draw.
    if judgement and (near(factsheet) or decided_kind(judgement) or claimed_draw(factsheet)
                      or allowed_draw(factsheet)):
        honesty = honesty_plan(factsheet)
        if honesty:
            lines.append(line("honesty", honesty, [], []))

    # 1) Judgement
    if judgement and played:
        label = judgement.get("label", "ok")
        badge = judgement.get("badge") or ""
        drop = judgement.get("drop")
        band = judgement.get("label_band") or []
        san = played.get("san") or ""
        book = book_shown(factsheet)
        if label == "unjudged":
            plan = sentence("judgement.unjudged", mover=mover, san=san)
        elif decided_kind(judgement) == "winning":
            plan = sentence("judgement.winning", mover=mover, san=san)
        elif book_ok(factsheet):
            # Theory move: not counted as an inaccuracy.
            plan = sentence("judgement.book", mover=mover, san=san, opening=opening_name(book or {}))
        elif played_in_best_set(factsheet):
            # No drop number; `noise` says once that a raw drop of 0.1 or more is calculation noise.
            plan = sentence("judgement.best_set", mover=mover, san=san, engine_best=played_is_best(factsheet),
                            noise=drop_visible(drop))
        elif near(factsheet) and len(band) == 2 and band[0] != band[1]:
            # A losing theory move: the line says that first too (`opening` is set).
            plan = sentence("judgement.near", mover=mover, san=san, drop=drop, low=band[0], high=band[1],
                            opening=opening_name(book or {}) if book is not None else None)
        elif book is not None and label in BAD_LABELS:
            plan = sentence("judgement.book_bad", mover=mover, san=san, label=label, badge=badge, drop=drop,
                            opening=opening_name(book or {}))
        else:
            plan = sentence("judgement.plain", mover=mover, san=san, label=label, badge=badge, drop=drop)
        lines.append(line("judgement", plan, squares_of(played.get("uci")),
                          [move(played.get("san"), played.get("uci"), "played")]))
    elif played:
        lines.append(line("judgement", sentence("judgement.pending", mover=mover, san=played.get("san") or ""),
                          squares_of(played.get("uci")), [move(played.get("san"), played.get("uci"), "played")]))

    # 1b) Why: the frontend lifts it into the summary card.
    why = why_plan(factsheet)
    if why:
        lines.append(why)
    if game_over(factsheet) is not None:
        # The game ended with this move: the result and the judgement only, nothing about play going on.
        return _tidy(lines)
    # 1c) Tactic lines
    lines.extend(motif_line_plans(factsheet))
    # 1d) Weaknesses and key squares
    lines.extend(positional_line_plans(factsheet))

    # 2) Best move and its line: the recommended move; with none and the played move at MultiPV 1, the played move.
    best = recommended(factsheet)
    if best is not None:
        key = "best.first_in_set" if played_in_best_set(factsheet) else "best.best"   # "first choice" in a set
    elif played_is_best(factsheet) and played:
        best, key = played, "best.played"
    if best is not None:
        pv = best.get("pv_san", [])[:4]
        lines.append(line("best", sentence(key, mover=mover, best=best.get("san") or "", pv=list(pv)),
                          squares_of(best.get("uci")),
                          [move(best.get("san"), best.get("uci"), "best")]
                          + [move(s, u, "best_pv") for s, u in
                             zip(best.get("pv_san", [])[1:4], best.get("pv_uci", [])[1:4])]))

    # 3) Decent alternatives (`engine.alternatives`)
    alts = alternatives_of(factsheet)
    if alts:
        lines.append(line("alternatives", sentence("alternatives", moves=[a.get("san", "") for a in alts]),
                          [sq for a in alts for sq in squares_of(a.get("uci"))],
                          [move(a.get("san"), a.get("uci"), "alt") for a in alts]))

    # 4) Threat just before my move (null move), only when big enough to be called a threat. A threat still there after
    #    a bad move is the reply the "why" line already names (with "this threat was already there"), so it is not
    #    said again; the same goes for the after-move threat lines below.
    before = before_threat(factsheet)
    why_reply = why_reply_san(factsheet)
    still = get(factsheet, "threats", "still_there_after_played", default=False)
    if before and not (still and why_reply and (before.get("moves_san") or [None])[0] == why_reply):
        targets = before.get("targets") or []
        lines.append(line("threat",
                          sentence("threat", mover=mover, threat=(before.get("moves_san") or ["?"])[0],
                                   what=threat_what_plan(factsheet, "before_my_move", before),
                                   kind=before.get("kind"), targets=targets, gain=before.get("gain")),
                          squares_of((before.get("moves_uci") or [None])[0]) + targets,
                          [move(s, u, "threat") for s, u in
                           zip((before.get("moves_san") or [])[:3], (before.get("moves_uci") or [])[:3])]))

    # 5) What became of that threat: "it no longer works", not "it is stopped" (the sheet only knows the best reply
    #    changed and the eval holds). Played = best uses `prevented_by_played`; the engine's best move already has it
    #    in its "why" line, so only a move as good as the best (`played_equal`) gets the line here.
    prevents = get(factsheet, "threats", "what_best_prevents", default=None)
    if before and played_is_top(factsheet):
        status = None if why_names_threat_fate(factsheet) else prevented_by_played(factsheet)
        threat_san = before["moves_san"][0]
        threat_uci = (before.get("moves_uci") or [""])[0]
        played_san = (played or {}).get("san") or ""
        if status == "prevented":
            lines.append(line("threat_prevented", sentence("threat_prevented.played", mover=mover, played=played_san,
                                                           threat=threat_san), [], []))
        elif status == "defused":
            lines.append(line("threat_defused", sentence("threat_defused", mover=mover, played=played_san,
                                                         threat=threat_san),
                              squares_of(threat_uci), [move(threat_san, threat_uci, "threat")]))
    elif prevents and before and recommended(factsheet) is not None:
        lines.append(line("threat_prevented", sentence("threat_prevented.best", prevents=str(prevents)), [], []))
    after_played_threat = get(factsheet, "threats", "after_played", default=None)
    # In the best set, the after-played threat's `gain` is just the raw drop (noise); do not say the line loses.
    if (after_played_threat and after_played_threat.get("moves_san") and not played_in_best_set(factsheet)
            and after_played_threat["moves_san"][0] != why_reply):
        head_san = after_played_threat["moves_san"][0]
        head_uci = (after_played_threat.get("moves_uci") or [""])[0]
        gain = after_played_threat.get("gain") or 0.0
        plan = None
        if still:
            plan = sentence("threat_allowed", mover=mover, threat=head_san)
        elif threat_after(factsheet):
            # The loser is the mover (the opponent when looking at their move).
            plan = sentence("threat_after", mover=mover, reply=head_san,
                            what=threat_what_plan(factsheet, "after_played", after_played_threat),
                            kind=after_played_threat.get("kind"), gain=gain)
        if plan:
            lines.append(line("threat_allowed" if still else "threat_after", plan,
                              squares_of(head_uci) + list(after_played_threat.get("targets") or []),
                              [move(head_san, head_uci, "threat")]))

    # 6) Hanging pieces
    my_color = get(factsheet, "context", "my_color", default="white")
    for item in (get(factsheet, "tactics", "hanging", default=[]) or [])[:3]:
        mine = item.get("color") == my_color
        lines.append(line("hanging",
                          sentence("hanging", side=mover if mine else other_side(mover), piece=hanging_piece(item),
                                   square=item.get("square"), attackers=list(item.get("attackers", []))),
                          [item.get("square")] + list(item.get("attackers", [])), []))

    # 6b) Pins and exact mates in 1 on the current board (static facts)
    lines.extend(mate_threat_line_plans(factsheet))
    lines.extend(pin_line_plans(factsheet))

    # 7) Features: a stuck piece, pieces aimed at the king, a material difference (weak pawns come only through the
    #    positional group). A king nobody aims at and equal material are the default, so they are not said.
    now = get(factsheet, "features", "now", default={}) or {}
    worst = stuck_piece(factsheet)
    if worst:
        mobility = worst.get("mobility")
        mobility = mobility if isinstance(mobility, int) else None
        lines.append(line("feature",
                          sentence("feature.worst_piece", mover=mover, piece_label=worst.get("piece") or "",
                                   mobility=mobility,
                                   blockers=list(worst.get("blocked_by_own") or []) if mobility is not None else []),
                          [worst.get("square")] + list(worst.get("blocked_by_own", [])), []))
    ks = (now.get("king_safety") or {}).get(my_color) or {}
    attackers = ks.get("attackers_in_zone")
    if ks.get("king_square") and isinstance(attackers, int) and attackers > 0:
        lines.append(line("feature",
                          sentence("feature.king", mover=mover, square=ks.get("king_square"), castled=ks.get("castled"),
                                   attackers=attackers),
                          [ks.get("king_square")] + list(ks.get("attacker_squares", []))[:4], []))
    material = now.get("material") or {}
    diff = _viewer_diff(factsheet, material.get("diff"))
    if isinstance(diff, (int, float)) and int(diff) != 0:
        lines.append(line("feature", sentence("feature.material", diff=int(diff)), [], []))

    # 8) Best vs played comparison
    for row in delta_rows(factsheet)[:4]:
        lines.append(line("delta", row, [], []))

    # 9) The engine's plan: the mover's manoeuvre routes in the best line (`engine_plan`); not for a saved draw.
    for route in plan_routes(factsheet)[:2]:
        man = route["maneuver"]
        lines.append(line("plan", sentence("plan.maneuver", mover=mover, piece=piece_of_letter(man.get("piece") or ""),
                                           symbol=str(man.get("piece") or ""), route=route["route"]),
                          route["route"], []))

    # 10) The only decent move, and revealed depth
    dw = get(factsheet, "depth_width", default={}) or {}
    width = None if blind_top_line(factsheet) else dw.get("width_ok_moves")   # saved draw: other "ok" moves lose
    revealed = revealed_moves(factsheet)
    if width and (width == 1 or revealed is not None):
        lines.append(line("width", sentence("width", count=only_move_count(width), moves=revealed), [], []))

    return _tidy(lines)


def _tidy(lines: list[dict]) -> list[dict]:
    for row in lines:
        row["squares"] = [s for s in dict.fromkeys(row["squares"]) if s]
        row["moves"] = [m for m in row["moves"] if m.get("uci")]
    return lines


# --- Template answer: conclusion → evidence → principle → next ---

def decided_plan(factsheet: dict) -> dict:
    """A decided position: who is well ahead, with the pre-move eval (viewer's point of view)."""
    judgement = _judgement(factsheet)
    score = viewer_score(factsheet, judgement)
    score, mate = score if score is not None else (None, None)
    mover = mover_side(factsheet)
    leader = mover if decided_kind(judgement) == "winning" else other_side(mover)
    return sentence("conclusion.decided", leader=leader, score=score, mate=mate, viewer_known=viewer_known(factsheet))


def conclusion_plan(factsheet: dict, *, decided: bool = True) -> dict:
    """The answer's first sentence. It names the grade the card shows, never a nearby grade."""
    judgement = get(factsheet, "engine", "judgement", default=None)
    played = get(factsheet, "engine", "played", default=None)
    best = recommended(factsheet)
    if not played:
        if best:
            return sentence("conclusion.best_only", best=best["san"])
        return sentence("conclusion.unseen")
    who = {"san": played["san"], "mover": mover_side(factsheet)}
    if not judgement:
        return sentence("conclusion.no_judgement", **who)
    label = judgement.get("label")
    if claimed_draw(factsheet) is not None:
        return sentence("conclusion.claimed_draw", **who,
                        outcome=_draw_outcome(judgement), drop=judgement.get("drop"))
    if allowed_draw(factsheet) is not None:
        return sentence("conclusion.allowed_draw", **who, label=label, drop=judgement.get("drop"))
    if decided and decided_kind(judgement) is not None:
        return decided_plan(factsheet)
    book = book_shown(factsheet)
    if book is not None and label == "ok":
        return sentence("conclusion.book", **who, opening=opening_name(book))
    if book is not None and label in BAD_LABELS:
        return sentence("conclusion.book_bad", **who, label=label, drop=judgement.get("drop"))
    if played_in_best_set(factsheet):
        if played_is_best(factsheet):
            return sentence("conclusion.engine_best", **who)
        return sentence("conclusion.best_set", **who)
    if label == "ok":
        drop = judgement.get("drop")
        if drop is not None and drop < 0:
            return sentence("conclusion.ok_negative", **who)
        return sentence("conclusion.ok", **who, drop=drop)
    return sentence("conclusion.bad", **who, label=label, drop=judgement.get("drop"))


ANSWER_FOCUS = ("why", "best", "threat")
"""What a question asks for (`answer_plan(focus=)`): why the move was good or bad (the default order), the better move,
or what the opponent is up to. A pack reads it from the question's words."""

_FOCUS_KEYS = {
    "best": ("evidence.best", "missed.single", "missed.among_many"),
    "threat": ("refutation.", "evidence.threat", "evidence.threat_allowed", "evidence.threat_after",
               "evidence.prevented"),
}
"""Evidence keys (or key prefixes ending in ".") that answer each focus; they move to the front."""


def _focused(out: list[dict], focus: str | None) -> list[dict]:
    keys = _FOCUS_KEYS.get(focus or "")
    if not keys:
        return out

    def hit(plan: dict) -> bool:
        return any(plan["key"] == k or (k.endswith(".") and plan["key"].startswith(k)) for k in keys)

    return [p for p in out if hit(p)] + [p for p in out if not hit(p)]


def evidence_plans(factsheet: dict, focus: str | None = None) -> list[dict]:
    """Evidence candidates, in order; only what the fact sheet contains. Packs use the first few (`fit_answer`). Each
    move is named once: a reply the refutation already names is not told again as a threat, and a missed tactic that
    names the better move replaces "the best move is". A move that allows mate leads with the mate and leaves out the
    smaller facts. `focus` (`ANSWER_FOCUS`) moves the evidence the question asks about to the front."""
    out: list[dict] = []
    best = recommended(factsheet)
    played = get(factsheet, "engine", "played", default=None)
    mover = mover_side(factsheet)
    in_set = played_in_best_set(factsheet)
    label = get(factsheet, "engine", "judgement", "label", default=None)
    bad = bool(played and played.get("san") and label in BAD_LABELS and not in_set)
    mate = allows_mate(factsheet)
    after = get(factsheet, "threats", "after_played", default={}) or {}
    reply = (after.get("moves_san") or [None])[0] if not in_set else None    # in the set, the loss is drop noise
    named: str | None = None
    named_squares: list[str] = []
    missed = None
    # Tactical motifs come first: a confirmed name is the shortest explanation.
    if bad:
        ref = motif_of(factsheet, "refutation")
        if ref is not None:
            out.append(refutation_plan(factsheet, ref, played["san"]))
            named = None if ref.get("pre_uci") else ref.get("move_san")
            named_squares = list(ref.get("target_squares") or [])
        elif mate and reply:
            out.append(sentence("evidence.threat_after", mover=mover, reply=reply, gain=after.get("gain")))
            named = reply
        missed = motif_of(factsheet, "missed") if best and best.get("san") else None
        if missed is not None:
            out.append(missed_plan(factsheet, missed, [], best["san"]))
    if best and missed is None:
        # In the best set too, "the best move is X" would read as if it were not best (`first_in_set`).
        out.append(sentence("evidence.best", mover=mover, best=best["san"], pv=list(best.get("pv_san", [])[:4]),
                            first_in_set=in_set))
    if mate:
        return _focused(out, focus)

    before = before_threat(factsheet)
    if before and before["moves_san"][0] != named:
        out.append(sentence("evidence.threat", mover=mover, threat=before["moves_san"][0],
                            what=threat_what_plan(factsheet, "before_my_move", before), kind=before.get("kind"),
                            gain=before.get("gain")))
    if reply and reply != named:
        if get(factsheet, "threats", "still_there_after_played", default=False):
            out.append(sentence("evidence.threat_allowed", mover=mover, threat=reply))
        elif threat_after(factsheet):
            out.append(sentence("evidence.threat_after", mover=mover, reply=reply, gain=after.get("gain")))
    prevents = get(factsheet, "threats", "what_best_prevents", default=None)
    # With nothing better than the played move, decide as the fact panel does (`prevented_by_played`).
    if before and played_is_top(factsheet):
        prevents = before["moves_san"][0] if prevented_by_played(factsheet) == "prevented" else None
    if prevents and before and (recommended(factsheet) is not None or played_is_top(factsheet)):
        out.append(sentence("evidence.prevented", prevents=str(prevents)))

    # A hanging piece the refutation already takes is not told again.
    mine_hanging = [h for h in _my_hanging(factsheet) if h.get("square") not in named_squares]
    if mine_hanging:
        item = mine_hanging[0]
        out.append(sentence("evidence.hanging", mover=mover, piece=hanging_piece(item), square=item.get("square")))

    for row in delta_rows(factsheet):
        out.append(row)
        if len(out) >= 5:
            break

    dw = {} if blind_top_line(factsheet) else (get(factsheet, "depth_width", default={}) or {})
    if dw and revealed_moves(factsheet) is not None:
        out.append(sentence("evidence.revealed", moves=revealed_moves(factsheet)))
    elif only_move_count(dw.get("width_ok_moves")):
        out.append(sentence("evidence.width", count=1))

    stuck = stuck_piece(factsheet)
    if stuck:
        out.append(sentence("evidence.worst_piece", mover=mover, piece_label=stuck["piece"]))
    return _focused(out, focus)


def principle_plan(factsheet: dict) -> dict | None:
    """One principle line, only for an inaccuracy or worse and only when it follows from the reason for the drop, else
    None. It carries no side, so on the opponent's move it does not read as advice to the opponent."""
    judgement = _judgement(factsheet)
    if judgement.get("label") not in BAD_LABELS or played_in_best_set(factsheet):
        return None
    before = before_threat(factsheet)
    still = get(factsheet, "threats", "still_there_after_played", default=False)
    dw = get(factsheet, "depth_width", default={}) or {}
    width = dw.get("width_ok_moves") or 0

    allowed = allowed_draw(factsheet)
    if allowed is not None:
        return sentence("principle.allowed_draw", rule=allowed)
    if still and before:
        return sentence("principle.threat_first")
    ref = motif_of(factsheet, "refutation")
    if ref is not None:
        # The motif is the reason; one without a principle of its own (a mate, a promotion) gets none.
        key = principle_key(ref)
        return sentence("principle.motif", motif=key) if key else None
    if allows_mate(factsheet):
        return None
    if gave_away(factsheet):
        return sentence("principle.no_free_material")
    if dw.get("refutation_forcing"):
        return sentence("principle.forcing_first")
    if 0 < width <= 1:
        # Width 1 is not a quiet position: there is nothing to choose, the move must be found.
        return sentence("principle.single_move")
    stuck = stuck_piece(factsheet)
    best = recommended(factsheet)
    if dw.get("class") == "quiet" and stuck and best and (best.get("uci") or "")[:2] == stuck.get("square"):
        # A quiet loss where the better move frees exactly the stuck piece.
        return sentence("principle.quiet_worst_piece")
    return None


def next_plan(factsheet: dict) -> dict | None:
    """What to look at next. Only an allowed draw has something specific; otherwise None."""
    allowed = allowed_draw(factsheet)
    if allowed is not None:
        return sentence("next.allowed_draw", mover=mover_side(factsheet), rule=allowed)
    return None


def answer_plan(factsheet: dict, focus: str | None = None) -> dict:
    """Plan of the template answer: `{head, evidence, principle (or None), next (or None)}`. It states the result, never
    the judging rules: a decided position opens with who is ahead. After a claimed or allowed draw, how the game was
    drawn goes before the conclusion (and replaces it in a decided position). `focus` (`ANSWER_FOCUS`) orders the
    evidence for the question."""
    judgement = get(factsheet, "engine", "judgement", default=None) or {}
    head = [conclusion_plan(factsheet)]
    kind = decided_kind(judgement) if judgement else None
    if claimed_draw(factsheet) is not None or allowed_draw(factsheet) is not None:
        honesty = honesty_plan(factsheet)
        if honesty:
            head = [honesty] if kind else [honesty, head[0]]
    over = game_over(factsheet)
    if over is not None:
        # The game ended with this move: the result and the judgement, no evidence, principle or next step.
        played = get(factsheet, "engine", "played", default=None) or {}
        if claimed_draw(factsheet) is None and played.get("san"):
            head = [sentence("conclusion.game_over", san=played["san"], mover=mover_side(factsheet), kind=over)]
            if over != "checkmate" and judgement and judgement.get("label") not in (None, "unjudged"):
                head.append(conclusion_plan(factsheet, decided=False))
        return {"head": head, "evidence": [], "principle": None, "next": None}
    return {"head": head, "evidence": evidence_plans(factsheet, focus), "principle": principle_plan(factsheet),
            "next": next_plan(factsheet)}


def fit_answer(head: str, evidence: Sequence[str], principle: str, tail: str, lo: int, hi: int,
               ellipsis: str = "…") -> str:
    """Pick the evidence count (tried in the order 3, 2, 4, 1, 5, 0) so the answer fits `lo`-`hi` characters. If none
    fits, a short answer says as much of its evidence as stays within `hi`; a long one uses 3 and is cut at `hi` with
    `ellipsis`."""
    def join(count: int) -> str:
        return " ".join(part for part in (head, " ".join(evidence[:count]), principle, tail) if part)

    for count in (3, 2, 4, 1, 5, 0):
        text = join(count)
        if lo <= len(text) <= hi:
            return text
    text = join(3)
    if len(text) < lo:
        return next((longer for longer in (join(n) for n in range(len(evidence), 3, -1)) if len(longer) <= hi), text)
    if len(text) > hi:
        text = text[:hi - 1].rstrip() + ellipsis
    return text


def walk_sentences(plan: Any) -> list[dict]:
    """All sentences in a plan, nested ones included; used to check that a pack has a renderer for every key."""
    out: list[dict] = []

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("key"), str) and isinstance(node.get("params"), dict):
                out.append({"key": node["key"], "params": node["params"]})
            for value in node.values():
                visit(value)
        elif isinstance(node, (list, tuple)):
            for value in node:
                visit(value)

    visit(plan)
    return out


__all__ = [
    "ME", "OPPONENT", "SIDES", "THREAT_MIN_GAIN", "BAD_LABELS", "MOTIFS", "MOTIF_SEMANTIC", "PRINCIPLE_MOTIFS",
    "POSITIONAL_MIN_PLIES", "DEEPER_DROP", "CLAIM_MIN_DROP", "POSITIONAL_KINDS", "POSITIONAL_ASSET_KINDS",
    "POSITIONAL_MAX", "PIECE_VALUES", "SENTENCES", "LINE_KINDS",
    "sentence", "line", "get", "viewer_moves", "mover_side", "other_side", "viewer_known", "negate", "squares_of", "move",
    "piece_of_letter", "piece_value", "target", "side_of_letter", "hanging_piece", "drop_visible", "moves_of_plies",
    "decided_kind", "book_of", "book_shown", "book_ok", "opening_name", "played_is_best", "played_in_best_set", "best_set_names",
    "near", "viewer_score", "honesty_plan",
    "before_threat", "threat_after", "threat_board", "threat_pieces", "split_capture", "threat_what_plan",
    "threat_clause_plan", "threat_squares", "prevented_by_played",
    "motif_of", "is_known_motif", "principle_key", "quiet_line", "positional_note_plan",
    "claim_ok", "motif_targets", "motif_squares", "motif_body_plan", "refutation_plan", "missed_plan",
    "motif_sentence_plan", "motif_line_plans", "pin_line_plans", "mate_threat_line_plans",
    "positional_items", "positional_sentence_plan", "positional_marks", "positional_line_plans",
    "why_plan", "delta_value_plan", "delta_rows", "fact_line_plans", "claimed_draw",
    "allowed_draw", "recommended", "no_recommendation", "alternatives_of", "played_is_top", "explanation_uci", "stale_sans",
    "blind_top_line",
    "why_reply_san", "why_names_threat_fate", "allows_mate", "STUCK_MAX_SQUARES", "stuck_piece", "plan_routes",
    "only_move_count",
    "decided_plan", "conclusion_plan", "ANSWER_FOCUS", "evidence_plans", "principle_plan", "next_plan", "answer_plan",
    "fit_answer", "walk_sentences",
]

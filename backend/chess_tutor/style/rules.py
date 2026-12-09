"""Thresholds of the playstyle report; `shared/style_rules.json` is a copy (`tests/test_shared_parity.py` checks).

The frozen exe does not ship `shared/`, so the backend never reads the JSON. Basis: `docs/PLAYSTYLE.md`.
"""
from __future__ import annotations

TIME_CLASSES = ("bullet", "blitz", "rapid")
"""Time classes that get a report, never mixed (daily games refill the clock every move)."""

PIECE_VALUES = {"p": 1, "n": 3, "b": 3, "r": 5, "q": 9}

TIME_TROUBLE_SHARE = 0.10
"""Time trouble: clock left after the move < base time × this (a fixed 10 s is too coarse for bullet, late for rapid)."""

CLOCK_LOW, CLOCK_OK = "low", "ok"
"""Deep analysis `clock_state`: low when my clock before the move is under `TIME_TROUBLE_SHARE` of base; NULL without
a clock."""

CLOCK_STATES = (CLOCK_LOW, CLOCK_OK)

HANG_NET = -2
"""A move "leaves a piece hanging" when material won right away − the opponent's best SEE reply ≤ this (about a free
piece; 1–2 pawn mistakes cannot be caught statically)."""

CAPTURE_NET = 2

CAPTURE_MARGIN = 2

MATERIAL_LOSS = -2

SUSTAINED_LEAD = 3
"""Threshold of a material lead or deficit (±3)."""

SUSTAINED_PLIES = 3
"""A lead is "sustained" when the same side keeps it this many plies (skips mid-exchange gaps)."""

ENDGAME_PIECES = 6

OPENING_PLIES = 20

OPENING_CLOCK_MOVES = 10

CASTLE_MIN_PLIES = 30

WINDOWS = {"bullet": 300, "blitz": 150, "rapid": 150}
"""Games per period, because a 25% relative change in per-move rates takes about 300 games to see."""

VERDICT_Z = 2.58
"""A strength or weakness (me vs opponents) needs |z| ≥ this and a relative gap ≥ `VERDICT_REL`."""

VERDICT_REL = 0.25

CHANGE_Z_FINDING = 2.58

CHANGE_Z_WATCH = 1.96

CHANGE_MIN_REL = 0.25

CHANGE_MIN_EVENTS = 20

CHANGE_MIN_GAMES = 50

OPENING_SHOW_N = 30

OPENING_CLAIM_N = 100
"""A claim needs at least this many games, or an interval that excludes the overall score."""

MIN_GAMES = 150

HIGHLIGHTS_MAX = 3

EN_PRISE_NET = 2
"""A piece already hanging before the move by at least this much (SEE) is an existing threat (`ignored_threat`)."""

SUBTYPE_MIN_N = 20

CAPTURE_DECIDED = 5

KINGSIDE_PUSH_MOVES = 10

OPEN_CENTER_MOVE = 12

OPEN_CENTER_KING_FILES = (2, 3, 4, 5)
"""The king must be on these files (c–f, 0 = a); a king walked to g/h is not "central"."""

HABIT_LOSS_MOVES = 10

HABIT_LOSS = -2

HABIT_MIN_N = 20


def as_json() -> dict:
    """Same shape as `shared/style_rules.json` without the description strings; a parity test compares the two."""
    return {
        "time_classes": list(TIME_CLASSES),
        "piece_values": dict(PIECE_VALUES),
        "time_trouble_share": TIME_TROUBLE_SHARE,
        "hang_net": HANG_NET,
        "capture_net": CAPTURE_NET,
        "capture_margin": CAPTURE_MARGIN,
        "material_loss": MATERIAL_LOSS,
        "sustained_lead": SUSTAINED_LEAD,
        "sustained_plies": SUSTAINED_PLIES,
        "endgame_pieces": ENDGAME_PIECES,
        "opening_plies": OPENING_PLIES,
        "opening_clock_moves": OPENING_CLOCK_MOVES,
        "castle_min_plies": CASTLE_MIN_PLIES,
        "windows": dict(WINDOWS),
        "verdict": {"z": VERDICT_Z, "min_rel": VERDICT_REL},
        "change": {"z_finding": CHANGE_Z_FINDING, "z_watch": CHANGE_Z_WATCH, "min_rel": CHANGE_MIN_REL,
                   "min_events": CHANGE_MIN_EVENTS, "min_games": CHANGE_MIN_GAMES},
        "openings": {"show_n": OPENING_SHOW_N, "claim_n": OPENING_CLAIM_N},
        "min_games": MIN_GAMES,
        "highlights_max": HIGHLIGHTS_MAX,
        "en_prise_net": EN_PRISE_NET,
        "subtype_min_n": SUBTYPE_MIN_N,
        "capture_decided": CAPTURE_DECIDED,
        "habits": {"kingside_push_moves": KINGSIDE_PUSH_MOVES, "open_center_move": OPEN_CENTER_MOVE,
                   "open_center_king_files": list(OPEN_CENTER_KING_FILES),
                   "loss_moves": HABIT_LOSS_MOVES, "loss": HABIT_LOSS, "min_n": HABIT_MIN_N},
    }


__all__ = [
    "TIME_CLASSES", "PIECE_VALUES", "TIME_TROUBLE_SHARE", "HANG_NET", "CAPTURE_NET", "CAPTURE_MARGIN",
    "MATERIAL_LOSS", "SUSTAINED_LEAD", "SUSTAINED_PLIES", "ENDGAME_PIECES", "OPENING_PLIES",
    "OPENING_CLOCK_MOVES", "CASTLE_MIN_PLIES", "WINDOWS", "VERDICT_Z", "VERDICT_REL", "CHANGE_Z_FINDING",
    "CHANGE_Z_WATCH", "CHANGE_MIN_REL", "CHANGE_MIN_EVENTS", "CHANGE_MIN_GAMES", "OPENING_SHOW_N",
    "OPENING_CLAIM_N", "MIN_GAMES", "HIGHLIGHTS_MAX", "EN_PRISE_NET", "SUBTYPE_MIN_N", "CAPTURE_DECIDED",
    "KINGSIDE_PUSH_MOVES", "OPEN_CENTER_MOVE", "OPEN_CENTER_KING_FILES", "HABIT_LOSS_MOVES", "HABIT_LOSS",
    "HABIT_MIN_N",
    "as_json",
]

"""Shared import model: `Game`, `Ply` and the functions that normalise each platform's raw shape (Chess.com PubAPI,
Lichess API, pasted PGN). `Game` is flat, 1:1 with the `games` columns; `game_summary()` builds the nested API shape."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Mapping
from urllib.parse import unquote

from ..config import env, load_env
from .accounts import account_usernames


def my_usernames() -> frozenset[str]:
    """The user's own usernames (lowercase), the basis for `my_color`: `CHESS_TUTOR_USERNAME` (comma-separated) plus
    the imported accounts. Reads `.env` and the DB, so call it once and pass the result as `me`, not per game."""
    load_env()
    raw = env("CHESS_TUTOR_USERNAME") or ""
    names = {name.strip().lower() for name in raw.split(",") if name.strip()}
    return frozenset(names | account_usernames())


RESULTS = ("win", "loss", "draw")

# Chess.com PubAPI per-player result code to our termination. The loser's code carries the reason ("win" does not).
_LOSS_CODE_TO_TERMINATION: dict[str, str | None] = {
    "checkmated": "checkmate",
    "resigned": "resign",
    "timeout": "timeout",
    "abandoned": "abandon",
    "lose": None,                 # variant rules only; the reason is unknown
    "kingofthehill": None,
    "threecheck": None,
    "bughousepartnerlose": None,
}

_DRAW_CODE_TO_TERMINATION: dict[str, str] = {
    "agreed": "draw_agreed",
    "repetition": "draw_repetition",
    "stalemate": "draw_stalemate",
    "insufficient": "draw_insufficient",
    "timevsinsufficient": "draw_insufficient",  # flag fall + opponent lacks mating material = draw
    "50move": "draw_50move",
}

_HAS_DIGIT = re.compile(r"\d")


@dataclass(frozen=True)
class Ply:
    """One ply: `ply` counts from 1, `side` is who moved, `fen_after` is the 6-field FEN after the move (never sent to
    the screen)."""
    ply: int
    san: str
    uci: str
    fen_after: str
    clock_s: float | None
    spent_s: float | None
    side: str  # "white" | "black"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Game:
    """One game. Maps 1:1 to the `games` table columns."""
    id: str
    source: str               # "chesscom" | "lichess" | "pgn"
    source_id: str
    url: str | None = None
    end_time: int | None = None          # epoch seconds (UTC)
    time_class: str | None = None        # bullet | blitz | rapid | daily | classical(Lichess)
    time_control: str | None = None      # raw string ("600", "600+5", "1/259200")
    rated: int = 0
    white_name: str | None = None
    white_rating: int | None = None
    black_name: str | None = None
    black_rating: int | None = None
    my_color: str | None = None          # "white" | "black" | None (not my game)
    result: str | None = None            # win | loss | draw, from my view
    # checkmate | resign | timeout | abandon | draw_agreed | draw_repetition | draw_stalemate | draw_insufficient |
    # draw_50move; no other value is stored.
    termination: str | None = None
    eco: str | None = None
    opening_family: str = ""
    opening_name: str = ""
    plies: int = 0
    pgn: str = ""
    analyzable: int = 1                  # 0 for non-standard chess
    moves: list[Ply] = field(default_factory=list)  # not stored in the DB (parsed from the PGN when needed)

    def to_row(self) -> dict:
        """The dict for the `games` INSERT (`moves` left out)."""
        row = asdict(self)
        row.pop("moves", None)
        return row


# Column order of the `games` table, shared by INSERT and SELECT.
GAME_COLUMNS = (
    "id", "source", "source_id", "url", "end_time", "time_class", "time_control", "rated",
    "white_name", "white_rating", "black_name", "black_rating",
    "my_color", "result", "termination",
    "eco", "opening_family", "opening_name", "plies", "pgn", "analyzable",
)

# Idempotent: no conflict target, so both the `id` PK and `UNIQUE(source, source_id)` apply.
INSERT_GAME_SQL = (
    f"INSERT INTO games ({', '.join(GAME_COLUMNS)}) "
    f"VALUES ({', '.join(':' + c for c in GAME_COLUMNS)}) "
    "ON CONFLICT DO NOTHING"
)


def game_summary(row: Mapping[str, Any], analysis: Mapping[str, Any] | None = None) -> dict:
    """`games` row to `GameSummary`. `pgn` is never included (list responses would grow to several MB); without
    `analysis` it is filled as not yet run."""
    return {
        "id": row["id"],
        "source": row["source"],
        "url": row.get("url"),
        "end_time": row.get("end_time"),
        "time_class": row.get("time_class"),
        "rated": bool(row.get("rated")),
        "white": {"name": row.get("white_name"), "rating": row.get("white_rating")},
        "black": {"name": row.get("black_name"), "rating": row.get("black_rating")},
        "my_color": row.get("my_color"),
        "result": row.get("result"),
        "termination": row.get("termination"),
        "eco": row.get("eco"),
        "opening_family": row.get("opening_family") or "",
        "opening_name": row.get("opening_name") or "",
        "plies": row.get("plies") or 0,
        "analyzable": bool(row.get("analyzable", 1)),
        "analysis": (dict(analysis) if analysis
                     else {"state": "none", "done": 0, "total": 0, "job_id": None}),
    }


def game_detail(row: Mapping[str, Any], plies: Iterable[Ply],
                analysis: Mapping[str, Any] | None = None) -> dict:
    """`GameDetail` = `GameSummary` + all plies: the `plies` key becomes the array and `ply_count` the count."""
    detail = game_summary(row, analysis=analysis)
    items = [p.to_dict() for p in plies]
    detail["ply_count"] = detail["plies"]
    detail["plies"] = items
    return detail


def detect_my_color(white_name: str | None, black_name: str | None,
                    me: str | Iterable[str] | None = None) -> str | None:
    """My colour from the usernames (case-insensitive); None if the game is not mine. `me` is one or several
    usernames, else `my_usernames()`."""
    if me is None:
        targets = my_usernames()
    elif isinstance(me, str):
        targets = frozenset({me.strip().lower()} - {""})
    else:
        targets = frozenset(name.strip().lower() for name in me if name and name.strip())
    if not targets:
        return None
    if (white_name or "").strip().lower() in targets:
        return "white"
    if (black_name or "").strip().lower() in targets:
        return "black"
    return None


def opening_slug(eco_url: str | None) -> str:
    """The slug of an ECO URL: `.../openings/Sicilian-Defense-Najdorf-Variation-6.Be3-e5` gives
    `Sicilian-Defense-Najdorf-Variation-6.Be3-e5`."""
    if not eco_url:
        return ""
    return unquote(str(eco_url).strip().rstrip("/").rsplit("/", 1)[-1])


def opening_family(eco_url: str | None) -> str:
    """Opening family: the part of the slug before the first token containing a digit (`Sicilian Defense Najdorf
    Variation` above); Chess.com slugs append move tokens, which would scatter families into hundreds."""
    tokens = [t for t in opening_slug(eco_url).split("-") if t]
    if not tokens:
        return ""
    head: list[str] = []
    for token in tokens:
        if _HAS_DIGIT.search(token):
            break
        head.append(token)
    # If the first token already has a digit, the family cannot be cut; return it whole.
    return " ".join(head or tokens)


def opening_name(eco_url: str | None) -> str:
    """Full name including the moves: the slug with '-' turned into spaces."""
    return " ".join(t for t in opening_slug(eco_url).split("-") if t)


def normalize_result(my_code: str | None, opp_code: str | None) -> tuple[str | None, str | None]:
    """Chess.com's two per-player result codes to `(result, termination)`: `result` from my view, `termination` from
    the loser's code."""
    mine = (my_code or "").strip().lower()
    opp = (opp_code or "").strip().lower()

    if mine in _DRAW_CODE_TO_TERMINATION:
        return "draw", _DRAW_CODE_TO_TERMINATION[mine]
    if mine == "win":
        return "win", _LOSS_CODE_TO_TERMINATION.get(opp)
    if not mine:
        return None, None
    return "loss", _LOSS_CODE_TO_TERMINATION.get(mine)


def result_from_tag(tag: str | None, perspective: str) -> str | None:
    """PGN `Result` tag to win/loss/draw from `perspective` (my colour; White if the game is not mine)."""
    if tag == "1/2-1/2":
        return "draw"
    if tag == "1-0":
        return "win" if perspective == "white" else "loss"
    if tag == "0-1":
        return "win" if perspective == "black" else "loss"
    return None


_TERMINATION_PATTERNS: tuple[tuple[str, str], ...] = (
    ("checkmate", "checkmate"),
    ("resign", "resign"),
    ("on time", "timeout"),
    ("time forfeit", "timeout"),
    ("timeout", "timeout"),
    ("abandon", "abandon"),
    ("agreement", "draw_agreed"),
    ("agreed", "draw_agreed"),
    ("repetition", "draw_repetition"),
    ("stalemate", "draw_stalemate"),
    ("insufficient", "draw_insufficient"),
    ("50-move", "draw_50move"),
    ("50 move", "draw_50move"),
    ("fifty", "draw_50move"),
)


def termination_from_text(text: str | None) -> str | None:
    """Recovers the reason from the PGN `Termination` text ("alice won on time", "Time forfeit"); None if not
    recognised: better empty than a wrong guess."""
    low = (text or "").strip().lower()
    if not low:
        return None
    for needle, termination in _TERMINATION_PATTERNS:
        if needle in low:
            return termination
    return None


def parse_time_control(time_control: str | None) -> tuple[int | None, int]:
    """`TimeControl` to `(base seconds, increment seconds)`; Chess.com forms are `"600"`, `"600+5"` and `"1/259200"`
    (daily per-move limit)."""
    raw = (time_control or "").strip()
    if not raw or raw == "-":
        return None, 0
    if "/" in raw:
        tail = raw.rsplit("/", 1)[-1]
        try:
            return int(tail), 0
        except ValueError:
            return None, 0
    base, _, inc = raw.partition("+")
    try:
        base_s = int(float(base))
    except ValueError:
        return None, 0
    try:
        inc_s = int(float(inc)) if inc else 0
    except ValueError:
        inc_s = 0
    return base_s, inc_s


def guess_time_class(time_control: str | None) -> str | None:
    """Chess.com-style time class from `TimeControl` alone (for PGN paste): under 180 s bullet, under 600 s blitz,
    else rapid; a per-move limit is daily."""
    raw = (time_control or "").strip()
    if not raw or raw == "-":
        return None
    if "/" in raw:
        return "daily"
    base, inc = parse_time_control(raw)
    if base is None:
        return None
    # The increment counts as about 40 moves (the Lichess and Chess.com convention).
    estimate = base + 40 * inc
    if estimate < 180:
        return "bullet"
    if estimate < 600:
        return "blitz"
    return "rapid"

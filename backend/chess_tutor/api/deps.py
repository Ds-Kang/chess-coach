"""What routes share: app state, budget parsing, DB call wrappers, game node resolution.
`db` and `importers` are synchronous, so routes call them through `await db_run(...)`. `resolve_node`: an empty `line`
is the main line (subject = ply `ply`); with a `line`, `ply` is the branch point and the subject is the line's last move.
`my_color` is the mover (`board_before.turn`), not the game owner: else every opponent blunder would read as `ok`."""
from __future__ import annotations

import asyncio
import dataclasses
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable

import chess
from fastapi import Request

from ..analysis.chessutil import color_name
from ..analysis.gamefacts import game_facts
from ..analysis.engine_loop import BUDGETS, Budget, Engines
from ..gamedb import fetch_game_row
from ..importers import Ply, plies_of, start_board_of
from ..settings import Settings
from ..style.rules import TIME_CLASSES
from .errors import (
    ApiError,
    bad_budget,
    bad_fen,
    bad_request,
    engine_unavailable,
    not_analyzable,
    not_found,
)

MAX_MULTIPV = 5
"""MultiPV cap; engine cost grows linearly."""

CONTEXT_TEXT_MAX = 200
"""Cap for PGN header strings in the fact sheet's `context`: they are free text that reaches the LLM prompt, so
truncating them and stripping control characters shrinks the prompt-injection surface."""


@dataclass
class AppState:
    """Stored in `app.state.tutor`; the lifespan fills and empties it."""

    settings: Settings
    engines: Engines | None = None
    engine_requested: str | None = None    # the saved engine path read at startup; None = bundled
    jobs: Any = None                       # jobs.runner.JobRunner (Any to avoid a circular import)
    prewarm: Any = None                    # jobs.prewarm.PrewarmRunner (only with engines)
    style: Any = None                      # style.indexer.StyleIndexer (always present, engines or not)
    style_deep: Any = None                 # style.deep.DeepRunner (only with engines)
    imports: Any = None                    # jobs.imports.ImportRunner (always present, engines or not)
    started_at: float = 0.0


def get_state(request: Request) -> AppState:
    state: AppState | None = getattr(request.app.state, "tutor", None)
    if state is None:  # the app did not go through create_app()
        raise ApiError("not_ready", "error.not_ready", status=503)
    return state


def state_part(request: Request, name: str, unavailable: Callable[[], ApiError]) -> Any:
    """`app.state.tutor.<name>` (a runner the lifespan creates). `unavailable()` is raised (a 503) when it is None."""
    part = getattr(get_state(request), name)
    if part is None:
        raise unavailable()
    return part


def get_settings_dep(request: Request) -> Settings:
    return get_state(request).settings


def get_engines(request: Request) -> Engines:
    engines = get_state(request).engines
    if engines is None:
        raise engine_unavailable(detail_key="detail.no_engine_pool")
    return engines


def get_jobs(request: Request):
    return state_part(request, "jobs", lambda: ApiError("jobs_unavailable", "error.jobs_unavailable", status=503))


def budget_for(name: str | None, multipv: int | None = None) -> Budget:
    """Name -> `Budget`. A MultiPV override changes `budget.key`, so the cache splits (intended)."""
    key = (name or "chat").strip().lower()
    budget = BUDGETS.get(key)
    if budget is None:
        raise bad_budget(key)
    if multipv is not None:
        n = max(1, min(int(multipv), MAX_MULTIPV))
        if n != budget.multipv:
            budget = dataclasses.replace(budget, multipv=n)
    return budget


def board_from_fen(fen: str | None) -> chess.Board:
    if not fen or not fen.strip():
        raise bad_fen(detail_key="detail.empty_fen")
    try:
        board = chess.Board(fen.strip())
    except ValueError as exc:
        raise bad_fen(str(exc)) from exc
    if not board.is_valid():
        # No kings or an inconsistent check state; the engine silently returns odd values.
        raise bad_fen(detail_key="detail.invalid_position")
    return board


def color_from_str(value: str | None, default: bool = chess.WHITE) -> bool:
    if value is None:
        return default
    v = value.strip().lower()
    if v in ("white", "w", "백"):
        return chess.WHITE
    if v in ("black", "b", "흑"):
        return chess.BLACK
    raise bad_request("bad_color", "error.bad_color", detail=value)


def time_class_from_str(value: str | None) -> str:
    """Read a `time_class` for the playstyle routes (case and whitespace tolerated); missing or unknown is a 400."""
    tc = (value or "").strip().lower()
    if tc not in TIME_CLASSES:
        raise bad_request("bad_time_class", "error.bad_time_class", detail=value)
    return tc


def parse_line(line: str | None) -> list[str]:
    """Variation string (`gameStore.lineKey()`) -> UCI moves, space-separated."""
    return [token for token in (line or "").replace(",", " ").split() if token]


async def db_run(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    return await asyncio.to_thread(fn, *args, **kwargs)


@dataclass
class GameNode:
    """The one point a question is about; fact sheet, analysis and chat all start from it."""

    game: dict
    plies: list[Ply]
    ply: int
    line: list[str]
    board_before: chess.Board
    played_move: chess.Move | None
    context: dict

    @property
    def mover(self) -> bool:
        """The side making the move; the fact sheet's `my_color`."""
        return self.board_before.turn


_BAD_LINE_KEYS = {
    "mainline": ("error.bad_line.mainline_unreadable", "error.bad_line.mainline_illegal"),
    "line": ("error.bad_line.line_unreadable", "error.bad_line.line_illegal"),
    "last": ("error.bad_line.last_unreadable", "error.bad_line.last_illegal"),
}
"""`where` of `_push_uci` -> message keys for (unreadable move, illegal move)."""


def _push_uci(board: chess.Board, uci: str, *, where: str, push: bool = True) -> chess.Move:
    """Read one UCI move and check it is legal on `board`; push it unless `push` is False."""
    unreadable, illegal = _BAD_LINE_KEYS[where]
    try:
        move = chess.Move.from_uci(uci)
    except ValueError as exc:
        raise bad_request("bad_line", unreadable, params={"uci": uci}) from exc
    if move not in board.legal_moves:
        raise bad_request("bad_line", illegal, params={"uci": uci})
    if push:
        board.push(move)
    return move


def load_game_row(game_id: str) -> dict:
    """**Synchronous**. One `games` row (`gamedb.fetch_game_row`); 404 if missing."""
    row = fetch_game_row(game_id)
    if row is None:
        raise not_found("error.not_found.game", detail=game_id)
    return row


def load_analyzable_row(game_id: str) -> dict:
    """**Synchronous**. `load_game_row` + 400 `not_analyzable` for non-standard games (Chess960, variants): standard
    rules would make the whole fact sheet false."""
    row = load_game_row(game_id)
    if not row.get("analyzable", 1):
        raise not_analyzable(game_id)
    return row


def _header_text(value: Any) -> str | None:
    """Make a string from a PGN header safe to put in the prompt (`CONTEXT_TEXT_MAX`)."""
    if value is None:
        return None
    text = "".join(ch for ch in str(value) if unicodedata.category(ch)[0] != "C")
    text = " ".join(text.split())[:CONTEXT_TEXT_MAX]
    return text or None


def resolve_node_sync(game_id: str, ply: int, line: str | None = None) -> GameNode:
    """**Synchronous**. `(game_id, ply, line)` -> the node (module docstring)."""
    row = load_analyzable_row(game_id)
    return node_from_row(row, game_id, ply, line, plies=plies_of(row))


def node_from_row(row: dict, game_id: str, ply: int, line: str | None = None, *,
                  plies: list[Ply] | None = None) -> GameNode:
    """**Synchronous**. One node from a loaded game row; prewarm (`jobs/prewarm.py`) uses it so cache keys equal
    `/factsheet`'s exactly. The caller does the `analyzable` check."""
    plies = plies_of(row) if plies is None else plies
    total = len(plies)
    line_moves = parse_line(line)

    if ply < 0 or ply > total:
        raise bad_request("bad_ply", "error.bad_ply", params={"total": total}, detail=ply)

    # The position before the first move (not the standard start for `[FEN]` games).
    board = start_board_of(row)
    played: chess.Move | None = None

    if line_moves:
        # Main line to the branch point, then the variation; its last move is the subject.
        for item in plies[:ply]:
            _push_uci(board, item.uci, where="mainline")
        for uci in line_moves[:-1]:
            _push_uci(board, uci, where="line")
        played = _push_uci(board, line_moves[-1], where="last", push=False)
    else:
        for item in plies[:max(ply - 1, 0)]:
            _push_uci(board, item.uci, where="mainline")
        if ply >= 1:
            try:
                played = chess.Move.from_uci(plies[ply - 1].uci)
            except ValueError:  # the stored moves are broken; show the position without a judgement.
                played = None
            if played is not None and played not in board.legal_moves:
                played = None

    clock: dict[str, Any] = {"my_remaining_s": None, "spent_on_move_s": None,
                             "time_class": row.get("time_class")}
    if not line_moves and 1 <= ply <= total:
        item = plies[ply - 1]
        clock["my_remaining_s"] = item.clock_s
        clock["spent_on_move_s"] = item.spent_s

    # `my_color` is the mover (the judgement is how much the mover lost), but on-screen wording must follow the viewer:
    # the owner as Black looking at a White move must not read "my king on e1". So `viewer_color` is carried
    # separately for the locale's `render.py`.
    viewer = row.get("my_color") or "white"
    mover = color_name(board.turn)
    context = {
        "game_id": game_id,
        "ply": ply,
        "url": _header_text(row.get("url")),
        "time_class": _header_text(row.get("time_class")),
        "clock": clock,
        "opening": {"eco": _header_text(row.get("eco")),
                    "name": _header_text(row.get("opening_name"))},
        "viewer_color": viewer,
        "mover_is_viewer": mover == viewer,
        # Owner colour unknown (pasted game): the viewer is White, so sentences say "eval from White's side".
        "viewer_known": bool(row.get("my_color")),
    }
    # `GameFacts.judge_rules`: only main-line moves of a game ended by a draw rule carry `claimed_draw` (the last move),
    # `allowed_draw` (the first ply of a draw cap) or the caps; the replay runs only for drawn games and the last two.
    if not line_moves and played is not None and (ply >= total - 1 or row.get("result") == "draw"):
        facts = game_facts(row, plies, start_board_of(row))
        rules = facts.judge_rules(ply)
        if rules["draw_rule"]:
            context["claimed_draw"] = rules["draw_rule"]
        if rules["claim_forced"]:
            context["claim_forced"] = True
        if rules["allowed_draw"]:
            context["allowed_draw"] = rules["allowed_draw"]
            context["allowed_draw_depth"] = facts.draw_depth(ply)
        if rules["cap_before"]:
            context["cap_before"] = list(rules["cap_before"])
        if rules["cap_after"]:
            context["cap_after"] = list(rules["cap_after"])
    return GameNode(game=row, plies=plies, ply=ply, line=line_moves,
                    board_before=board, played_move=played, context=context)


async def resolve_node(game_id: str, ply: int, line: str | None = None) -> GameNode:
    """`resolve_node_sync` in a thread."""
    return await asyncio.to_thread(resolve_node_sync, game_id, ply, line)


__all__ = [
    "AppState", "GameNode", "MAX_MULTIPV",
    "get_state", "state_part", "get_settings_dep", "get_engines", "get_jobs",
    "budget_for", "board_from_fen", "color_from_str", "parse_line",
    "time_class_from_str",
    "db_run",
    "load_game_row", "load_analyzable_row", "resolve_node", "resolve_node_sync", "node_from_row",
]

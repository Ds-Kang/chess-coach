"""The corpus the invariants read: a private snapshot of a DB copy, the analysed games replayed, cache-only lookups.

Nothing here searches. `CacheOnlyPool` stands in for an engine pool: a cache hit is served by the normal cache code
(`cache.analyse_cached`), a miss raises `CacheMiss` and the caller counts the item as skipped.
"""
from __future__ import annotations

import asyncio
import gc
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

import chess

REFUSED_NAME = ("data", "tutor.db")
"""The live DB by path: any `data/tutor.db`, wherever the checkout is (main checkout, worktree, frozen app data)."""


class Refused(RuntimeError):
    """The checker will not read this path."""


class CacheMiss(RuntimeError):
    """A search the checker would need is not in the cache. The item is skipped, never searched."""


def _main_checkout(repo_root: Path) -> Path | None:
    """The main checkout when `repo_root` is a git worktree (its `.git` is a file: `gitdir: <main>/.git/worktrees/x`)."""
    marker = repo_root / ".git"
    if not marker.is_file():
        return None
    try:
        line = marker.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    gitdir = Path(line.split(":", 1)[1].strip())
    if not gitdir.is_absolute():
        gitdir = (repo_root / gitdir).resolve()
    return gitdir.parents[2] if len(gitdir.parents) >= 3 and gitdir.parent.name == "worktrees" else None


def live_db_candidates() -> list[Path]:
    """Where the live DB can be: this checkout, the main checkout, the data root, the frozen app data folder."""
    from ...settings import DEFAULT_DB, REPO_ROOT, _os_user_data_dir, data_root
    roots = [Path(REPO_ROOT), data_root(Path(REPO_ROOT)), _os_user_data_dir()]
    main = _main_checkout(Path(REPO_ROOT))
    if main is not None:
        roots.append(main)
    out: list[Path] = []
    for root in roots:
        candidate = (Path(root) / DEFAULT_DB).resolve()
        if candidate not in out:
            out.append(candidate)
    return out


def refuse_live_db(path: Path) -> None:
    """Refuse any `data/tutor.db` and any path that is the same file as a live DB location (hard link, other spelling)."""
    resolved = path.expanduser().resolve()
    if (resolved.parent.name.lower(), resolved.name.lower()) == REFUSED_NAME:
        raise Refused("refusing to read the live DB (data/tutor.db). Make a copy with the SQLite backup API first.")
    for live in live_db_candidates():
        try:
            same = resolved == live or (live.exists() and resolved.exists() and os.path.samefile(resolved, live))
        except OSError:
            same = False
        if same:
            raise Refused("refusing to read the live DB (same file as data/tutor.db). Pass a copy.")


def private_tmp_root() -> Path:
    """User-private snapshot folder (the app data folder's `tmp`), never the system temp folder, which other users may
    be able to read."""
    from ...settings import _os_user_data_dir
    root = _os_user_data_dir() / "tmp"
    root.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(root, 0o700)
    return root


def allowed_private_path(path: Path) -> bool:
    """`--private-out` may only write under `private/`, the snapshot folder or the user's `TEMP`/`TMP`, never a shared
    temp folder."""
    from ...settings import REPO_ROOT, _os_user_data_dir
    resolved = path.expanduser().resolve()
    roots = [(Path(REPO_ROOT) / "private").resolve(), _os_user_data_dir().resolve()]
    roots += [Path(os.environ[k]).resolve() for k in ("TEMP", "TMP") if os.environ.get(k)]
    return any(root == resolved or root in resolved.parents for root in roots)


class Snapshot:
    """A private DB copy (backup API, source opened read-only) in `private_tmp_root()`; the app settings point at it
    while open. On exit every connection to it is closed and it is deleted (a failure goes to stderr)."""

    def __init__(self, source: Path) -> None:
        refuse_live_db(source)
        if not source.exists():
            raise FileNotFoundError(str(source))
        self.source = source
        self.dir: Path | None = None
        self.path: Path | None = None
        self._env: dict[str, str | None] = {}

    def __enter__(self) -> "Snapshot":
        self.dir = Path(tempfile.mkdtemp(prefix="invariants-", dir=private_tmp_root()))
        self.path = self.dir / "snapshot.db"
        try:
            src = sqlite3.connect(f"{self.source.resolve().as_uri()}?mode=ro", uri=True)
            try:
                dst = sqlite3.connect(str(self.path))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
            for key, value in (("CHESS_TUTOR_DB", str(self.path)), ("CHESS_TUTOR_DATA_ROOT", str(self.dir)),
                               ("LLM_PROVIDER", "ollama"), ("OLLAMA_BASE_URL", "http://127.0.0.1:9")):
                self._env[key] = os.environ.get(key)
                os.environ[key] = value
            from ... import db
            from ...settings import reset_settings
            db.close()
            db.track_path(self.path)    # dev-only: lets `_cleanup` close the snapshot's connections in every thread
            reset_settings()
            db.init_db()            # the snapshot only: adds columns an older copy lacks
        except BaseException:
            self._cleanup()
            raise
        return self

    def __exit__(self, *exc: Any) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        from ... import db
        from ...settings import reset_settings
        db.close()
        if self.path is not None:
            # Close other threads' connections (to_thread, TestClient); safe only because no query is in flight.
            db.close_path(self.path)
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._env = {}
        reset_settings()
        if self.dir is not None:
            gc.collect()
            shutil.rmtree(self.dir, ignore_errors=True)
            if self.dir.exists():
                print(f"warning: could not delete the snapshot folder {self.dir}; delete it by hand (it holds a copy "
                      f"of the games).", file=sys.stderr)


class CacheOnlyPool:
    """An engine pool that never searches. `cache.analyse_cached` serves hits before it would `submit`."""

    def __init__(self, engine_id: str) -> None:
        self.engine_id = engine_id

    async def submit(self, fn: Any, timeout: float | None = None) -> Any:
        raise CacheMiss("not in the cache")


class CacheOnlyEngines:

    def __init__(self, engine_id: str) -> None:
        self.engine_id = engine_id
        self.chat = CacheOnlyPool(engine_id)
        self.batch = CacheOnlyPool(engine_id)

    def close(self) -> None:
        pass


@dataclass
class Game:
    """One analysed game, replayed. Boards are stackless copies; `final` keeps the move stack (repetitions)."""

    id: str
    row: dict
    plies: list
    start: chess.Board
    boards: list[chess.Board]
    moves: list[chess.Move]
    final: chess.Board
    draw_rule: str | None
    """Production's rule for the last move (`GameFacts.draw_rule`): what the judgement rows were written with."""
    board_rule: str | None
    """The same from the board alone (`board_draw_rule`); game-truth invariants select games with it, a disagreement
    with `draw_rule` is counted."""
    standard_start: bool
    rows: dict[int, dict] = field(default_factory=dict)
    """Judgement rows of the budget the screens show, by ply."""
    groups: dict[tuple[str, str], dict[int, dict]] = field(default_factory=dict)
    facts: Any = None
    """Production's `GameFacts`; only G4 uses them (it re-runs production)."""

    @property
    def n(self) -> int:
        return len(self.moves)

    @property
    def my_color(self) -> bool | None:
        value = self.row.get("my_color")
        return None if value not in ("white", "black") else value == "white"

    def side(self, ply: int) -> str:
        """`me`/`opponent` for the mover of `ply` (1-based), or the colour when the owner is unknown."""
        mover = self.boards[ply - 1].turn
        if self.my_color is None:
            return "white" if mover == chess.WHITE else "black"
        return "me" if mover == self.my_color else "opponent"

    def outcome(self) -> chess.Outcome | None:
        return self.final.outcome(claim_draw=False)


def board_draw_rule(final: chess.Board, result: str | None) -> str | None:
    """Whether the last move ended the game by repetition or the move rules, from the replayed board and the recorded
    result only (not `GameFacts.draw_rule`). On the board: fivefold → `repetition`, 75-move → `fifty`; for a recorded
    draw: threefold → `repetition`, halfmove clock ≥ 100 → `fifty` (the game ended on this move, so the clock counts)."""
    if final.is_checkmate() or final.is_stalemate():
        return None
    if final.is_fivefold_repetition():
        return "repetition"
    if final.is_seventyfive_moves():
        return "fifty"
    if result != "draw":
        return None
    if final.is_repetition(3):
        return "repetition"
    if final.halfmove_clock >= 100:
        return "fifty"
    return None


class Corpus:

    def __init__(self, *, sample: int | None = None, seed: int = 86) -> None:
        from ... import db
        from ...analysis.book import is_standard_board
        from ...analysis.chessutil import replay_plies
        from ...analysis.gamefacts import game_facts
        from ...api.games import budget_rank
        from ...importers import plies_of, start_board_of

        self.sample = sample
        self.seed = seed
        rows = db.query('SELECT * FROM judgements ORDER BY game_id, ply')
        by_game: dict[str, dict[tuple[str, str], dict[int, dict]]] = {}
        for r in rows:
            by_game.setdefault(r["game_id"], {}).setdefault((r["engine_id"], r["budget_key"]), {})[r["ply"]] = dict(r)
        self.games: list[Game] = []
        self.broken = 0
        engine_ids: dict[str, int] = {}
        for game_id, groups in by_game.items():
            row = db.query_one("SELECT * FROM games WHERE id=?", (game_id,))
            if row is None or not row.get("analyzable", 1):
                self.broken += 1
                continue
            row = dict(row)
            plies = plies_of(row)
            start = start_board_of(row)
            boards, moves = replay_plies(plies, start)
            final = start.copy()
            for move in moves:
                final.push(move)
            pref = sorted(groups, key=lambda k: (budget_rank(k[1]), k))
            facts = game_facts(row, plies, start)
            game = Game(id=game_id, row=row, plies=plies, start=start, boards=boards, moves=moves, final=final,
                        draw_rule=facts.draw_rule, facts=facts,
                        board_rule=board_draw_rule(final, row.get("result")) if len(moves) == len(plies) else None,
                        standard_start=is_standard_board(start), rows=groups[pref[0]], groups=groups)
            for (engine_id, _budget), group in groups.items():
                engine_ids[engine_id] = engine_ids.get(engine_id, 0) + len(group)
            self.games.append(game)
        self.engine_id = max(engine_ids, key=engine_ids.get) if engine_ids else ""
        self._sheets: dict[tuple[str, int], tuple[str, dict | None]] | None = None

    def cache_row(self, board: chess.Board, budget_key: str, engine_id: str | None = None) -> dict | None:
        """The raw cache row (white POV `multipv_json`) for a position, own budget key first, then shared keys."""
        from ... import db
        from ...analysis import cache
        from ...analysis.engine_loop import shared_budget_keys
        keys = shared_budget_keys(budget_key)
        for key in keys:
            row = db.query_one(
                "SELECT multipv_json, depth, budget_key FROM evals WHERE pos_key=? AND engine_id=? AND budget_key=? "
                "AND root_moves_key=''", (cache.pos_key(board), engine_id or self.engine_id, key))
            if row is not None:
                try:
                    return {"lines": json.loads(row["multipv_json"]), "budget_key": row["budget_key"]}
                except ValueError:
                    continue
        return None

    def analysis(self, board: chess.Board, budget_key: str, engine_id: str | None = None):
        from ...analysis import cache
        return cache.get(cache.pos_key(board), engine_id or self.engine_id, budget_key, "", my_color=chess.WHITE)

    def plies_for_sheets(self) -> Iterator[tuple[Game, int]]:
        items = [(g, ply) for g in self.games for ply in sorted(g.rows) if 1 <= ply <= g.n]
        if self.sample is not None and self.sample < len(items):
            import random
            items = random.Random(self.seed).sample(items, self.sample)
        return iter(items)

    def sheets(self) -> dict[tuple[str, int], tuple[str, dict | None]]:
        """`(game_id, ply) → (status, sheet)`, built cache-only once (`chat` budget). Status: `full`, `no_threats`
        (threat probes not cached, so no threat lines) or `miss` (base search not cached; sheet None)."""
        if self._sheets is None:
            self._sheets = asyncio.run(self._build_sheets())
        return self._sheets

    async def _build_sheets(self) -> dict[tuple[str, int], tuple[str, dict | None]]:
        from ...analysis.engine_loop import BUDGETS
        from ...analysis.factsheet import build_factsheet_async
        from ...api.deps import node_from_row
        from ...locales import get_pack

        pack = get_pack("ko")
        pool = CacheOnlyPool(self.engine_id)
        out: dict[tuple[str, int], tuple[str, dict | None]] = {}
        for game, ply in self.plies_for_sheets():
            node = node_from_row(game.row, game.id, ply, plies=game.plies)
            status, sheet = "miss", None
            for with_threats in (True, False):
                try:
                    sheet = await build_factsheet_async(pool, node.board_before, node.mover,
                                                        played_move=node.played_move, budget=BUDGETS["chat"],
                                                        context=node.context, with_threats=with_threats)
                except CacheMiss:
                    continue
                status = "full" if with_threats else "no_threats"
                break
            if sheet is not None:
                sheet["fact_lines"] = pack.render_fact_lines(sheet)
                sheet["_answer"] = pack.render_answer(sheet)
            out[(game.id, ply)] = (status, sheet)
        return out


def card_text(sheet: dict) -> str:
    lines = [line.get("text") or "" for line in sheet.get("fact_lines") or []]
    return "\n".join([*lines, sheet.get("_answer") or ""])


__all__ = ["Snapshot", "Corpus", "Game", "CacheOnlyPool", "CacheOnlyEngines", "CacheMiss", "Refused",
           "refuse_live_db", "allowed_private_path", "card_text"]

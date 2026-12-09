"""Loads the already-downloaded Chess.com monthly archives (`data/chesscom/games/*.json`) into the DB.

No network. The files are the PubAPI responses as is (`{"games": [...]}`); this module normalises them to our shape
and inserts them into `games` idempotently.

Each game is committed in its own `BEGIN IMMEDIATE`...`COMMIT`: one transaction around thousands of games would lose
everything if the user closes the window during the tens of seconds a load takes. That is also why `db.connect()`
sets `synchronous=NORMAL` (no fsync per commit).

Generic PGN reading and the single-game insert live in `pgnio.py`.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping

from ..db import init_db
from ..settings import get_settings
from .model import (
    Game,
    detect_my_color,
    my_usernames,
    normalize_result,
    opening_family,
    opening_name,
)
from .openings import node_family
from .pgnio import insert_game, read_pgn

log = logging.getLogger(__name__)

SOURCE = "chesscom"

# Progress callback: (games processed so far, total games, id of the game just processed)
ProgressCb = Callable[[int, int, str], None]


def games_dir() -> Path:
    return get_settings().chesscom_games_dir


def iter_raw_games(directory: Path | None = None) -> Iterator[dict]:
    """Yields game dicts from the monthly files in name (= time) order."""
    root = Path(directory) if directory is not None else games_dir()
    if not root.exists():
        raise FileNotFoundError(f"No Chess.com archive folder: {root}")
    for path in sorted(root.glob("*.json")):
        with path.open(encoding="utf-8") as fp:
            payload = json.load(fp)
        for raw in payload.get("games", []):
            yield raw


def parse_game(raw: Mapping[str, Any], me: Iterable[str] | str | None = None) -> Game:
    """One PubAPI game dict to `Game`. Without `me` (my usernames) it reads `my_usernames()`.

    Archive files and the username import share the PubAPI raw shape, so both use this function. For games that are
    not mine, `result` is from White's view (`accounts.relabel_my_games` relies on this).
    """
    uuid = str(raw["uuid"])
    pgn = raw.get("pgn") or ""
    white = raw.get("white") or {}
    black = raw.get("black") or {}
    white_name = white.get("username")
    black_name = black.get("username")
    my_color = detect_my_color(white_name, black_name, me)

    my_code = (white if my_color == "white" else black).get("result") if my_color else white.get("result")
    opp_code = (black if my_color == "white" else white).get("result") if my_color else black.get("result")
    result, termination = normalize_result(my_code, opp_code)

    node_game = read_pgn(pgn)
    headers = node_game.headers if node_game is not None else {}

    # Non-standard chess (odds, 960) is excluded from engine analysis.
    rules = raw.get("rules")
    analyzable = 1 if rules == "chess" else 0

    ply_count = 0
    if node_game is not None:
        ply_count = sum(1 for _ in node_game.mainline_moves())
    else:
        # Without a readable PGN, moves can be neither counted nor analysed.
        analyzable = 0
        log.warning("Loading without a PGN: %s", uuid)

    eco_url = raw.get("eco") or headers.get("ECOUrl")
    return Game(
        id=f"{SOURCE}:{uuid}",
        source=SOURCE,
        source_id=uuid,
        url=raw.get("url") or headers.get("Link"),
        end_time=int(raw["end_time"]) if raw.get("end_time") is not None else None,
        time_class=raw.get("time_class"),
        time_control=raw.get("time_control"),
        rated=1 if raw.get("rated") else 0,
        white_name=white_name,
        white_rating=white.get("rating"),
        black_name=black_name,
        black_rating=black.get("rating"),
        my_color=my_color,
        result=result,
        termination=termination,
        eco=headers.get("ECO") or None,
        opening_family=opening_family(eco_url) or node_family(node_game),
        opening_name=opening_name(eco_url),
        plies=ply_count,
        pgn=pgn,
        analyzable=analyzable,
    )


def load_all(progress_cb: ProgressCb | None = None, *,
             directory: Path | None = None) -> dict:
    """Loads the whole archive and returns `{"inserted", "skipped", "seconds", "total", "failed"}`.

    `progress_cb(done, total, game_id)` is called per game; if it raises, loading stops.
    """
    started = time.perf_counter()
    init_db()

    raws = list(iter_raw_games(directory))
    me = my_usernames()          # once, so .env and the DB are not read per game
    total = len(raws)
    inserted = skipped = failed = 0

    for done, raw in enumerate(raws, start=1):
        game_id = f"{SOURCE}:{raw.get('uuid')}"
        try:
            game = parse_game(raw, me=me)
        except Exception:  # noqa: BLE001 - one odd game must not keep out the rest
            failed += 1
            log.warning("Could not normalise the game: %s", game_id, exc_info=True)
        else:
            game_id = game.id
            if insert_game(game):
                inserted += 1
            else:
                skipped += 1
        if progress_cb is not None:
            progress_cb(done, total, game_id)

    return {
        "inserted": inserted,
        "skipped": skipped,
        "seconds": round(time.perf_counter() - started, 2),
        "total": total,
        "failed": failed,
    }

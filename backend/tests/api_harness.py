"""Shared setup for API tests (a helper, not collected); import it before `chess_tutor` (env vars beat .env).
Temp DBs only (`data/tutor.db` is never touched); `Engines.start` is faked (`patch_engines`).
`TestClient` uses `base_url="http://127.0.0.1"`: the default `testserver` fails the app's Host check.
"""
from __future__ import annotations

import atexit
import contextlib
import dataclasses
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any, Iterable, Iterator
from unittest import mock

_TMP = Path(tempfile.mkdtemp(prefix="chess-tutor-api-tests-"))
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ["CHESS_TUTOR_DATA_ROOT"] = str(_TMP)
os.environ["CHESS_TUTOR_DB"] = str(_TMP / "bootstrap.db")
os.environ["CHESS_TUTOR_MODE"] = "dev"
os.environ["CHESS_TUTOR_DEV"] = "0"
# Turn off the playstyle indexer's worker process; worker tests turn it on with `use_worker=True`.
os.environ["CHESS_TUTOR_STYLE_WORKER"] = "0"
os.environ.pop("CHESS_TUTOR_ALLOW_ORIGINS", None)

from fastapi.testclient import TestClient  # noqa: E402

from chess_tutor import db  # noqa: E402
from chess_tutor.analysis.engine_loop import Engines  # noqa: E402
from chess_tutor.api import chat as chat_routes  # noqa: E402
from chess_tutor.api.app import create_app  # noqa: E402
from chess_tutor.events import EventRing, RingEvent  # noqa: E402
from chess_tutor.settings import Settings, get_settings, reset_settings  # noqa: E402
from tests.engine_fakes import FakeEngines  # noqa: E402,F401  (the API tests import it from here)

BASE_URL = "http://127.0.0.1"

SCHOLAR = """[Event "Casual"]
[White "a"]
[Black "b"]
[Result "1-0"]

1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0
"""

FROM_POSITION_FEN = "4k3/8/8/8/8/8/4P3/4K2R w K - 0 1"
FROM_POSITION_MOVES = "1. Rh8+ Kd7 2. Rh7+ Ke6 3. e4 Kf6"
FROM_POSITION = f"""[Event "Casual"]
[White "a"]
[Black "b"]
[Result "1-0"]
[Variant "From Position"]
[SetUp "1"]
[FEN "{FROM_POSITION_FEN}"]

{FROM_POSITION_MOVES} 1-0
"""

LONGER = """[Event "Casual"]
[White "a"]
[Black "b"]
[Result "1/2-1/2"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3 Nf6 5. d4 exd4 6. cxd4 Bb4+ 1/2-1/2
"""

CHESS960 = """[Event "Casual"]
[White "a"]
[Black "b"]
[Result "1-0"]
[Variant "Chess960"]
[SetUp "1"]
[FEN "bqnbrkrn/pppppppp/8/8/8/8/PPPPPPPP/BQNBRKRN w GEge - 0 1"]

1. e4 e5 1-0
"""


def fresh_settings(**changes) -> Settings:
    """One temp DB per test; `changes` overrides `Settings` fields."""
    db_dir = Path(tempfile.mkdtemp(dir=_TMP))
    os.environ["CHESS_TUTOR_DB"] = str(db_dir / "test.db")
    reset_settings()
    settings = get_settings()
    # Safety net: stop here if anything leaks to the real DB.
    assert _TMP in settings.db_path.parents, settings.db_path
    db.close()
    db.init_db()
    return dataclasses.replace(settings, **changes) if changes else settings


def patch_engines(engines: FakeEngines | None):
    """Replaces `Engines.start` in the lifespan. None simulates an engine startup failure."""
    def start(**_kwargs):
        if engines is None:
            raise FileNotFoundError("test: engines disabled")
        return engines

    return mock.patch.object(Engines, "start", new=staticmethod(start))


def insert_job_row(job_id: str, target: str, state: str, created_at: int = 1) -> None:
    with db.write() as conn:
        conn.execute(
            "INSERT INTO jobs (id, kind, target, params_json, state, done, total, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (job_id, "game_pass", target, "{}", state, 0, 7, created_at))


def set_my_color(game_id: str, color: str | None) -> None:
    with db.write() as conn:
        conn.execute("UPDATE games SET my_color=? WHERE id=?", (color, game_id))


_FAKE = object()


def open_client(test: unittest.TestCase, settings: Settings | None = None, *, engines: Any = _FAKE,
                patches: Iterable[Any] = ()) -> TestClient:
    """A started `TestClient`: `patch_engines(engines)`, then each of `patches`, then the client; all undone when
    `test` ends. `settings` defaults to `fresh_settings()`."""
    settings = fresh_settings() if settings is None else settings
    test.enterContext(patch_engines(FakeEngines() if engines is _FAKE else engines))
    for patcher in patches:
        test.enterContext(patcher)
    return test.enterContext(TestClient(create_app(settings), base_url=BASE_URL))


@contextlib.contextmanager
def client(settings: Settings | None = None, *, engines: Any = _FAKE, raise_server_exceptions: bool = True,
           **changes: Any) -> Iterator[TestClient]:
    """`with` form of `open_client`. `changes` override `Settings` fields of a new `fresh_settings()`."""
    with patch_engines(FakeEngines() if engines is _FAKE else engines):
        app = create_app(fresh_settings(**changes) if settings is None else settings)
        with TestClient(app, base_url=BASE_URL, raise_server_exceptions=raise_server_exceptions) as c:
            yield c


async def empty_factsheet(_engines, _node, _budget, *, counterfactual_move=None) -> dict:
    return {"context": {}, "engine": {}, "coverage": {"not_computed": []}}


def open_chat(test: unittest.TestCase, *, dev: bool, factsheet: Any = None,
              patches: Iterable[Any] = ()) -> tuple[TestClient, str]:
    """A client whose `build_node_factsheet` is `factsheet` (default `empty_factsheet`), plus a chat session on
    `SCHOLAR` at ply 3. Returns `(client, session_id)`."""
    c = open_client(test, fresh_settings(dev=dev), patches=(
        mock.patch.object(chat_routes, "build_node_factsheet", factsheet or empty_factsheet), *patches))
    gid = c.post("/api/games/import/pgn", json={"pgn": SCHOLAR}).json()["game_id"]
    return c, c.post("/api/chat/sessions", json={"game_id": gid, "ply": 3}).json()["session_id"]


def sse_events(text: str) -> list[tuple[int | None, str, str]]:
    """List of `(id, event, data)` from SSE text. Heartbeat comments are dropped."""
    out = []
    for block in text.split("\n\n"):
        seq = name = None
        data = []
        for line in block.splitlines():
            if line.startswith("id: "):
                seq = int(line[4:])
            elif line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data.append(line[6:])
        if name:
            out.append((seq, name, "\n".join(data)))
    return out


def sse_json(text: str) -> list[tuple[str, Any]]:
    """`(event, parsed data)` per event; an event without data gives None."""
    return [(name, json.loads(data) if data else None) for _, name, data in sse_events(text)]


def ring_events(ring: EventRing) -> list[RingEvent]:
    """Every event a job published, oldest first: the replay a client reattaching from the start gets."""
    events, gap = ring.replay_since(0)
    assert not gap, "the ring dropped events, so the test cannot see all of them"
    return events

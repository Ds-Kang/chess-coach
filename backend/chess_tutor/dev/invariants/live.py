"""The live routes, in-process (`TestClient`) with cache-only engines: what the screen would show for a position.

The app is a bare FastAPI with the real routers and an `AppState` whose engines never search (`CacheOnlyEngines`).
There is no lifespan, so nothing runs the startup rejudges or writes; every route only reads the snapshot.
"""
from __future__ import annotations

import logging
from typing import Any

import chess

from ...analysis.engine_loop import BUDGETS
from . import Result, invariant
from .corpus import CacheOnlyEngines, Corpus, Game
from .games import _allowed_draw_cap, _capped_ply, _draw_caps, _pov_pawns

EPS = 0.011


def _client(corpus: Corpus):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ...api import analysis, games, prewarm
    from ...api.deps import AppState
    from ...settings import get_settings

    app = FastAPI()
    for module in (games, analysis, prewarm):
        app.include_router(module.router, prefix="/api")
    app.state.tutor = AppState(settings=get_settings(), engines=CacheOnlyEngines(corpus.engine_id))
    return TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False)


def _terminal(game: Game) -> tuple[str, float] | None:
    """(kind, value from the POV of the last move's mover) when the game ended on the board or by a claimed draw."""
    outcome = game.outcome()
    if outcome is not None:
        if outcome.winner is None:
            return outcome.termination.name.lower(), 0.0
        mover = game.boards[game.n - 1].turn
        return "checkmate", 10.0 if outcome.winner == mover else -10.0
    if game.board_rule:
        return f"claimed_{game.board_rule}", 0.0
    return None


def _viewer(game: Game) -> bool:
    return chess.BLACK if game.row.get("my_color") == "black" else chess.WHITE


@invariant("L1", "terminal_live_eval",
           "For a game's final position that is over (mate, stalemate, claimed draw), what the eval graph, the live "
           "view (the game's `facts`, read instead of streaming), the fact sheet and the move list report equals the "
           "game result, not a raw engine eval. The graph point of ply n-1 before a claimed draw is capped at the draw "
           "for the side that allowed it, like its judgement.",
           blocking=True, group="live")
def terminal_live_eval(corpus: Corpus) -> Result:
    # A cache miss in the stream route is logged as a warning per position; here a miss is an expected skip.
    stream_log = logging.getLogger("chess_tutor.api.analysis")
    level = stream_log.level
    stream_log.setLevel(logging.ERROR)
    try:
        return _terminal_live_eval(corpus)
    finally:
        stream_log.setLevel(level)


def _terminal_live_eval(corpus: Corpus) -> Result:
    res = Result()
    client = _client(corpus)
    for game in corpus.games:
        term = _terminal(game)
        if term is None or game.n != len(game.plies) or game.n == 0:
            continue
        kind, mover_value = term
        viewer = _viewer(game)
        mover = game.boards[game.n - 1].turn
        viewer_value = (mover_value if mover == viewer else -mover_value) + 0.0
        side = game.side(game.n)

        def record(path: str, ok: bool, got: Any) -> None:
            res.count(f"{path}:{'ok' if ok else 'wrong'}")
            res.check(ok, game.id, f"{path} ({kind})", ply=game.n, side=side, path=path, kind=kind,
                      result=viewer_value, shown=got)

        # 1. Eval graph (`mainline-evals`, viewer's view). A missing point means the graph never shows the result.
        body = client.get(f"/api/games/{game.id}/mainline-evals").json()
        point = next((p for p in body.get("points") or [] if p.get("ply") == game.n), None)
        if point is None:
            record("graph", False, "missing")
        else:
            record("graph", abs(float(point["score"]) - viewer_value) < EPS, point["score"])

        # 1b. Graph point of ply n-1 when the last move claimed a draw: the allowing side is worth at most 0.0.
        capped = _capped_ply(game)
        if capped is not None:
            cached = corpus.cache_row(game.boards[capped], BUDGETS["chat"].key)
            if cached is None or not cached["lines"]:
                res.skip("graph n-1: not cached")
            else:
                allower = game.boards[capped - 1].turn
                value = _allowed_draw_cap(_pov_pawns(cached["lines"][0], allower == chess.WHITE))
                want = (value if allower == viewer else -value) + 0.0
                cap_point = next((p for p in body.get("points") or [] if p.get("ply") == capped), None)
                got = "missing" if cap_point is None else cap_point["score"]
                ok = cap_point is not None and abs(float(cap_point["score"]) - want) < EPS
                res.count(f"graph_n-1:{'ok' if ok else 'wrong'}")
                res.check(ok, game.id, "graph n-1 (draw cap)", ply=capped, side=game.side(capped),
                          path="graph_n-1", kind=kind, result=want, shown=got)

        # 2. The live view of the final position. The review screen reads the game's `facts` (`GET /games/{id}`) and
        #    shows the result there instead of opening the engine stream, so that is what is checked. The stream route
        #    itself is FEN-only (free analysis, variations) and keeps the engine's view by design.
        detail = client.get(f"/api/games/{game.id}").json()
        final = ((detail.get("facts") or {}).get("final") or None)
        if final is None or final.get("ply") != game.n:
            record("live", False, "no final fact")
        else:
            shown = float(final["score_white"]) * (1 if viewer == chess.WHITE else -1) + 0.0
            record("live", abs(shown - viewer_value) < EPS, shown)

        # 3. Fact sheet of the final ply (mover's view) through the real route.
        sheet = client.get(f"/api/games/{game.id}/factsheet", params={"ply": game.n})
        if sheet.status_code != 200:
            res.skip("factsheet: not cached")
        else:
            judgement = ((sheet.json().get("engine") or {}).get("judgement") or {})
            after = judgement.get("score_after")
            record("factsheet", after is not None and abs(float(after) - mover_value) < EPS, after)

        # 4. Move list badges (`/judgements`, mover's view).
        rows = client.get(f"/api/games/{game.id}/judgements").json()
        last = next((r for r in rows if r.get("ply") == game.n), None)
        if last is None or last.get("score_after") is None:
            res.skip("judgements: final ply not judged")
        else:
            record("judgements", abs(float(last["score_after"]) - mover_value) < EPS, last["score_after"])
    return res


@invariant("L2", "graph_viewer_pov",
           "Every eval-graph point is the cached evaluation in the viewer's view (Black games flipped once, never "
           "twice), computed here from the raw cache JSON (MultiPV 1, the position's eval).",
           blocking=True, group="live")
def graph_viewer_pov(corpus: Corpus) -> Result:
    res = Result()
    client = _client(corpus)
    for game in corpus.games:
        body = client.get(f"/api/games/{game.id}/mainline-evals").json()
        viewer_white = _viewer(game) == chess.WHITE
        fact_plies = set()
        if game.n == len(game.plies) and _terminal(game) is not None:
            fact_plies.add(game.n)                   # the game result, checked by L1
        if _capped_ply(game) is not None:
            fact_plies.add(_capped_ply(game))        # the draw cap, checked by L1
        for start in _draw_caps(game).values():
            fact_plies.update(range(start, game.n))  # the rest of a draw cap after forced moves
        for point in body.get("points") or []:
            ply = point["ply"]
            if ply > game.n:
                res.skip("beyond the replayed record")
                continue
            if ply in fact_plies:
                res.skip("game-fact point (L1)")
                continue
            cached = corpus.cache_row(game.boards[ply], BUDGETS["chat"].key)
            if cached is None or not cached["lines"]:
                res.skip("cache row not found")
                continue
            want = _pov_pawns(cached["lines"][0], viewer_white)
            res.check(abs(float(point["score"]) - want) < EPS, game.id, "graph point vs cache",
                      ply=ply, side="viewer", shown=point["score"], cache=want)
    return res


__all__: list[str] = []

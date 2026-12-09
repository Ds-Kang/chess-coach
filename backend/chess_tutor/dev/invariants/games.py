"""Stored judgement rows against the game record, the board and the eval cache (no fact sheets).

Where an invariant would only re-run the production code it guards, it is written independently from the board and the
raw cache JSON instead, and the docstring says so. G4 is the one deliberate exception: it is "the current `judge()`
gives the stored row", which is how rows left stale by a rule change show up.
"""
from __future__ import annotations

import json

import chess

from ...analysis.severity import LABEL_ORDER, THRESHOLDS
from . import Result, invariant
from .corpus import Corpus, Game

DECIDED = 5.0
"""Spec value (severity module notes): a side at +5 or more that stays there is not judged as erring."""

SCORE_EPS = 0.011
"""Stored scores and drops are rounded to centipawns; allow that rounding."""


def _label_of(drop: float) -> str:
    """Thresholds 0.5 / 1 / 2, written out here rather than calling `label_for`."""
    label = "ok"
    for threshold, name in sorted(THRESHOLDS):
        if drop >= threshold - 1e-9:
            label = name
    return label


def _rank(label: str | None) -> int:
    return LABEL_ORDER.index(label) if label in LABEL_ORDER else -1


def _f(value) -> float | None:
    return None if value is None else round(float(value), 2)


def _public(game: Game, ply: int, row: dict | None, **extra) -> dict:
    out = {"ply": ply, "side": game.side(ply)}
    if row is not None:
        out.update(before=_f(row.get("score_before")), after=_f(row.get("score_after")), drop=_f(row.get("drop")),
                   label=row.get("label"))
    out.update(extra)
    return out


def _ok_moves(row: dict) -> list | None:
    """The stored `ok_moves_json` as a list, or None when it is not a JSON list (counted as a violation, never a
    crash)."""
    try:
        value = json.loads(row.get("ok_moves_json") or "[]")
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, list) and all(isinstance(v, str) for v in value) else None


def _allowed_draw_cap(score: float) -> float:
    """Spec, written out here: the side that let the opponent claim a draw is worth at most 0.0."""
    return min(score, 0.0)


def _capped_ply(game: Game) -> int | None:
    """Ply n-1 when the opponent's last move claimed a draw (decided from the board, `board_rule`), else None."""
    return game.n - 1 if game.board_rule and game.n >= 2 else None


def _free_ply(game: Game, ply: int) -> int:
    """Spec: a forced move (one legal move) is no choice, so walk back over the same side's forced moves."""
    while ply >= 1 and game.boards[ply - 1].legal_moves.count() == 1:
        ply -= 2
    return max(ply, 0)


def _draw_caps(game: Game) -> dict[bool, int]:
    """Spec, written out here: colour -> first ply of its draw cap (positions from there to n-1 are worth at most 0.0
    for it). The side that allowed the draw is capped from its last free move; the claimer too when its last move was
    forced."""
    if not game.board_rule or game.n < 2:
        return {}
    allower = not game.boards[game.n - 1].turn
    out = {allower: _free_ply(game, game.n - 1)}
    claim = _free_ply(game, game.n)
    if claim != game.n:
        out[not allower] = claim
    return out


def _cap_for(game: Game, k: int, mover: bool, score: float) -> float:
    """`score` (mover's view) of position k with the spec's draw caps applied."""
    if k >= game.n:
        return score
    for color, start in _draw_caps(game).items():
        if start <= k:
            score = min(score, 0.0) if color == mover else max(score, 0.0)
    return score


def _claimed(game: Game) -> bool:
    return bool(game.board_rule) and _free_ply(game, game.n) == game.n


def _final_row(game: Game) -> dict | None:
    row = game.rows.get(game.n)
    return row if row is not None and row.get("score_before") is not None and game.n == len(game.plies) else None


# --- game truth ---

@invariant("G1", "final_draw_scored_zero",
           "A game that ended drawn on its last move (stalemate, insufficient material, repetition or the move rules) "
           "scores the position after it 0.0, and a claimed draw's label follows the drop to 0.0.",
           blocking=True, group="game")
def final_draw_scored_zero(corpus: Corpus) -> Result:
    res = Result()
    for game in corpus.games:
        outcome = game.outcome()
        board_draw = outcome is not None and outcome.winner is None
        if game.board_rule != game.draw_rule:
            res.count(f"selection: board says {game.board_rule}, GameFacts.draw_rule says {game.draw_rule}")
        if not (board_draw or game.board_rule):
            continue
        row = _final_row(game)
        if row is None:
            res.skip("final ply not judged")
            continue
        kind = game.board_rule or outcome.termination.name.lower()
        res.count(f"kind:{kind}")
        ok = row.get("score_after") is not None and abs(float(row["score_after"])) < SCORE_EPS \
            and row.get("mate_after") is None
        if ok and game.board_rule:
            # Claimed draw: no decided softening, no best set, no book; the label is the drop's.
            ok = row.get("label") == _label_of(round(float(row["score_before"]), 2))
        res.check(ok, game.id, kind, **_public(game, game.n, row, expected_after=0.0))
    return res


@invariant("G2", "final_mate_scored_ten",
           "A game that ended in checkmate scores the mating move +10 for its mover (mate_after 0).",
           blocking=True, group="game")
def final_mate_scored_ten(corpus: Corpus) -> Result:
    res = Result()
    for game in corpus.games:
        outcome = game.outcome()
        if outcome is None or outcome.termination != chess.Termination.CHECKMATE:
            continue
        row = _final_row(game)
        if row is None:
            res.skip("final ply not judged")
            continue
        mover = game.boards[game.n - 1].turn
        want = 10.0 if outcome.winner == mover else -10.0
        ok = row.get("score_after") is not None and abs(float(row["score_after"]) - want) < SCORE_EPS \
            and row.get("mate_after") == 0
        res.check(ok, game.id, "checkmate", **_public(game, game.n, row, expected_after=want))
    return res


@invariant("G3", "winning_side_allowed_draw",
           "When the opponent's last move claims a draw, the move before it (played at +2 or better) let a won game be "
           "drawn and is judged against 0.0 (the game-facts draw cap).",
           blocking=True, group="game")
def winning_side_allowed_draw(corpus: Corpus) -> Result:
    res = Result()
    for game in corpus.games:
        if game.board_rule != game.draw_rule:
            res.count(f"selection: board says {game.board_rule}, GameFacts.draw_rule says {game.draw_rule}")
        if not game.board_rule or game.n < 2:
            continue
        blamed = _draw_caps(game).get(not game.boards[game.n - 1].turn, 0)
        if blamed < 1:
            res.count("every move of the allowing side was forced")
            continue
        row = game.rows.get(blamed)
        if row is None or row.get("score_before") is None:
            res.skip("ply n-1 not judged")
            continue
        before = float(row["score_before"])
        if before < 2.0:
            res.count("ply n-1 below +2 (not in scope)")
            continue
        expected = _label_of(round(before, 2))
        res.check(_rank(row.get("label")) >= _rank(expected), game.id, "allowed the claimed draw",
                  **_public(game, blamed, row, expected_label=expected, expected_after=0.0))
    return res


@invariant("G4", "rows_match_current_rules",
           "Every stored row equals what the current judge() gives on the same cached searches — catches rows left "
           "stale by a rule change (deliberately re-runs production: that is the invariant).",
           group="game")
def rows_match_current_rules(corpus: Corpus) -> Result:
    from ...jobs.runner import judge_played

    res = Result()
    for game in corpus.games:
        for (engine_id, budget_key), group in game.groups.items():
            for ply, row in sorted(group.items()):
                if ply > game.n or row.get("score_before") is None:
                    res.skip("unscored row")
                    continue
                k = ply - 1
                board_before, board_after, move = game.boards[k], game.boards[k + 1], game.moves[k]
                # Production's game facts: terminal positions and the rules for the last two plies.
                terminal = game.facts.is_terminal(ply)
                before = corpus.analysis(board_before, budget_key, engine_id)
                after = None if terminal else corpus.analysis(board_after, budget_key, engine_id)
                if before is None or (after is None and not terminal):
                    res.skip("search not cached")
                    continue
                verdict = judge_played(board_before=board_before, move=move, board_after=board_after, before=before,
                                       after=after, standard_start=game.standard_start,
                                       **game.facts.judge_rules(ply))
                if verdict is None:
                    res.skip("not judgeable")
                    continue
                diffs = []
                if verdict.label != row.get("label"):
                    diffs.append("label")
                if abs(round(verdict.drop, 2) - float(row.get("drop") or 0.0)) > SCORE_EPS:
                    diffs.append("drop")
                if abs(round(verdict.score_after, 2) - float(row.get("score_after") or 0.0)) > SCORE_EPS:
                    diffs.append("score_after")
                if bool(verdict.near_threshold) != bool(row.get("near_threshold")):
                    diffs.append("near_threshold")
                if verdict.best_san != row.get("best_san"):
                    diffs.append("best_san")
                stored_ok = _ok_moves(row)
                if stored_ok is None:
                    diffs.append("ok_moves_json unreadable")
                elif list(verdict.ok_moves) != stored_ok:
                    diffs.append("ok_moves")
                for name in diffs:
                    res.count(f"field:{name}")
                res.check(not diffs, game.id, ",".join(diffs),
                          **_public(game, ply, row, now_label=verdict.label, now_after=_f(verdict.score_after)))
    return res


@invariant("G5", "one_row_per_ply",
           "An analysed game has exactly one judgement row per ply 1..n for each engine/budget it was analysed with "
           "(a pass the user cancelled, or that failed, is skipped: it keeps the plies it finished).",
           blocking=True, group="game")
def one_row_per_ply(corpus: Corpus) -> Result:
    from ... import db

    res = Result()
    for game in corpus.games:
        last_job = db.query_one("SELECT state FROM jobs WHERE target=? AND kind='game_pass' "
                                "ORDER BY COALESCE(finished_at, started_at, created_at) DESC LIMIT 1", (game.id,))
        for _key, group in game.groups.items():
            want = set(range(1, game.n + 1))
            have = set(group)
            missing, extra = len(want - have), len(have - want)
            if missing and not extra and last_job is not None and last_job["state"] != "done":
                # A pass the user cancelled (or that failed) keeps the plies it finished, by design — not a gap.
                res.skip(f"pass {last_job['state']}")
                continue
            if game.n != len(game.plies):
                res.count("record breaks before the end (replayed part only)")
            res.check(not missing and not extra, game.id, "coverage",
                      ply=game.n, side="-", missing=missing, extra=extra)
    return res


# --- sign ---

@invariant("S1", "consecutive_plies_agree",
           "The position after ply k is the position before ply k+1, so score_after(k) = -score_before(k+1) "
           "(each in its mover's view) within rounding. At ply n-1 of a game whose last move claimed a draw, "
           "score_after is capped at the draw: min(-score_before(n), 0.0).",
           blocking=True, group="sign")
def consecutive_plies_agree(corpus: Corpus) -> Result:
    res = Result()
    buckets = {"exact": 0, "<=0.1": 0, "<=0.5": 0, "<=2": 0, ">2": 0}
    for game in corpus.games:
        capped = _capped_ply(game)
        for ply in range(1, game.n):
            a, b = game.rows.get(ply), game.rows.get(ply + 1)
            if a is None or b is None or a.get("score_after") is None or b.get("score_before") is None:
                res.skip("pair not scored")
                continue
            want = -float(b["score_before"])
            if ply == capped:
                want = _allowed_draw_cap(want)
                res.count("draw-capped pair")
            diff = abs(float(a["score_after"]) - want)
            key = ("exact" if diff < 0.005 else "<=0.1" if diff <= 0.1 else "<=0.5" if diff <= 0.5
                   else "<=2" if diff <= 2 else ">2")
            buckets[key] += 1
            res.check(diff <= 0.05, game.id, "after(k) != -before(k+1)",
                      **_public(game, ply, a, next_before=_f(b["score_before"]), gap=round(diff, 2)))
    res.details["distribution"] = buckets
    return res


def _pov_pawns(line: dict, white_pov: bool) -> float:
    """Raw cache line (white POV `cp_white`/`mate_white`) → pawns for one side, written independently of
    `pawns_from_cp_mate`: mate is ±10, cp clamps at ±1000 then /100."""
    sign = 1 if white_pov else -1
    mate = line.get("mate_white")
    if mate is not None:
        mate = mate * sign
        return 10.0 if mate > 0 else -10.0
    cp = line.get("cp_white")
    if cp is None:
        return 0.0
    return round(max(-1000, min(1000, int(cp) * sign)) / 100, 2)


@invariant("S2", "score_matches_cache_pov",
           "score_before (and score_after when searched) equals the cached white-POV evaluation turned to the mover's "
           "view — the Black-eval-flip class of bug. Computed from the raw cache JSON, not through the Analysis code.",
           blocking=True, group="sign")
def score_matches_cache_pov(corpus: Corpus) -> Result:
    res = Result()
    for game in corpus.games:
        capped = _capped_ply(game)
        for (engine_id, budget_key), group in game.groups.items():
            for ply, row in sorted(group.items()):
                if ply > game.n or row.get("score_before") is None:
                    continue
                k = ply - 1
                mover_white = game.boards[k].turn == chess.WHITE
                cached = corpus.cache_row(game.boards[k], budget_key, engine_id)
                if cached is None or not cached["lines"]:
                    res.skip("before not cached")
                else:
                    want = _pov_pawns(cached["lines"][0], mover_white)
                    if not (ply == game.n and _claimed(game)):
                        want = _cap_for(game, k, mover_white, want)      # inside a draw cap (forced moves)
                    res.check(abs(want - float(row["score_before"])) < SCORE_EPS, game.id, "score_before",
                              **_public(game, ply, row, cache_before=want))
                after_board = game.boards[k + 1]
                if after_board.is_game_over(claim_draw=False) or (ply == game.n and game.board_rule):
                    continue
                cached = corpus.cache_row(after_board, budget_key, engine_id)
                if cached is None or not cached["lines"] or row.get("score_after") is None:
                    res.skip("after not cached")
                    continue
                want = _pov_pawns(cached["lines"][0], mover_white)
                if ply == capped:
                    want = _allowed_draw_cap(want)          # the opponent's claimed draw caps this ply
                want = _cap_for(game, ply, mover_white, want)
                res.check(abs(want - float(row["score_after"])) < SCORE_EPS, game.id, "score_after",
                          **_public(game, ply, row, cache_after=want))
    return res


@invariant("S3", "scores_in_range_mate_signed",
           "Scores lie in [-10, 10], a mate is exactly ±10 with the mate's sign (mate_after 0 = the mover mated, +10), "
           "and drop = score_before - score_after.",
           blocking=True, group="sign")
def scores_in_range_mate_signed(corpus: Corpus) -> Result:
    res = Result()
    for game in corpus.games:
        for _key, group in game.groups.items():
            for ply, row in sorted(group.items()):
                sb, sa = row.get("score_before"), row.get("score_after")
                if sb is None and sa is None:
                    res.skip("unscored row")
                    continue
                problems = []
                for name, value in (("score_before", sb), ("score_after", sa)):
                    if value is not None and not -10.0 - 1e-9 <= float(value) <= 10.0 + 1e-9:
                        problems.append(f"{name} out of range")
                mb, ma = row.get("mate_before"), row.get("mate_after")
                if mb is not None and sb is not None and float(sb) != (10.0 if mb > 0 else -10.0):
                    problems.append("mate_before sign")
                if ma is not None and sa is not None and float(sa) != (10.0 if ma >= 0 else -10.0):
                    problems.append("mate_after sign")
                drop = row.get("drop")
                if drop is not None and sb is not None and sa is not None \
                        and abs(round(float(sb) - float(sa), 2) - float(drop)) > SCORE_EPS:
                    problems.append("drop != before - after")
                for p in problems:
                    res.count(p)
                res.check(not problems, game.id, "; ".join(problems), **_public(game, ply, row))
    return res


# --- recommendations ---

@invariant("R2", "named_moves_legal",
           "The stored best_san, every ok_moves entry and played_san are legal moves in the position before the ply.",
           blocking=True, group="rec")
def named_moves_legal(corpus: Corpus) -> Result:
    res = Result()
    for game in corpus.games:
        for _key, group in game.groups.items():
            for ply, row in sorted(group.items()):
                if ply > game.n:
                    res.skip("beyond the replayed record")
                    continue
                board = game.boards[ply - 1]
                stored_ok = _ok_moves(row)
                bad = [] if stored_ok is not None else ["ok_moves_json unreadable"]
                names = [row.get("best_san")] + (stored_ok or [])
                for san in [s for s in names if s]:
                    try:
                        board.parse_san(san)
                    except ValueError:
                        bad.append("named move")
                if row.get("played_san") and row.get("played_san") != board.san(game.moves[ply - 1]):
                    bad.append("played_san")
                res.check(not bad, game.id, ",".join(bad), **_public(game, ply, row))
    return res


@invariant("R3", "ok_rows_have_small_drop",
           "A row labelled ok has drop < 0.5 unless an explicit exception applies (decided win kept, engine's first "
           "move, best set, opening theory); a row whose move was the engine's first is never labelled an error.",
           blocking=True, group="rec")
def ok_rows_have_small_drop(corpus: Corpus) -> Result:
    from ...analysis.book import book_move
    from ...analysis.severity import best_set_sans

    res = Result()
    for game in corpus.games:
        capped = _capped_ply(game)
        for (engine_id, budget_key), group in game.groups.items():
            for ply, row in sorted(group.items()):
                label, drop = row.get("label"), row.get("drop")
                if label in (None, "unjudged") or drop is None or ply > game.n:
                    continue
                final_draw = ply == game.n and bool(game.draw_rule) and _claimed(game)
                if ply != capped and _draw_caps(game).get(game.boards[ply - 1].turn) == ply:
                    # An earlier first ply of a draw cap (forced moves after it) is judged against the draw too.
                    final_draw = abs(float(row["score_after"] or 0.0)) < SCORE_EPS
                if ply == capped:
                    # When the opponent's next move claimed the draw and the cap binds (the position after this
                    # move was above 0.0 for its mover), the move is judged against the draw with no exceptions, like
                    # the claimed draw itself.
                    nxt = group.get(ply + 1)
                    if nxt is not None and nxt.get("score_before") is not None \
                            and -float(nxt["score_before"]) > 0.0:
                        final_draw = True
                if label != "ok":
                    if row.get("played_rank") == 1 and not final_draw:
                        res.check(False, game.id, "engine first move labelled an error", **_public(game, ply, row))
                    else:
                        res.checked += 1
                    continue
                if float(drop) < 0.5 - 1e-9:
                    res.checked += 1
                    continue
                exception = None
                sb, sa = float(row["score_before"]), float(row["score_after"])
                if final_draw:
                    exception = None                     # a claimed draw has no exceptions
                elif sb >= DECIDED and sa >= DECIDED:
                    exception = "decided win kept"
                elif row.get("played_rank") == 1:
                    exception = "engine first move"
                else:
                    board_before, board_after = game.boards[ply - 1], game.boards[ply]
                    if book_move(board_before, board_after, standard_start=game.standard_start):
                        exception = "opening theory"
                    else:
                        analysis = corpus.analysis(board_before, budget_key, engine_id)
                        if analysis is None:
                            res.skip("best set not cached")
                            continue
                        mover = analysis.for_color(board_before.turn)
                        if row.get("played_san") in best_set_sans(mover.multipv):
                            exception = "best set"
                if exception:
                    res.count(f"exception:{exception}")
                res.check(exception is not None, game.id, "ok with drop >= 0.5", **_public(game, ply, row))
    return res


__all__: list[str] = []

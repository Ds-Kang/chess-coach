"""Legacy win-chance judgements rejudged into pawn scores (`jobs/rejudge.py`), and best-set fixing of stored rows.

An old-schema `judgements` table is converted in startup order (`init_db` -> `rejudge_legacy`): plies with a cache
reuse the base-pass `judge()`, the rest revert wc, and a rerun changes nothing. No engine runs.
"""
from __future__ import annotations

import math
import unittest

from tests.api_harness import SCHOLAR, client, fresh_settings

import chess  # noqa: E402

from chess_tutor import db  # noqa: E402
from chess_tutor.analysis import cache  # noqa: E402
from chess_tutor.analysis.chessutil import replay_plies  # noqa: E402
from chess_tutor.analysis.engine_loop import BUDGETS  # noqa: E402
from chess_tutor.gamedb import fetch_game_row  # noqa: E402
from chess_tutor.importers import import_pgn, plies_of, start_board_of  # noqa: E402
from chess_tutor.jobs import rejudge  # noqa: E402
from chess_tutor.jobs.runner import JUDGEMENT_SQL, _judgement_row  # noqa: E402
from chess_tutor.settings import get_settings  # noqa: E402

ENGINE = "sf-test/T1"
BUDGET = BUDGETS["base"]
BEST_SET_BUDGET = "n40000/t3/mpv3"

OLD_JUDGEMENTS = """
DROP TABLE judgements;
CREATE TABLE judgements (
  game_id TEXT NOT NULL, ply INTEGER NOT NULL, engine_id TEXT NOT NULL, budget_key TEXT NOT NULL,
  wc_before REAL, wc_after REAL, "drop" REAL, label TEXT,
  near_threshold INTEGER, best_san TEXT, played_san TEXT, played_rank INTEGER,
  ok_moves_json TEXT, PRIMARY KEY (game_id, ply, engine_id, budget_key));
"""


def old_wc(cp: float) -> float:
    """The old app's win-chance formula, stored with 4 decimals."""
    cp = max(-1000, min(1000, cp))
    return round(2 / (1 + math.exp(-rejudge.LEGACY_WC_SCALE * cp)) - 1, 4)


# Engine best line at each position (before the played move) of the 7-ply Scholar's mate:
# (best uci, cp from white's view, mate from white's view)
LINES = {
    0: ("e2e4", 30, None),
    1: ("c7c5", 35, None),
    2: ("g1f3", 30, None),
    3: ("g7g6", 30, None),
    4: ("f1c4", 40, None),
    5: ("g7g6", 20, None),
    6: ("h5f7", None, 1),        # before 4.Qxf7# (white): mate in 1
}


def judgement_rows(game_id: str) -> dict[int, dict]:
    return {r["ply"]: r for r in db.query("SELECT * FROM judgements WHERE game_id=?", (game_id,))}


class RejudgeTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.game_id = import_pgn(SCHOLAR).id
        row = fetch_game_row(self.game_id)
        self.boards, self.moves = replay_plies(plies_of(row), start_board_of(row))
        self.assertEqual(len(self.moves), 7)
        db.connect().executescript(OLD_JUDGEMENTS)

    def _put_eval(self, index: int) -> None:
        board = self.boards[index]
        uci, cp_white, mate_white = LINES[index]
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            move = next(iter(board.legal_moves))
        analysis = cache.Analysis(
            pos_key=cache.pos_key(board), engine_id=ENGINE, budget=BUDGET.name, budget_key=BUDGET.key,
            depth=20, nodes=800_000, time_ms=900, exact=True,
            lines_white=[{"rank": 1, "san": board.san(move), "uci": move.uci(),
                          "cp_white": cp_white, "mate_white": mate_white,
                          "pv_san": [board.san(move)], "pv_uci": [move.uci()]}])
        self.assertTrue(cache.put(analysis, conn=db.connect()))

    def _wc_of(self, index: int, mover: bool) -> float | None:
        if index >= len(self.boards) - 1 and self.boards[index].is_checkmate():
            return 1.0 if self.boards[index].turn != mover else -1.0
        _, cp_white, mate_white = LINES[index]
        sign = 1 if mover == chess.WHITE else -1
        if mate_white is not None:
            return 1.0 if sign * mate_white > 0 else -1.0
        return old_wc(sign * cp_white)

    def _insert_old(self, ply: int, label: str = "inaccuracy") -> None:
        mover = self.boards[ply - 1].turn
        before, after = self._wc_of(ply - 1, mover), self._wc_of(ply, mover)
        with db.write() as conn:
            conn.execute(
                'INSERT INTO judgements (game_id, ply, engine_id, budget_key, wc_before, wc_after, "drop", '
                "label, near_threshold, best_san, played_san, played_rank, ok_moves_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (self.game_id, ply, ENGINE, BUDGET.key, before, after, round(before - after, 4), label, 0,
                 None, self.boards[ply - 1].san(self.moves[ply - 1]), None, "[]"))

    def _migrate(self) -> dict:
        db.init_db()                       # startup order: DDL → (add columns + rejudge)
        return rejudge.rejudge_legacy()

    def test_columns_are_added_to_an_old_table(self):
        cols = lambda: {r[1] for r in db.connect().execute("PRAGMA table_info(judgements)").fetchall()}  # noqa: E731
        self.assertNotIn("score_before", cols())
        db.init_db()                       # adds the columns via `db.ADDED_COLUMNS`
        self.assertTrue({"score_before", "score_after", "mate_before", "mate_after"} <= cols())
        db.init_db()                       # the second run has nothing to do (no duplicate-column error)

    def test_concurrent_init_does_not_add_twice(self):
        """Threads starting up at once add the columns only once (re-checked after taking the lock)."""
        import threading
        errors: list[BaseException] = []

        def init():
            try:
                db.init_db()
                rejudge.rejudge_legacy()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
            finally:
                db.close()

        threads = [threading.Thread(target=init) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        cols = [r[1] for r in db.connect().execute("PRAGMA table_info(judgements)").fetchall()]
        self.assertEqual(cols.count("score_before"), 1)

    def test_cached_plies_match_a_fresh_pass(self):
        for index in range(7):            # the final position (index 7) is not given to the engine
            self._put_eval(index)
        for ply in range(1, 8):
            self._insert_old(ply)
        summary = self._migrate()
        self.assertEqual((summary["rows"], summary["from_cache"]), (7, 7))
        rows = judgement_rows(self.game_id)
        for ply in range(1, 8):
            board_before, board_after = self.boards[ply - 1], self.boards[ply]
            before = cache.get(cache.pos_key(board_before), ENGINE, BUDGET.key)
            after = None if board_after.is_game_over() else cache.get(cache.pos_key(board_after), ENGINE, BUDGET.key)
            fresh = _judgement_row(game_id=self.game_id, ply=ply, engine_id=ENGINE, budget_key=BUDGET.key,
                                   board_before=board_before, move=self.moves[ply - 1],
                                   board_after=board_after, before=before, after=after, standard_start=True)
            row = rows[ply]
            with self.subTest(ply=ply):
                self.assertEqual((row["score_before"], row["score_after"], row["mate_before"], row["mate_after"],
                                  row["drop"], row["label"]), fresh[4:10])
                self.assertIsNone(row["wc_before"])
                self.assertIsNone(row["wc_after"])
        # 3...Nf6?? is a blunder (-0.2 -> mated, -10); 4.Qxf7# delivers mate, so it is not a mistake.
        self.assertEqual((rows[6]["score_before"], rows[6]["score_after"], rows[6]["mate_after"]), (-0.2, -10.0, -1))
        self.assertEqual(rows[6]["label"], "blunder")
        self.assertEqual((rows[7]["score_after"], rows[7]["mate_after"], rows[7]["label"]), (10.0, 0, "ok"))
        self.assertEqual(rows[1]["label"], "ok")                   # the old label (inaccuracy) changed

    def test_missing_cache_falls_back_to_stored_wc(self):
        for ply in range(1, 8):
            self._insert_old(ply)
        summary = self._migrate()
        self.assertEqual((summary["rows"], summary["from_cache"]), (7, 0))
        rows = judgement_rows(self.game_id)
        self.assertAlmostEqual(rows[1]["score_before"], 0.30, delta=0.011)   # 30cp → wc → back
        self.assertAlmostEqual(rows[1]["score_after"], 0.35, delta=0.011)    # 35cp from white's view
        self.assertEqual(rows[6]["score_after"], -10.0)            # old mate (wc=-1) = -10
        self.assertIsNone(rows[6]["mate_after"])                   # mate distance unknown
        self.assertEqual(rows[6]["label"], "blunder")
        self.assertEqual(rows[7]["label"], "ok")                   # +10 → +10: winning side, not a mistake

    def test_idempotent(self):
        for index in (0, 1, 2):
            self._put_eval(index)
        for ply in range(1, 8):
            self._insert_old(ply)
        first = self._migrate()
        snapshot = judgement_rows(self.game_id)
        second = self._migrate()
        self.assertEqual(first["rows"], 7)
        self.assertEqual(second, {"games": 0, "rows": 0, "from_cache": 0, "changed": 0})
        self.assertEqual(judgement_rows(self.game_id), snapshot)

    def test_unmeasured_legacy_row_is_kept_as_unjudged(self):
        with db.write() as conn:
            conn.execute(
                'INSERT INTO judgements (game_id, ply, engine_id, budget_key, wc_before, wc_after, "drop", '
                "label, near_threshold, played_san, ok_moves_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (self.game_id, 2, ENGINE, BUDGET.key, 0.05, None, None, "unjudged", 0, "e5", "[]"))
        self._migrate()
        row = judgement_rows(self.game_id)[2]
        self.assertEqual(row["label"], "unjudged")
        self.assertIsNotNone(row["score_before"])
        self.assertIsNone(row["score_after"])
        self.assertEqual(rejudge.rejudge_legacy()["rows"], 0)

    def test_lifespan_rejudges_before_serving(self):
        for ply in range(1, 8):
            self._insert_old(ply)
        # Calling fresh_settings again would make a new DB; keep using the one setUp made.
        with client(get_settings()) as c:
            body = c.get(f"/api/games/{self.game_id}/judgements").json()
        self.assertEqual(len(body), 7)
        for item in body:
            self.assertNotIn("wc_before", item)
            self.assertIn("score_after", item)
        by_ply = {item["ply"]: item for item in body}
        self.assertEqual(by_ply[6]["label"], "blunder")
        self.assertEqual(by_ply[6]["score_after"], -10.0)


class LegacyInverseTest(unittest.TestCase):
    def test_round_trip_is_within_one_centipawn(self):
        for cp in range(-1000, 1001, 7):
            with self.subTest(cp=cp):
                score, mate = rejudge.legacy_wc_to_score(old_wc(cp))
                self.assertIsNone(mate)
                self.assertLessEqual(abs(score - cp / 100), 0.011)

    def test_mate_and_none(self):
        self.assertEqual(rejudge.legacy_wc_to_score(1.0), (10.0, None))
        self.assertEqual(rejudge.legacy_wc_to_score(-1.0), (-10.0, None))
        self.assertEqual(rejudge.legacy_wc_to_score(None), (None, None))


class RejudgeBestSetTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.game_id = import_pgn(SCHOLAR).id

    def _put(self, ply: int, before: float, after: float, label: str, near: int, rank: int | None) -> None:
        with db.write() as conn:
            conn.execute(JUDGEMENT_SQL, (self.game_id, ply, ENGINE, BEST_SET_BUDGET, before, after, None, None,
                                         round(before - after, 2), label, near, "e4", "e4", rank, "[]"))

    def test_rank_one_bad_rows_become_ok_and_rerun_is_a_no_op(self):
        self._put(1, 0.5, -1.0, "mistake", 0, 1)        # rank 1, 1.5 drop → ok
        self._put(2, 0.3, -0.1, "ok", 1, 1)             # rank 1, near threshold 0.4 → no longer near
        self._put(3, 6.3, 4.3, "blunder", 0, 1)         # rank 1, 2.0 drop that failed to hold +5 → ok
        self._put(4, 0.5, -1.0, "mistake", 0, 2)        # rank 2: not in the best set (drop 1.5)
        self._put(5, -6.0, -8.0, "unjudged", 0, 1)      # losing side: stays unjudged
        summary = rejudge.rejudge_best_set()
        self.assertEqual(summary["changed"], 3)
        rows = judgement_rows(self.game_id)
        self.assertEqual([(rows[p]["label"], rows[p]["near_threshold"]) for p in (1, 2, 3)], [("ok", 0)] * 3)
        self.assertEqual(rows[1]["drop"], 1.5)          # the raw value is kept
        self.assertEqual(rows[4]["label"], "mistake")
        self.assertEqual(rows[5]["label"], "unjudged")
        again = rejudge.rejudge_best_set()
        self.assertEqual(again, {"rows": 0, "changed": 0})

    def test_no_rows_is_cheap(self):
        self.assertEqual(rejudge.rejudge_best_set(), {"rows": 0, "changed": 0})


if __name__ == "__main__":
    unittest.main()

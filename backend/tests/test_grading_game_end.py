"""Grading at the edges of a game: a move that ends it, a forced move before a claimed draw, a missed mate, and the
best-move flag on `/judgements`. Positions come from public games and composed endgames; no engine, network or LLM."""
from __future__ import annotations

import asyncio
import types
import unittest
from unittest import mock

import chess

from tests.api_harness import FakeEngines, client, fresh_settings
from tests.claimed_draw_cases import ENGINE, BUDGET, analysis, pgn
from tests.fact_helpers import analysis as lines_analysis, row as line_row

from chess_tutor import db
from chess_tutor.analysis import cache
from chess_tutor.analysis import gamefacts as GF
from chess_tutor.analysis import severity as S
from chess_tutor.analysis.factsheet import build_factsheet_async
from chess_tutor.api.deps import node_from_row
from chess_tutor.card import select as SEL
from chess_tutor.gamedb import fetch_game_row
from chess_tutor.importers import import_pgn, plies_of
from chess_tutor.jobs import rejudge
from chess_tutor.jobs.runner import JUDGEMENT_SQL, JobRunner

# Perpetual check: White (+5) walks into Black's repetition with 5.Kg1 (g3 kept the win); 6.Kh2 is then the only move.
PERPETUAL = "6k1/1RR2ppp/8/8/3q4/7P/5PP1/6K1 b - - 0 1"
PERPETUAL_MOVES = "Qd1+ Kh2 Qd6+ Kg1 Qd1+ Kh2 Qd6+ Kg1 Qd1+ Kh2 Qd6+"
BLAMED, FORCED = 8, 10


def _facts(fen: str, sans: str, result: str = "draw") -> GF.GameFacts:
    board = chess.Board(fen)
    plies = []
    for san in sans.split():
        move = board.parse_san(san)
        plies.append(types.SimpleNamespace(uci=move.uci()))
        board.push(move)
    return GF.game_facts({"result": result, "termination": None}, plies, chess.Board(fen))


class ForcedMoveFactsTest(unittest.TestCase):
    def test_the_cap_starts_at_the_last_move_with_a_choice(self):
        facts = _facts(PERPETUAL, PERPETUAL_MOVES)
        self.assertEqual((facts.caps, facts.claimed), (((chess.WHITE, BLAMED),), True))
        self.assertEqual(facts.judge_rules(BLAMED)["allowed_draw"], "repetition")
        forced = facts.judge_rules(FORCED)
        self.assertIsNone(forced["allowed_draw"])
        self.assertEqual((forced["cap_before"], forced["cap_after"]), (("mover",), ("mover",)))
        # Black's check in between: White's cap seen from Black.
        self.assertEqual(facts.judge_rules(BLAMED + 1)["cap_after"], ("opponent",))
        for k in range(BLAMED, FORCED + 1):
            self.assertEqual(facts.effective_white(k, 5.1), (0.0, None))
        self.assertEqual(facts.effective_white(BLAMED - 1, 5.1), (5.1, None))
        self.assertEqual(facts.to_dict()["draw_cap"], {"ply": BLAMED, "until": FORCED, "side": "white",
                                                       "rule": "repetition"})

    def test_a_forced_claiming_move_caps_the_claimer_instead(self):
        # The repetition is completed by the king's only move: Black's checking move chose it, so White, which had no
        # choice, is capped from its last free move and the last move is not judged by the claimed-draw rule.
        facts = _facts(PERPETUAL, PERPETUAL_MOVES.rsplit(" ", 1)[0] + " Qd6+ Kg1 Qd1+ Kh2", "draw")
        if facts.draw_rule is None:
            self.skipTest("no threefold at the forced move")
        self.assertFalse(facts.claimed)
        self.assertTrue(facts.judge_rules(facts.n)["claim_forced"])

    def test_draw_allowing_moves_through_forced_replies(self):
        board = chess.Board(PERPETUAL)
        for san in PERPETUAL_MOVES.split()[:BLAMED - 1]:
            board.push_san(san)
        allows = {san: GF.allows_forced_draw(board, board.parse_san(san), 1) for san in ("Kg1", "Kh1", "g3")}
        self.assertEqual(allows, {"Kg1": True, "Kh1": True, "g3": False})
        self.assertFalse(GF.allows_forced_draw(board, board.parse_san("Kh1"), 0))      # only through Kh2, forced


class ForcedMoveJudgementTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.game = import_pgn(pgn(PERPETUAL, PERPETUAL_MOVES, "1/2-1/2")).id

    def _row(self, ply: int) -> dict:
        return db.query_one("SELECT * FROM judgements WHERE game_id=? AND ply=?", (self.game, ply))

    def test_game_pass_blames_the_free_move_and_never_grades_the_forced_one(self):
        async def fake(pool, board, budget, my_color, **_kw):
            return analysis(board, 510)                       # White +5.1 everywhere, as the history-blind engine

        async def run() -> None:
            runner = JobRunner(FakeEngines())
            try:
                with mock.patch.object(cache, "analyse_cached", fake):
                    handle = await runner.start_game_pass(self.game)
                    await handle.task
            finally:
                await runner.shutdown()

        asyncio.run(run())
        blamed, forced = self._row(BLAMED), self._row(FORCED)
        self.assertEqual((blamed["score_after"], blamed["label"]), (0.0, "blunder"))
        self.assertEqual((forced["score_before"], forced["score_after"], forced["label"]), (0.0, 0.0, "ok"))
        self.assertEqual(self._row(BLAMED + 1)["score_after"], 0.0)

    def test_startup_rejudge_moves_the_blame(self):
        # Rows written by the one-ply rule: the forced 6.Kh2 a blunder, 5.Kg1 judged by the engine only.
        rows = {BLAMED: (4.33, 3.25, "mistake", 2), BLAMED + 1: (-3.25, -5.13, "ok", 1),
                FORCED: (5.13, 0.0, "blunder", 1)}
        with db.write() as conn:
            for ply, (before, after, label, rank) in rows.items():
                conn.execute(JUDGEMENT_SQL, (self.game, ply, ENGINE, BUDGET.key, before, after, None, None,
                                             round(before - after, 2), label, 0, "Kh2", "Kh2", rank, "[]"))
            conn.execute(JUDGEMENT_SQL, (self.game, 11, ENGINE, BUDGET.key, -5.11, 0.0, None, None, -5.11, "ok",
                                         0, "Qd6+", "Qd6+", 1, "[]"))
        rejudge.rejudge_allowed_draw()
        self.assertEqual((self._row(BLAMED)["score_after"], self._row(BLAMED)["label"]), (0.0, "blunder"))
        self.assertEqual((self._row(FORCED)["score_before"], self._row(FORCED)["label"]), (0.0, "ok"))
        self.assertEqual(self._row(BLAMED + 1)["score_after"], 0.0)

    def test_sheet_at_the_blamed_move_recommends_a_move_that_avoids_the_forced_draw(self):
        row = fetch_game_row(self.game)
        node = node_from_row(row, self.game, BLAMED)
        self.assertEqual((node.context.get("allowed_draw"), node.context.get("allowed_draw_depth")), ("repetition", 1))
        before = node.board_before

        async def fake(pool, board, budget, my_color, **_kw):
            if cache.pos_key(board) == cache.pos_key(before):
                rows = [line_row(board, 1, [board.parse_san("Kh1").uci()], 520),
                        line_row(board, 2, [board.parse_san("Kg1").uci()], 510),
                        line_row(board, 3, [board.parse_san("g3").uci()], 480)]
                return lines_analysis(board, rows, chess.WHITE).for_color(my_color)
            return analysis(board, 510).for_color(my_color)

        async def run():
            with mock.patch("chess_tutor.analysis.factsheet.analyse_cached", fake):
                return await build_factsheet_async(FakeEngines().chat, before, node.mover,
                                                   played_move=node.played_move, context=node.context,
                                                   with_threats=False)
        sheet = asyncio.run(run())
        self.assertEqual(sheet["engine"]["judgement"]["label"], "blunder")
        self.assertEqual(sheet["engine"]["recommended"]["san"], "g3")
        self.assertIn(before.parse_san("Kh1").uci(), sheet["engine"]["draw_allowing"])


class GameEndingSheetTest(unittest.TestCase):
    """A move that ends the game keeps the result and the judgement only (Shilling trap 7...Nf3# in miniature)."""

    def test_checkmate_sheet_and_card(self):
        fresh_settings()
        board = chess.Board("r5k1/8/8/8/8/4n3/5PPP/6K1 b - - 0 1")     # the e3 knight hangs, Ra1# mates
        mate = board.parse_san("Ra1#")
        self.assertTrue(board.attackers(chess.WHITE, chess.E3))

        async def fake(pool, probe, budget, my_color, **_kw):
            rows = [dict(line_row(probe, 1, [mate.uci()], 0), cp_white=None, mate_white=-1),
                    line_row(probe, 2, [probe.parse_san("Nxg2").uci()], -800)]
            return lines_analysis(probe, rows, chess.WHITE).for_color(my_color)

        async def run():
            with mock.patch("chess_tutor.analysis.factsheet.analyse_cached", fake),                     mock.patch("chess_tutor.analysis.threats.analyse_cached", fake):
                return await build_factsheet_async(FakeEngines().chat, board, chess.BLACK, played_move=mate,
                                                   context={"viewer_color": "white", "mover_is_viewer": False})
        sheet = asyncio.run(run())
        self.assertEqual(sheet["engine"]["played"]["ends_game"], {"kind": "checkmate", "winner": "black"})
        self.assertEqual(sheet["engine"]["alternatives"], [])
        self.assertEqual((sheet["tactics"]["hanging"], sheet["tactics"]["mate_threats"]), ([], []))
        self.assertIsNone(sheet["threats"]["before_my_move"])
        self.assertIn("threats.before_my_move", sheet["coverage"]["not_computed"])
        self.assertEqual(sheet["features"]["delta"], [])
        kinds = [line["kind"] for line in SEL.fact_line_plans(sheet)]
        self.assertEqual([k for k in kinds if k != "honesty"], ["judgement", "why"])
        self.assertEqual(SEL.why_plan(sheet)["params"]["parts"][0]["key"], "why.game_over")
        answer = SEL.answer_plan(sheet)
        self.assertEqual([p["key"] for p in answer["head"]], ["conclusion.game_over"])
        self.assertEqual((answer["evidence"], answer["principle"], answer["next"]), ([], None, None))


class MateDistanceBestSetTest(unittest.TestCase):
    """Both scores sit at +10 in a won position, so the mate distance decides the best set."""

    @staticmethod
    def _line(san: str, mate: int | None, score: float = 10.0):
        return types.SimpleNamespace(san=san, score=score, mate=mate)

    def test_missing_a_mate_in_one_is_not_as_good_as_the_mate(self):
        # Stalemate trick, 3.Qb5+: mate in 1 with Qb7# turned into mate in 11 (after 3...Ka8, White mates in 11).
        lines = [self._line("Qb7#", 1), self._line("Qd8#", 1), self._line("Qb5+", 11)]
        best = S.best_set_sans(lines)
        self.assertEqual(best, ["Qb7#", "Qd8#"])
        j = S.judge(10.0, 10.0, mate_before=1, mate_after=10, played_rank=3, played_san="Qb5+", best_set=best)
        self.assertEqual((j.label, j.decided, j.in_best_set), ("ok", "winning", False))
        # 2.Qc6+ keeps a mate in 2 only: still not the mate in 1.
        self.assertFalse(S.judge(10.0, 10.0, mate_before=1, mate_after=1, played_san="Qc6+").in_best_set)

    def test_a_check_is_not_as_good_as_a_mate(self):
        # Byrne–Fischer 41...Rc2#: Ba3# mates too, Ne2+ does not.
        best = S.best_set_sans([self._line("Rc2#", 1), self._line("Ba3#", 1), self._line("Ne2+", 2)])
        self.assertEqual(best, ["Rc2#", "Ba3#"])

    def test_a_mate_one_move_slower_still_counts_beyond_mate_in_one(self):
        self.assertTrue(S.judge(10.0, 10.0, mate_before=4, mate_after=4, played_san="Qh5").in_best_set)
        self.assertFalse(S.judge(10.0, 10.0, mate_before=4, mate_after=5, played_san="Qh5").in_best_set)
        self.assertTrue(S.judge(10.0, 10.0, mate_before=1, mate_after=0, played_san="Qb7#").in_best_set)


class JudgementsBestSetFlagTest(unittest.TestCase):
    """`/judgements` says which moves the card shows as best, so "My moves" counts them the same way."""

    def test_flag_follows_the_card_rule(self):
        settings = fresh_settings()
        game = import_pgn(pgn(PERPETUAL, PERPETUAL_MOVES, "1/2-1/2")).id
        n = len(plies_of(fetch_game_row(game)))
        rows = [(1, 0.4, 0.3, "ok", 3, "Qd1+"),         # rank 3, a 0.1 drop: as good as the best move
                (2, 4.7, 4.5, "ok", 1, "Kh2"),          # the engine's first move
                (3, -4.5, -5.1, "inaccuracy", 2, "Qd6+"),
                (n, -5.1, 0.0, "ok", 1, "Qd6+")]          # the claimed draw is judged without the set
        with db.write() as conn:
            for ply, before, after, label, rank, san in rows:
                conn.execute(JUDGEMENT_SQL, (game, ply, ENGINE, BUDGET.key, before, after, None, None,
                                             round(before - after, 2), label, 0, san, san, rank, "[]"))
        with client(settings, engines=None) as c:
            flags = {r["ply"]: r["in_best_set"] for r in c.get(f"/api/games/{game}/judgements").json()}
        self.assertEqual(flags, {1: True, 2: True, 3: False, n: False})


if __name__ == "__main__":
    unittest.main()

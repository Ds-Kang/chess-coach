"""Game facts: finished positions and the effective evaluation are decided in one place (`analysis/gamefacts.py`).

Covers finished positions (mates, stalemate, claimed draws, an agreed draw at a repetition) and the effective eval: the
result at the end, `min(engine, 0.0)` in the view of the side that allowed a claimed draw (at n-1), else the engine
value. Consumers must use this rule and never ask the board directly. Positions are hand-made endgames; claimed-draw
games come from `claimed_draw_cases`.
"""
from __future__ import annotations

import ast
import asyncio
import types
import warnings
import unittest
from pathlib import Path
from unittest import mock

from tests.api_harness import FakeEngines, client, fresh_settings, set_my_color
from tests.claimed_draw_cases import (
    FIFTY_MOVE,
    FIFTY_START,
    LOOP,
    LOSER_REPEATS,
    MID_REPETITION,
    STALEMATE_MOVE,
    STALEMATE_START,
    START,
    WIN_REPEATS,
    analysis,
    pgn,
)

import chess  # noqa: E402

from chess_tutor import db  # noqa: E402
from chess_tutor.analysis import cache  # noqa: E402
from chess_tutor.analysis import gamefacts as GF  # noqa: E402
from chess_tutor.analysis import severity as S  # noqa: E402
from chess_tutor.analysis.engine_loop import BUDGETS  # noqa: E402
from chess_tutor.api.deps import node_from_row  # noqa: E402
from chess_tutor.api.prewarm import mainline_points  # noqa: E402
from chess_tutor.gamedb import fetch_game_row  # noqa: E402
from chess_tutor.importers import import_pgn, plies_of  # noqa: E402
from chess_tutor.jobs import rejudge  # noqa: E402
from chess_tutor.jobs.runner import JUDGEMENT_SQL, JobRunner, _judgement_row  # noqa: E402

WHITE_MATES = ("7k/6pp/8/8/8/8/4K3/R7 w - - 0 1", "Ra8#")
BLACK_MATES = ("r5k1/8/8/8/8/8/5PPP/6K1 b - - 0 1", "Ra1#")
BARE_KINGS = ("4k3/8/8/8/8/8/3n4/4K3 w - - 0 1", "Kxd2")            # only kings left (insufficient material)
# Fifty-move clock at 98 plies: black king once (99), white rook check (100) completes the fifty moves; n-1 is black's move.
FIFTY_LATE = ("8/8/3k4/3r4/8/3RK3/8/8 b - - 98 80", "Kc7 Rc3+")
ENGINE = "sf-test/T1"
NO_RULES = {"draw_rule": None, "claim_forced": False, "allowed_draw": None, "cap_before": (), "cap_after": ()}
BASE = BUDGETS["base"]
CHAT = BUDGETS["chat"]


def _row(fen: str, sans: str, result: str, termination: str | None = None):
    """(fake game row, plies, start board). `result` is the row's value (`win`/`loss`/`draw`)."""
    board = chess.Board(fen)
    plies = []
    for san in sans.split():
        move = board.parse_san(san)
        plies.append(types.SimpleNamespace(uci=move.uci()))
        board.push(move)
    return {"result": result, "termination": termination}, plies, chess.Board(fen)


def _facts(fen: str, sans: str, result: str, termination: str | None = None) -> GF.GameFacts:
    return GF.game_facts(*_row(fen, sans, result, termination))


class TerminalFactsTest(unittest.TestCase):
    """Is the last ply a finished game, how, and with what result (white's view)."""

    def test_mates_by_white_and_by_black(self):
        white = _facts(*WHITE_MATES, "win")
        self.assertEqual((white.final.kind, white.final.winner, white.final.result), ("checkmate", chess.WHITE, "1-0"))
        self.assertEqual((white.final.score_white, white.final.mate), (10.0, 0))
        self.assertEqual(white.final.score_for(chess.BLACK), -10.0)
        black = _facts(*BLACK_MATES, "loss")
        self.assertEqual((black.final.kind, black.final.winner, black.final.result), ("checkmate", chess.BLACK, "0-1"))
        self.assertEqual(black.final.score_white, -10.0)
        for facts in (white, black):
            self.assertIsNone(facts.draw_rule)
            self.assertIsNone(facts.draw_cap_ply)                # the engine sees mate as an end too — no cap
            self.assertEqual(facts.terminal_at(facts.n), facts.final)

    def test_board_draws(self):
        stalemate = _facts(STALEMATE_START, STALEMATE_MOVE, "draw")
        self.assertEqual((stalemate.final.kind, stalemate.final.winner, stalemate.final.score_white),
                         ("stalemate", None, 0.0))
        self.assertIsNone(stalemate.draw_rule)
        bare = _facts(*BARE_KINGS, "draw")
        self.assertEqual((bare.final.kind, bare.final.result), ("insufficient_material", "1/2-1/2"))
        five = _facts(START, LOOP + " " + LOOP, "draw")
        self.assertEqual((five.final.kind, five.draw_rule), ("fivefold", "repetition"))

    def test_claimed_threefold_and_fifty(self):
        win = _facts(START, WIN_REPEATS, "draw", "draw_repetition")
        self.assertEqual((win.final.kind, win.draw_rule, win.final.score_white), ("threefold", "repetition", 0.0))
        fifty = _facts(FIFTY_START, FIFTY_MOVE, "draw", "draw_50move")
        self.assertEqual((fifty.final.kind, fifty.draw_rule), ("fifty", "fifty"))
        self.assertEqual(fifty.draw_cap_ply, 0)                  # one-move game: the capped spot is the start position
        late = _facts(*FIFTY_LATE, "draw")
        self.assertEqual((late.final.kind, late.draw_cap_ply, late.draw_cap_side), ("fifty", 1, chess.BLACK))

    def test_agreed_draw_at_a_repeated_position_counts_as_a_repetition(self):
        agreed = _facts(START, WIN_REPEATS, "draw", "draw_agreed")
        self.assertEqual(agreed.draw_rule, "repetition")         # documented decision of `chessutil.claimed_draw_rule`
        self.assertIsNone(_facts(START, "Rd6+ Kf5", "draw", "draw_agreed").final)

    def test_unclaimed_mid_game_repetition_is_not_terminal(self):
        mid = _facts(START, MID_REPETITION, "win")
        self.assertIsNone(mid.final)
        self.assertIsNone(mid.draw_cap_ply)
        self.assertFalse(any(mid.is_terminal(k) for k in range(mid.n + 1)))
        # Even with a draw result, the game is not finished on the board unless the last move made the repetition.
        self.assertIsNone(_facts(START, LOOP + " Rb6+", "draw").final)

    def test_draw_rule_of_the_last_move(self):
        for args, rule in (((START, WIN_REPEATS, "draw"), "repetition"), ((START, LOSER_REPEATS, "draw"), "repetition"),
                           ((FIFTY_START, FIFTY_MOVE, "draw"), "fifty"), ((START, MID_REPETITION, "win"), None),
                           ((*WHITE_MATES, "win"), None), ((START, LOOP + " " + LOOP, "win"), "repetition")):
            with self.subTest(args=args[1][:12]):
                self.assertEqual(GF.game_facts(*_row(*args)).draw_rule, rule)

    def test_broken_record_has_no_final(self):
        row, plies, start = _row(START, WIN_REPEATS, "draw")
        broken = plies[:-1] + [types.SimpleNamespace(uci="a1a8")]
        facts = GF.game_facts(row, broken, start)
        self.assertEqual((facts.complete, facts.final, facts.n), (False, None, len(plies) - 1))

    def test_to_dict_is_white_pov(self):
        out = _facts(*BLACK_MATES, "loss").to_dict()
        self.assertEqual(out["final"], {"ply": 1, "kind": "checkmate", "winner": "black", "result": "0-1",
                                        "score_white": -10.0, "mate": 0, "draw_rule": None})
        self.assertIsNone(out["draw_cap"])
        save = _facts(START, LOSER_REPEATS, "draw").to_dict()
        self.assertEqual(save["draw_cap"], {"ply": 7, "until": 7, "side": "white", "rule": "repetition"})
        self.assertEqual(save["draw_caps"], [save["draw_cap"]])


class EffectiveEvalTest(unittest.TestCase):
    """Effective eval: the result at the end, the draw cap at n-1, the engine value elsewhere. The POV is in the name."""

    def test_terminal_ignores_the_engine(self):
        facts = _facts(START, WIN_REPEATS, "draw")
        self.assertEqual(facts.effective_white(facts.n, 6.33), (0.0, None))
        self.assertEqual(facts.effective_white(facts.n, None), (0.0, None))
        mate = _facts(*BLACK_MATES, "loss")
        self.assertEqual(mate.effective_white(1, None), (-10.0, 0))
        self.assertEqual(mate.effective_for(1, chess.BLACK, None), (10.0, 0))

    def test_cap_for_the_side_that_allowed_the_draw(self):
        save = _facts(START, LOSER_REPEATS, "draw")               # black claimed the repetition → white (n−1) is capped
        k = save.draw_cap_ply
        self.assertEqual((k, save.draw_cap_side), (save.n - 1, chess.WHITE))
        self.assertEqual(save.effective_white(k, 5.2), (0.0, None))
        self.assertEqual(save.effective_white(k, 10.0, 4), (0.0, None))
        self.assertEqual(save.effective_white(k, -1.5), (-1.5, None))
        self.assertEqual(save.effective_for(k, chess.BLACK, -5.2), (0.0, None))
        win = _facts(START, WIN_REPEATS, "draw")                  # white repeated → black (n−1) is capped
        self.assertEqual(win.draw_cap_side, chess.BLACK)
        self.assertEqual(win.effective_white(win.n - 1, 5.2), (5.2, None))     # −5.2 for black: not capped
        self.assertEqual(win.effective_white(win.n - 1, -0.4), (0.0, None))    # +0.4 for black → 0.0
        late = _facts(*FIFTY_LATE, "draw")
        self.assertEqual(late.effective_for(1, chess.BLACK, 0.7), (0.0, None))

    def test_no_cap_without_a_claimed_draw_ending_the_game(self):
        mid = _facts(START, MID_REPETITION, "win")
        self.assertEqual(mid.effective_white(mid.n - 1, 5.2, None), (5.2, None))
        self.assertEqual(mid.effective_white(8, 5.2), (5.2, None))              # third repetition, but the game went on
        agreed = _facts(START, "Rd6+ Kf5", "draw", "draw_agreed")
        self.assertEqual(agreed.effective_white(1, 5.2), (5.2, None))
        self.assertEqual(agreed.judge_rules(2), NO_RULES)

    def test_judge_rules(self):
        save = _facts(START, LOSER_REPEATS, "draw")
        n = save.n
        self.assertEqual(save.judge_rules(n), {**NO_RULES, "draw_rule": "repetition"})
        self.assertEqual(save.judge_rules(n - 1), {**NO_RULES, "allowed_draw": "repetition", "cap_after": ("mover",)})
        self.assertEqual(save.judge_rules(n - 2), NO_RULES)
        self.assertEqual(save.judge_rules(n - 3), NO_RULES)

    def test_board_terminal_is_board_only(self):
        board = chess.Board(START)
        for san in WIN_REPEATS.split():
            board.push_san(san)
        self.assertIsNone(GF.board_terminal(board))                 # threefold repetition is not an end on the board
        self.assertEqual(GF.board_terminal(board, draw_rule="repetition").kind, "threefold")
        self.assertEqual(GF.board_terminal(board, draw_rule="fifty").score_for(chess.WHITE), 0.0)


class AllowedDrawJudgeTest(unittest.TestCase):
    """Ply n−1: an engine value above 0 after the move is capped at 0.0 and judged like a claimed draw."""

    def test_judged_against_the_draw_without_exceptions(self):
        verdict = S.judge(5.8, 0.0, played_rank=1, played_san="Rd5+", ok_moves=["Rd5+", "Rb6+"],
                          best_set=["Rd5+"], allowed_draw="repetition")
        self.assertEqual((verdict.label, verdict.drop, verdict.decided, verdict.in_best_set, verdict.book),
                         ("blunder", 5.8, None, False, None))
        self.assertEqual(verdict.ok_moves, ["Rb6+"])
        out = verdict.to_dict()
        self.assertEqual(out["allowed_draw"], "repetition")
        self.assertNotIn("draw", out)
        self.assertEqual(verdict.honesty["key"], "allowed_draw")
        self.assertIn("3회 반복", verdict.honesty_text)
        self.assertEqual(S.judge(1.6, 0.0, allowed_draw="fifty").label, "mistake")
        self.assertNotIn("allowed_draw", S.judge(1.6, 1.5).to_dict())

    def test_judgement_row_caps_only_when_it_binds(self):
        fresh_settings()
        save = import_pgn(pgn(START, LOSER_REPEATS, "1/2-1/2")).id
        row = fetch_game_row(save)
        facts = GF.game_facts(row)
        k = facts.n - 1
        before, after = analysis(facts.boards[k - 1], 520), analysis(facts.boards[k], 510)
        common = dict(game_id=save, ply=k, engine_id=ENGINE, budget_key=BASE.key, board_before=facts.boards[k - 1],
                      move=facts.moves[k - 1], board_after=facts.boards[k], before=before, standard_start=False)
        capped = _judgement_row(after=after, **facts.judge_rules(k), **common)
        self.assertEqual((capped[4], capped[5], capped[7], capped[8], capped[9]), (5.2, 0.0, None, 5.2, "blunder"))
        plain = _judgement_row(after=after, **common)
        self.assertEqual((plain[5], plain[9]), (5.1, "ok"))
        # An engine value already 0 or below is not changed by the cap — the judgement stays the ordinary one.
        low_after = analysis(facts.boards[k], -30)
        self.assertEqual(_judgement_row(after=low_after, **facts.judge_rules(k), **common),
                         _judgement_row(after=low_after, **common))


class ConsumersTest(unittest.TestCase):
    """The base pass, startup rejudge, fact sheet nodes, eval graph and game response use the same facts."""

    def setUp(self) -> None:
        fresh_settings()
        self.save = import_pgn(pgn(START, LOSER_REPEATS, "1/2-1/2")).id      # black repeats (white allowed it)
        self.win = import_pgn(pgn(START, WIN_REPEATS, "1/2-1/2")).id         # white repeats (black allowed it)
        self.mid = import_pgn(pgn(START, MID_REPETITION, "1-0")).id
        self.mate = import_pgn(pgn(*BLACK_MATES, "0-1")).id

    def _put(self, game_id: str, ply: int, before: float, after: float, label: str, rank: int | None = 1,
             ok: str = '["Rd5+"]') -> None:
        with db.write() as conn:
            conn.execute(JUDGEMENT_SQL, (game_id, ply, ENGINE, BASE.key, before, after, None, None,
                                         round(before - after, 2), label, 0, "Rd5+", "Rd5+", rank, ok))

    def _get(self, game_id: str, ply: int) -> dict:
        return db.query_one("SELECT * FROM judgements WHERE game_id=? AND ply=?", (game_id, ply))

    def test_game_pass_caps_the_move_before_the_claimed_draw(self):
        async def fake(pool, board, budget, my_color, **_kw):
            return analysis(board, 520)

        async def run() -> None:
            runner = JobRunner(FakeEngines())
            try:
                with mock.patch.object(cache, "analyse_cached", fake):
                    handle = await runner.start_game_pass(self.save)
                    await handle.task
            finally:
                await runner.shutdown()

        asyncio.run(run())
        n = len(LOSER_REPEATS.split())
        prev = self._get(self.save, n - 1)
        self.assertEqual((prev["score_before"], prev["score_after"], prev["drop"], prev["label"]),
                         (5.2, 0.0, 5.2, "blunder"))
        last = self._get(self.save, n)
        self.assertEqual((last["score_before"], last["score_after"], last["label"]), (-5.2, 0.0, "ok"))
        self.assertEqual(self._get(self.save, n - 2)["score_after"], -5.2)

    def test_startup_rejudge_is_idempotent(self):
        n = len(LOSER_REPEATS.split())
        self._put(self.save, n - 1, 5.2, 5.1, "ok")                 # old row: the move allowing the repetition is "ok"
        self._put(self.save, n, -5.1, 0.0, "ok")
        self._put(self.win, len(WIN_REPEATS.split()) - 1, -5.1, -5.2, "unjudged", rank=2)   # no cap for black
        self._put(self.mid, len(MID_REPETITION.split()) - 1, 5.0, 4.9, "ok")
        first = rejudge.rejudge_allowed_draw()
        self.assertEqual((first["games"], first["capped"], first["changed"], first["skipped"]), (2, 1, 1, False))
        row = self._get(self.save, n - 1)
        self.assertEqual((row["score_after"], row["mate_after"], row["drop"], row["label"], row["ok_moves_json"]),
                         (0.0, None, 5.2, "blunder", "[]"))
        self.assertEqual(self._get(self.win, len(WIN_REPEATS.split()) - 1)["label"], "unjudged")
        self.assertEqual(self._get(self.mid, len(MID_REPETITION.split()) - 1)["label"], "ok")
        self.assertEqual(db.meta_get(rejudge.ALLOWED_DRAW_KEY), rejudge.ALLOWED_DRAW_VERSION)
        # The second startup is skipped by the marker. Deleting the marker gives the same values (the engine value
        # is recovered from ply n's before-move score).
        self.assertTrue(rejudge.rejudge_allowed_draw()["skipped"])
        with db.write() as conn:
            conn.execute("DELETE FROM meta WHERE key=?", (rejudge.ALLOWED_DRAW_KEY,))
        again = rejudge.rejudge_allowed_draw()
        self.assertEqual((again["capped"], again["changed"]), (1, 0))
        # The best-set rejudge (runs at every startup) does not turn it back into "ok" for being the top move.
        rejudge.rejudge_best_set()
        self.assertEqual(self._get(self.save, n - 1)["label"], "blunder")

    def test_factsheet_node_context(self):
        row = fetch_game_row(self.save)
        n = len(plies_of(row))
        self.assertEqual(node_from_row(row, self.save, n - 1).context.get("allowed_draw"), "repetition")
        self.assertNotIn("claimed_draw", node_from_row(row, self.save, n - 1).context)
        self.assertEqual(node_from_row(row, self.save, n).context.get("claimed_draw"), "repetition")
        self.assertNotIn("allowed_draw", node_from_row(row, self.save, n - 2).context)
        self.assertNotIn("allowed_draw", node_from_row(row, self.save, n - 1, line="f5g6").context)
        mid = fetch_game_row(self.mid)
        self.assertNotIn("allowed_draw", node_from_row(mid, self.mid, len(plies_of(mid)) - 1).context)

    def test_factsheet_caps_the_judgement_and_the_played_eval(self):
        from chess_tutor.analysis.factsheet import build_factsheet_async
        row = fetch_game_row(self.save)
        n = len(plies_of(row))
        node = node_from_row(row, self.save, n - 1)

        async def fake(pool, board, budget, my_color, **_kw):
            return analysis(board, 520).for_color(my_color)

        async def run():
            with mock.patch("chess_tutor.analysis.factsheet.analyse_cached", fake):
                return await build_factsheet_async(FakeEngines().chat, node.board_before, node.mover,
                                                   played_move=node.played_move, context=node.context,
                                                   with_threats=False)
        sheet = asyncio.run(run())
        judgement = sheet["engine"]["judgement"]
        self.assertEqual((judgement["score_after"], judgement["label"], judgement["allowed_draw"]),
                         (0.0, "blunder", "repetition"))
        self.assertEqual(sheet["engine"]["played"]["score"], 0.0)

    def test_deep_plan_uses_the_same_rules(self):
        from chess_tutor.style import deep
        set_my_color(self.save, "white")
        plan = deep.plan_game(fetch_game_row(self.save))
        n = len(plan.moves)
        self.assertNotIn(n, plan.positions)                       # a finished game is not a position to measure
        row = deep.classify_move(plan, n - 2, analysis(plan.boards[n - 2], 520), analysis(plan.boards[n - 1], 520))
        self.assertEqual((row["ply"], row["label"], row["drop"]), (n - 1, "blunder", 5.2))
        self.assertIsNone(row["motif_refutation"])                # the engine line after the move is not why it dropped

    def test_eval_graph_points(self):
        set_my_color(self.save, "black")
        row = fetch_game_row(self.save)
        facts = GF.game_facts(row)
        for board in facts.boards:
            if not GF.board_terminal(board):
                move = next(iter(board.legal_moves))
                cache.put(cache.Analysis(pos_key=cache.pos_key(board), engine_id=ENGINE, budget=CHAT.name,
                                         budget_key=CHAT.key, depth=20, nodes=CHAT.nodes, time_ms=1, exact=True,
                                         lines_white=[{"rank": 1, "san": board.san(move), "uci": move.uci(),
                                                       "cp_white": 520, "mate_white": None,
                                                       "pv_san": [board.san(move)], "pv_uci": [move.uci()]}]))
        points = {p["ply"]: p for p in mainline_points(row, plies_of(row), ENGINE)}
        n = facts.n
        self.assertEqual(points[n], {"ply": n, "score": 0.0, "mate": None})            # result, not engine −5.2
        self.assertEqual(points[n - 1], {"ply": n - 1, "score": 0.0, "mate": None, "capped": True})   # white's +5.2
        self.assertEqual(points[n - 2]["score"], -5.2)
        mate = fetch_game_row(self.mate)
        self.assertEqual(mainline_points(mate, plies_of(mate), ENGINE), [{"ply": 1, "score": -10.0, "mate": 0}])

    def test_game_payload_carries_facts(self):
        settings = fresh_settings()
        save = import_pgn(pgn(START, LOSER_REPEATS, "1/2-1/2")).id
        mid = import_pgn(pgn(START, MID_REPETITION, "1-0")).id
        with client(settings, engines=None) as c:
            facts = c.get(f"/api/games/{save}").json()["facts"]
            self.assertEqual(facts["final"]["kind"], "threefold")
            self.assertEqual(facts["final"]["score_white"], 0.0)
            self.assertEqual(facts["draw_cap"], {"ply": 7, "until": 7, "side": "white", "rule": "repetition"})
            # With a judgement: whether the cap applied and its value (ply n's before-move score = −5.1 for the
            # claiming black → white +5.1 → 0.0).
            with db.write() as conn:
                conn.execute(JUDGEMENT_SQL, (save, 8, ENGINE, BASE.key, -5.1, 0.0, None, None, -5.1, "ok", 0,
                                             None, "Kf6", None, "[]"))
            self.assertEqual(c.get(f"/api/games/{save}").json()["facts"]["draw_cap"],
                             {"ply": 7, "until": 7, "side": "white", "rule": "repetition", "capped": True,
                              "score_white": 0.0})
            with db.write() as conn:
                conn.execute("UPDATE judgements SET score_before=0.4 WHERE game_id=? AND ply=8", (save,))
            self.assertFalse(c.get(f"/api/games/{save}").json()["facts"]["draw_cap"]["capped"])   # white −0.4: as is
            mid_facts = c.get(f"/api/games/{mid}").json()["facts"]
            self.assertEqual((mid_facts["final"], mid_facts["draw_cap"], mid_facts["complete"]), (None, None, True))


class AllowedDrawCardTest(unittest.TestCase):
    """Card for the move that allowed the draw (n-1): says why it is bad and how much was lost, and never offers a move
    allowing the same draw as "best" or an alternative. Full sentences are covered by the goldens (`allowed_draw_*`)."""

    @classmethod
    def setUpClass(cls) -> None:
        from chess_tutor.locales.ko import render as ko
        from tests import card_corpus as corpus
        cls.ko = ko
        cls.rep = corpus.load_fixture("allowed_draw_repetition")["sheet"]
        cls.fifty = corpus.load_fixture("allowed_draw_fifty_seen_by_claimer")["sheet"]

    def test_the_sheet_marks_the_draw_allowing_moves(self):
        self.assertEqual(self.rep["engine"]["judgement"]["allowed_draw"], "repetition")
        self.assertEqual(self.rep["engine"]["draw_allowing"], ["d6d5"])
        self.assertEqual(sorted(self.fifty["engine"]["draw_allowing"]), ["d6c7", "d6e6"])

    def test_the_card_says_why_and_how_much(self):
        lines = {ln["kind"]: ln["text"] for ln in self.ko.render_fact_lines(self.rep)}
        self.assertIn("이 수 뒤 상대가 같은 수를 반복해 무승부를 만들었어요", lines["honesty"])
        self.assertIn("내 평가 +5.2", lines["honesty"])
        self.assertIn("같은 포지션을 세 번째로 만들 수 있게 해 줬어요. 그 무승부로 5.2점을 잃었어요", lines["why"])
        self.assertIn("Rb5+", lines["best"])
        self.assertNotIn("plan", lines)
        fifty = {ln["kind"]: ln["text"] for ln in self.ko.render_fact_lines(self.fifty)}
        self.assertIn("이 수 뒤 내가 50수 규칙으로 무승부를 만들었어요", fifty["honesty"])
        for kind in ("best", "alternatives", "width"):
            self.assertNotIn(kind, fifty)                                         # other MultiPV moves draw too


class DrawCapFrontendTest(unittest.TestCase):
    """The screen's n−1 chip and the "best" pick (the TS as is)."""

    def test_chip_and_offered_best(self):
        from tests.ts_bridge import run_harness
        facts = {"plies": 8, "complete": True, "final": None,
                 "draw_cap": {"ply": 7, "side": "white", "rule": "repetition"}}
        rec = {"san": "Rb5+", "uci": "b2b5", "score": 0.4, "mate": None, "pv_san": ["Rb5+"], "pv_uci": ["b2b5"],
               "reason": "avoids_draw"}
        engine = {"multipv": [{"san": "Rd5+", "uci": "d6d5"}, {"san": "Rb5+", "uci": "b2b5"}],
                  "played": {"uci": "d6d5"}, "judgement": {"allowed_draw": "repetition"}, "draw_allowing": ["d6d5"],
                  "recommended": rec, "no_recommendation": None}
        out = run_harness([
            {"id": "mine", "module": "lib/gameFacts.ts", "fn": "drawCapChip", "args": [facts, "white", True]},
            {"id": "theirs", "module": "lib/gameFacts.ts", "fn": "drawCapChip", "args": [facts, "black", True]},
            {"id": "unknown", "module": "lib/gameFacts.ts", "fn": "drawCapChip",
             "args": [{**facts, "draw_cap": {"ply": 7, "side": "black", "rule": "fifty"}}, "white", False]},
            # The screen's "best" is the server's recommended move; it does not re-filter draw-allowing moves.
            {"id": "offer", "module": "lib/judgement.ts", "fn": "recommendedOf", "args": [engine]},
            {"id": "none", "module": "lib/judgement.ts", "fn": "recommendedOf",
             "args": [{**engine, "recommended": None, "no_recommendation": "no_better"}]},
        ])
        self.assertEqual(out["mine"], "상대가 반복으로 비길 수 있는 자리예요")
        self.assertEqual(out["theirs"], "내가 반복으로 비길 수 있는 자리예요")
        self.assertEqual(out["unknown"], "백이 50수 규칙으로 비길 수 있는 자리예요")
        self.assertEqual(out["offer"]["san"], "Rb5+")
        self.assertIsNone(out["none"])

    def test_no_faint_arrow_for_a_draw_allowing_move(self):
        """The board's ghost "other fine move" arrows also skip moves allowing the same draw (same rule as the card and panel)."""
        from tests import card_corpus as corpus
        from tests.ts_bridge import CHESS_JS, run_harness
        if not CHESS_JS.exists():
            self.skipTest("chess.js 가 없다")
        sheet = corpus.load_fixture("allowed_draw_fifty_seen_by_claimer")["sheet"]
        self.assertIn("Ke6", sheet["engine"]["judgement"]["ok_moves"])          # the judgement sees a fine alternative
        self.assertIn("d6e6", sheet["engine"]["draw_allowing"])                 # but it allows the same draw
        self.assertNotIn("d6e6", [a["uci"] for a in sheet["engine"]["alternatives"]])
        before = sheet["context"]["fen"]
        board = chess.Board(before)
        uci = sheet["engine"]["played"]["uci"]
        board.push_uci(uci)
        scene = {"sheet": sheet, "view": "before", "afterFen": board.fen(), "beforeFen": before, "playedUci": uci,
                 "live": None, "viewer": "white", "step": 0, "showGhosts": True, "finalized": True,
                 "judgement": sheet["engine"]["judgement"]}
        out = run_harness([{"id": "now", "module": "board/viz.ts", "fn": "buildScene", "args": [scene]}])
        arrows = out["now"]["viz"]["arrows"]
        self.assertNotIn(("d6", "e6"), {(a["from"], a["to"]) for a in arrows if a.get("label") == "괜찮은 다른 수"})
        # Neither the played move nor any other beats that draw (`no_better`): no "best" or "engine top" arrow, and the
        # played move is the only solid arrow.
        self.assertEqual(sheet["engine"]["no_recommendation"], "no_better")
        self.assertEqual([a["label"] for a in arrows], ["상대 수"])


REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend" / "chess_tutor"

CONSUMERS = ["jobs/runner.py", "jobs/rejudge.py", "style/deep.py", "analysis/factsheet.py", "api/prewarm.py",
             "api/deps.py", "api/games.py", "api/analysis.py", "card/select.py"]
"""Modules that use the end and value of game positions; they learn finished games and draw rules only from `gamefacts`."""

TERMINAL_CALLS = {"outcome", "is_game_over", "is_checkmate", "is_stalemate", "is_insufficient_material"}
"""Calls asking about an end on the board. Outside the game facts only board-level modules (`BOARD_LEVEL`) use them."""

HISTORY_CALLS = {"is_repetition", "is_fifty_moves", "is_seventyfive_moves", "is_fivefold_repetition",
                 "can_claim_draw", "can_claim_threefold_repetition", "can_claim_fifty_moves"}
"""Calls asking about repetition / fifty moves (move history); only `gamefacts`, `chessutil` and the import layer use them."""

RULE_NAMES = {"claimed_draw_rule"}

BOARD_LEVEL = {"analysis/positional.py", "analysis/threats.py", "analysis/motifs.py", "analysis/see.py",
               "style/extract.py"}
"""Modules that ask the board itself (documented exception): `positional.game_over`, the threat-probe
board, motif/SEE lines and playstyle features. These are boards without a game record and ask only about mate and
stalemate."""

IMPORT_LEVEL = {"importers/lichess_api.py", "importers/pgn_paste.py"}
"""Import layer: sets the record's end reason (`termination`) from the board — a step before game facts exist."""

FACT_SOURCES = {"analysis/gamefacts.py", "analysis/chessutil.py"}


class OneSourceTest(unittest.TestCase):
    """Calls asking the board about ends and draws do not leak outside the game facts (AST, so docstrings do not count).

    Consumers may use no end/history queries or rule names; elsewhere history queries are allowed only in the game
    facts and import layer, on-board end queries also in `BOARD_LEVEL`. `dev/` re-measures on purpose.
    """

    def _calls(self, rel: str) -> list[tuple[int, str]]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)       # escapes in other modules' docstrings
            warnings.simplefilter("ignore", DeprecationWarning)
            tree = ast.parse((BACKEND / rel).read_text(encoding="utf-8"))
        out = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                out.append((node.lineno, node.func.attr))
            elif isinstance(node, ast.Name) and node.id in RULE_NAMES:
                out.append((node.lineno, node.id))
            elif isinstance(node, ast.Attribute) and node.attr in RULE_NAMES:
                out.append((node.lineno, node.attr))
            elif isinstance(node, ast.ImportFrom):
                out.extend((node.lineno, a.name) for a in node.names if a.name in RULE_NAMES)
        return out

    def _hits(self, rel: str, names: set[str]) -> list[str]:
        return [f"{line}: {name}" for line, name in self._calls(rel) if name in names]

    def test_consumers_read_game_facts(self):
        for rel in CONSUMERS:
            with self.subTest(module=rel):
                self.assertEqual(self._hits(rel, TERMINAL_CALLS | HISTORY_CALLS | RULE_NAMES), [])

    def test_only_documented_modules_ask_the_board(self):
        offenders = []
        for path in BACKEND.rglob("*.py"):
            rel = path.relative_to(BACKEND).as_posix()
            if rel in FACT_SOURCES or rel.startswith("dev/"):
                continue
            banned = set(HISTORY_CALLS | RULE_NAMES) if rel not in IMPORT_LEVEL else set()
            if rel not in BOARD_LEVEL and rel not in IMPORT_LEVEL:
                banned |= TERMINAL_CALLS
            hits = self._hits(rel, banned)
            if hits:
                offenders.append((rel, hits))
        self.assertEqual(offenders, [])

    def test_board_level_modules_ask_only_about_the_board(self):
        """`BOARD_LEVEL` does not ask about repetition / fifty moves either; those need the move history."""
        for rel in BOARD_LEVEL:
            with self.subTest(module=rel):
                self.assertEqual(self._hits(rel, HISTORY_CALLS | RULE_NAMES), [])

    def test_frontend_reads_the_server_fact_for_game_plies(self):
        review = (REPO / "frontend" / "src" / "pages" / "ReviewPage.tsx").read_text(encoding="utf-8")
        self.assertNotIn("isGameOver(", review)
        self.assertIn("finalResult(", review)


class FrontendFactsTest(unittest.TestCase):
    """The screen reads the server's game facts from my point of view (the TS as is, `ts_harness.mjs`)."""

    def test_final_result_in_my_view(self):
        from tests.ts_bridge import run_harness
        facts = {"plies": 1, "complete": True, "draw_cap": None,
                 "final": {"ply": 1, "kind": "checkmate", "winner": "black", "result": "0-1", "score_white": -10.0,
                           "mate": 0, "draw_rule": None}}
        draw = {"plies": 8, "complete": True, "draw_cap": {"ply": 7, "side": "white", "rule": "repetition"},
                "final": {"ply": 8, "kind": "threefold", "winner": None, "result": "1/2-1/2", "score_white": 0.0,
                          "mate": None, "draw_rule": "repetition"}}
        out = run_harness([
            {"id": "white", "module": "lib/gameFacts.ts", "fn": "finalResult", "args": [facts, "white"]},
            {"id": "black", "module": "lib/gameFacts.ts", "fn": "finalResult", "args": [facts, "black"]},
            {"id": "draw", "module": "lib/gameFacts.ts", "fn": "finalResult", "args": [draw, "black"]},
            {"id": "none", "module": "lib/gameFacts.ts", "fn": "finalResult", "args": [None, "white"]},
        ])
        self.assertEqual(out["white"], {"ply": 1, "score": -10.0, "mate": 0})
        self.assertEqual(out["black"], {"ply": 1, "score": 10.0, "mate": 0})
        self.assertEqual(out["draw"], {"ply": 8, "score": 0, "mate": None})
        self.assertIsNone(out["none"])


if __name__ == "__main__":
    unittest.main()

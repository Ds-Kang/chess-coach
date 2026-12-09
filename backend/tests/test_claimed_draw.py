"""Last moves ending in a claimed draw (threefold repetition, 50 moves); python-chess only ends games at fivefold and 75
moves, so the engine rated a drawing repetition "decent". Guards: detection (`claimed_draw_rule`, `game_facts`: last move
of a recorded draw only, the board decides), `severity.judge(draw_rule=)`, the same rule at every judgement point, and
the saving side's card and screen (its engine top move is never "best"). No engine, network or LLM.
"""
from __future__ import annotations

import asyncio
import types
import unittest
from pathlib import Path
from unittest import mock

from tests.api_harness import FakeEngines, fresh_settings, set_my_color
from tests.claimed_draw_cases import (
    BUDGET,
    ENGINE,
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
from tests.import_fakes import chesscom_game, lichess_game

import chess  # noqa: E402

from chess_tutor import db  # noqa: E402
from chess_tutor.analysis import cache  # noqa: E402
from chess_tutor.analysis import severity as S  # noqa: E402
from chess_tutor.analysis.chessutil import claimed_draw_rule, replay_plies  # noqa: E402
from chess_tutor.analysis.gamefacts import board_terminal, game_facts  # noqa: E402
from chess_tutor.api.deps import node_from_row  # noqa: E402
from chess_tutor.gamedb import fetch_game_row  # noqa: E402
from chess_tutor.importers import chesscom_local, import_pgn, lichess_api, plies_of, start_board_of  # noqa: E402
from chess_tutor.jobs import rejudge  # noqa: E402
from chess_tutor.jobs.runner import JUDGEMENT_SQL, JobRunner, _judgement_row  # noqa: E402
from chess_tutor.style import deep  # noqa: E402

def _plies(fen: str, sans: str) -> list:
    board = chess.Board(fen)
    out = []
    for san in sans.split():
        move = board.parse_san(san)
        out.append(types.SimpleNamespace(uci=move.uci()))
        board.push(move)
    return out


def _final(fen: str, sans: str) -> chess.Board:
    board = chess.Board(fen)
    for san in sans.split():
        board.push_san(san)
    return board


class DetectTest(unittest.TestCase):
    """Only the last move, only games recorded as draws."""

    def test_rules(self):
        self.assertEqual(claimed_draw_rule("draw", "draw_repetition", _final(START, WIN_REPEATS)), "repetition")
        self.assertEqual(claimed_draw_rule("draw", "draw_repetition", _final(START, LOSER_REPEATS)), "repetition")
        self.assertEqual(claimed_draw_rule("draw", "draw_50move", _final(FIFTY_START, FIFTY_MOVE)), "fifty")
        # Without a recorded reason, the final position decides the rule (Lichess games that do not tell agreed
        # from claimed).
        self.assertEqual(claimed_draw_rule("draw", None, _final(START, WIN_REPEATS)), "repetition")
        self.assertEqual(claimed_draw_rule("draw", None, _final(FIFTY_START, FIFTY_MOVE)), "fifty")

    def test_agreed_draw_at_a_repeated_position_is_a_repetition(self):
        """Decision: an agreed draw whose final position is a third repetition counts as repetition (that move made the
        draw claimable)."""
        self.assertEqual(claimed_draw_rule("draw", "draw_agreed", _final(START, WIN_REPEATS)), "repetition")
        self.assertIsNone(claimed_draw_rule("draw", "draw_agreed", _final(START, "Rd6+ Kf5")))

    def test_not_a_claimed_draw(self):
        self.assertIsNone(claimed_draw_rule("win", "resign", _final(START, WIN_REPEATS)))
        # A repetition happened midway, but the game went on.
        self.assertIsNone(claimed_draw_rule("draw", "draw_agreed", _final(START, MID_REPETITION)))
        # Stalemate already ended the game on the board (`outcome()` counts it as a draw) — not this rule's job.
        stalemate = _final(STALEMATE_START, STALEMATE_MOVE)
        self.assertTrue(stalemate.is_stalemate())
        self.assertIsNone(claimed_draw_rule("draw", "draw_stalemate", stalemate))
        self.assertEqual(board_terminal(stalemate).score_for(chess.WHITE), 0.0)

    def test_termination_alone_counts_only_when_the_board_cannot_show_it(self):
        """The recorded reason is trusted only for threefold repetition in games started from a FEN (earlier moves are
        unknown); otherwise the board decides."""
        short = _final(START, "Rd6+")
        self.assertEqual(claimed_draw_rule("draw", "draw_repetition", short, history_complete=False), "repetition")
        self.assertIsNone(claimed_draw_rule("draw", "draw_repetition", short))      # full move list: the board says no
        self.assertEqual(game_facts({"result": "draw", "termination": "draw_repetition"},
                                    _plies(START, "Rd6+"), chess.Board(START)).draw_rule, "repetition")
        standard = {"result": "draw", "termination": "draw_repetition"}
        self.assertIsNone(game_facts(standard, _plies(chess.STARTING_FEN, "e4 e5 Nf3 Nc6"), chess.Board()).draw_rule)

    def test_fifty_move_tag_at_ninety_nine_half_moves_is_not_fifty(self):
        """Lichess records a fifty-move claim at 99 plies as `draw_50move`; if the board says no, it is not (the clock is
        in the FEN too)."""
        board = _final(FIFTY_START.replace(" 99 80", " 98 80"), FIFTY_MOVE)
        self.assertEqual(board.halfmove_clock, 99)
        self.assertIsNone(claimed_draw_rule("draw", "draw_50move", board))
        self.assertIsNone(claimed_draw_rule("draw", "draw_50move", board, history_complete=False))

    def test_fivefold_and_seventy_five_moves_are_the_same_rule(self):
        """Fivefold repetition and 75 moves, already over on the board, follow the same rule."""
        fivefold_win = _final(START, LOOP + " " + LOOP + " Rd6+")
        fivefold_save = _final(START, LOOP + " " + LOOP)
        self.assertTrue(fivefold_win.is_fivefold_repetition() and fivefold_save.is_fivefold_repetition())
        self.assertEqual(claimed_draw_rule("draw", None, fivefold_win), "repetition")
        self.assertEqual(claimed_draw_rule("draw", "draw_agreed", fivefold_save), "repetition")
        row = {"result": "draw", "termination": None}
        rule = game_facts(row, _plies(START, LOOP + " " + LOOP + " Rd6+"), chess.Board(START)).draw_rule
        self.assertEqual(rule, "repetition")
        verdict = S.judge(5.2, 0.0, played_rank=1, played_san="Rd6+", best_set=["Rd6+"], draw_rule=rule)
        self.assertEqual((verdict.label, verdict.in_best_set), ("blunder", False))
        self.assertEqual(S.judge(5.2, 0.0, played_rank=1, best_set=["Rd6+"], played_san="Rd6+").label, "ok")
        seventy_five = _final(FIFTY_START.replace(" 99 80", " 149 80"), FIFTY_MOVE)
        self.assertTrue(seventy_five.is_seventyfive_moves())
        self.assertEqual(claimed_draw_rule("draw", None, seventy_five), "fifty")
        self.assertIsNone(claimed_draw_rule("draw", None, _final(STALEMATE_START, STALEMATE_MOVE)))

    def test_draw_rule_needs_the_whole_record(self):
        row = {"result": "draw", "termination": "draw_repetition"}
        self.assertEqual(game_facts(row, _plies(START, WIN_REPEATS), chess.Board(START)).draw_rule, "repetition")
        broken = _plies(START, WIN_REPEATS) + [types.SimpleNamespace(uci="a1a8")]   # broken record
        self.assertIsNone(game_facts({"result": "draw", "termination": None}, broken, chess.Board(START)).draw_rule)
        self.assertIsNone(game_facts({"result": "win"}, _plies(START, WIN_REPEATS), chess.Board(START)).draw_rule)
        # Boards without a move stack (`replay_plies`) cannot see the repetition — hence the separate replay.
        boards, _ = replay_plies(_plies(START, WIN_REPEATS), chess.Board(START))
        self.assertFalse(boards[-1].is_repetition(3))


class PlatformTest(unittest.TestCase):
    """Checked on the imported row of each platform. Chess.com: per-player result codes; Lichess: `status: draw` +
    final position; PGN: the Result tag."""

    def setUp(self) -> None:
        fresh_settings()

    def test_chesscom_repetition_and_fifty(self):
        raw = chesscom_game("rep-1", white_result="repetition", black_result="repetition")
        raw["pgn"] = pgn(START, WIN_REPEATS, "1/2-1/2")
        game = chesscom_local.parse_game(raw, me="alice")
        self.assertEqual((game.result, game.termination), ("draw", "draw_repetition"))
        row = game.to_row()
        self.assertEqual(game_facts(row, plies_of(row), start_board_of(row)).draw_rule, "repetition")
        raw = chesscom_game("fifty-1", white_result="50move", black_result="50move")
        raw["pgn"] = pgn(FIFTY_START, FIFTY_MOVE, "1/2-1/2")
        game = chesscom_local.parse_game(raw, me="alice")
        self.assertEqual((game.result, game.termination), ("draw", "draw_50move"))
        row = game.to_row()
        self.assertEqual(game_facts(row, plies_of(row), start_board_of(row)).draw_rule, "fifty")

    def test_lichess_draw_status(self):
        moves = pgn(START, WIN_REPEATS, "1/2-1/2").split("\n\n", 1)[1].rsplit(" ", 1)[0]
        raw = lichess_game("repABCDE", status="draw", winner=None, result="1/2-1/2", moves=moves, fen=START,
                           variant="fromPosition")
        game = lichess_api.parse_game(raw, me=frozenset({"alice"}))
        self.assertEqual((game.result, game.termination), ("draw", "draw_repetition"))
        row = game.to_row()
        self.assertEqual(game_facts(row, plies_of(row), start_board_of(row)).draw_rule, "repetition")

    def test_pasted_pgn(self):
        game = import_pgn(pgn(START, LOSER_REPEATS, "1/2-1/2", "Game drawn by repetition"))
        row = fetch_game_row(game.id)
        self.assertEqual((row["result"], row["termination"]), ("draw", "draw_repetition"))
        self.assertEqual(game_facts(row, plies_of(row), start_board_of(row)).draw_rule, "repetition")


class JudgeTest(unittest.TestCase):
    def test_winning_side_repeats_is_judged_by_the_drop(self):
        verdict = S.judge(5.2, 0.0, played_rank=1, played_san="Rd6+", ok_moves=["Rd6+", "Rb6+"],
                          best_set=["Rd6+"], draw_rule="repetition")
        self.assertEqual((verdict.label, verdict.drop, verdict.decided, verdict.in_best_set),
                         ("blunder", 5.2, None, False))
        self.assertEqual(verdict.ok_moves, ["Rb6+"])
        self.assertEqual(verdict.to_dict()["draw"], "repetition")
        self.assertEqual(verdict.honesty["params"]["outcome"], "gave_up")
        self.assertEqual(S.judge(5.2, 5.1, played_rank=1).label, "ok")
        self.assertEqual(S.judge(1.5, 0.0, draw_rule="repetition").label, "mistake")

    def test_losing_side_forcing_a_repetition_is_a_save(self):
        verdict = S.judge(-5.2, 0.0, draw_rule="repetition")
        self.assertEqual((verdict.label, verdict.drop, verdict.decided), ("ok", -5.2, None))
        self.assertEqual(verdict.honesty["params"]["outcome"], "saved")
        self.assertEqual(S.judge(-5.2, -5.3).label, "unjudged")

    def test_fifty_move_and_level(self):
        verdict = S.judge(0.1, 0.0, draw_rule="fifty")
        self.assertEqual((verdict.label, verdict.honesty["params"]["rule"], verdict.honesty["params"]["outcome"]),
                         ("ok", "fifty", "level"))
        self.assertNotIn("draw", S.judge(0.1, 0.0).to_dict())

    def test_board_terminal_scores_a_claimed_draw_only_with_draw_rule(self):
        board = _final(START, WIN_REPEATS)
        self.assertIsNone(board_terminal(board))
        self.assertEqual(board_terminal(board, draw_rule="repetition").score_for(chess.WHITE), 0.0)
        self.assertIsNone(board_terminal(board, draw_rule="repetition").mate)


class JudgingPointsTest(unittest.TestCase):
    """The base pass, startup rejudge, fact sheet nodes and deep analysis use the same rule."""

    def setUp(self) -> None:
        fresh_settings()
        self.win = import_pgn(pgn(START, WIN_REPEATS, "1/2-1/2")).id
        self.save = import_pgn(pgn(START, LOSER_REPEATS, "1/2-1/2")).id
        self.mid = import_pgn(pgn(START, MID_REPETITION, "1-0")).id

    def _boards(self, game_id: str):
        row = fetch_game_row(game_id)
        return row, *replay_plies(plies_of(row), start_board_of(row))

    def test_judgement_row_uses_the_draw_rule(self):
        row, boards, moves = self._boards(self.win)
        n = len(moves)
        before = analysis(boards[n - 1], 520)
        engine_after = analysis(boards[n], 510)  # history-blind engine value
        draw = _judgement_row(game_id=self.win, ply=n, engine_id=ENGINE, budget_key=BUDGET.key,
                              board_before=boards[n - 1], move=moves[n - 1], board_after=boards[n],
                              before=before, after=engine_after, standard_start=False, draw_rule="repetition")
        old = _judgement_row(game_id=self.win, ply=n, engine_id=ENGINE, budget_key=BUDGET.key,
                             board_before=boards[n - 1], move=moves[n - 1], board_after=boards[n],
                             before=before, after=engine_after, standard_start=False)
        self.assertEqual((draw[4], draw[5], draw[8], draw[9]), (5.2, 0.0, 5.2, "blunder"))
        self.assertEqual(old[9], "ok")

    def test_game_pass_skips_the_drawn_position_and_judges_it(self):
        row, boards, moves = self._boards(self.win)
        final_key = cache.pos_key(boards[-1])
        seen: list[str] = []

        async def fake(pool, board, budget, my_color, **_kw):
            seen.append(cache.pos_key(board))
            return analysis(board, 520)

        async def run() -> None:
            runner = JobRunner(FakeEngines())
            try:
                with mock.patch.object(cache, "analyse_cached", fake):
                    handle = await runner.start_game_pass(self.win)
                    await handle.task
            finally:
                await runner.shutdown()

        asyncio.run(run())
        self.assertNotIn(final_key, seen)
        last = db.query_one("SELECT * FROM judgements WHERE game_id=? AND ply=?", (self.win, len(moves)))
        self.assertEqual((last["score_after"], last["label"], last["drop"]), (0.0, "blunder", 5.2))

    def _put(self, game_id: str, ply: int, before: float, after: float, label: str, rank: int | None = 1) -> None:
        with db.write() as conn:
            conn.execute(JUDGEMENT_SQL, (game_id, ply, ENGINE, BUDGET.key, before, after, None, None,
                                         round(before - after, 2), label, 0, "Rd6+", "Rd6+", rank, '["Rd6+"]'))

    def _row(self, game_id: str, ply: int) -> dict:
        return db.query_one("SELECT * FROM judgements WHERE game_id=? AND ply=?", (game_id, ply))

    def test_startup_rejudge_is_idempotent_with_a_marker(self):
        self._put(self.win, 9, 5.2, 5.1, "ok")              # winning side's repetition: the old row says "ok"
        self._put(self.win, 8, -5.1, -5.2, "unjudged", rank=2)   # not the last move → unchanged
        self._put(self.save, 8, -5.2, -5.3, "unjudged")     # losing side's repetition: the old row withheld judgement
        self._put(self.mid, 11, 5.0, 4.9, "ok")             # not a drawn game → unchanged
        first = rejudge.rejudge_claimed_draw()
        self.assertEqual((first["games"], first["claimed"], first["changed"], first["skipped"]), (2, 2, 2, False))
        win = self._row(self.win, 9)
        self.assertEqual((win["score_after"], win["mate_after"], win["drop"], win["label"]), (0.0, None, 5.2, "blunder"))
        self.assertEqual(win["ok_moves_json"], "[]")
        save = self._row(self.save, 8)
        self.assertEqual((save["score_after"], save["drop"], save["label"]), (0.0, -5.2, "ok"))
        self.assertEqual(self._row(self.win, 8)["label"], "unjudged")
        self.assertEqual(self._row(self.mid, 11)["label"], "ok")
        self.assertEqual(db.meta_get(rejudge.CLAIMED_DRAW_KEY), rejudge.CLAIMED_DRAW_VERSION)

        # The second startup is skipped by the marker; deleting the marker gives the same values (idempotent).
        self.assertEqual(rejudge.rejudge_claimed_draw()["skipped"], True)
        with db.write() as conn:
            conn.execute("DELETE FROM meta WHERE key=?", (rejudge.CLAIMED_DRAW_KEY,))
        self.assertEqual(rejudge.rejudge_claimed_draw()["changed"], 0)

        # The best-set rejudge (runs at every startup) does not turn it back into "ok" for being the top move.
        rejudge.rejudge_best_set()
        self.assertEqual(self._row(self.win, 9)["label"], "blunder")

    def test_factsheet_node_carries_the_rule_on_the_final_ply_only(self):
        row = fetch_game_row(self.win)
        self.assertEqual(node_from_row(row, self.win, 9).context.get("claimed_draw"), "repetition")
        self.assertNotIn("claimed_draw", node_from_row(row, self.win, 8).context)
        self.assertNotIn("claimed_draw", node_from_row(row, self.win, 8, line="d5d6").context)
        mid = fetch_game_row(self.mid)
        self.assertNotIn("claimed_draw", node_from_row(mid, self.mid, len(plies_of(mid))).context)

    def test_deep_check_plan_and_row(self):
        set_my_color(self.win, "white")
        plan = deep.plan_game(fetch_game_row(self.win))
        last = len(plan.moves)
        self.assertEqual(plan.facts.draw_rule, "repetition")
        self.assertNotIn(last, plan.positions)
        row = deep.classify_move(plan, last - 1, analysis(plan.boards[last - 1], 520), None)
        self.assertEqual((row["label"], row["drop"]), ("blunder", 5.2))


class SavedDrawCardTest(unittest.TestCase):
    """Card of the side that saved a lost game by repetition: the history-blind engine's top move (losing at −8.9) is
    never called "best". No best, alternatives, comparison table, plan or width lines; the why line says the game was
    saved."""

    @classmethod
    def setUpClass(cls) -> None:
        from chess_tutor.card import select as card
        from chess_tutor.locales.ko import render as ko
        from tests import card_corpus as corpus
        cls.card, cls.ko = card, ko
        cls.saved = corpus.load_fixture("claimed_draw_saved_me")["sheet"]
        cls.gave_up = corpus.load_fixture("claimed_draw_gave_up")["sheet"]

    def test_the_sheet_says_saved_and_offers_no_alternative(self):
        judgement = self.saved["engine"]["judgement"]
        self.assertEqual((judgement["draw"], judgement["draw_outcome"], judgement["label"]), ("repetition", "saved", "ok"))
        self.assertEqual(judgement["ok_moves"], [])
        judged = S.judge(-8.9, 0.0, ok_moves=["Qd1", "Qe5+"], played_san="Qe5+", draw_rule="repetition")
        self.assertEqual(judged.to_dict()["draw_outcome"], "saved")
        self.assertEqual(judged.ok_moves, [])
        self.assertEqual(self.card.no_recommendation(self.saved), "saved_draw")
        self.assertNotEqual(self.card.no_recommendation(self.gave_up), "saved_draw")

    def test_no_best_delta_plan_or_width_lines(self):
        kinds = [p["kind"] for p in self.card.fact_line_plans(self.saved)]
        for kind in ("best", "alternatives", "delta", "plan", "width", "threat_prevented"):
            self.assertNotIn(kind, kinds)
        self.assertEqual(kinds, ["honesty", "judgement", "why"])
        # The game ended there: a drawn win names the move that played on in its why line, with no other lines.
        gave_up = self.card.fact_line_plans(self.gave_up)
        self.assertEqual([p["kind"] for p in gave_up], ["honesty", "judgement", "why"])
        self.assertIn("best", [m["role"] for m in gave_up[2]["moves"]])

    def test_the_why_line_says_the_game_was_saved(self):
        lines = {ln["kind"]: ln["text"] for ln in self.ko.render_fact_lines(self.saved)}
        self.assertIn("밀리던 판을 무승부로 지켰어요", lines["why"])
        self.assertNotIn("최선", " ".join(lines.values()))
        self.assertNotIn("Qd1", " ".join(lines.values()))


FRONT = Path(__file__).resolve().parents[2] / "frontend" / "src"


class SavedDrawFrontendTest(unittest.TestCase):
    """The screen follows the same rule: pure functions run as TS (`ts_harness.mjs`); the JSX guard is checked in the source."""

    def test_judgement_helpers_and_board_labels(self):
        """The server drops "best" for a saved draw (no `engine.recommended`); the screen reads only that field."""
        from tests import card_corpus as corpus
        from tests.ts_bridge import CHESS_JS, run_harness
        saved = corpus.load_fixture("claimed_draw_saved_me")["sheet"]["engine"]
        gave_up = corpus.load_fixture("claimed_draw_gave_up")["sheet"]["engine"]
        calls = [
            {"id": "saved", "module": "lib/judgement.ts", "fn": "noRecommendation", "args": [saved]},
            {"id": "saved_rec", "module": "lib/judgement.ts", "fn": "recommendedOf", "args": [saved]},
            {"id": "gave_up_rec", "module": "lib/judgement.ts", "fn": "recommendedOf", "args": [gave_up]},
            {"id": "claimed", "module": "lib/judgement.ts", "fn": "isClaimedDraw", "args": [{"draw": "fifty"}]},
        ]
        if CHESS_JS.exists():
            for name in ("claimed_draw_saved_me", "claimed_draw_gave_up"):
                sheet = corpus.load_fixture(name)["sheet"]
                before = sheet["context"]["fen"]
                board = chess.Board(before)
                uci = sheet["engine"]["played"]["uci"]
                board.push_uci(uci)
                calls.append({"id": name, "module": "board/viz.ts", "fn": "buildScene", "args": [{
                    "sheet": sheet, "view": "before", "afterFen": board.fen(), "beforeFen": before, "playedUci": uci,
                    "live": None, "viewer": "white", "step": 0, "showGhosts": True, "finalized": True,
                    "judgement": sheet["engine"]["judgement"]}]})
        out = run_harness(calls)
        self.assertEqual((out["saved"], out["saved_rec"], out["claimed"]), ("saved_draw", None, True))
        self.assertEqual(out["gave_up_rec"]["san"], "Rb6+")
        if not CHESS_JS.exists():
            return
        labels = {name: {(a["from"], a["to"]): a["label"] for a in out[name]["viz"]["arrows"]}
                  for name in ("claimed_draw_saved_me", "claimed_draw_gave_up")}
        # Saving side: the engine's top move (Qd1, a losing move) is not drawn; the played move is the only solid arrow.
        self.assertNotIn(("e2", "d1"), labels["claimed_draw_saved_me"])
        self.assertEqual(set(labels["claimed_draw_saved_me"].values()), {"내 수"})
        # Even when the leading side's repeating move is the engine's top, it is not "best = played": best is Rb6+, the
        # played move is grey.
        self.assertEqual(labels["claimed_draw_gave_up"][("d5", "d6")], "내 수")
        self.assertIn("최선", labels["claimed_draw_gave_up"].values())
        for text in (t for per in labels.values() for t in per.values()):
            self.assertNotIn("= 둔 수", text)

    def test_fact_panel_hides_best_for_a_saved_draw(self):
        ts = (FRONT / "panels" / "facts" / "SummaryCard.tsx").read_text(encoding="utf-8")
        self.assertIn("const best = recommendedOf(factsheet.engine)", ts)
        self.assertIn("const bestSan = best?.san ?? null", ts)
        self.assertIn("if (!best?.pv_uci?.length) return null", ts)


if __name__ == "__main__":
    unittest.main()

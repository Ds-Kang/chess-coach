"""Corpus invariant checker (`chess_tutor.dev.invariants`): a composed endgame corpus (FEN starts, fake cached searches,
production judgement rows) on which every invariant holds; each test breaks one thing in a private copy and checks that
exactly that invariant reports it. No engine, network or LLM."""
from __future__ import annotations

import dataclasses
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tests.api_harness import fresh_settings

import chess  # noqa: E402

from chess_tutor import db  # noqa: E402
from chess_tutor.analysis import cache  # noqa: E402
from chess_tutor.analysis.chessutil import replay_plies  # noqa: E402
from chess_tutor.analysis.gamefacts import game_facts  # noqa: E402
from chess_tutor.analysis.engine_loop import BUDGETS  # noqa: E402
from chess_tutor.dev import invariants as INV  # noqa: E402
from chess_tutor.dev.invariants import __main__ as CLI  # noqa: E402
from chess_tutor.dev.invariants import corpus as CORPUS  # noqa: E402
from chess_tutor.dev.invariants.corpus import (  # noqa: E402
    Corpus, Refused, Snapshot, allowed_private_path, board_draw_rule, private_tmp_root, refuse_live_db)
from chess_tutor.gamedb import fetch_game_row  # noqa: E402
from chess_tutor.importers import import_pgn, plies_of, start_board_of  # noqa: E402
from chess_tutor.locales import get_pack  # noqa: E402
from chess_tutor.jobs.runner import JUDGEMENT_SQL, _judgement_row  # noqa: E402
from chess_tutor.style import deep  # noqa: E402

ENGINE = "sf-test/T1"
BUDGET = BUDGETS["base"]

REP_START = "8/8/5k2/3R3p/8/2K5/1R6/8 w - - 0 1"
LOOP = "Rd6+ Kf5 Rd5+ Kf6 Rd6+ Kf5 Rd5+ Kf6"
GAMES = {
    # name: (start FEN, moves, result, my_color, white-POV centipawns of every searched position)
    "rep_win": (REP_START, LOOP + " Rd6+", "1/2-1/2", "white", 520),     # white (winning) repeats
    "rep_save": (REP_START, LOOP, "1/2-1/2", "black", 520),              # black (losing) saves by repeating
    "mate": ("7k/6pp/8/8/8/8/4K3/R7 w - - 0 1", "Ra8#", "1-0", "white", 1000),
    "stalemate": ("7k/8/6K1/8/8/8/8/5Q2 w - - 0 1", "Qf7", "1/2-1/2", "white", 900),
}


def _pgn(fen: str, sans: str, result: str) -> str:
    board = chess.Board(fen)
    moves = []
    for san in sans.split():
        if board.turn == chess.WHITE:
            moves.append(f"{board.fullmove_number}.")
        elif not moves:
            moves.append(f"{board.fullmove_number}...")
        moves.append(san)
        board.push_san(san)
    tags = [("Event", "Composed"), ("White", "W"), ("Black", "B"), ("Result", result), ("FEN", fen), ("SetUp", "1")]
    head = "\n".join(f'[{k} "{v}"]' for k, v in tags)
    return f"{head}\n\n{' '.join(moves)} {result}\n"


def _put(board: chess.Board, cp_white: int, avoid: chess.Move | None) -> cache.Analysis | None:
    """A fake cached search: three legal moves other than the one played next, best first (30 cp apart)."""
    if board.is_game_over(claim_draw=False):
        return None
    sign = 1 if board.turn == chess.WHITE else -1
    moves = [m for m in board.legal_moves if m != avoid][:3] or list(board.legal_moves)[:1]
    lines = []
    for rank, move in enumerate(moves, 1):
        lines.append({"rank": rank, "san": board.san(move), "uci": move.uci(), "cp_white": cp_white - sign * 30 * (rank - 1),
                      "mate_white": None, "pv_san": [board.san(move)], "pv_uci": [move.uci()]})
    analysis = cache.Analysis(pos_key=cache.pos_key(board), engine_id=ENGINE, budget=BUDGET.name,
                              budget_key=BUDGET.key, depth=20, nodes=800_000, time_ms=900, exact=True,
                              lines_white=lines)
    cache.put(analysis)
    return analysis


def _build(path: Path) -> dict[str, str]:
    """Write the composed corpus to the current settings' DB; return name → game id."""
    ids = {}
    for name, (fen, sans, result, color, cp) in GAMES.items():
        game_id = import_pgn(_pgn(fen, sans, result)).id
        with db.write() as conn:
            conn.execute("UPDATE games SET my_color=?, time_class='blitz', rated=1 WHERE id=?", (color, game_id))
        ids[name] = game_id
        row = fetch_game_row(game_id)
        plies = plies_of(row)
        start = start_board_of(row)
        facts = game_facts(row, plies, start)
        boards, moves = facts.boards, facts.moves
        analyses = [_put(b, cp, moves[k] if k < len(moves) else None)
                    if not facts.is_terminal(k) else None for k, b in enumerate(boards)]
        with db.write() as conn:
            for k, move in enumerate(moves):
                conn.execute(JUDGEMENT_SQL, _judgement_row(
                    game_id=game_id, ply=k + 1, engine_id=ENGINE, budget_key=BUDGET.key, board_before=boards[k],
                    move=move, board_after=boards[k + 1], before=analyses[k], after=analyses[k + 1],
                    standard_start=False, **facts.judge_rules(k + 1)))
    # Deep rows for one game at the current version.
    with db.write() as conn:
        rows = db.query("SELECT ply, label, \"drop\" AS d FROM judgements WHERE game_id=? AND ply % 2 = 1",
                        (ids["rep_win"],))
        conn.executemany(
            'INSERT INTO style_deep (game_id, ply, budget_key, version, label, "drop", phase) VALUES (?,?,?,?,?,?,?)',
            [(ids["rep_win"], r["ply"], deep.budget().key, deep.STYLE_DEEP_VERSION, r["label"], r["d"], "endgame")
             for r in rows])
        conn.execute("INSERT INTO style_deep_games (game_id, budget_key, version, engine_id, computed_at, moves, "
                     "failed, my_color) VALUES (?,?,?,?,?,?,?,?)",
                     (ids["rep_win"], deep.budget().key, deep.STYLE_DEEP_VERSION, ENGINE, 1, len(rows), 0, "white"))
    db.close()
    shutil.copyfile(Path(os.environ["CHESS_TUTOR_DB"]), path)
    return ids


def _run(path: Path, keys: str, mutate=None, *, sheets=None, prepare=None) -> dict[str, INV.Result]:
    """Run some invariants on a private snapshot of the fixture, after an optional SQL mutation (`mutate(conn)`, in one
    transaction) and/or `prepare()` (outside a transaction, e.g. to cache a search)."""
    wanted = {k.strip() for k in keys.split(",")}
    with Snapshot(path):
        if mutate:
            with db.write() as conn:
                mutate(conn)
        if prepare:
            prepare()
        corpus = Corpus()
        if sheets:
            built = corpus.sheets()
            sheets(built)
        return {inv.key: inv.fn(corpus) for inv in INV.load_all() if inv.key in wanted}


class InvariantsTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        fresh_settings()
        db.init_db()
        cls.tmp = Path(tempfile.mkdtemp(prefix="inv-fixture-"))
        cls.path = cls.tmp / "fixture.db"
        cls.ids = _build(cls.path)
        cls.clean = _run(cls.path, ",".join(inv.key for inv in INV.load_all()))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def violations(self, results: dict, key: str) -> int:
        return len(results[key].violations)

    # clean corpus

    def test_registry_is_named_and_documented(self):
        invs = INV.load_all()
        self.assertGreaterEqual(len(invs), 12)
        self.assertEqual(len({i.key for i in invs}), len(invs))
        for inv in invs:
            self.assertTrue(inv.rationale and inv.name and inv.group, inv.key)
        doc = (Path(__file__).resolve().parents[2] / "docs" / "INVARIANTS.md").read_text(encoding="utf-8")
        for inv in invs:
            self.assertIn(f"`{inv.key}`", doc)
            self.assertIn(inv.name, doc)

    def test_clean_corpus_passes_everything(self):
        for key, result in self.clean.items():
            with self.subTest(key=key):
                self.assertNotIn("crashed", result.details)
                self.assertEqual(result.violations, [], key)
                if key not in ("D1",):
                    self.assertGreater(result.checked, 0, key)

    # one break per invariant

    def _final(self, name: str) -> int:
        _fen, sans, *_ = GAMES[name]
        return len(sans.split())

    def test_G1_draw_scored_as_a_result(self):
        n = self._final("rep_win")
        self.assertEqual(self.clean["G1"].checked, 3)              # two repetitions + the stalemate
        out = _run(self.path, "G1", lambda c: c.execute(
            "UPDATE judgements SET score_after=5.1, \"drop\"=0.1, label='ok' WHERE game_id=? AND ply=?",
            (self.ids["rep_win"], n)))
        self.assertEqual(self.violations(out, "G1"), 1)

    def test_G2_mate_scored_ten(self):
        self.assertEqual(self.clean["G2"].checked, 1)
        out = _run(self.path, "G2", lambda c: c.execute(
            "UPDATE judgements SET score_after=-10.0 WHERE game_id=?", (self.ids["mate"],)))
        self.assertEqual(self.violations(out, "G2"), 1)

    def test_G3_move_before_a_claimed_draw(self):
        # White's last move before black's repetition (+5.2) is judged against the draw (0.0).
        self.assertEqual((self.clean["G3"].checked, self.violations(self.clean, "G3")), (1, 0))
        n = self._final("rep_save")
        out = _run(self.path, "G3", lambda c: c.execute(
            "UPDATE judgements SET score_after=5.2, \"drop\"=0.0, label='ok' WHERE game_id=? AND ply=?",
            (self.ids["rep_save"], n - 1)))                    # the history-free engine eval
        self.assertEqual((out["G3"].checked, self.violations(out, "G3")), (1, 1))

    def test_G4_stale_row(self):
        out = _run(self.path, "G4", lambda c: c.execute(
            "UPDATE judgements SET label='mistake' WHERE game_id=? AND ply=1", (self.ids["rep_win"],)))
        self.assertEqual(self.violations(out, "G4"), 1)
        self.assertEqual(out["G4"].details.get("field:label"), 1)

    def test_G5_gap_unless_the_pass_was_cancelled(self):
        def drop_row(c):
            c.execute("DELETE FROM judgements WHERE game_id=? AND ply=2", (self.ids["rep_win"],))
        self.assertEqual(self.violations(_run(self.path, "G5", drop_row), "G5"), 1)

        def cancelled(c):
            drop_row(c)
            c.execute("INSERT INTO jobs (id, kind, target, state, created_at) VALUES ('j1','game_pass',?,'cancelled',1)",
                      (self.ids["rep_win"],))
        out = _run(self.path, "G5", cancelled)
        self.assertEqual((self.violations(out, "G5"), out["G5"].skipped), (0, 1))

    def test_S1_consecutive_plies(self):
        out = _run(self.path, "S1", lambda c: c.execute(
            "UPDATE judgements SET score_after=4.0 WHERE game_id=? AND ply=1", (self.ids["rep_win"],)))
        self.assertEqual(self.violations(out, "S1"), 1)
        # Ply n-1 before a claimed draw is capped at the draw; the raw engine eval is the violation.
        self.assertEqual(self.clean["S1"].details.get("draw-capped pair"), 2)
        n = self._final("rep_save")
        out = _run(self.path, "S1", lambda c: c.execute(
            "UPDATE judgements SET score_after=5.2 WHERE game_id=? AND ply=?", (self.ids["rep_save"], n - 1)))
        self.assertEqual(self.violations(out, "S1"), 1)

    def test_S2_flipped_sign_against_the_cache(self):
        out = _run(self.path, "S2", lambda c: c.execute(
            "UPDATE judgements SET score_before=-score_before WHERE game_id=? AND ply=2", (self.ids["rep_win"],)))
        self.assertEqual(self.violations(out, "S2"), 1)

    def test_S3_range_and_drop(self):
        out = _run(self.path, "S3", lambda c: c.execute(
            "UPDATE judgements SET score_after=12.0 WHERE game_id=? AND ply=1", (self.ids["rep_win"],)))
        self.assertEqual(self.violations(out, "S3"), 1)
        self.assertIn("score_after out of range", out["S3"].details)

    def _edit_sheet(self, name: str, ply: int, fn):
        def apply(built):
            key = (self.ids[name], ply)
            status, sheet = built[key]
            fn(sheet)
            built[key] = (status, sheet)
        return apply

    def test_S4_my_eval_with_the_opponents_sign(self):
        def wrong(sheet):
            sheet["fact_lines"].append({"kind": "honesty", "text": "그 전에는 내가 앞서 있었어요(내 평가 −5.2).",
                                        "squares": [], "moves": []})
        out = _run(self.path, "S4", sheets=self._edit_sheet("rep_win", 1, wrong))
        self.assertEqual(self.violations(out, "S4"), 1)

    def test_R1_saved_draw_must_not_offer_the_losing_best(self):
        n = self._final("rep_save")

        def forget_saved(sheet):
            # The bug: a recommendation that offers MultiPV 1 (a losing move) after a saved draw.
            engine = sheet["engine"]
            self.assertIsNone(engine["recommended"])
            self.assertEqual(engine["no_recommendation"], "saved_draw")
            engine["recommended"] = {**engine["multipv"][0], "reason": "top"}
            engine["no_recommendation"] = None
        self.assertEqual(self.violations(self.clean, "R1"), 0)
        out = _run(self.path, "R1", sheets=self._edit_sheet("rep_save", n, forget_saved))
        self.assertEqual(self.violations(out, "R1"), 1)
        self.assertIn("worse:panel:best vs result", out["R1"].details)

    def test_R1_judges_offers_against_completed_depth_evidence(self):
        """A played line that scores above MultiPV 1 is evidence only when it is a completed-depth line.
        A shallower (stale) played line is the previous iteration's value: offering MultiPV 1 is then checked against the
        after-search, not against that line. A completed played line above MultiPV 1 while line 1 is offered is R1."""
        def above(depths):
            def edit(sheet):
                engine = sheet["engine"]
                played, first = engine["played"], engine["multipv"][0]
                engine["multipv"][0] = {**first, "depth": depths[0]}
                engine["multipv"][1] = {**engine["multipv"][1], "uci": played["uci"], "san": played["san"],
                                        "score": round(first["score"] + 0.3, 2), "depth": depths[1],
                                        "cp": None if first.get("cp") is None else first["cp"] + 30}
                engine["recommended"] = {**engine["multipv"][0], "reason": "top"}
                engine["no_recommendation"] = None
                engine["alternatives"] = []
                sheet["fact_lines"] = get_pack("ko").render_fact_lines(sheet)     # the card reads the same field
            return edit
        out = _run(self.path, "R1", sheets=self._edit_sheet("rep_win", 1, above((16, 15))))
        self.assertEqual(self.violations(out, "R1"), 0)                          # stale: the after-search decides
        out = _run(self.path, "R1", sheets=self._edit_sheet("rep_win", 1, above((16, 16))))
        self.assertEqual(self.violations(out, "R1"), 1)
        self.assertTrue(any(k.endswith("played >= MultiPV-1 score") for k in out["R1"].details), out["R1"].details)

    def test_R2_illegal_named_move(self):
        out = _run(self.path, "R2", lambda c: c.execute(
            "UPDATE judgements SET best_san='Qh8' WHERE game_id=? AND ply=1", (self.ids["rep_win"],)))
        self.assertEqual(self.violations(out, "R2"), 1)

    def test_R3_ok_with_a_real_drop(self):
        out = _run(self.path, "R3", lambda c: c.execute(
            "UPDATE judgements SET score_before=1.0, score_after=0.2, \"drop\"=0.8, label='ok', played_rank=NULL "
            "WHERE game_id=? AND ply=1", (self.ids["rep_win"],)))
        self.assertEqual(self.violations(out, "R3"), 1)
        out = _run(self.path, "R3", lambda c: c.execute(
            "UPDATE judgements SET label='mistake', played_rank=1 WHERE game_id=? AND ply=1", (self.ids["rep_win"],)))
        self.assertEqual(self.violations(out, "R3"), 1)

    def test_C1_false_board_fact(self):
        def wrong(sheet):
            sheet["fact_lines"].append({"kind": "feature", "text": "물량은 내가 3점 앞서요.", "squares": [], "moves": []})
        out = _run(self.path, "C1", sheets=self._edit_sheet("rep_win", 1, wrong))
        self.assertEqual(self.violations(out, "C1"), 1)
        self.assertIn("material", out["C1"].details)

    def test_C2_number_not_in_the_sheet(self):
        def wrong(sheet):
            sheet["_answer"] = (sheet.get("_answer") or "") + " 지금 평가는 +3.7이에요."
        out = _run(self.path, "C2", sheets=self._edit_sheet("rep_win", 1, wrong))
        self.assertEqual(self.violations(out, "C2"), 1)

    def test_C2_a_tenth_off_on_the_drop_or_the_eval_fails(self):
        """The card's own numbers are exact: 0.1 off on a drop or an eval is a violation (no LLM tolerance)."""
        n = self._final("rep_win")
        for old, new in (("5.2점", "5.3점"), ("+5.2", "+5.3")):
            seen = []

            def nudge(sheet, old=old, new=new, seen=seen):
                for line in sheet["fact_lines"]:
                    if old in line["text"]:
                        line["text"] = line["text"].replace(old, new, 1)
                        seen.append(line["kind"])
                        return
            out = _run(self.path, "C2", sheets=self._edit_sheet("rep_win", n, nudge))
            with self.subTest(change=old):
                self.assertTrue(seen, old)
                self.assertEqual(self.violations(out, "C2"), 1)
                self.assertIn(f"text {new.replace('점', '')}", out["C2"].details)

    def test_C2_plan_drop_off_by_a_tenth_is_caught_against_the_sheet(self):
        """A planner bug (+0.1 on the drop) renders consistently — text equals plan — so only plan == sheet catches it."""
        from chess_tutor.card import select
        real = select.fact_line_plans

        def drifting(sheet):
            plans = real(sheet)
            for plan in plans:
                for sentence in select.walk_sentences(plan):
                    if isinstance(sentence["params"].get("drop"), float):
                        sentence["params"]["drop"] = round(sentence["params"]["drop"] + 0.1, 2)
            return plans
        with mock.patch.object(select, "fact_line_plans", drifting):
            out = _run(self.path, "C2")
        self.assertGreater(self.violations(out, "C2"), 0)
        self.assertTrue(any(k.startswith("plan judgement.") and k.endswith("!= engine.judgement.drop")
                            for k in out["C2"].details), out["C2"].details)

    def test_C2_a_drop_that_lands_on_a_threshold_is_not_exempt(self):
        """0.9 written as 1.0 must fail: 1.0 is a label threshold, but only ±5.0 in the decided sentence is a constant."""
        pack = get_pack("ko")

        def plain_drop(written):
            def edit(sheet):
                j = sheet["engine"]["judgement"]
                j.update({"score_before": 0.9, "score_after": 0.0, "drop": 0.9, "label": "inaccuracy",
                          "near_threshold": False, "label_band": ["inaccuracy", "inaccuracy"], "decided": None,
                          "in_best_set": False, "honesty": None, "played_rank": None})
                sheet["fact_lines"] = pack.render_fact_lines(sheet)
                sheet["_answer"] = pack.render_answer(sheet)
                lines = [ln for ln in sheet["fact_lines"] if "0.9점 하락" in ln["text"]]
                self.assertTrue(lines, [ln["text"] for ln in sheet["fact_lines"]])
                lines[0]["text"] = lines[0]["text"].replace("0.9점", written)
            return edit
        clean = _run(self.path, "C2", sheets=self._edit_sheet("rep_win", 2, plain_drop("0.9점")))
        self.assertEqual(self.violations(clean, "C2"), 0)
        out = _run(self.path, "C2", sheets=self._edit_sheet("rep_win", 2, plain_drop("1.0점")))
        self.assertEqual(self.violations(out, "C2"), 1)
        self.assertIn("text 1.0", out["C2"].details)

    def test_C2_every_numeric_param_of_the_golden_cards_is_mapped(self):
        """The golden card corpus reaches every sentence key; none may carry a numeric param C2 cannot place."""
        from chess_tutor.card import select
        from chess_tutor.dev.invariants import cards
        from tests import card_corpus as CC
        unmapped = set()
        for name in CC.fixture_names():
            sheet = CC.load_fixture(name)["sheet"]
            for plan in [*select.fact_line_plans(sheet), select.answer_plan(sheet)]:
                problems, _numbers, _keys = cards._plan_problems(plan, sheet)
                unmapped |= {p for p in problems if p.startswith("unmapped")}
        self.assertEqual(unmapped, set())

    def test_snapshot_registry_is_dev_only(self):
        """App connections are as before (thread check on, not registered); only the snapshot path is tracked."""
        conn = db.connect()
        self.assertNotIsInstance(conn, db._Connection)
        with Snapshot(self.path) as snap:
            snapshot_conn = db.connect()
            self.assertIsInstance(snapshot_conn, db._Connection)
            self.assertEqual(snapshot_conn.db_path, snap.path)
        self.assertNotIn(snap.path, db._tracked)
        self.assertNotIsInstance(db.connect(), db._Connection)

    def test_C3_badge_and_card_disagree(self):
        out = _run(self.path, "C3", lambda c: c.execute(
            "UPDATE judgements SET label='blunder' WHERE game_id=? AND ply=1", (self.ids["rep_win"],)))
        self.assertEqual(self.violations(out, "C3"), 1)

    def test_L1_terminal_positions_in_live_paths(self):
        # Every route shows the result at the four finished positions, and the graph caps ply n-1.
        details = self.clean["L1"].details
        for path in ("graph", "live", "judgements"):
            self.assertEqual(details.get(f"{path}:ok"), 4, path)
        self.assertEqual(details.get("graph_n-1:ok"), 2)

        def cache_final(cp):
            def prepare():
                for name in ("rep_win", "rep_save"):
                    row = fetch_game_row(self.ids[name])
                    boards, _ = replay_plies(plies_of(row), start_board_of(row))
                    _put(boards[-1], cp, None)               # the drawn final position as a live search saw it
            return prepare
        out = _run(self.path, "L1", prepare=cache_final(510))    # a raw engine eval of a drawn game is ignored
        self.assertEqual(self.violations(out, "L1"), 0)

        from chess_tutor.api import prewarm
        real = prewarm.mainline_points

        def raw_points(row, plies, engine_id):                   # a graph without game facts
            with mock.patch.object(prewarm, "game_facts",
                                   lambda *a: dataclasses.replace(game_facts(*a), final=None)):
                return real(row, plies, engine_id)
        with mock.patch.object(prewarm, "mainline_points", raw_points):
            out = _run(self.path, "L1", prepare=cache_final(510))
        # The two claimed draws at the raw +5.1 (a mate or stalemate is a board fact, so it still scores right).
        self.assertEqual(out["L1"].details.get("graph:wrong"), 2)
        self.assertEqual(out["L1"].details.get("graph_n-1:wrong"), 1)

        from chess_tutor.api import games as games_api
        with mock.patch.object(games_api, "game_facts", lambda *a: dataclasses.replace(game_facts(*a), final=None)):
            out = _run(self.path, "L1")
        self.assertEqual(out["L1"].details.get("live:wrong"), 4)

    def test_L2_graph_sign(self):
        from chess_tutor.api import prewarm
        real = prewarm.mainline_points

        def flipped(row, plies, engine_id):
            return [{**p, "score": -p["score"]} for p in real(row, plies, engine_id)]
        with mock.patch.object(prewarm, "mainline_points", flipped):
            out = _run(self.path, "L2")
        self.assertGreater(self.violations(out, "L2"), 0)

    def test_D1_D2_deep_rows(self):
        self.assertEqual(self.clean["D2"].violations, [])
        self.assertGreater(self.clean["D2"].checked, 0)
        out = _run(self.path, "D1,D2", lambda c: c.execute(
            "UPDATE style_deep SET version=? WHERE game_id=? AND ply=1", (deep.STYLE_DEEP_VERSION - 1, self.ids["rep_win"])))
        self.assertEqual(self.violations(out, "D1"), 1)
        self.assertGreater(self.violations(out, "D2"), 0)

    # safety and output

    def test_refuses_the_live_db_and_private_paths(self):
        with self.assertRaises(Refused):
            refuse_live_db(Path("C:/somewhere/data/tutor.db"))
        refuse_live_db(self.path)                                   # a copy is fine
        self.assertFalse(allowed_private_path(Path(__file__).resolve().parent / "ids.json"))
        self.assertTrue(allowed_private_path(private_tmp_root() / "ids.json"))
        with mock.patch.dict(os.environ, {"TEMP": str(self.tmp / "user-temp"), "TMP": ""}), \
                mock.patch("tempfile.gettempdir", return_value=str(self.tmp / "shared")):
            self.assertTrue(allowed_private_path(self.tmp / "user-temp" / "ids.json"))
            self.assertFalse(allowed_private_path(self.tmp / "shared" / "ids.json"))   # a shared temp folder

    def test_refuses_a_hard_link_and_the_main_checkouts_db(self):
        live = self.tmp / "main" / "data" / "tutor.db"
        live.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.path, live)
        link = self.tmp / "innocent.db"
        os.link(live, link)
        with mock.patch.object(CORPUS, "live_db_candidates", return_value=[live.resolve()]):
            with self.assertRaises(Refused):
                refuse_live_db(link)
        wt = self.tmp / "wt"
        wt.mkdir(exist_ok=True)
        (wt / ".git").write_text(f"gitdir: {self.tmp / 'main' / '.git' / 'worktrees' / 'wt'}\n", encoding="utf-8")
        self.assertEqual(CORPUS._main_checkout(wt), self.tmp / "main")
        self.assertIsNone(CORPUS._main_checkout(self.tmp / "main"))
        self.assertTrue(any(c.name == "tutor.db" for c in CORPUS.live_db_candidates()))

    def test_snapshot_is_user_private_and_always_deleted(self):
        snap = Snapshot(self.path)
        with snap:
            self.assertEqual(snap.dir.parent, private_tmp_root())
            corpus = Corpus()
            corpus.sheets()                                      # asyncio.to_thread connections
            for inv in INV.load_all():
                if inv.key in ("L1", "L2"):                      # TestClient worker-thread connections
                    inv.fn(corpus)
        self.assertFalse(snap.dir.exists())
        snap = Snapshot(self.path)
        with self.assertRaises(RuntimeError):
            with snap:
                Corpus().sheets()
                raise RuntimeError("boom")
        self.assertFalse(snap.dir.exists())
        garbage = self.tmp / "not-a-db.db"
        garbage.write_bytes(b"this is not sqlite" * 100)
        snap = Snapshot(garbage)
        with self.assertRaises(Exception):
            with snap:
                pass
        self.assertFalse(snap.dir.exists())

    def test_unreadable_ok_moves_is_a_violation_not_a_crash(self):
        out = _run(self.path, "G4,R2", lambda c: c.execute(
            "UPDATE judgements SET ok_moves_json='{not json' WHERE game_id=? AND ply=1", (self.ids["rep_win"],)))
        for key in ("G4", "R2"):
            self.assertNotIn("crashed", out[key].details)
            self.assertEqual(self.violations(out, key), 1)

    def test_board_draw_rule_is_decided_from_the_board(self):
        def final(fen, sans):
            board = chess.Board(fen)
            for san in sans.split():
                board.push_san(san)
            return board
        self.assertEqual(board_draw_rule(final(REP_START, LOOP), "draw"), "repetition")
        self.assertIsNone(board_draw_rule(final(REP_START, LOOP), "win"))
        self.assertEqual(board_draw_rule(final(REP_START, LOOP + " " + LOOP), "win"), "repetition")    # fivefold
        fifty = "8/8/3k4/3r4/8/3RK3/8/8 w - - {} 80"
        self.assertEqual(board_draw_rule(final(fifty.format(99), "Rc3"), "draw"), "fifty")
        self.assertIsNone(board_draw_rule(final(fifty.format(98), "Rc3"), "draw"))          # clock 99: not yet
        self.assertEqual(board_draw_rule(final(fifty.format(149), "Rc3"), "win"), "fifty")  # 75 moves
        self.assertIsNone(board_draw_rule(final("7k/8/6K1/8/8/8/8/5Q2 w - - 0 1", "Qf7"), "draw"))   # stalemate
        self.assertEqual(self.clean["G1"].details.get("kind:repetition"), 2)
        self.assertFalse(any(k.startswith("selection:") for k in self.clean["G1"].details))

    def test_crash_message_is_kept_off_stdout_and_zero_games_warn(self):
        boom = INV.Invariant("G1", "final_draw_scored_zero", "x", lambda corpus: (_ for _ in ()).throw(
            ValueError("8/8/5k2/3R3p secret")), blocking=True, group="game")
        private = private_tmp_root() / f"inv-crash-{os.getpid()}.json"
        out = io.StringIO()
        with mock.patch.object(CLI, "load_all", return_value=[boom]):
            code = CLI.run(CLI._parse(["--db", str(self.path), "--private-out", str(private)]), out=out)
        self.assertEqual(code, 1)
        self.assertIn("crashed: ValueError", out.getvalue())
        self.assertNotIn("8/8/5k2", out.getvalue())
        self.assertIn("8/8/5k2", private.read_text(encoding="utf-8"))
        private.unlink()
        empty = self.tmp / "empty.db"
        __import__("sqlite3").connect(empty).close()
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.assertEqual(CLI.run(CLI._parse(["--db", str(empty), "--only", "G1"]), out=io.StringIO()), 0)
        self.assertIn("no analysed games", err.getvalue())

    def test_snapshot_never_writes_the_source(self):
        before = self.path.stat().st_mtime_ns, self.path.read_bytes()
        _run(self.path, "G4", lambda c: c.execute("DELETE FROM judgements"))
        self.assertEqual((self.path.stat().st_mtime_ns, self.path.read_bytes()), before)

    def test_cli_prints_no_ids_or_fens_and_exits_on_blocking(self):
        broken = self.tmp / "broken.db"
        shutil.copyfile(self.path, broken)
        conn = __import__("sqlite3").connect(broken)
        conn.execute("UPDATE judgements SET score_after=-10.0 WHERE game_id=?", (self.ids["mate"],))
        conn.commit()
        conn.close()
        private = private_tmp_root() / f"inv-private-{os.getpid()}.json"
        report = self.tmp / "report.json"
        out = io.StringIO()
        with redirect_stdout(out):
            code = CLI.run(CLI._parse(["--db", str(broken), "--json", str(report), "--private-out", str(private)]),
                           out=out)
        text = out.getvalue() + report.read_text(encoding="utf-8")
        self.assertEqual(code, 1)                                   # G2 is blocking
        self.assertIn("G2   final_mate_scored_ten", text)
        for game_id in self.ids.values():
            self.assertNotIn(game_id, text)
        for fen, *_ in GAMES.values():
            self.assertNotIn(fen.split(" ")[0], text)
        ids = {v["game_id"] for v in json.loads(private.read_text(encoding="utf-8"))}
        self.assertIn(self.ids["mate"], ids)
        private.unlink()
        self.assertEqual(CLI.run(CLI._parse(["--db", str(self.path), "--only", "G1,G2,S3"]), out=io.StringIO()), 0)


if __name__ == "__main__":
    unittest.main()

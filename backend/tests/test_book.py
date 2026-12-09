"""Opening theory (book) moves: lookup, the judgement rule, the three judgement points (fact sheet, base pass, startup
rejudge) and the judgements API. Data is the repo's `shared/openings` (lichess `chess-openings`, CC0), read as is.
No network, engine or `data/tutor.db`.
"""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.api_harness import BASE_URL, FakeEngines, fresh_settings, patch_engines, set_my_color  # noqa: I001
from tests import engine_fakes
from tests.engine_fakes import FakePool

import chess
import chess.engine
from fastapi.testclient import TestClient

from chess_tutor import db
from chess_tutor.analysis import book, cache
from chess_tutor.analysis import factsheet as FS
from chess_tutor.analysis.engine_loop import BUDGETS
from chess_tutor.analysis.severity import judge
from chess_tutor.api.app import create_app
from chess_tutor.importers import import_pgn
from chess_tutor.jobs import rejudge
from chess_tutor.jobs.runner import JUDGEMENT_SQL, _judgement_row
from chess_tutor.locales.ko import render as R
from chess_tutor.settings import get_settings

SCANDI = {"eco": "B01", "name": "Scandinavian Defense"}

# 1.e4 d5 2.exd5 Qxd5 3.Nc3 Qa5 (Scandinavian main line), then 4.Qh5?? — leaves the book.
SCANDI_PGN = """[Event "Synthetic"]
[White "a"]
[Black "b"]
[Result "1-0"]

1. e4 d5 2. exd5 Qxd5 3. Nc3 Qa5 4. Qh5 Nf6 1-0
"""

# The same moves in a game started from the position after 1.e4 (`[FEN]`). Same positions, but no book.
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
FROM_FEN_PGN = f"""[Event "Synthetic"]
[White "a"]
[Black "b"]
[Result "1-0"]
[SetUp "1"]
[FEN "{AFTER_E4}"]

1... d5 2. exd5 Qxd5 1-0
"""


# Tal–Larsen (`docs/samples/tal_larsen_1965_g10.pgn`), moves 1–8 for White.
TAL_LARSEN_OPENING = ("e4", "c5", "Nf3", "Nc6", "d4", "cxd4", "Nxd4", "e6", "Nc3", "d6", "Be3", "Nf6", "f4", "Be7",
                      "Qf3")


def _played(*sans: str) -> tuple[chess.Board, chess.Board]:
    """Plays `sans` from the standard start; returns (board before the last move (with stack), board after it)."""
    board = chess.Board()
    for san in sans[:-1]:
        board.push_san(san)
    after = board.copy()
    after.push_san(sans[-1])
    return board, after



class BookLookupTest(unittest.TestCase):
    def setUp(self) -> None:
        book.set_book_for_tests(None)       # re-read the repo data (drop a book another test patched in)

    def test_scandinavian_is_book_with_its_name(self):
        before, after = _played("e4", "d5")
        self.assertEqual(book.book_move(before, after, standard_start=book.starts_standard(before)), SCANDI)
        self.assertEqual(book.get_book().info(after), SCANDI)

    def test_transposition_into_a_known_position_is_book(self):
        # The data only has the order 1.e3 e5 2.c4 d6. 1.c4 e5 2.e3 d6 transposes to the same position.
        listed = chess.Board()
        for san in ("e3", "e5", "c4", "d6"):
            listed.push_san(san)
        before, after = _played("c4", "e5", "e3", "d6")
        self.assertEqual(book.book_key(after), book.book_key(listed))
        info = book.book_move(before, after, standard_start=True)
        self.assertIsNotNone(info)
        self.assertEqual(info, book.get_book().info(listed))

    def test_move_out_of_theory_is_not_book(self):
        before, after = _played("e4", "d5", "Qg4")
        self.assertIsNone(book.book_move(before, after, standard_start=True))
        # Moves after leaving the book are not book moves either (the position before the move is not in the book).
        after2 = after.copy()
        after2.push_san("Bxg4")
        self.assertIsNone(book.book_move(after, after2, standard_start=True))

    def test_custom_start_fen_is_not_book(self):
        start = chess.Board(AFTER_E4)
        after = start.copy()
        after.push_san("d5")
        self.assertFalse(book.starts_standard(start))
        self.assertFalse(book.is_standard_board(start))
        self.assertIsNone(book.book_move(start, after, standard_start=book.starts_standard(start)))
        self.assertTrue(book.starts_standard(_played("e4", "d5")[0]))

    def test_game_book_per_ply(self):
        board = chess.Board()
        boards = [board.copy(stack=False)]
        for san in ("e4", "d5", "exd5", "Qxd5", "Nc3", "Qa5", "Qh5"):
            board.push_san(san)
            boards.append(board.copy(stack=False))
        books = book.game_book(boards, standard_start=True)
        self.assertEqual(len(books), 7)
        self.assertEqual(books[1], SCANDI)
        self.assertTrue(all(info is not None for info in books[:6]))
        self.assertIsNone(books[6])
        self.assertEqual(book.game_book(boards, standard_start=False), [None] * 7)

    def test_book_run_stops_at_the_first_move_out_of_book(self):
        board = chess.Board()
        boards = [board.copy(stack=False)]
        for san in TAL_LARSEN_OPENING:
            board.push_san(san)
            boards.append(board.copy(stack=False))
        books = book.game_book(boards, standard_start=True)
        # 6.Be3 Nf6 7.f4 are not in the data; 7...Be7 and 8.Qf3 reach named positions by another move order.
        self.assertEqual([ply for ply, info in enumerate(books, start=1) if info], [*range(1, 11), 14, 15])
        run = book.book_run(books)
        self.assertEqual(len(run), len(books))
        self.assertEqual(run[:10], books[:10])
        self.assertEqual(run[10:], [None] * 5)
        self.assertEqual(book.book_run([SCANDI, SCANDI]), [SCANDI, SCANDI])
        self.assertEqual(book.book_run([]), [])

    def test_committed_index_matches_the_tsv(self):
        """`book_index.tsv` matches the parsed TSVs (as `scripts/openings/build_book_index.py --check`)."""
        directory = book.data_dir()
        rows = book.read_rows(directory)
        self.assertGreater(len(rows), 3800)
        built = book.build_book(rows)
        self.assertEqual(book.read_index(directory / book.INDEX_FILE, book.source_digest(directory)), built)
        loaded = book.load_book(directory)
        self.assertEqual(loaded.source, "index")
        self.assertEqual(loaded.max_ply, built[1])

    def test_every_book_position_but_the_start_has_a_name(self):
        """`book_move`'s `{eco: None, name: None}` (allowed by the contract) does not occur with the current data."""
        positions = book.get_book().positions
        unnamed = [key for key, named in positions.items() if named is None]
        self.assertEqual(unnamed, [book.STANDARD_START_KEY])

    def test_stale_or_missing_index_falls_back_to_the_tsv(self):
        directory = book.data_dir()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            (tmp_dir / "b.tsv").write_text("eco\tname\tpgn\nB01\tScandinavian Defense\t1. e4 d5\n",
                                           encoding="utf-8")
            (tmp_dir / book.INDEX_FILE).write_bytes((directory / book.INDEX_FILE).read_bytes())   # other index
            self.assertIsNone(book.read_index(tmp_dir / book.INDEX_FILE, book.source_digest(tmp_dir)))
            with self.assertLogs("chess_tutor.analysis.book", level="WARNING"):
                small = book.load_book(tmp_dir)
            self.assertEqual(small.source, "tsv")
            before, after = _played("e4", "d5")
            self.assertIn(after, small)
            self.assertEqual(small.info(after), SCANDI)
            self.assertIsNone(small.info(before))          # no name after 1.e4 (this small book has no line naming it)

    def test_no_data_means_no_book(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertLogs("chess_tutor.analysis.book", level="WARNING"):
                empty = book.load_book(Path(tmp))
        book.set_book_for_tests(empty)
        try:
            before, after = _played("e4", "d5")
            self.assertIsNone(book.book_move(before, after, standard_start=True))
        finally:
            book.set_book_for_tests(None)



class BookJudgementRuleTest(unittest.TestCase):
    def test_book_inaccuracy_becomes_ok_with_book_set(self):
        plain = judge(-0.3, -0.81)
        self.assertEqual((plain.drop, plain.label), (0.51, "inaccuracy"))
        verdict = judge(-0.3, -0.81, book=SCANDI)
        self.assertEqual((verdict.label, verdict.near_threshold, verdict.label_band), ("ok", False, ["ok", "ok"]))
        self.assertEqual(verdict.to_dict()["book"], SCANDI)
        self.assertIn("오프닝 이론", verdict.honesty_text)
        self.assertIn("부정확·실수라고 부르지 말고", verdict.honesty_text)
        self.assertIsNone(plain.to_dict()["book"])

    def test_near_half_pawn_is_not_a_boundary_for_book_moves(self):
        self.assertTrue(judge(0.0, -0.4).near_threshold)
        verdict = judge(0.0, -0.4, book=SCANDI)
        self.assertEqual((verdict.label, verdict.near_threshold), ("ok", False))

    def test_book_near_one_pawn_is_ok_or_mistake(self):
        verdict = judge(0.0, -0.9, book=SCANDI)
        self.assertEqual((verdict.label, verdict.near_threshold, verdict.label_band), ("ok", True, ["ok", "mistake"]))
        self.assertIn("'괜찮은 수'인지 '실수'인지", verdict.honesty_text)

    def test_book_mistake_and_blunder_keep_their_label(self):
        for after, label in ((-1.5, "mistake"), (-2.6, "blunder")):
            with self.subTest(label=label):
                verdict = judge(0.0, after, book=SCANDI)
                self.assertEqual(verdict.label, label)
                self.assertEqual(verdict.to_dict()["book"], SCANDI)
                self.assertIn("그래도 평가가", verdict.honesty_text)

    def test_non_book_is_unchanged(self):
        for after in (-0.1, -0.6, -0.9, -1.5, -2.6):
            with self.subTest(after=after):
                self.assertEqual(judge(0.0, after).to_dict(), {**judge(0.0, after).to_dict(), "book": None})
                self.assertEqual(judge(0.0, after, book=None).label, judge(0.0, after).label)

    def test_best_set_and_decided_rules_still_come_first(self):
        best = judge(0.0, -0.6, played_rank=1, book=SCANDI)
        self.assertEqual((best.label, best.in_best_set), ("ok", True))
        self.assertIn("오프닝 이론", best.honesty_text)
        losing = judge(-6.0, -6.6, book=SCANDI)
        self.assertEqual(losing.label, "unjudged")
        self.assertEqual(losing.book, SCANDI)



def _scripted_infos(scores: dict[str, int]):
    """Position key → white-view cp. The best line has that score; the other lines are slightly lower."""

    def infos(board: chess.Board, budget, *, truncated: bool = False) -> list[dict]:
        cp = scores.get(cache.pos_key(board), 0)
        moves = list(board.legal_moves)[: budget.multipv]
        sign = 1 if board.turn == chess.WHITE else -1
        return [{"multipv": i, "score": chess.engine.PovScore(chess.engine.Cp(cp - sign * 5 * (i - 1)), chess.WHITE),
                 "pv": [move], "depth": 14, "nodes": budget.nodes or 0, "time": 0.1}
                for i, move in enumerate(moves, 1)]
    return infos


class BookJudgingPointsTest(unittest.TestCase):
    """With a fake engine where 1...d5 drops 0.51, the fact sheet and the base pass use the same rule."""

    def setUp(self) -> None:
        fresh_settings()
        book.set_book_for_tests(None)
        before, after = _played("e4", "d5")
        # Black's view: −0.30 before, −0.81 after d5 → drop 0.51 (an inaccuracy outside the book).
        self.scores = {cache.pos_key(before): 30, cache.pos_key(after): 81}
        self.before, self.after = before, after

    def _sheet(self, board_before: chess.Board) -> dict:
        async def run() -> dict:
            return await FS.build_factsheet_async(FakePool("chat"), board_before, board_before.turn,
                                                  played_move=chess.Move.from_uci("d7d5"), with_threats=False)
        with mock.patch.object(engine_fakes, "fake_infos", _scripted_infos(self.scores)):
            return asyncio.run(run())

    def test_live_fact_sheet_applies_the_book_rule(self):
        judgement = self._sheet(self.before)["engine"]["judgement"]
        self.assertEqual((judgement["drop"], judgement["label"]), (0.51, "ok"))
        self.assertEqual(judgement["book"], SCANDI)

    def test_card_text_names_the_opening(self):
        sheet = self._sheet(self.before)
        lines = {line["kind"]: line["text"] for line in R.render_fact_lines(sheet)}
        self.assertEqual(lines["judgement"], "내가 둔 수 d5 — 이론 수, Scandinavian Defense에 나오는 알려진 오프닝 수예요.")
        self.assertTrue(lines["why"].startswith("d5는 Scandinavian Defense에 나오는 알려진 오프닝 수예요."))
        self.assertNotIn("치지 않아요", lines["why"])
        self.assertNotIn("honesty", lines)
        self.assertIn("Scandinavian Defense에 나오는 알려진 오프닝 수예요", R.render_answer(sheet))
        self.assertNotIn("부정확이에요", R.render_answer(sheet))
        self.assertIn("오프닝 이론", R.honesty_for_viewer(sheet))

    def test_card_for_a_book_move_that_still_loses(self):
        self.scores[cache.pos_key(self.after)] = 180                # drop 1.5 → a mistake even in theory
        sheet = self._sheet(self.before)
        judgement = sheet["engine"]["judgement"]
        self.assertEqual((judgement["label"], judgement["book"]), ("mistake", SCANDI))
        lines = {line["kind"]: line["text"] for line in R.render_fact_lines(sheet)}
        self.assertTrue(lines["why"].startswith("d5는 Scandinavian Defense 이론에 있는 수지만 1.5점을 잃어요."))
        self.assertEqual(lines["judgement"],
                         "내가 둔 수 d5 — 실수 ?, Scandinavian Defense 이론에 있는 수지만 1.5점 하락이에요.")
        self.assertTrue(R.render_answer(sheet).startswith("d5는 오프닝 이론에 있지만 실수예요(1.5점 하락)."))

    def test_verdict_line_of_a_book_move_near_one_pawn_says_it_is_theory(self):
        self.scores[cache.pos_key(self.after)] = 140                # drop 1.1 → a mistake, but near the 1.0 threshold
        sheet = self._sheet(self.before)
        judgement = sheet["engine"]["judgement"]
        self.assertEqual((judgement["label"], judgement["near_threshold"], judgement["label_band"]),
                         ("mistake", True, ["ok", "mistake"]))
        lines = {line["kind"]: line["text"] for line in R.render_fact_lines(sheet)}
        self.assertEqual(lines["judgement"], "내가 둔 수 d5 — Scandinavian Defense 이론에 있는 수지만 "
                                             "1.1점 하락이에요. 괜찮은 수와 실수 사이예요.")
        self.assertTrue(lines["honesty"].startswith(
            "이론에 있는 수지만 1.1점 하락이라 ‘괜찮은 수’와 ‘실수’의 경계예요."))
        # The summary names the card's grade, not the border.
        self.assertIn("d5는 오프닝 이론에 있지만 실수예요(1.1점 하락).", R.render_answer(sheet))

    def test_book_ok_near_one_pawn_does_not_quote_the_drop(self):
        self.scores[cache.pos_key(self.after)] = 120                # drop 0.9 → "ok" as theory, near the 1.0 threshold
        sheet = self._sheet(self.before)
        judgement = sheet["engine"]["judgement"]
        self.assertEqual((judgement["label"], judgement["near_threshold"]), ("ok", True))
        lines = {line["kind"]: line["text"] for line in R.render_fact_lines(sheet)}
        self.assertTrue(lines["honesty"].startswith("이론에 있는 수지만 ‘괜찮은 수’와 ‘실수’의 경계예요."))
        self.assertNotIn("0.9", lines["honesty"] + lines["judgement"])

    def test_fact_sheet_from_a_custom_start_is_not_book(self):
        judgement = self._sheet(chess.Board(AFTER_E4))["engine"]["judgement"]
        self.assertEqual((judgement["drop"], judgement["label"], judgement["book"]), (0.51, "inaccuracy", None))

    def test_job_runner_row_applies_the_book_rule(self):
        base = BUDGETS["base"]
        rows = {}
        for standard in (True, False):
            async def run() -> tuple:
                pool = FakePool("batch")
                with mock.patch.object(engine_fakes, "fake_infos", _scripted_infos(self.scores)):
                    before = await cache.analyse_cached(pool, self.before.copy(stack=False), base, chess.WHITE)
                    after = await cache.analyse_cached(pool, self.after.copy(stack=False), base, chess.WHITE)
                return _judgement_row(game_id="g", ply=2, engine_id=pool.engine_id, budget_key=base.key,
                                      board_before=self.before.copy(stack=False), move=chess.Move.from_uci("d7d5"),
                                      board_after=self.after.copy(stack=False), before=before, after=after,
                                      standard_start=standard)
            rows[standard] = asyncio.run(run())
        self.assertEqual((rows[True][8], rows[True][9]), (0.51, "ok"))
        self.assertEqual((rows[False][8], rows[False][9]), (0.51, "inaccuracy"))



ENGINE = "sf-test/T1"
BUDGET = "n40000/t3/mpv3"


class RejudgeBookTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        book.set_book_for_tests(None)
        self.game_id = import_pgn(SCANDI_PGN).id
        self.fen_game_id = import_pgn(FROM_FEN_PGN).id

    def _put(self, game_id: str, ply: int, before: float, after: float, label: str, near: int,
             rank: int | None = 3) -> None:
        with db.write() as conn:
            conn.execute(JUDGEMENT_SQL, (game_id, ply, ENGINE, BUDGET, before, after, None, None,
                                         round(before - after, 2), label, near, "e5", "x", rank, "[]"))

    def _rows(self, game_id: str) -> dict[int, dict]:
        return {r["ply"]: r for r in db.query("SELECT * FROM judgements WHERE game_id=?", (game_id,))}

    def test_stored_book_inaccuracy_becomes_ok_and_rerun_changes_nothing(self):
        self._put(self.game_id, 2, -0.3, -0.81, "inaccuracy", 1)   # 1...d5: book, 0.51 → ok
        self._put(self.game_id, 4, -0.1, -0.5, "ok", 1)            # 2...Qxd5: book, 0.4 near threshold → outside it
        self._put(self.game_id, 6, -0.2, -1.4, "mistake", 0)       # 3...Qa5: book but 1.2 → stays a mistake
        self._put(self.game_id, 7, 0.4, -0.2, "inaccuracy", 0)     # 4.Qh5: not book → unchanged
        self._put(self.game_id, 8, -0.2, -0.75, "inaccuracy", 0)   # 4...Nf6: outside the book → unchanged
        self._put(self.fen_game_id, 1, -0.3, -0.81, "inaccuracy", 1)   # 1...d5 in the [FEN] game → unchanged
        summary = rejudge.rejudge_book()
        self.assertEqual(summary["changed"], 2)
        rows = self._rows(self.game_id)
        self.assertEqual((rows[2]["label"], rows[2]["near_threshold"]), ("ok", 0))
        self.assertEqual(rows[2]["drop"], 0.51)
        self.assertEqual((rows[4]["label"], rows[4]["near_threshold"]), ("ok", 0))
        self.assertEqual(rows[6]["label"], "mistake")
        self.assertEqual(rows[7]["label"], "inaccuracy")
        self.assertEqual(rows[8]["label"], "inaccuracy")
        self.assertEqual(self._rows(self.fen_game_id)[1]["label"], "inaccuracy")
        again = rejudge.rejudge_book()
        self.assertEqual(again["changed"], 0)
        self.assertEqual(self._rows(self.game_id), rows)

    def test_no_rows_is_cheap(self):
        self.assertEqual(rejudge.rejudge_book(),
                         {"games": 0, "rows": 0, "book": 0, "changed": 0, "skipped": False})
        self.assertEqual(db.meta_get(rejudge.BOOK_REJUDGE_KEY), rejudge.book_rejudge_marker(book.get_book()))

    def test_marker_skips_the_pass_until_the_book_changes(self):
        """The first run fixes rows and leaves a marker; with the same marker games are not replayed; a new book version runs it again."""
        self._put(self.game_id, 2, -0.3, -0.81, "inaccuracy", 1)   # book move → ok
        self._put(self.game_id, 7, 0.4, -0.2, "inaccuracy", 0)     # outside the book → unchanged
        first = rejudge.rejudge_book()
        self.assertEqual((first["changed"], first["skipped"]), (1, False))
        real = book.get_book()
        self.assertTrue(real.digest)
        self.assertEqual(db.meta_get(rejudge.BOOK_REJUDGE_KEY), f"{rejudge.BOOK_REJUDGE_VERSION}:{real.digest}")

        # Even if an old-rule row appears after the marker (for the test), the same book neither reads nor replays.
        self._put(self.game_id, 2, -0.3, -0.81, "inaccuracy", 1)
        with mock.patch.object(rejudge, "fetch_game_row", side_effect=AssertionError("replayed")), \
                mock.patch.object(rejudge, "replay_plies", side_effect=AssertionError("replayed")):
            second = rejudge.rejudge_book()
        self.assertEqual(second, {"games": 0, "rows": 0, "book": 0, "changed": 0, "skipped": True})
        self.assertEqual(self._rows(self.game_id)[2]["label"], "inaccuracy")

        # A changed index (another book version) runs it again.
        book.set_book_for_tests(book.Book(real.positions, real.max_ply, lines=real.lines, digest="other-index"))
        try:
            third = rejudge.rejudge_book()
        finally:
            book.set_book_for_tests(None)
        self.assertEqual((third["changed"], third["skipped"]), (1, False))
        self.assertEqual(self._rows(self.game_id)[2]["label"], "ok")
        self.assertEqual(db.meta_get(rejudge.BOOK_REJUDGE_KEY), f"{rejudge.BOOK_REJUDGE_VERSION}:other-index")

    def test_index_digest_is_the_index_file_hash(self):
        import hashlib
        loaded = book.load_book(book.data_dir())
        raw = (book.data_dir() / book.INDEX_FILE).read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(loaded.digest, hashlib.sha256(raw).hexdigest())

    def test_startup_runs_it_and_the_judgements_api_carries_book(self):
        """The startup rejudge runs and the judgement list carries `book`."""
        set_my_color(self.game_id, "black")
        self._put(self.game_id, 1, 0.3, 0.3, "ok", 0, rank=1)      # the engine's top move
        self._put(self.game_id, 2, -0.3, -0.81, "inaccuracy", 1)   # my (black) book move
        self._put(self.game_id, 7, 0.4, -0.2, "inaccuracy", 0)     # opponent's move outside the book
        self._put(self.game_id, 8, -0.2, -0.75, "inaccuracy", 0)   # my move outside the book
        with patch_engines(FakeEngines()):
            with TestClient(create_app(get_settings()), base_url=BASE_URL) as client:
                listed = client.get(f"/api/games/{self.game_id}/judgements").json()
                games = client.get("/api/games").json()
        by_ply = {row["ply"]: row for row in listed}
        self.assertEqual((by_ply[2]["label"], by_ply[2]["book"]), ("ok", SCANDI))
        self.assertEqual(by_ply[1]["book"], {"eco": "B00", "name": "King's Pawn Game"})
        self.assertEqual((by_ply[7]["label"], by_ply[7]["book"]), ("inaccuracy", None))
        self.assertEqual((by_ply[8]["label"], by_ply[8]["book"]), ("inaccuracy", None))
        # `played_rank` rides along so the screen can count best moves.
        self.assertEqual([by_ply[p]["played_rank"] for p in (1, 2)], [1, 3])
        self.assertEqual(by_ply[2]["best_san"], "e5")
        item = next(g for g in games["items"] if g["id"] == self.game_id)
        self.assertIsNone(item["analysis"]["accuracy"])            # only some plies are judged


class JudgementsBookRunTest(unittest.TestCase):
    """`/judgements` marks only the run of book moves from the start; the book rule still judges a later book move."""

    def setUp(self) -> None:
        fresh_settings()
        book.set_book_for_tests(None)
        samples = Path(__file__).resolve().parents[2] / "docs" / "samples"
        self.game_id = import_pgn((samples / "tal_larsen_1965_g10.pgn").read_text(encoding="utf-8")).id

    def test_a_move_back_in_the_book_after_leaving_it_has_no_book_mark(self):
        with db.write() as conn:
            for ply, label in ((10, "ok"), (11, "ok"), (14, "inaccuracy")):
                conn.execute(JUDGEMENT_SQL, (self.game_id, ply, ENGINE, BUDGET, 0.2, -0.31 if ply == 14 else 0.1,
                                             None, None, 0.51 if ply == 14 else 0.1, label, 1 if ply == 14 else 0,
                                             "e5", "x", 3, "[]"))
        with patch_engines(FakeEngines()):
            with TestClient(create_app(get_settings()), base_url=BASE_URL) as client:
                listed = client.get(f"/api/games/{self.game_id}/judgements").json()
        by_ply = {row["ply"]: row for row in listed}
        self.assertIsNotNone(by_ply[10]["book"])                    # 5...d6
        self.assertIsNone(by_ply[11]["book"])                       # 6.Be3, out of the data
        # 7...Be7 is a book position again: the startup rejudge applies the book rule, the mark stays off.
        self.assertEqual((by_ply[14]["label"], by_ply[14]["book"]), ("ok", None))


if __name__ == "__main__":
    unittest.main()

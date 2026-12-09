"""The opening family of games whose source names none: pasted PGNs, Chess.com games without `ECOUrl`, Lichess games
without an opening, and the startup pass for stored games. Book data is the repo's `shared/openings`. No network,
engine or `data/tutor.db`.
"""
from __future__ import annotations

import io
import unittest
from pathlib import Path
from unittest import mock

from tests.api_harness import BASE_URL, FakeEngines, fresh_settings, patch_engines  # noqa: I001
from tests.import_fakes import chesscom_game, lichess_game
from tests.pgn_samples import OPERA, OPERA_TAGS

import chess
import chess.pgn
from fastapi.testclient import TestClient

from chess_tutor import db
from chess_tutor.analysis import book
from chess_tutor.api.app import create_app
from chess_tutor.importers import chesscom_local, import_pgn, lichess_api, openings, parse_pgn
from chess_tutor.settings import get_settings

SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "samples"

ENDGAME = "8/5k2/8/8/8/8/3R4/3K4 w - - 0 1"


def _fen_pgn(*tags: str) -> str:
    """A game from a FEN (no book), with the extra `tags` lines."""
    head = "\n".join(['[White "a"]', '[Black "b"]', '[Result "1-0"]', '[SetUp "1"]', f'[FEN "{ENDGAME}"]', *tags])
    return head + "\n\n1. Rd7+ Ke6 1-0\n"


def _family_of_rows() -> dict[str, str | None]:
    return {r["id"]: r["opening_family"] for r in db.query("SELECT id, opening_family FROM games")}


class DerivedFamilyTest(unittest.TestCase):
    def setUp(self) -> None:
        book.set_book_for_tests(None)

    def test_pasted_sample_gets_the_family_of_its_book_line(self):
        game = parse_pgn((SAMPLES / "tal_larsen_1965_g10.pgn").read_text(encoding="utf-8"))
        self.assertEqual(game.opening_family, "Sicilian Defense")
        self.assertEqual(game.opening_name, "Sicilian Defense: Scheveningen Variation")

    def test_untagged_game_gets_the_family_from_its_moves(self):
        self.assertEqual(parse_pgn(OPERA_TAGS + OPERA).opening_family, "Philidor Defense")

    def test_book_comes_before_the_opening_tag(self):
        tagged = OPERA_TAGS.replace('[Result', '[Opening "Some Other Name: Line"]\n[Result') + OPERA
        self.assertEqual(parse_pgn(tagged).opening_family, "Philidor Defense")

    def test_without_book_moves_the_tags_decide(self):
        self.assertEqual(parse_pgn(_fen_pgn('[Opening "Ruy Lopez: Closed"]', '[ECO "B82"]')).opening_family,
                         "Ruy Lopez")
        self.assertEqual(parse_pgn(_fen_pgn('[ECO "B82"]')).opening_family, "Sicilian Defense")
        # A code shared by several families names none.
        self.assertEqual(parse_pgn(_fen_pgn('[ECO "A00"]')).opening_family, "")
        self.assertEqual(parse_pgn(_fen_pgn()).opening_family, "")

    def test_chesscom_url_family_is_kept_and_a_game_without_one_gets_the_book_family(self):
        raw = chesscom_game("u1")
        self.assertEqual(chesscom_local.parse_game(raw, me="alice").opening_family, "Bishops Opening Scholars Mate")
        raw.pop("eco")
        # 1.e4 e5 2.Qh5: "King's Pawn Game: Wayward Queen Attack"
        self.assertEqual(chesscom_local.parse_game(raw, me="alice").opening_family, "King's Pawn Game")

    def test_lichess_name_is_kept_and_a_game_without_one_gets_the_book_family(self):
        self.assertEqual(lichess_api.parse_game(lichess_game("abcdEFGH"), me=frozenset()).opening_family,
                         "Bishop's Opening")
        self.assertEqual(lichess_api.parse_game(lichess_game("abcdEFGH", opening=None), me=frozenset()).opening_family,
                         "King's Pawn Game")

    def test_broken_fen_header_falls_back_to_the_tags(self):
        node_game = chess.pgn.read_game(io.StringIO('[Opening "Ruy Lopez"]\n[FEN "bad"]\n[SetUp "1"]\n\n*'))
        self.assertEqual(openings.node_family(node_game), "Ruy Lopez")
        self.assertEqual(openings.node_family(None), "")


class FillOpeningFamiliesTest(unittest.TestCase):
    def setUp(self) -> None:
        fresh_settings()
        book.set_book_for_tests(None)
        self.tal = import_pgn((SAMPLES / "tal_larsen_1965_g10.pgn").read_text(encoding="utf-8")).id
        self.fen = import_pgn(_fen_pgn()).id
        self.kept = import_pgn(OPERA_TAGS + OPERA).id
        # Rows stored before the family was derived.
        with db.write() as conn:
            conn.execute("UPDATE games SET opening_family = '' WHERE id = ?", (self.tal,))
            conn.execute("UPDATE games SET opening_family = NULL WHERE id = ?", (self.fen,))
            conn.execute("UPDATE games SET opening_family = 'Kept' WHERE id = ?", (self.kept,))

    def test_fills_empty_families_once(self):
        summary = openings.fill_opening_families()
        self.assertEqual(summary, {"games": 2, "filled": 1, "skipped": False})
        self.assertEqual(_family_of_rows(), {self.tal: "Sicilian Defense", self.fen: None, self.kept: "Kept"})
        self.assertEqual(db.meta_get(openings.FAMILY_FILL_KEY), openings.family_fill_marker())
        with mock.patch.object(openings, "read_pgn", side_effect=AssertionError("replayed")):
            again = openings.fill_opening_families()
        self.assertEqual(again, {"games": 0, "filled": 0, "skipped": True})

    def test_startup_fills_them_and_the_list_shows_them(self):
        with patch_engines(FakeEngines()):
            with TestClient(create_app(get_settings()), base_url=BASE_URL) as client:
                items = client.get("/api/games").json()["items"]
                facets = client.get("/api/games/facets").json()
        by_id = {item["id"]: item for item in items}
        self.assertEqual(by_id[self.tal]["opening_family"], "Sicilian Defense")
        self.assertEqual(facets["opening_family"].get("Sicilian Defense"), 1)


if __name__ == "__main__":
    unittest.main()

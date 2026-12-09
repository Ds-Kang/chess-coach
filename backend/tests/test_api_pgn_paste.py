"""PGN paste: leading text, comment-only text, several games, unsupported variants. One table row per case: status,
`code`, `message` (and the plies of the imported game). Text before the score is stripped, but a text line mixed
with moves is never stripped; several games import only the first (preview: `test_pgn_paste_parity.py`). Scores are
public classics or hand-made.
"""
from __future__ import annotations

import tests.api_harness  # noqa: F401,I001 - before chess_tutor (temp DB environment)

import unittest
from pathlib import Path
from unittest import mock


from chess_tutor.importers import pgn_paste
from chess_tutor.locales import message
from tests.api_harness import client, fresh_settings
from tests.pgn_samples import BACK_RANK, IMMORTAL, LINE_KINDS, OPERA, OPERA_TAGS

def variant_pgn(variant: str, moves: str, fen: str | None = None) -> str:
    setup = f'[SetUp "1"]\n[FEN "{fen}"]\n' if fen else ""
    return f'[Event "Composed"]\n[Variant "{variant}"]\n{setup}[Result "1-0"]\n\n{moves} 1-0'


ZH_FEN = "4k3/8/8/8/8/8/8/4K3[Qq] w - - 0 1"           # hand-made crazyhouse position (one queen in each hand)
THREE_CHECK_FEN = "4k3/8/8/8/8/8/4P3/4K3 w - - 3+3 0 1"  # hand-made three-check position
BAD_MOVE_GAME = '[Event "Composed"]\n[Result "1-0"]\n\n1. e4 e5 2. Ke3 1-0'   # hand-made illegal move (2. Ke3)

# (name, body, status, message key, message params, plies of the imported game). 200 rows have key None.
ROWS = [
    # 1. Text before the score
    ("prose_before_tags", "Here is my game:\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("prose_before_tags_korean", "제 게임이에요. 봐 주세요!\n\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("prose_two_lines_before_tags", "Here is my game:\nI lost on move 17.\n\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("prose_before_moves_only", "My game from the club:\n" + OPERA, 200, None, {}, 33),
    ("prose_before_tags_crlf_bom", "\ufeffHere is my game:\r\n" + (OPERA_TAGS + OPERA).replace("\n", "\r\n"),
     200, None, {}, 33),
    # CR-only line breaks (old Mac): python-chess splits lines only on `\n`, so without normalising this is `not_pgn`
    ("prose_before_tags_cr_only", "Here is my game:\r" + (OPERA_TAGS + OPERA).replace("\n", "\r"), 200, None, {}, 33),
    ("cr_only", (OPERA_TAGS + OPERA).replace("\n", "\r"), 200, None, {}, 33),
    # A text line mixed with moves is not stripped: dropping `1. e4 e5` would import another game (from 2. Nf3)
    ("mixed_line_keeps_moves", "My game: 1. e4 e5\n" + OPERA.split(" ", 4)[4], 200, None, {}, 33),
    # Without a result marker before the first tag line, the game starts at the tags (not a one-move game made of the
    # e4 in the text); an invalid game after the tags is refused for that reason.
    ("numbered_prose_then_tags", "1. I played e4\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("mixed_prose_then_tags", "I played e4\n\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("mixed_prose_then_bad_tags", "1. I played e4\n" + BAD_MOVE_GAME, 400, "error.pgn_invalid.bad_move",
     {"move_number": 2, "color": "white", "san": "Ke3"}, None),
    ("mixed_prose_then_moveless_tags", "1. I played e4\n" + '[Event "Composed"]\n[Result "1-0"]\n\n1-0', 400,
     "error.pgn_invalid.no_moves", {}, None),
    ("mixed_prose_then_unfinished_tags", "I played e4\n" + '[Event "Composed"]\n[Result "*"]\n\n1. e4 e5 *', 400,
     "error.pgn_invalid.unfinished", {}, None),
    # Whatever the line kind (a move-starting `pgn` line, a comment line before the tags, a `*` bullet), cut at the
    # tags when there is no result marker before the first tag line.
    ("move_first_prose_then_tags", "1. e4 is my favourite opening. Game:\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("san_first_prose_then_tags", "e4 was my first move\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("prose_comment_then_tags", "1. I played e4\n{note}\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("capture_first_prose_then_tags", "Qxf7 lost me the game\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("bullet_prose_then_tags", "* I played e4\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    ("comment_then_tags", "{ a comment }\n\n" + OPERA_TAGS + OPERA, 200, None, {}, 33),
    # With a result marker before the first tag line, that text is the first game (move numbers without dots, unfinished)
    ("untagged_first_game_kept", "1 e4 e5 2 Nf3 Nc6 3 Bb5 a6 1-0\n\n" + IMMORTAL, 200, None, {}, 6),
    ("unfinished_first_game_kept", "1. e4 e5 *\n\n" + OPERA_TAGS + OPERA, 400, "error.pgn_invalid.unfinished",
     {}, None),
    # Moves without tags are not stripped. Without a result tag, an illegal mainline move made python-chess skip to the
    # trailing `1-0` (the game looked "in progress"); the illegal move is reported instead.
    ("numbered_prose_then_moves", "1. I played e4\n" + OPERA, 400, "error.pgn_invalid.bad_move",
     {"move_number": 1, "color": "black", "san": "e4"}, None),
    ("moves_only_bad_move", "1. e4 e5 2. Ke3 1-0", 400, "error.pgn_invalid.bad_move",
     {"move_number": 2, "color": "white", "san": "Ke3"}, None),
    # Text with only comments and NAGs
    ("comment_only", "{ just a comment }", 400, "error.pgn_invalid.not_pgn", {}, None),
    ("comment_only_clock", "{ [%clk 0:03:00] }", 400, "error.pgn_invalid.not_pgn", {}, None),
    ("comment_only_multiline", "{ first line\n\nsecond line }", 400, "error.pgn_invalid.not_pgn", {}, None),
    ("nag_only", "$1 $3 !!", 400, "error.pgn_invalid.not_pgn", {}, None),
    ("prose_then_comment_only", "Look at this:\n{ a comment }", 400, "error.pgn_invalid.not_pgn", {}, None),
    # With a result marker it is "a PGN with no moves"
    ("comment_and_result", "{ adjourned } 1-0", 400, "error.pgn_invalid.no_moves", {}, None),
    # 2. Several games: only the first is imported
    ("two_games_first_only", OPERA_TAGS + OPERA + "\n\n" + IMMORTAL, 200, None, {}, 33),
    ("two_games_other_order", IMMORTAL + "\n\n" + OPERA_TAGS + OPERA, 200, None, {}, 45),
    ("prose_then_two_games", "Two games:\n" + IMMORTAL + "\n\n" + OPERA_TAGS + OPERA, 200, None, {}, 45),
    # 3. Unsupported variants
    ("variant_crazyhouse_fen", variant_pgn("Crazyhouse", "1. Q@e2", ZH_FEN), 400, "error.pgn_invalid.variant",
     {"variant": "Crazyhouse"}, None),
    ("variant_crazyhouse", variant_pgn("Crazyhouse", "1. e4 d5 2. exd5 Qxd5"), 400, "error.pgn_invalid.variant",
     {"variant": "Crazyhouse"}, None),
    ("variant_crazyhouse_alias", variant_pgn("ZH", "1. e4 d5"), 400, "error.pgn_invalid.variant",
     {"variant": "Crazyhouse"}, None),
    ("variant_three_check_fen", variant_pgn("Three-check", "1. e4", THREE_CHECK_FEN), 400,
     "error.pgn_invalid.variant", {"variant": "Three-check"}, None),
    ("variant_three_check", variant_pgn("3check", "1. e4 e5"), 400, "error.pgn_invalid.variant",
     {"variant": "Three-check"}, None),
    ("variant_unknown_fen", variant_pgn("Foo", "1. Rh8#", BACK_RANK), 400, "error.pgn_invalid.variant",
     {"variant": "Foo"}, None),
    ("variant_unknown", variant_pgn("Foo", "1. e4 e5"), 400, "error.pgn_invalid.variant", {"variant": "Foo"}, None),
    ("variant_unknown_long_name", variant_pgn("x" * 40, "1. e4 e5"), 400, "error.pgn_invalid.variant",
     {"variant": "x" * 30 + "…"}, None),
    # The variant wins even over an unfinished game (fixing and re-pasting would not get it in)
    ("variant_before_unfinished", variant_pgn("Crazyhouse", "1. e4").replace("1-0", "*"), 400,
     "error.pgn_invalid.variant", {"variant": "Crazyhouse"}, None),
    # Variants usually written with a plain FEN are accepted as before (analyzable=0)
    ("ok_chess960", variant_pgn("Chess960", "1. Rh8#", BACK_RANK), 200, None, {}, 1),
    ("ok_atomic", variant_pgn("Atomic", "1. e4 e5"), 200, None, {}, 2),
]


class PgnPasteApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = fresh_settings()

    def test_rows(self) -> None:
        with client(self.settings) as c:
            for name, pgn, status, key, params, plies in ROWS:
                with self.subTest(name):
                    r = c.post("/api/games/import/pgn", json={"pgn": pgn})
                    self.assertEqual(r.status_code, status, (name, r.text))
                    body = r.json()
                    if key is None:
                        self.assertEqual(body["plies"], plies, name)
                        continue
                    self.assertEqual(body["code"], "pgn_invalid", name)
                    self.assertEqual(body["message"], message(key, **params), name)

    def test_sample_games_import(self) -> None:
        """`docs/samples/*.pgn` (public games offered in the README) stay importable."""
        samples = Path(__file__).resolve().parents[2] / "docs" / "samples"
        expected = {"tal_larsen_1965_g10.pgn": 73, "carlsen_rapport_world_blitz_2023.pgn": 113}
        with client(self.settings) as c:
            for name, plies in expected.items():
                with self.subTest(name):
                    r = c.post("/api/games/import/pgn", json={"pgn": (samples / name).read_text(encoding="utf-8")})
                    self.assertEqual((r.status_code, r.json().get("plies")), (200, plies), r.text)

    def test_prose_is_not_part_of_the_game_id(self) -> None:
        """A game with its text stripped is the same row as the same game pasted without text (same `source_id`)."""
        with client(self.settings) as c:
            plain = c.post("/api/games/import/pgn", json={"pgn": OPERA_TAGS + OPERA}).json()
            prose = c.post("/api/games/import/pgn", json={"pgn": "Here is my game:\n" + OPERA_TAGS + OPERA}).json()
            self.assertEqual(prose["game_id"], plain["game_id"])

    def test_line_endings_are_not_part_of_the_game_id(self) -> None:
        """The same game pasted with CR-only or CRLF is one row too (normalised like `_dedup_text`; `source_id` unchanged)."""
        lf = OPERA_TAGS + OPERA
        with client(self.settings) as c:
            ids = {name: c.post("/api/games/import/pgn", json={"pgn": text}).json()["game_id"]
                   for name, text in (("lf", lf), ("crlf", lf.replace("\n", "\r\n")), ("cr", lf.replace("\n", "\r")),
                                      ("cr_prose", "Here is my game:\r" + lf.replace("\n", "\r")))}
            self.assertEqual(set(ids.values()), {ids["lf"]}, ids)
        # A body without leading text keeps its pre-normalisation id (ids stored earlier still match)
        self.assertEqual(pgn_paste.parse_pgn(lf.replace("\n", "\r\n")).source_id, pgn_paste.parse_pgn(lf).source_id)

    def test_variant_message_names_it(self) -> None:
        self.assertEqual(message("error.pgn_invalid.variant", variant="Crazyhouse"),
                         "Crazyhouse 변형 체스 기보는 가져올 수 없어요. 이 앱이 다루지 못하는 변형이에요.")

    def test_no_raw_exception_text(self) -> None:
        """An unexpected `ValueError` on this path gives the "could not read it" message, not an English sentence, and not
        "unsupported variant" in a supported one (Atomic). Both places: `parse_pgn` and the route (`import_pgn_response`)."""
        boom = ValueError("invalid character in position part of fen: 'xyz'")
        with client(self.settings) as c:
            cases = [
                ("parser_standard", "chess_tutor.importers.pgn_paste.plies_from_node", OPERA_TAGS + OPERA,
                 message("error.pgn_invalid.empty")),
                ("parser_supported_variant", "chess_tutor.importers.pgn_paste.plies_from_node",
                 variant_pgn("Atomic", "1. e4 e5"), message("error.pgn_invalid.empty")),
                ("route", "chess_tutor.api.games.import_pgn_response", OPERA_TAGS + OPERA,
                 message("error.pgn_invalid.empty")),
            ]
            for name, target, pgn, want in cases:
                with self.subTest(name), mock.patch(target, side_effect=boom), \
                        self.assertLogs(level="WARNING"):
                    r = c.post("/api/games/import/pgn", json={"pgn": pgn})
                    self.assertEqual(r.status_code, 400)
                    self.assertEqual(r.json()["code"], "pgn_invalid")
                    self.assertEqual(r.json()["message"], want)
                    self.assertNotIn("fen", r.text)

    def test_line_kinds(self) -> None:
        """Line kinds that decide leading text; the frontend (`lib/pgnPaste.ts`) matches the same table (`test_pgn_paste_parity.py`)."""
        for line, kind in LINE_KINDS:
            with self.subTest(line=line):
                self.assertEqual(pgn_paste.pgn_line_kind(line), kind)


if __name__ == "__main__":
    unittest.main()

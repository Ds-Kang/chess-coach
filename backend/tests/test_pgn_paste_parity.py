"""Does the PGN paste preview (frontend `lib/pgnPaste.ts`) read the same game as the server (`importers/pgn_paste.py`)?

`ts_harness.mjs` runs the real TS; skipped without node or `frontend/node_modules/chess.js`. Compared: line kinds, leading-prose
stripping, the first game (plies, final position, side to move) and the number of games. Scores are public classics
(1858 Opera Game, 1851 Immortal Game) and hand-made positions."""
from __future__ import annotations

import io
import unittest

import chess.pgn

from chess_tutor.importers import pgn_paste
from tests.pgn_samples import BACK_RANK, IMMORTAL, LINE_KINDS, OPERA, OPERA_TAGS
from tests.ts_bridge import CHESS_JS, run_harness

IMMORTAL_MOVES = IMMORTAL.split("\n\n", 1)[1]
ANNOTATED = ('[Event "Paris"]\n[White "Morphy"]\n[Black "Allies"]\n[Result "1-0"]\n\n'
             "1. e4 { [%eval 0.2] [%clk 0:03:00] } 1... e5 2. Nf3 d6 3. d4 Bg4?! { Inaccuracy. } ( 3... exd4 4. Nxd4 ) "
             "4. dxe5 $1 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 8. Nc3 c6 9. Bg5 b5?? 10. Nxb5 cxb5 "
             "11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 15. Bxd7+ Nxd7 16. Qb8+! Nxb8 17. Rd8# 1-0")
COMMENT_WITH_BLANK_LINE = (OPERA_TAGS + "1. e4 { a long note\n\nthat goes on } 1... e5 "
                           + OPERA.split(" ", 3)[3])

# (name, pasted text, games recognised, does the preview read the same first game as the server)
CASES = [
    ("plain", OPERA_TAGS + OPERA, 1, True),
    ("moves_only", OPERA, 1, True),
    ("prose_before_tags", "Here is my game:\n" + OPERA_TAGS + OPERA, 1, True),
    ("prose_before_tags_korean", "제 게임이에요. 봐 주세요!\n\n" + OPERA_TAGS + OPERA, 1, True),
    ("prose_two_lines", "Here is my game:\nI lost on move 17.\n\n" + OPERA_TAGS + OPERA, 1, True),
    ("prose_before_moves", "My game from the club:\n" + OPERA, 1, True),
    ("prose_crlf_bom", "\ufeffHere is my game:\r\n" + (OPERA_TAGS + OPERA).replace("\n", "\r\n"), 1, True),
    ("annotated", ANNOTATED, 1, True),
    ("comment_spans_blank_line", COMMENT_WITH_BLANK_LINE, 1, True),
    ("blank_line_between_tags", '[Event "Paris"]\n\n[White "Morphy"]\n[Result "1-0"]\n\n' + OPERA, 1, True),
    ("fen_start", f'[Event "Composed"]\n[SetUp "1"]\n[FEN "{BACK_RANK}"]\n[Result "1-0"]\n\n1. Rh8# 1-0', 1, True),
    ("two_games", OPERA_TAGS + OPERA + "\n\n" + IMMORTAL, 2, True),
    ("two_games_moves_only", OPERA + "\n\n" + IMMORTAL_MOVES, 2, True),
    ("three_games", IMMORTAL + "\n\n" + OPERA_TAGS + OPERA + "\n\n\n" + IMMORTAL, 3, True),
    ("prose_then_two_games", "Two games:\n" + IMMORTAL + "\n\n" + OPERA_TAGS + OPERA, 2, True),
    ("trailing_remark", OPERA_TAGS + OPERA + "\n\nThanks for looking!", 1, True),
    ("trailing_mixed_remark", OPERA_TAGS + OPERA + "\n\n이 판은 Qxf7 때문에 졌어요", 1, True),
    # A prose line with moves mixed in is stripped by neither side. python-chess skips unknown characters, chess.js
    # rejects it, so only the preview is missing.
    ("mixed_line_first", "My game: 1. e4 e5\n" + OPERA.split(" ", 4)[4], 1, False),
    # A chunk of only comments / NAGs is not a game. If the first chunk is like that, the server reads it as the first
    # game and rejects it, so it is 0 games even with games after it (a tagged game after it is cut at the tags).
    ("comment_only", "{ just a comment }", 0, True),
    ("comment_only_multiline", "{ first line\n\nsecond line }", 0, True),
    ("comment_only_clock", "{ [%clk 0:03:00] }", 0, True),
    ("prose_then_comment_only", "Look at this:\n{ a comment }", 0, True),
    ("comment_then_game", "{ a comment }\n\n" + OPERA_TAGS + OPERA, 1, True),
    ("comment_then_moves", "{ a comment }\n\n" + OPERA, 0, True),
    ("game_then_comment", OPERA_TAGS + OPERA + "\n\n{ trailing comment }", 1, True),
    ("game_comment_game", OPERA_TAGS + OPERA + "\n\n{ note }\n\n" + IMMORTAL, 2, True),
    ("comment_and_result", "{ adjourned } 1-0", 1, True),
    # Without a result marker before the first tag line, cut at the tags; with one, that text is the first game.
    # Moves without tags are not stripped.
    ("numbered_prose_then_tags", "1. I played e4\n" + OPERA_TAGS + OPERA, 1, True),
    ("mixed_prose_then_tags", "I played e4\n\n" + OPERA_TAGS + OPERA, 1, True),
    ("move_first_prose_then_tags", "1. e4 is my favourite opening. Game:\n" + OPERA_TAGS + OPERA, 1, True),
    ("san_first_prose_then_tags", "e4 was my first move\n" + OPERA_TAGS + OPERA, 1, True),
    ("prose_comment_then_tags", "1. I played e4\n{note}\n" + OPERA_TAGS + OPERA, 1, True),
    ("capture_first_prose_then_tags", "Qxf7 lost me the game\n" + OPERA_TAGS + OPERA, 1, True),
    ("bullet_prose_then_tags", "* I played e4\n" + OPERA_TAGS + OPERA, 1, True),
    # chess.js cannot read move numbers without a dot, so only the preview board is missing (the server accepts the
    # first game)
    ("untagged_first_game_kept", "1 e4 e5 2 Nf3 Nc6 3 Bb5 a6 1-0\n\n" + IMMORTAL, 2, False),
    ("unfinished_first_game_kept", "1. e4 e5 *\n\n" + OPERA_TAGS + OPERA, 2, True),
    ("numbered_prose_then_moves", "1. I played e4\n" + OPERA, 1, False),
    ("not_pgn", "hello world", 0, True),
    # CR-only line breaks, a BOM before a middle game, a % line between tags (python-chess skips it)
    ("prose_cr_only", "Here is my game:\r" + (OPERA_TAGS + OPERA).replace("\n", "\r"), 1, True),
    ("bom_before_second_game", OPERA_TAGS + OPERA + "\n\n\ufeff" + IMMORTAL, 2, True),
    ("percent_line_between_tags", '[Event "Paris"]\n% escaped line\n[Result "1-0"]\n\n' + OPERA, 1, True),
]


def _server_first_game(text: str) -> tuple[int, str | None]:
    """The first game the server reads (plies, final placement / side to move), after stripping leading prose."""
    game = chess.pgn.read_game(io.StringIO(pgn_paste.paste_body(text)))
    if game is None:
        return 0, None
    board = game.board()
    n = 0
    for move in game.mainline_moves():
        board.push(move)
        n += 1
    return n, (" ".join(board.fen().split()[:2]) if n else None)


def _norm(text: str) -> str:
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


class PgnPastePreviewParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not CHESS_JS.exists():
            raise unittest.SkipTest("frontend/node_modules/chess.js 가 없다(npm install 안 한 체크아웃)")
        calls = []
        for name, text, _games, _same in CASES:
            calls.append({"id": f"preview:{name}", "module": "lib/pgnPaste.ts", "fn": "pgnPastePreview",
                          "args": [text]})
            calls.append({"id": f"skip:{name}", "module": "lib/pgnPaste.ts", "fn": "skipLeadingProse", "args": [text]})
        for i, (line, _kind) in enumerate(LINE_KINDS):
            calls.append({"id": f"kind:{i}", "module": "lib/pgnPaste.ts", "fn": "pgnLineKind", "args": [line]})
        cls.out = run_harness(calls)

    def _got(self, cid: str):
        got = self.out[cid]
        if isinstance(got, dict) and "error" in got:
            self.fail(got["error"])
        return got

    def test_line_kinds(self) -> None:
        for i, (line, kind) in enumerate(LINE_KINDS):
            with self.subTest(line=line):
                self.assertEqual(self._got(f"kind:{i}"), kind)
                self.assertEqual(pgn_paste.pgn_line_kind(line), kind)

    def test_skip_leading_prose(self) -> None:
        for name, text, _games, _same in CASES:
            with self.subTest(name):
                self.assertEqual(_norm(self._got(f"skip:{name}")), _norm(pgn_paste.paste_body(text)))

    def test_preview_reads_the_server_first_game(self) -> None:
        for name, text, games, same in CASES:
            with self.subTest(name):
                got = self._got(f"preview:{name}")
                self.assertEqual(got["games"], games)
                plies, fen = _server_first_game(text)
                if same:
                    self.assertEqual(got["plies"], plies)
                    self.assertEqual(" ".join(got["fen"].split()[:2]) if got["fen"] else None, fen)
                else:
                    self.assertEqual((got["plies"], got["fen"]), (0, None))
                    self.assertGreater(plies, 0)

    def test_zero_games_means_the_server_rejects(self) -> None:
        """A preview of 0 games means the server also rejects it as no game (`not_pgn`); 1 or more is never `not_pgn`."""
        for name, text, games, _same in CASES:
            with self.subTest(name):
                try:
                    pgn_paste.parse_pgn(text)
                    key = None
                except pgn_paste.PgnError as exc:
                    key = exc.key
                self.assertEqual(self._got(f"preview:{name}")["games"] == 0, key == "error.pgn_invalid.not_pgn")

    def test_multi_game_previews_the_first(self) -> None:
        """Several games preview the first one (chess.js would reject the whole paste)."""
        got = self._got("preview:two_games")
        self.assertEqual((got["games"], got["plies"]), (2, 33))
        got = self._got("preview:three_games")
        self.assertEqual((got["games"], got["plies"]), (3, 45))


if __name__ == "__main__":
    unittest.main()

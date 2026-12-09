"""API input validation: a wrong value is named by that value's error code, before a missing one. One table row per
case: status, `code`, `message`. Covers bad `kind`/`time_class`/`scope`, text that is not PGN, an unreadable or
king-less `[FEN]`, and that valid input still passes. Positions are hand-made or a public classic.
"""
from __future__ import annotations

import tests.api_harness  # noqa: F401,I001 - before chess_tutor (temp DB environment)

import unittest


from chess_tutor.locales import message
from tests.api_harness import client, fresh_settings

OPERA = ("1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 8. Nc3 c6 9. Bg5 b5 "
         "10. Nxb5 cxb5 11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 15. Bxd7+ Nxd7 16. Qb8+ Nxb8 "
         "17. Rd8# 1-0")

ANNOTATED = ('[Event "Paris"]\n[White "Morphy"]\n[Black "Allies"]\n[Result "1-0"]\n\n'
             "1. e4 { [%clk 0:03:00] } 1... e5 2. Nf3 d6 3. d4 Bg4?! { Inaccuracy. } ( 3... exd4 4. Nxd4 ) "
             "4. dxe5 $1 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 8. Nc3 c6 9. Bg5 b5?? 10. Nxb5 cxb5 "
             "11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 15. Bxd7+ Nxd7 16. Qb8+! Nxb8 17. Rd8# 1-0")


def fen_pgn(fen: str, moves: str, result: str = "1-0") -> str:
    return f'[Event "Composed"]\n[SetUp "1"]\n[FEN "{fen}"]\n[Result "{result}"]\n\n{moves} {result}'


BACK_RANK = "k7/8/1K6/8/8/8/8/7R w - - 0 1"

# (name, path, query, status, code, message key, detail); a detail of `...` is not checked. 200 rows have code and key
# None.
STYLE_ROWS = [
    ("examples_unknown_kind", "/api/style/examples", {"kind": "zzz"}, 400, "bad_kind", "error.bad_kind", "zzz"),
    ("status_unknown_time_class", "/api/style/status", {"time_class": "hyper"}, 400, "bad_time_class",
     "error.bad_time_class", "hyper"),
    # More of the same kind: a wrong value that was sent must be reported, not the missing time class
    ("examples_unknown_scope", "/api/style/examples", {"scope": "zzz"}, 400, "bad_scope", "error.bad_scope", "zzz"),
    ("examples_kind_before_scope", "/api/style/examples", {"time_class": "rapid", "kind": "zzz", "scope": "zzz"},
     400, "bad_kind", "error.bad_kind", "zzz"),
    # Both sent and both wrong: the time class comes first, in URL order
    ("examples_both_unknown", "/api/style/examples", {"time_class": "zzz", "kind": "zzz"}, 400, "bad_time_class",
     "error.bad_time_class", "zzz"),
    # Missing values are reported (no detail)
    ("examples_nothing", "/api/style/examples", {}, 400, "bad_time_class", "error.bad_time_class", None),
    ("examples_kind_only", "/api/style/examples", {"kind": "hang"}, 400, "bad_time_class",
     "error.bad_time_class", None),
    ("examples_missing_kind", "/api/style/examples", {"time_class": "rapid"}, 400, "bad_kind",
     "error.bad_kind", None),
    ("status_empty_time_class", "/api/style/status", {"time_class": ""}, 400, "bad_time_class",
     "error.bad_time_class", ""),
    ("status_no_time_class", "/api/style/status", {}, 200, None, None, ...),
    ("status_known_time_class", "/api/style/status", {"time_class": " Rapid "}, 200, None, None, ...),
    ("examples_ok", "/api/style/examples", {"time_class": "rapid", "kind": "hang"}, 200, None, None, ...),
    ("report_unknown_time_class", "/api/style/report", {"time_class": "hyper"}, 400, "bad_time_class",
     "error.bad_time_class", "hyper"),
    ("deep_status_unknown_time_class", "/api/style/deep/status", {"time_class": "hyper"}, 400, "bad_time_class",
     "error.bad_time_class", "hyper"),
    ("deep_report_unknown_time_class", "/api/style/deep/report", {"time_class": "hyper"}, 400, "bad_time_class",
     "error.bad_time_class", "hyper"),
]

PGN_ROWS = [
    # Text that is not PGN
    ("not_pgn_words", "hello world", 400, "error.pgn_invalid.not_pgn"),
    ("not_pgn_korean", "체스 게임 봐 주세요", 400, "error.pgn_invalid.not_pgn"),
    ("not_pgn_game_url", "https://lichess.org/AbCdEfGh", 400, "error.pgn_invalid.not_pgn"),
    ("not_pgn_fen_line", BACK_RANK, 400, "error.pgn_invalid.not_pgn"),
    ("not_pgn_punctuation_only", "what?!", 400, "error.pgn_invalid.not_pgn"),
    # An unusable [FEN]
    ("bad_fen_garbage", fen_pgn("garbage fen", "1. e4"), 400, "error.pgn_invalid.bad_fen"),
    ("bad_fen_garbage_no_result_tag", '[SetUp "1"]\n[FEN "garbage fen"]\n\n1. e4 1-0', 400,
     "error.pgn_invalid.bad_fen"),
    ("bad_fen_no_kings", fen_pgn("8/8/8/8/8/8/4P3/8 w - - 0 1", "1. e4"), 400, "error.pgn_invalid.bad_fen"),
    ("bad_fen_pawn_on_back_rank", fen_pgn("P3k3/8/8/8/8/8/8/4K3 w - - 0 1", "1. Kd2"), 400,
     "error.pgn_invalid.bad_fen"),
    ("bad_fen_side_not_to_move_in_check", fen_pgn("4k2R/8/8/8/8/8/8/4K3 w - - 0 1", "1. Kd2"), 400,
     "error.pgn_invalid.bad_fen"),
    ("unfinished_result_star", '[Result "*"]\n\n1. e4 e5 *', 400, "error.pgn_invalid.unfinished"),
    ("unfinished_moves_without_result", "1. e4 e5 2. Nf3", 400, "error.pgn_invalid.unfinished"),
    ("unfinished_headers_only", '[Event "x"]\n[White "a"]\n[Black "b"]', 400, "error.pgn_invalid.unfinished"),
    ("no_moves_result_only", "1-0", 400, "error.pgn_invalid.no_moves"),
    ("no_moves_comment_and_result", "{ adjourned } 1-0", 400, "error.pgn_invalid.no_moves"),
    ("blank", "  \n ", 400, "error.pgn_invalid.empty"),
    # Valid input is accepted
    ("ok_moves_only", OPERA, 200, None),
    ("ok_annotated", ANNOTATED, 200, None),
    ("ok_fen_start", fen_pgn(BACK_RANK, "1. Rh8#"), 200, None),
    ("ok_fen_start_black", fen_pgn("7K/8/6k1/8/8/8/8/r7 b - - 0 30", "30... Ra8#", "0-1"), 200, None),
    ("ok_fen_loose_castling_rights", fen_pgn(BACK_RANK.replace(" w - -", " w KQkq -"), "1. Rh8#"), 200, None),
]


class ApiValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = fresh_settings()

    def _check(self, name: str, r, status: int, code: str | None, key: str | None, detail=...) -> None:
        with self.subTest(name):
            self.assertEqual(r.status_code, status, (name, r.text))
            if code is None:
                return
            body = r.json()
            self.assertEqual(body["code"], code, name)
            self.assertEqual(body["message"], message(key), name)
            if detail is not ...:
                self.assertEqual(body.get("detail"), detail, name)

    def test_style_parameters(self) -> None:
        with client(self.settings) as c:
            for name, path, params, status, code, key, detail in STYLE_ROWS:
                self._check(name, c.get(path, params=params), status, code, key, detail)
            # Starting a deep analysis (parameters in the body) uses the same validator
            r = c.post("/api/style/deep", json={"time_class": "hyper", "games": 50})
            self._check("deep_start_unknown_time_class", r, 400, "bad_time_class", "error.bad_time_class", "hyper")

    def test_pgn_paste(self) -> None:
        with client(self.settings) as c:
            for name, pgn, status, key in PGN_ROWS:
                r = c.post("/api/games/import/pgn", json={"pgn": pgn})
                self._check(name, r, status, "pgn_invalid" if key else None, key)

    def test_rejected_fen_is_not_stored(self) -> None:
        """A game whose FEN has no kings is refused and nothing is written."""
        with client(self.settings) as c:
            before = c.get("/api/games").json()["items"]
            r = c.post("/api/games/import/pgn", json={"pgn": fen_pgn("8/8/8/8/8/8/4P3/8 w - - 0 1", "1. e4")})
            self.assertEqual(r.status_code, 400)
            self.assertEqual(c.get("/api/games").json()["items"], before)


if __name__ == "__main__":
    unittest.main()

"""PGN texts shared by the paste tests (`test_api_pgn_paste`, `test_pgn_paste_parity`): two public classics, a
hand-made position and the table of line kinds."""
from __future__ import annotations

OPERA = ("1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 8. Nc3 c6 9. Bg5 b5 "
         "10. Nxb5 cxb5 11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 15. Bxd7+ Nxd7 16. Qb8+ Nxb8 "
         "17. Rd8# 1-0")                                    # 33 plies
OPERA_TAGS = '[Event "Paris"]\n[White "Morphy"]\n[Black "Allies"]\n[Result "1-0"]\n\n'
IMMORTAL = ('[Event "London"]\n[White "Anderssen"]\n[Black "Kieseritzky"]\n[Result "1-0"]\n\n'
            "1. e4 e5 2. f4 exf4 3. Bc4 Qh4+ 4. Kf1 b5 5. Bxb5 Nf6 6. Nf3 Qh6 7. d3 Nh5 8. Nh4 Qg5 9. Nf5 c6 "
            "10. g4 Nf6 11. Rg1 cxb5 12. h4 Qg6 13. h5 Qg5 14. Qf3 Ng8 15. Bxf4 Qf6 16. Nc3 Bc5 17. Nd5 Qxb2 "
            "18. Bd6 Bxg1 19. e5 Qxa1+ 20. Ke2 Na6 21. Nxg7+ Kd8 22. Qf6+ Nxf6 23. Be7# 1-0")   # 45 plies
BACK_RANK = "k7/8/1K6/8/8/8/8/7R w - - 0 1"              # hand-made back-rank mate (1. Rh8#)


LINE_KINDS = [
    ("", "blank"), ("   ", "blank"),
    ("Here is my game:", "prose"), ("제 게임이에요. 봐 주세요!", "prose"), ("I lost on move 17.", "prose"),
    ("Game vs abc123 (rapid)", "prose"), ("Qxf7이 실수였어요", "prose"), ("*important*", "prose"),
    ("what?!", "prose"), ("Played on 2024-01-05", "prose"),
    ('[Event "Paris"]', "pgn"), ("\ufeff[Event \"x\"]", "pgn"), ("{ comment }", "pgn"),
    ("1. e4 e5", "pgn"), ("1.e4 e5", "pgn"), ("1... e5", "pgn"), ("e4 e5 Nf3", "pgn"), ("O-O-O+", "pgn"),
    ("1-0", "pgn"), ("(3... exd4)", "pgn"), ("12. exd8=Q+", "pgn"),
    ("My game: 1. e4 e5", "mixed"), ("이 판은 Qxf7 때문에 졌어요", "mixed"), ("Note { see }", "mixed"),
    ("It ended 1-0", "mixed"),
]

# Sample games

Public games to try the app without an account: paste one on the Games page (**Paste PGN**). Move lists and headers
only; game scores are facts, and no annotations are copied.

| File | Game | Source |
|---|---|---|
| `tal_larsen_1965_g10.pgn` | Tal – Larsen, Candidates semifinal, Bled 1965, game 10, 1-0 (the 16.Nd5 sacrifice), 73 plies | [mark-weeks.com](https://www.mark-weeks.com/aboutcom/aa05e21.htm), [chessgames.com](https://www.chessgames.com/perl/chessgame?gid=1139729) |
| `carlsen_rapport_world_blitz_2023.pgn` | Carlsen – Rapport, FIDE World Blitz 2023, Samarkand, round 19, 1-0, 113 plies | [Lichess broadcast](https://lichess.org/broadcast/2023-fide-world-blitz-championship-boards-1-30/round-19/EH0ivYLz/2gLjS2s2) |

`backend/tests/test_api_pgn_paste.py` imports both, so they stay valid.

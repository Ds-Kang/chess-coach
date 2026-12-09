# Corpus invariants

`chess_tutor.dev.invariants` checks rules that must hold for **every analysed game** in a database. Unit tests are
example-based; this tool runs the same rules over a whole real corpus, so a bug that only shows up on some games is
found by a count, not by chance.

## Running it

```
cd backend
python -m chess_tutor.dev.invariants --db <a COPY of the DB> [--sample N] [--json report.json] [--private-out path]
```

- **Read-only.** The file is opened `mode=ro` and copied with the SQLite backup API into a snapshot. Every query, and
  the production code the checker calls, runs on that snapshot.
  - The snapshot lives in a user-private folder: `%LOCALAPPDATA%/chess-tutor/tmp`, or the app data folder's `tmp` on
    other systems, created with mode 0700. It is never in the system temp folder, which on some machines every user
    can read.
  - On exit, including after an error, the checker closes every connection to the snapshot from every thread
    and deletes the folder. `asyncio.to_thread` and `TestClient` open their own connections, and
    `db.track_path` / `db.close_path` close them. This is dev-only: only connections on the snapshot path are
    registered and opened with `check_same_thread=False`, so app connections are unchanged. `close_path` is
    called only when no query is running, because closing a connection mid-query can crash the interpreter.
  - If the folder cannot be deleted, the checker prints its path to stderr.
- **Refusing the live DB.** The checker refuses any `data/tutor.db` by path. It also refuses any path that is the same
  file (another spelling or a hard link) as the live DB in this checkout, the main checkout (when run from a git
  worktree), the data root, or the app data folder.
- **No engine and no LLM.** The checker uses the stored judgement rows, the eval cache, and fact sheets built
  cache-only. If a search is not in the cache, that item is skipped and counted in the `skipped` column. Fact sheets
  whose threat probes are not cached are built without them, so the card then has no threat lines.
- **Match the engine id.** Cache rows are keyed by engine id, which includes the hash size when it is not 256 MB
  (`…/H128`). When you compare a live server with a DB copy, run the server with the same `CHESS_TUTOR_HASH_MB` the
  copy was analysed with, or every lookup misses and you measure fresh searches.
- **No game ids or FENs on stdout or in `--json`.** Examples give the ply, the side (`me` / `opponent`, or a colour when
  the owner is unknown), the scores and the labels.
  - `--private-out` writes the game id of every violation, and the message of any crashed invariant, to a file. The
    file may only go under the repo's `private/`, the user-private app data folder, or the user's own `TEMP`/`TMP`
    folder; the checker refuses any other location.
  - A crash prints only the exception type, because the message may contain a FEN.
  - A DB with no analysed games prints a warning to stderr.
- `--sample N` builds fact sheets for a seeded sample of N judged plies. The other invariants still read every row.
  On a corpus of about 60 games (about 4,000 judgement rows) a full run takes about 60 s, most of it building fact
  sheets.
- `--only G1,S2` runs a subset. The exit code is 1 when a **blocking** invariant has a violation (or crashes), 2 when
  the DB is refused, and 0 otherwise.

## For verifiers

Run it on a fresh DB copy before and after an analysis PR (`--json` both times) and compare the counts.

- A blocking failure is a regression.
- A non-blocking count that goes up needs an explanation in the PR.
- The non-blocking invariants measure known gaps.

## The invariants

Each one is a small function `(Corpus) -> Result` registered with `@invariant(key, name, rationale, blocking=...)`.
Most invariants are computed **independently** of the production code they guard, from the board, the raw cache JSON,
or the rendered text parsed back, because re-running the same code would only check it against itself. G4 is the
deliberate exception: its definition is "the current `judge()` gives the stored row". The card checks reuse the
`llm/verify.py` detectors where they exist, because those read text and compare it with the board.

G1, G3, L1, L2, S1, S2 and the draw-cap part of R3 choose their games from the board alone, through `board_draw_rule`
in `corpus.py`, not through the production game facts (`gamefacts.GameFacts.draw_rule`):

- **Fivefold repetition or the 75-move rule** on the board.
- **A game recorded as a draw** whose final position is a threefold repetition, or whose half-move clock has reached 100.

G1 counts each game where the two rules disagree as `selection: …`.

An unreadable `ok_moves_json` row counts as a violation of G4 and R2. It does not crash them.

| key | name | blocking | meaning |
|---|---|---|---|
| `G1` | final_draw_scored_zero | yes | A game drawn by its last move (stalemate, insufficient material, repetition or the move rules) scores the position after that move 0.0. A claimed draw's label is the drop's own label: no decided softening, best set or book. |
| `G2` | final_mate_scored_ten | yes | The mating move scores +10 for its mover, with `mate_after` 0. |
| `G3` | winning_side_allowed_draw | yes | The opponent's last move claims a draw, and the allowing side's last move with another legal choice (n−1 unless its moves after that were forced) was played at +2 or better. That move let a won game be drawn and is judged against 0.0: its label is at least the label of a drop to 0.0 (the `gamefacts` draw cap). |
| `G4` | rows_match_current_rules | no | Re-running `judge_played` on the cached searches, with the production game facts (`GameFacts.judge_rules`), gives the stored row (label, drop, `score_after`, `near_threshold`, `best_san`, `ok_moves`). This catches rows left stale by a rule change. |
| `G5` | one_row_per_ply | yes | There is exactly one row per ply 1..n for each engine and budget. A pass that was cancelled or failed is skipped, because it keeps the plies it finished by design. |
| `S1` | consecutive_plies_agree | yes | `score_after(k)` = −`score_before(k+1)`, since both are the same position seen from the two sides. At ply n−1 of a game whose last move claimed a draw (chosen from the board), `score_after` is `min(−score_before(n), 0.0)`: the draw cap, counted as `draw-capped pair`. The distribution of gaps is in the details. |
| `S2` | score_matches_cache_pov | yes | Stored scores equal the cached white-POV line turned to the mover's view, computed from the raw `multipv_json`. At ply n−1 before a claimed draw the expected `score_after` is that value capped at 0.0, and inside a draw cap that starts earlier (forced moves) both scores are capped for the capped side (the claim's own before-score excepted). This is the Black-eval-flip class of bug. |
| `S3` | scores_in_range_mate_signed | yes | Scores lie in [−10, 10]. A mate is exactly ±10 with the mate's sign. `drop` = `score_before` − `score_after`. |
| `S4` | wording_matches_side | yes | "my eval X" on a card is the viewer's number, not the opponent's sign. "I am / my opponent is ahead" agrees with that sign. "my / opponent's <piece>" names the right owner (`verify` owner check). |
| `R1` | no_worse_recommendation | yes | A move that the card offers (`best` / `alternatives` lines), or that the fact panel shows as "best", is not worse than the played move. The panel shows the sheet's `engine.recommended`, which R1 reads as-is instead of re-deriving the rule. The comparison depends on the played move: if it ended the game or allowed the claimed draw, it is compared with the result (a claimed draw counts as 0.0); if it is in the MultiPV and its line is a completed-depth line, with its score in the **same** search (0.05 tolerance); otherwise — outside the MultiPV, or a stale line (shallower than MultiPV 1 and not clearly below it, i.e. at least MultiPV 1 − 0.05; without per-line depths, more than 0.05 above it; unclamped `cp / 100` values), which is the previous iteration's value and not evidence — with the after-search (1.0 tolerance), which is reported separately. Alternatives are offered as "also fine", so they may be up to 0.5 below. |
| `R2` | named_moves_legal | yes | `best_san`, every `ok_moves` entry and `played_san` are legal in the position before the move. |
| `R3` | ok_rows_have_small_drop | yes | An `ok` row has a drop below 0.5 unless an explicit exception applies: a decided win that is kept, the engine's first move, the best set, or opening theory. A claimed draw has no exceptions, and neither has the move before it when the draw cap binds (the next row's before-score is below 0.0 for its mover). A row whose move was the engine's first move is never labelled an error, except those two. |
| `C1` | card_board_claims | yes | Board facts stated in the card are true on the board. The checker covers a piece on a square, piece names such as "Rd1", legal moves and material claims (all from `verify`, used directly), plus the material sentence, isolated pawns, and "the X-file with no pawns". |
| `C2` | card_numbers_match_sheet | yes | Card numbers are exact end to end (text = plan = sheet). Every numeric parameter of a line's plan (`card.select`) equals the sheet field it renders, through an explicit map (`cards.SHEET_SOURCES`), or is an integer count (`cards.COUNT_PARAMS`). An unmapped numeric parameter fails, so a new one cannot slip through. Every number in the rendered text is exactly that parameter formatted (`format_pawns` / `format_score` / integer), with no tolerance. The only fixed number is ±5.0, and only in the decided-position sentence (`honesty.winning`). |
| `C3` | card_label_matches_row | no | The card's label for a ply equals the stored row that the move-list and graph badges show. |
| `L1` | terminal_live_eval | yes | For a final position that is over (mate, stalemate or claimed draw), every route reports the game result rather than a raw engine eval. The routes are the eval graph (`mainline-evals`), the live view, the fact sheet and `/judgements`. The live view is the game's `facts.final` from `GET /games/{id}`: the review page reads it and opens no stream there; the FEN-only stream is not a game route. The graph point of ply n−1 before a claimed draw must be the cached eval capped at 0.0 for the side that allowed the draw (`graph_n-1`). All are called in-process (`TestClient`, no lifespan, cache-only engines). |
| `L2` | graph_viewer_pov | yes | Every eval-graph point is the cached eval in the viewer's view, computed from the raw cache JSON. Black games are flipped exactly once. The game-fact points (the final ply of a finished game, ply n−1 before a claimed draw) are L1's and are skipped here. |
| `D1` | deep_rows_current_or_excluded | yes | A game marked as measured at the current `STYLE_DEEP_VERSION` has only current rows, as many as its marker says. The report's games are exactly the current ones, so stale games stay out. |
| `D2` | deep_aggregates_sum_rows | yes | The deep report's games, judged moves, unjudged, failed, errors and per-label counts equal the sums of the current rows. |

**Stale lines (R1).** A node-limited search that stops mid-iteration leaves lower lines with the previous, shallower
iteration's score. Rows written by current code carry per-line depths; older rows do not, so the score rule decides
there. Stale counts therefore depend on the DB state and change as the cache refills.

### C2 sources

The map from a plan parameter to the sheet field it renders. The key is a sentence key, a `<prefix>.*` or `*`:

| plan parameter | sheet field |
|---|---|
| `*.drop` | `engine.judgement.drop` |
| `honesty.*.score`, `honesty.*.mate`, `conclusion.decided.score`, `conclusion.decided.mate` | `engine.judgement.score_before` / `mate_before`, in the viewer's view |
| `threat.gain`, `evidence.threat.gain` | `threats.before_my_move.gain` |
| `threat_after.gain`, `evidence.threat_after.gain` | `threats.after_played.gain` |
| `tail.lose_material.gain`, `tail.net_loss.gain` | `tactics.refutation.gain` |
| `gain.material.gain` | `tactics.missed.gain` |

Integer counts (`COUNT_PARAMS`) are pieces, squares, moves and features-row material. They are not evaluations, and
they must be integers. The material balance is also checked against the board, in C1.

A test fails if any numeric parameter in the golden card corpus is unmapped.

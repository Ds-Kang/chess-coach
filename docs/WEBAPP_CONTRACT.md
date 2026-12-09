# Web app contract

The shapes and rules the backend and the frontend agree on: settled design decisions, performance budgets, the HTTP
API, the SSE streams, the SQLite schema and the fact sheet. A PR that changes one of them updates this file.

---

## 0. Settled Design Decisions

### Engine (implemented · `backend/chess_tutor/analysis/engine_loop.py`)

| Decision | Rationale |
|---|---|
| Run a dedicated `ProactorEventLoop` on a dedicated thread and use async `popen_uci` | With `--reload`, uvicorn picks `SelectorEventLoop` on Windows, and that loop cannot open subprocesses. Owning the loop ourselves makes this irrelevant |
| Do not use `SimpleEngine` | Even wrapped in a thread, cancellation cannot interrupt the thread. Measured: on the async path, cancel 0.41 s → reuse of the same engine 0.23 s |
| Every engine runs **Threads=1** | At the same depth, T8 uses 8.8× the nodes of T1. Parallelism comes from the number of engines. Only T1 is reproducible, hence cacheable. Chat and batch share the cache |
| Pool: 2 chat + 4 batch | 8 cores, 6 engines. Measured: 4 batch engines give 2.4× over serial |
| Exclusive lease via `EnginePool.lease()` | `Protocol.communicate()` cancels the previous command, so if two commands reach one engine, the first one silently dies with `CancelledError` |
| Every Limit goes through `build_limit()` only. No `time_s` → `LimitError` | Without `limit.time`, the wait timeout disappears |
| Every `analyse()` gets `game=object()` | With hash accumulation, drop moves by 0.023 median / 0.279 max, and 7.5% of candidates flip across a threshold |
| Budgets are based on **nodes** | depth has a heavy tail, so its cost is unpredictable. `base`/`chat` = nodes 800k, time 15s/10s, MultiPV 3 |
| Exception: `style_deep` = depth 16, time 3 s, MultiPV 1 | At MultiPV 1 a node limit stops mid-iteration and 38% of PVs were cut to 2 plies (motif rules need 8). Depth 16 completes the iteration: 1% short PVs, median 0.15 s vs 0.22 s, p90 0.28 s, max 1.1 s on 300 positions |

### Analysis

| Decision | Rationale |
|---|---|
| **drop = next position, MultiPV 1**. `root_moves` is for counterfactuals only | Measured: no accuracy difference from `root_moves` (p95 0.059, no bias). The baseline pass visits every ply anyway, so 0 extra searches |
| If the played move is within the baseline pass's MultiPV, 0 re-searches | Same as above |
| **Evaluations are pawn scores** (engine centipawns / 100, clamped to ±10; mate = ±10 with the mate count kept separately). No win chance on any screen (the game list's accuracy uses one internally, section 2 "Games") | Win-% swings feel too large and unintuitive for a ~1200 player. Pawn 1, knight/bishop 3, rook 5, queen 9 is the scale they already know |
| Labels on the mover's score drop: inaccuracy ≥ 0.5, mistake ≥ 1, blunder ≥ 2 pawns | Product thresholds |
| Decided positions: mover ≥ +5 before and still ≥ +5 after → `ok` (`decided: "winning"`); mover ≤ −5 before → `unjudged` (`decided: "losing"`). Throwing away a decisive advantage (≥ +5 → below +5, or a forced mate into a non-winning position) is judged normally. Screens never state this rule: a decided-winning move just reads as decent, an `unjudged` move shows no grade, the chat summary only says who is well ahead, and only the coach prompt (`honesty_text`) mentions it | Softening rule: a decided game is not the place to grade moves. A mate counts as ±10, i.e. beyond ±5 |
| `judgement.near_threshold` = distance to a threshold (0.5/1/2) ≤ 0.2 (2σ) | Noise between two searches ≈ 0.1 pawn |
| **Best move is a set**: every MultiPV move less than 0.2 pawn (2σ) below the top move is a best move (`judgement.best_set`). The played move is in the set (`judgement.in_best_set`) when it is MultiPV rank 1 (always, even if the judgement search dropped ≥ 0.5: the label becomes `ok`), or when the label is `ok` and the drop is < 0.2 or the move is in `best_set`. **Mates are compared by distance**: both scores sit at the +10 clamp, so when line 1 mates, another line is in `best_set` only when it mates too and at most one move later (`severity.MATE_SLACK`), and a mate in 1 only matches another mate in 1; with a forced mate before the move, a played move outside the set joins only when its mate after the move (`mate_after` + 1 moves from before it) passes the same test, not by its 0.0 drop. Decided-winning moves follow the same rule; decided-losing (held) moves are never in the set. Then no screen shows a numeric drop, the card header keeps the before → after evals (the eval graph's values) and writes "no drop" only when the two shown evals are equal, the near-threshold flag is off, and the LLM gets "best-set member, no meaningful drop" instead of the number (no `drop`, played score/cp, after-played threat `gain` or `vs_played` in the prompt). The raw `drop` is kept. At startup `jobs/rejudge.rejudge_best_set` re-judges stored rank-1 rows with a bad label or the near flag from their stored scores (no engine, idempotent) | The judgement drop comes from a different search than MultiPV (the before-score is the search of the position before the move, the after-score the search of the position after it, the two eval-graph points), so playing the engine's top move could show a drop that is measurement noise. Outside rank 1 a bad label (≥ 0.5) is never overridden, so the move-list badge and the card agree. Missing a mate in 1 (M1 → M11 while winning) is not "as good as the best move" |
| **Book moves have no inaccuracy**: a move is a book move (`judgement.book = {eco: str|null, name: str|null}`) when the game starts from the standard position, the positions before and after the move are both on a named line of the lichess `chess-openings` data (`shared/openings`, CC0; key = first four FEN fields, so transpositions count) and the move is within the data's longest line (36 plies). A book move's label uses only the 1/2 thresholds: < 1 → `ok`, ≥ 1 `mistake`, ≥ 2 `blunder`; the near-threshold flag looks only at 1 and 2 (0.8–1.2 → band `["ok", "mistake"]`). Decided-position and best-set rules come first. `book` is set on every book move whatever its label; `honesty_text` tells the LLM not to call it an inaccuracy (or, for a mistake/blunder, to say it is theory but loses N). The fact sheet, the `base` game pass and the startup re-judge (`jobs/rejudge.rejudge_book`: stored `inaccuracy` rows and `ok` rows near 0.5 with ply ≤ 36, from their stored scores, no engine, idempotent; after a full pass it records `meta.rejudge_book = "<rule version>:<sha256 of book_index.tsv>"` and skips itself while that matches, so it reruns only when the index or `BOOK_REJUDGE_VERSION` changes) all call `severity.judge(..., book=)` with `book.book_move`. Screens never quote the drop of an `ok` book move (the card header keeps the before → after scores only) | A ~1200 player should not see main-line theory (1.e4 d5) called an inaccuracy. Named bad openings (1.e4 g5, traps, dubious gambits) still lose ≥ 1 pawn and keep their label |
| **A game ended by a claimed draw**: when the recorded result is a draw and the game's **final** move makes the position a threefold repetition or fills the 50-move rule, the position after that move is over (`gamefacts.GameFacts.draw_rule`), like stalemate: the after-score is 0.0 and it is not searched. The move is judged by the drop to 0.0 with the normal thresholds, without the best-move set, the MultiPV rank or the book rule (`judgement.draw = "repetition"|"fifty"`). Winning +5.2 and repeating is a 5.2 drop (blunder); a losing side forcing the repetition is `ok` (a save, not `unjudged`). A final move that ends the game on the board by fivefold repetition or the 75-move rule gets the same rule. The board decides: the recorded termination is trusted only for a threefold repetition in a game that starts from a FEN (the earlier moves are unknown); a `draw_50move` tag at 99 half-moves (Lichess) is not a 50-move draw. A save (`judgement.draw_outcome = "saved"`) has no alternatives (`ok_moves` empty) and the card and board never call the engine's first move "best" (it is the history-blind losing line). An agreed draw at a repeated position counts as a repetition. Mid-game repetitions that ended nothing are unchanged. **A forced move is never graded by these rules**: a final move that was the only legal move is judged like any move (`claim_forced`, from its capped before-score), and the blame goes to the side's last move before it that had another legal move (see "Game facts", `draw_cap`). At startup `jobs/rejudge.rejudge_claimed_draw` fixes stored final-ply rows from their stored before-score (no engine, `meta` marker) | python-chess `outcome(claim_draw=False)` only ends a game at fivefold repetition and 75 moves, and the engine cache key has no move history, so without this rule the drawing move would look like a normal position (a "decent move" for throwing a +5 win away). The engine's rank is history-blind, so the best-move set would wrongly clear it |
| Null-move threats only for `before_my_move`. If `is_check()`, the probe is skipped entirely | A null move is meaningful only when it is not the opponent's turn. `after_best`/`after_played` use a regular MultiPV 1 |
| **A threat must be concrete**: each `threats.*` entry carries `material` (the threatening side's material gain on its line: `motifs.line_gain` over the 8-ply window, with a good capture left to the side to move at the end counted, so a PV cut inside an exchange is not a loss) and `concrete` (the line mates within the shown plies or the engine mates within 3 moves; or the threat move itself captures, checks, promotes or attacks a piece, never castling, and the line wins ≥ 1 pawn of material with a gain ≥ 1, the mistake threshold). `gain` is capped at 10. `before_my_move` is published only when `gain` ≥ 0.5 and `concrete`, and, unless it mates, when its `material` is more than the side to move can win by a capture now (`see.best_see_capture`: a recapture, a piece left hanging). `what_best_prevents` and `still_there_after_played` need it too, and neither the sheet nor the card says a threat is stopped by a best or played move with the threat's own SAN. The card's `threat_after` line and the template's `evidence.threat_after` need `after_played.concrete`; the `why` line still names the reply | A pass hands the opponent a free tempo, worth 0.5–0.9 pawn in the opening, so an eval gain alone made "threats" of plain developing moves (1.e4: "…e5 is a quiet threat"), castling and trades (dxc5 dxc5). A won pawn the eval does not miss by a mistake's worth is compensated or comes back (a gambit pawn). A pass also gives up the mover's own capture, so in the middle of an exchange its loss is that capture's. Two capped scores differ by up to 20, off the pawn scale |
| Cache key = `(pos_key, engine_id, budget_key, root_moves_key)` | `pos_key` = 5 FEN fields (fullmove excluded). `engine_id` = exe SHA256, 12 chars + `/T{threads}`, plus `/H{mb}` when the engine Hash is not 256 MB (Hash changes results) |
| **`base` and `chat` share cached results**: a lookup for either budget also reads the other's row (`get`, `get_many`, own key first when both exist; the returned `budget_key` is the one asked for), and both use one single-flight key. Writes keep the searching budget's own key. No other budget shares (`threat`, `screen`, `style_deep`, or a `chat` with an overridden MultiPV) | The two differ only in the time cap, and capped or short searches are never stored, so every stored row ran to the 800k node budget; with Threads=1 and a fresh hash the result does not depend on `movetime`. Verified: public positions searched fresh under both budgets give identical results (score, best move, PV, depth, nodes) |
| Searches where the `time` cap fired are not written to the cache | Not reproducible |
| **Single-flight per cache key**: while a search for a key is running, another `analyse_cached` caller or `/positions/stream` for the same key awaits that result instead of starting a second engine search. A caller from the other pool joins only once that search holds an engine. A joiner that goes away never cancels the search for the others; the search is cancelled (UCI `stop`) only when nobody waits any more. Failures reach every waiter; a truncated result is handed to every waiter but not cached. **A search looks the cache up again right after it gets an engine** (own key + shared key; the live stream's own search too): on a hit it returns the cached result (the stream sends only `done`) and gives the engine back without searching. `base` callers that joined a `chat` search which hit its shorter time cap share one re-search, which ordinary callers do not join | On every ply change the live stream and the fact sheet's `after_played` searched the same position with the same budget at the same moment (2 engines, 1 result). A not-yet-started batch search may sit behind a game pass for minutes, so an interactive request must not wait on it |

### Frontend

| Decision | Rationale |
|---|---|
| Do not use `squareRenderer`. Badges and rings are all an overlay SVG | In react-chessboard v5, passing `squareRenderer` makes `squareStyles` stop working entirely |
| Semantic arrows are our own SVG overlay. The built-in `arrows` are only for right-click annotations | The built-in Arrow is just `{startSquare,endSquare,color}` — no width, dashes or labels |
| Colors: the 8 **Okabe-Ito** colors. Meaning is carried by line style + badge characters | Red-green color vision constraint. Color is only a secondary cue |
| **No spinners.** Indicators are ① nothing shown (≤250ms) ② skeleton ③ determinate progress | A spinning spinner conveys no progress information |
| Stepping through moves takes 0 server round trips | Opening a game fetches `{san, uci, fen_after, clock_s}` for every ply in one go |
| PVs and variation lines are **one compact row of moves joined by arrows** (`18... Rf7 → 19. h4 → 19... Nc5`), no mini boards. A variation's moves are buttons that put the main board there; a card line keeps its "Play on the main board" button and highlights the move being played | A strip of boards per line took most of the card and the side panels; the main board already shows each position when a move is clicked or played |
| **Eval-graph preview board**: hovering the graph, or keyboard focus on its slider, shows a `MiniBoard` of that ply after the move (grey played arrow, last-move squares, the judgement badge in the destination corner, and "move 18 Black c6" / "my eval −1.2" / "?? blunder" under it). FENs come from the game payload (0 round trips). The card is placed only **above or below the whole graph box** (`lib/placement.ts` `placeAboveOrBelow`), centred on the pointer and clamped to the viewport, and both of its edges must be on screen (below the header, above the bottom), so a graph scrolled out of view gets no card; when neither side fits, a one-line tip is shown instead. Hidden while the graph is pressed or dragged, closed by Esc, no animation; clicking still jumps to the ply | Picture first: the user scans the position before jumping. Placing it outside the graph band means it can never cover the hovered point or the markers |
| **Material as pieces**: the material row shows each side's surplus by piece type as piece pictures on a board-light chip ("material −1  me +♟♟  opponent +♞"), up to 3 of a kind then "×N", plus the `+N` number; a visually hidden sentence says it in words (`materialTrade`: "you gave a knight and got 2 pawns") | "+1" hides "a knight for two pawns". Who owns which pieces is said by the words "me/opponent" (or "White/Black"), not by piece colour |
| **Game navigation row**: `[◀?] [|‹] [‹ previous] [next ›] [›|] [?▶]` directly under the board (narrow screens: first row under the pinned board); the outer two jump to my previous/next mistake (keys p / n, shown once the game has judgements), the joined middle four step moves. A gear at the row's right end opens the board settings popover (flip, faint arrows, the before / after view, and the arrow legend and eval units as help); nothing else sits under the board except notes for the spot (variation, draw cap, engine error). Under 460 px the previous/next move buttons drop their words. The bar is 32 px (--hit) so the board keeps its height budget. Prev/next repeat while held and stop on release, pointer leave, cancel, blur, hidden tab or unmount: one step on press, the first repeat after 500 ms, then 350 ms × 0.9ᵏ down to a 100 ms floor (`shared/ux_budget.json` `hold_repeat_*`, `lib/holdRepeat.ts`); keyboard Enter/Space steps once; disabled at the ends; `aria-keyshortcuts` ←/→/Home/End/p/n | Mouse users who do not know the shortcuts need buttons, and all game navigation sits in one place. They differ from the explanation-line stepper in place (under the board vs. inside the summary card), shape (one joined bordered bar with drawn chevrons vs. borderless ◀ ▶ text) and name ("previous move / next move" vs. "line k/N") |
| **Converging arrows**: when two arrows end on the same square from directions less than 90° apart, the more important one (solid, then the earlier ghost) reaches the centre and the other stops outside its head (`coords.convergeEndGaps`, `viz_palette.json` `converge`), but its tip always stays 0.22 inside the target square's edge (`tip_inside`). **Trade-off:** the yielding head stays in the target square (measured with real head triangles: overshoot into a side square is at most 0.023), but near-parallel pairs cannot both fit, so about 33% of converging pairs under 45° still overlap partly. The issue's examples (about 63° and 72°) do not overlap | Heads sat on top of each other, e.g. the best Nxe5 and the grey played dxe5 in the "before" view. A tip left in the neighbouring square would read as a move to that square |
| FEN is not exposed outside `/dev` | The user cannot read notation |
| `react-router` v7 + FastAPI catch-all | 5 or more pages |
| No `enum` or parameter properties; `as const` unions | tsconfig `erasableSyntaxOnly` |

### LLM

| Decision | Rationale |
|---|---|
| **Only two** paths call `get_llm()`: `POST /api/chat/sessions/{id}/messages`, `POST /api/dev/llm/probe` (`confirm:true` required) | "Call the LLM only when asked" |
| Prefetch, warm-up and on-mount calls are **banned outright** | Same |
| Fixed chat SSE order: `open` → `factsheet` → `template` → `status` → `delta`×N → `verification` → `done` | The template answer covers the wait before the first token (up to 7.49 s measured) |
| The fact panel, judgements and analysis are complete with the locale pack's renderer alone (`locales/<tag>/render.py`) | The app must work without an LLM |
| Locale packs (`chess_tutor/locales/`) do not import the LLM layer (`chess_tutor.llm`) | Enforced by a test (`tests/test_locales.py`) |
| What a card says is chosen by `chess_tutor/card/select.py` (line plans); a locale pack only words the plans, so `squares`/`moves` are the same in every language | Enforced by tests (`tests/test_card_select.py`, `tests/test_card_golden.py`) |

### Platform

| Decision | Rationale |
|---|---|
| SSE uses `StreamingResponse` directly. `sse-starlette` is not installed | Minimal dependencies. 15 s heartbeat + `X-Accel-Buffering: no` |
| Do not add `GZipMiddleware` | It buffers and swallows the first SSE event |
| stdlib `sqlite3` + WAL + `BEGIN IMMEDIATE` + `busy_timeout=5000`, thread-local connections | SQLAlchemy is not installed |
| Jobs run in an asyncio runner in the same process | No separate worker process to manage (the style indexer's spawned worker is the one exception) |
| `PYTHONUTF8=1` at every entry point | The console is cp949 |
| When calling Windows tools via `subprocess`, no `text=True`; take bytes and use `errors="replace"` | `tasklist` output is cp949 |

---

## 1. Performance Budgets (Measured)

| Interaction | Target | Measured basis | If exceeded |
|---|---|---|---|
| Stepping through moves | ≤16ms | 0 server round trips | — |
| First analysis number | ≤100ms | **22ms** (d1 streaming) | Show depth chip |
| Analysis final | ≤1.5s | d18 0.50 s, MultiPV3 nodes800k 0.78~1.16 s | Depth progress bar |
| Baseline pass for 1 game | ≤120s | Rapid median 58 moves × 0.78 s ÷ 4 engines ≈ **11 s**, p90 108 moves ≈ 21 s | Job progress + cancel |
| Chat first token | — | **0.62 s** Claude API (`claude-haiku-5-5`, warm median); 7.49 s on the Claude Code CLI provider, the slowest measured and the `llm_ttft_ms` expectation | Show template answer first |

Judgement badges (`?!`/`?`/`??`) are drawn **only after the final budget is reached**. Before that, only the depth chip.

---

## 2. HTTP API

All under the `/api` prefix. Responses are `ensure_ascii=False` JSON.

### Games

```
GET  /api/games?cursor=&limit=50&time_class=&opening=&color=&result=&analysis=&since=&until=&q=
     -> {items: GameSummary[], next_cursor: string|null, total_estimate: int}
GET  /api/games/facets            -> {time_class: {k:n}, opening_family: {k:n}, color: {k:n}, result: {k:n},
                                     analysis: {done: n, partial: n, none: n}}
GET  /api/games/{game_id}         -> GameDetail   (includes all plies)
GET  /api/games/{game_id}/judgements -> {ply: int, drop: float, label: str, near_threshold: bool,
                                         score_before: float, score_after: float,
                                         mate_before: int|null, mate_after: int|null,
                                         played_rank: int|null, best_san: str|null,
                                         book: {eco: str|null, name: str|null}|null, in_best_set: bool}[]
     # pawn scores, **mover's POV** (the sign flips every ply); mate_after 0 = checkmate on the board
     # played_rank: MultiPV rank of the played move in the judging search (1 = engine's top move), null outside it;
     # best_san: the judging search's top move
     # in_best_set: the card's best-move set rule (`severity.in_best_set`) on the stored row, decided on read; a decent
     # move outside rank 1 with a drop of 0.2 or more reads the judging search's MultiPV from the cache, the draw rules'
     # plies are never in it. "My moves" counts these as best (a row without the field: rank-1 ok moves)
     # book: opening-theory move, computed on read by replaying the game (not stored). Only the run of book moves
     # from the start is marked: after the first move out of book, a move that reaches a book position again by
     # another move order has book null (its label and the accuracy still follow the book rule above)
     # eco/name are null only for a book position without a named line (none in the bundled data; tested)
POST /api/games/{game_id}/judge-engine/decline -> {game_id, engine_id, declined: true}
     # keep other engines' judgements while the running engine runs (no re-judge offer); 503 without engines
POST /api/games/import/pgn  {pgn: string}  -> {game_id, plies}   # finished games only
```

**Judgements from several engines.** Rows are keyed `(game_id, ply, engine_id, budget_key)`, so a game judged before
an engine change keeps its old rows next to the new ones; nothing deletes them and nothing re-judges by itself. Every
read picks **one row per ply** (`api/games.preferred_rows`): the running engine's row where it judged the ply, else
the row of the other engine with the most rows in that game, then budget preference base > chat > screen. Without a
running engine the most-rows engine wins. `/judgements`, the list's `analysis.accuracy`, the draw cap's claimer score and
the prewarm order all use it; `analysis.done` and the `analysis` filter count distinct plies.

`GameSummary` = `{id, source, url, end_time, time_class, rated, white:{name,rating}, black:{name,rating},
my_color, result, termination, eco, opening_family, opening_name, plies, analyzable, analysis:{state, done, total, job_id}}`
`opening_family` is the source's family (Chess.com: the `ECOUrl` slug up to its first move token; Lichess: the opening
name before `:`); a game without one (a pasted PGN, a Chess.com game without `ECOUrl`, a Lichess game without an opening)
gets the name before `:` of the deepest named book position its moves reach (`shared/openings`, as the card names
openings), else of its `Opening` tag, else the one family the book gives its `ECO` code, else none. At startup
`importers/openings.fill_opening_families` does the same for stored games with an empty family (no engine; `meta`
marker `fill_opening_family`, rerun when the book or `FAMILY_FILL_VERSION` changes).
(`my_color` is `null` if it is not my game. `analysis.job_id` is the id of the job running on that game (queued/running), or `null` if none —
used to reattach to the progress stream when the screen is reopened. `done` is the number of **distinct** plies that have a judgement.)
`result` filters on the stored value (`win|loss|draw`, mine for my games, White's otherwise); `analysis=done|partial|none` compares the
judged plies with `plies` (all / some / none — a running job is not considered). Unknown values of either are ignored.
In the list response only, `analysis.accuracy` = `{white, black}`, each side's **move accuracy** (0–100, one decimal),
or `null` until every ply has a judgement (`done >= plies`) or for a game that is not analyzable. A side with no counted
move is `null`. The game list shows my accuracy in the analysed chip and the opponent's beside it, smaller (White then
Black for someone else's game); `null` reads "—", never 0. Computed on read (`analysis/accuracy.py`) from the rows
`/judgements` shows (`preferred_rows`), so it follows engine changes and re-judges:

- Win percentage of the mover from a stored pawn score: `win% = 50 + 50 · (2 / (1 + exp(−0.00368208 · cp)) − 1)` with
  `cp = score × 100` (so ±10 pawns is 97.5 / 2.5); a row with a mate count is 100 (score > 0) or 0.
- Per move: `Δ = max(0, win%_before − win%_after)`, accuracy = `103.1668 · exp(−0.04354 · Δ) − 3.1669`, clamped to
  0–100. A move labelled `ok` with `played_rank` 1 scores 100 (the engine's top move; its measured drop is search noise,
  as in the best-move set).
- Left out: **book moves** (the opening-theory rule above: theory is never a mistake here), `unjudged` rows (a decided
  loss, or a position that was not measured) and rows without both scores. Decided-winning and claimed-draw moves count
  like any other.
- Per side: the plain mean of its counted moves.

Win percentages exist only inside this number; every screen still shows pawn scores. Book plies need the game replayed,
so they are cached per game in `book_plies` (filled when `/judgements` of a fully judged game is read, which replays
it anyway, or else the first time a list page shows the game; valid while the loaded book's digest is the same). A
page costs one judgement query plus a replay (about 10 ms) only for games not cached yet: measured on 50 fully judged
73-ply games, about 25 ms warm and 500 ms for a page that is all cold. Sorting the list by accuracy is not offered (the keyset cursor is by end time and accuracy is not stored).

`GameDetail` = `GameSummary` + `{start_fen, plies: Ply[], facts, judge_engine}`,
`Ply` = `{ply, san, uci, fen_after, clock_s, spent_s, side}`
`start_fen` is the game's actual starting position (for a "From Position"/`[FEN]` PGN it is not the standard start).

`judge_engine` = `{judged_by: {engine_id, name}|null, running: {engine_id, name, fallback}|null, other_plies: int,
differs: bool, can_rejudge: bool, declined: bool}`. Of the rows `/judgements` shows: `other_plies` = plies judged by
an engine other than the running one, `differs` = `other_plies > 0` (always false without a running engine).
`judged_by` = with a running engine, the other engine with the most shown plies when `differs`, else the running
engine; without one, the engine with the most shown plies; `null` for a game never judged. `name` is the UCI `id name`
recorded when that engine id last ran (table `engine_names`), `null` if never recorded. `running.fallback` = a custom
engine was chosen at startup but did not start, so the bundled one runs in its place. `can_rejudge` = a game pass can
start (engines up, game analyzable). `declined` = the user chose to keep these judgements for this game while this
engine runs (`POST …/judge-engine/decline`). The review page offers "judge again with the current engine" when
`differs && can_rejudge && !declined && !running.fallback` (no offer while the chosen engine is not the one running);
while a job is live it only says so. Accepting starts the normal `POST /api/games/{id}/jobs {budget: "base"}`, which
searches and writes every ply under the running engine id.

**Game facts** (`facts`, additive). One source for "is the game over at this ply, how, and what is it worth"
(`analysis/gamefacts.py`, `GameFacts.to_dict`); `null` for a game that is not `analyzable`. Older clients ignore it.

```
facts = {plies, complete, final, draw_cap, draw_caps}
final = null | {ply, kind, winner, result, score_white, mate, draw_rule}
draw_cap = null | {ply, until, side, rule, capped?, score_white?}
draw_caps = [{ply, until, side, rule}]
```

- `plies` = mainline plies replayed; `complete` = false when the record breaks (an illegal move), and then `final` is null.
- `final` is set when the position after the **last** ply is over. `kind` is `checkmate`, `stalemate`,
  `insufficient_material`, `fivefold` or `seventyfive` (over on the board), or `threefold` or `fifty` (a draw claimed by
  the last move: the claimed-draw rule, including an agreed draw at a repeated position). A repetition in the
  middle of a game that nobody claimed is not terminal. `winner` = `"white"` | `"black"` | null, `result` = `"1-0"` |
  `"0-1"` | `"1/2-1/2"`. `score_white` = the result in **pawns from White's view** (+10 / −10 / 0.0); `mate` = 0 for a
  checkmate (the sign is carried by the score), else null. `draw_rule` = `"repetition"` | `"fifty"` for the repetition
  and move-rule kinds, else null.
- `draw_cap` is set when the last move claimed a draw by repetition or the move rules. `side` = the side that allowed it
  (the opponent of the claimer). A forced move (the only legal move) is no choice, so `ply` is that side's last move
  before the claim that had another legal move: n−1, or two plies earlier for each forced move of that side in between
  (0 for a one-move game or when none was free); `until` = n−1. At the plies `ply`..`until` the allowing side's value is
  `min(engine, 0.0)` in its own view: the engine has no move history, so it rates those positions as if play went on.
  Move `ply` is judged by the allowed-draw rule; the moves after it judge both their before- and after-scores with the
  cap (a forced move goes 0.0 → 0.0), except that a move that claimed the draw by choice keeps its engine before-score
  for the claimed-draw rule. When the last move itself was forced, the claimer is capped the same way from its last free
  move and the last move is judged like any move. `draw_caps` lists every cap (`draw_cap` first). The eval-graph points,
  the eval bar and "my eval" use the caps. When the game has judgement rows and the cap is the single ply n−1,
  `draw_cap.capped` says whether the cap binds, judged from the stored before-score
  of ply n (the claimer's uncapped view, the same basis as the startup rejudge), and `score_white` is then 0.0; the page
  uses them until the graph point arrives, so a cold cache never shows the raw value first. When the cap changed the
  value, the `mainline-evals` point carries `capped: true`; the review page then shows that
  point's value on the eval bar and in "my eval" at that mainline ply and adds a chip naming the reason ("your opponent can draw
  by repetition here" / "I … by the fifty-move rule", or White/Black when the owner is unknown). The engine lines and arrows of
  that position stay (they are lines of the position), and a variation from it streams normally.
- The review page reads `final` instead of deriving game-over from a FEN: at the final mainline ply it opens **no**
  `/positions/stream`, shows the result on the eval bar and in "my eval" (`#` / `−#` for a mate, `0.0` for a draw), draws no
  engine arrow (no "opponent's best"), and puts a "game over" chip where the analysis chip was. Variations and free analysis are
  unchanged: the stream is FEN-only and keeps the engine's view.
**List responses do not include `pgn` or `tcn`.**

`since`/`until` outside epoch seconds 0 ~ 253402300799 (9999-12-31) → 422. PGN paste has a **1MB cap** (over it: 413
`pgn_too_large`), and if the mainline contains an illegal move it is rejected with 400 rather than truncated and saved (the message names the move it failed at).

Before parsing, leading text is dropped. (1) If no result marker (`1-0`, `0-1`, `1/2-1/2`, or a `*` that is not a
line-leading bullet) appears outside comments before the first tag line, everything before that tag line is dropped,
whatever it looks like ("1. I played e4", "e4 was my first move", a `{note}`): tags start a game, so the text is not
its movetext, and without a result it is not a finished game either. (2) Otherwise (no tags, or a result marker
first — the text may be a complete first game), lines with no tag, `{`, move or result token ("Here is my game:") are
skipped up to the first line that starts like PGN; if a prose line with a move in it ("My game: 1. e4") comes
first, nothing is dropped. Only the **first game** of a multi-game paste is imported; the paste box previews that game and says
"N games are pasted. Only the first one is imported." when it detects more than one (`frontend/src/lib/pgnPaste.ts`, same rules).

A rejected paste answers 400 `pgn_invalid`; `message` says why. The checks run in this order, and the first that
fails names the message (key in `locales/ko/messages.py`). No raw exception text is returned: an unexpected
`ValueError` answers `empty`. Line endings (CRLF, CR only) are normalised before parsing.

| Key | When |
|---|---|
| `error.pgn_invalid.empty` | blank text, or nothing python-chess can open |
| `error.pgn_invalid.not_pgn` | no tag pair, move token or result marker at all: prose, a game URL, a bare FEN; comments or NAGs alone |
| `error.pgn_invalid.variant` | `Variant` names a variant python-chess does not know (`Foo`), or one whose positions do not fit a standard FEN (Crazyhouse, Three-check). `variant` = the name (python-chess's name for a known variant, the tag value cut to 30 characters otherwise). Chess960, Atomic, Horde etc. are imported with `analyzable=false`. |
| `error.pgn_invalid.bad_fen` | `[FEN]` does not parse, or (standard chess) the start has no king, two kings, a pawn on the back rank, or the side not to move in check. Loose castling rights or en-passant squares are accepted. |
| `error.pgn_invalid.unfinished` | `Result` is `*` or missing (an unfinished game). Without a `Result` tag, a blocked mainline answers `bad_move` first: python-chess skips the trailing result after an illegal move |
| `error.pgn_invalid.bad_move` | the mainline has a move that cannot be played there (`move_number`, `color`, `san`) |
| `error.pgn_invalid.no_moves` | a finished game with no moves |

For `analyzable=false` games (Chess960 etc.), fact sheet, chat, prewarm and job requests return 400 `not_analyzable`.

### Import by username (Lichess · Chess.com)

```
GET    /api/accounts                        -> {accounts: [{platform, username, added_at, last_import_at,
                                                         fetched_from, fetched_until, games}]}
POST   /api/accounts/sync                   -> {accounts: [{platform, username, state, import_id, reason,
                                                         last_checked_at, last_state, last_new}]}
                                                         # auto check, 5-min cooldown per account
POST   /api/imports {platform: "lichess"|"chesscom", username: string, full?: bool}
                                            -> {import_id, state}   # same id while that (platform, lower(username)) import is live
GET    /api/imports/{import_id}             -> ImportSnapshot
GET    /api/imports/{import_id}/events      -> SSE (Last-Event-ID replay, like /api/jobs/{id}/events)
POST   /api/imports/{import_id}/cancel      -> {state}
DELETE /api/accounts/{platform}/{username}  -> {removed: bool}      # forget the account; its games stay
```

`ImportSnapshot` = `{import_id, platform, username, state, phase, phase_text, done, total, inserted, skipped, failed,
started_at, finished_at, error: {code, message} | null, full, auto}` (`full` = started as "fetch everything again";
`auto` = started by `POST /api/accounts/sync`, the UI then shows only quiet status text — see "Auto sync" below)
- `state`: `queued` (waiting for another import on the same platform — requests are strictly serial per platform) |
  `running` | `done` | `cancelled` | `failed`.
- `phase`: `archives` (Chess.com month list) | `months` (Chess.com, `done/total` = months fetched this run) |
  `stream` (Lichess, `done` = games read including skipped unfinished ones, `total` = null) | `finish` (relabel `my_color`).
  `phase_text` is a short label for the UI in the active locale (e.g. "checking the monthly list", `2024-05 (12/70)`, "fetching games 1,234").
- `inserted` = new rows, `skipped` = already in the DB (`UNIQUE(source, source_id)`; nothing is ever deleted), `failed` = unreadable.
- `games` in `/api/accounts` = rows **of that platform's source** in which the account played either colour.
- The username is validated **before any request**: Chess.com `^[A-Za-z0-9_-]{3,25}$`, Lichess `^[A-Za-z0-9_-]{2,30}$`
  (surrounding spaces are trimmed) → otherwise 400 `bad_username`. An unknown platform is 400 `bad_platform`.
  Imports live in memory only: an unknown id (including after a restart) is 404 `not_found`.
- Failure codes (snapshot `error` and SSE `error`): `user_not_found` ("no public games found for that username"),
  `rate_limited`, `network`, `upstream` (5xx after retries, or another unexpected status), `internal`.
- **Finished games only.** Lichess `created`/`started`/`aborted`/`noStart` are skipped; Chess.com monthly archives only hold finished games.
- Network etiquette: User-Agent `chess-coach/<app version> (local desktop app; +<project URL>)` (`importers.remote.USER_AGENT`;
  the Chess.com PubAPI asks for contact information in it), no redirects, only `https://api.chess.com/pub/...` and
  `https://lichess.org/api/games/user/...`. Month URLs from the archive list are accepted only in the shape
  `https://api.chess.com/pub/player/{name}/games/{YYYY}/{MM}` and are rebuilt, never followed as-is.
  Chess.com retries 429/5xx with 2/4/8 s backoff honouring `Retry-After` (≤60 s), 4 tries in total. A month URL that answers
  410 Gone is logged once, written to the cursor's `gone` list and never requested again (not even by `full: true`); it does
  not lower the fetched range. A 410 on the archive list fails the import as `upstream`. Lichess: 429 → wait 60 s, retry once.
- Incremental: Lichess is requested with `pgnInJson=true&clocks=true&opening=true&sort=dateAsc[&since=…]`, where `since` is the
  `createdAt` (ms) of the newest game processed so far (Lichess filters `since` on creation time; that one game comes back and is skipped).
  An ongoing game stops the cursor from moving past it. Chess.com never re-requests a month in `months_done`: a month is written there
  once it was read to the end **after** it was final (ended more than `LATE_S` = 1 day ago). This record (and `gone`, above) is the only reason to skip a
  month, so a listed month that returned 404 or stopped half-way is requested again by the next import. A month that is not final yet
  (the current month, and the previous one during the first day after it ended) is re-read every time; when it was read to the end,
  the request time is kept in `partial["YYYY-MM"]`, and the next read of that month skips games that ended before that time − 1 day.
  So a month fetched within a day of its end is fetched once more by the next import (with that filter) and then recorded as done.
  Cursors are saved per finished month / every 100 Lichess games and on cancel or failure, so a cancelled import resumes;
  `last_import_at` and the covered range are written only when an import finishes.
- Covered range: `fetched_from` / `fetched_until` (UTC epoch seconds, null until an import ran to the end).
  It is what the UI shows; which months/dates are requested is decided by the cursors above.
  `fetched_until` = the start time of the last complete import (everything that ended before it was fetched), lowered to the start
  of the earliest Chess.com month that could not be fetched in that run (404); `fetched_from` = the start of the fetched history
  (Chess.com: the first archive month, Lichess: the first game's `createdAt`). The range only grows; failed or cancelled imports
  leave it alone. Older DBs get the columns on start, backfilled from `last_import_at`. `full: true` ("fetch everything again") ignores the range and the cursors for that run
  (Lichess without `since`, every Chess.com month) without shrinking them. The UI shows the range as "fetched from 2024-03 to today."
- **Auto sync**: `POST /api/accounts/sync` starts an incremental import (`full=false`, `auto=true`) for
  every saved account, except when
  - an import for that account is live → `reason: "running"`, `import_id` = that import, `state` = its state;
  - the account's last check started less than `SYNC_COOLDOWN_S` = 300 s ago → `reason: "cooldown"`, `state: "skipped"`,
    `import_id: null`.

  A started one has `reason: null` and `state` `queued|running`. `last_checked_at` (epoch s, null if never checked) is when the
  last check **started**. Every import counts as a check from its start, auto or manual, succeeded or failed (a failure must not
  cause a retry storm). Check times live in the runner's memory, merged with `accounts.last_import_at` (the larger wins), so a
  restart does not re-check accounts that finished an import within the cooldown (a failed check before a restart is forgotten).
  `last_state` (`done`|`failed`|`cancelled`|null) and `last_new` (int|null) describe the last **finished** import of
  that account (auto or manual; `last_new` = its `inserted`), so a reload or a second tab during the cooldown can still show
  "could not check" or "N new games". They live in memory too: after a restart they are `"done"`/null when `last_import_at`
  is set, otherwise null/null. An `auto` import never re-creates an account: if the account row is gone when it starts (deleted
  while the sync read the list) it ends quietly as `cancelled` with no error and no HTTP request, and after the first response
  it only checks that the row still exists instead of calling `add_account`.
  No saved accounts → `{accounts: []}`. The per-platform queue, User-Agent, retries and error handling are the same as for a manual
  import; `rate_limited`/`network` failures keep the cursors and the range. A manual `POST /api/imports` that hits a live auto import
  returns its id (the usual dedupe) and turns it into a manual one (`auto` → false, a `progress` event is sent at once).
  The UI calls the route when the game list is entered and when the tab becomes visible again while the list is shown (at most
  once per 30 s on the client); the review page never does. The summary line is derived from the latest finished check per
  account (auto, manual or the sync response's `last_state`, whichever is newest) and is empty while a manual import runs.
- The account is added on the first successful response (never for a 404). From then on it counts as "me":
  `my_usernames()` = `CHESS_TUTOR_USERNAME` ∪ all account usernames (any platform). Existing rows by that name with `my_color` NULL
  are relabelled — `my_color` set, and `result` (stored from White's POV while `my_color` is NULL) flipped when I am Black.
- Lichess mapping: id `lichess:{id}`, url `https://lichess.org/{id}`; `speed` → `time_class` (ultraBullet/bullet → bullet, blitz, rapid,
  classical, correspondence → daily); `time_control` `"initial+increment"` in seconds (correspondence: `"1/{days×86400}"`);
  `status` → `termination`: mate → checkmate, resign, outoftime → timeout (a drawn flag → draw_insufficient), timeout → abandon,
  stalemate → draw_stalemate, draw → read from the final board (insufficient / 50-move / repetition) or null; others null.
  `variant` other than standard → `analyzable=0`; `fromPosition` stays analyzable only when the PGN carries `[FEN]`.
  `eco`/`opening_name` from `opening`, `opening_family` = the name before `:`. Plies (with `[%clk]`) come from the stored PGN via `plies_of()`.

### Analysis

```
GET  /api/positions/analysis?fen=&budget=chat&multipv=3   -> Analysis        (immediate on cache hit)
GET  /api/positions/stream?fen=&budget=chat               -> SSE progressive analysis
GET  /api/games/{id}/factsheet?ply=&line=                 -> FactSheet
POST /api/games/{id}/prewarm                              -> {game_id, state, done, total}
GET  /api/games/{id}/mainline-evals                       -> {game_id, color, budget, total, points, prewarm}
POST /api/games/{id}/jobs {budget: "base", auto?: bool}   -> {job_id}
GET  /api/jobs/{job_id}/events                            -> SSE progress (Last-Event-ID replay)
POST /api/jobs/{job_id}/cancel                            -> {state}
```

`Analysis` = `{pos_key, engine_id, budget, depth, nodes, time_ms, exact, multipv: Line[], cached: bool}`
`Line` = `{rank, san, uci, cp, mate, score, pv_san[], pv_uci[]}`  (`score` = pawn score from **my perspective (POV)**:
cp / 100 clamped to ±10, mate = ±10; the UI writes it as `+1.5`, `−0.3`, `M3` / `−M3`)

`/positions/*` is outside any game, so there is no "me", and the default is **White's perspective**. The review screen opens the stream with `color=white|black` (my color,
or White if it is not my game). The eval bar, "my eval" and the graph all use the same perspective. The bar and the
graph are full at ±5 pawns (the decided-position line) and linear in between.

A search that ends short of its node budget (aborted/restarted) is reported as `truncated` and **is not stored in the cache.**

**Client disconnects.** `/factsheet` watches the connection while it builds. When the
client goes away first (the review page aborts the request when the user moves to another ply), the build is cancelled:
searches it has not started never start, and the search it is waiting on is stopped (UCI `stop`) unless another caller
(the live stream, the prewarm, another sheet) still waits on it through the single-flight. The handler ends with
`499 client_gone`, which nobody receives. `/positions/stream` and the chat stream already stop on disconnect (SSE).

**Full analysis on open** (`POST /api/games/{id}/jobs`). The game pass judges every mainline ply with the `base`
budget. A request for a game with a live (queued/running) job returns that job's id, so a game never runs two passes.
The review page starts the pass by itself, once per open, with `auto: true`, when the game is analyzable, has plies and
its fresh detail (not a cached one being refetched) shows `analysis.state` other than `done` and no live `job_id`
(never analysed, stopped partway, or failed), unless `judge_engine.differs`: a game another engine judged waits for the
re-judge choice. A pass with `auto: true` cancels the live automatic passes of **other** games (passes started by a
click, such as the re-judge or a retry, are never cancelled that way, and a click on a game whose automatic pass runs
makes it a click-started one), so moving from game to game does not pile passes up on the batch pool; leaving the page
otherwise lets the pass finish, and judged plies are kept either way. A task cancelled before its first step still ends
as `cancelled` (job row and stream), so it never blocks its game. There is no panel: progress (bar, positions, time
left), errors with a "start again" button, and a start button for a missing analysis that did not start by itself
(`judge_engine.declined` or a fallback engine) sit in one line under the eval-graph title (`panels/AnalysisProgress.tsx`).

**Prewarm** (`POST /api/games/{id}/prewarm`). The review page calls it once when an analyzable game is loaded
(fire and forget, no UI). The server builds the fact sheet of every mainline ply 1..n through the same code path as
`/factsheet` (`node_from_row` → `build_factsheet_async`, budgets `chat` + `threat`), so it writes exactly the cache keys that
`/factsheet` and `/positions/stream` read later. Ply N's sheet also searches the position after move N, which is the
live-stream position (the final one included), and ply 0's sheet is a subset of ply 1's. Order: the viewer's judged
inaccuracies/mistakes/blunders first (viewer = `games.my_color`, White when unknown; label picked with the same budget
preference as `/judgements`), then from the start. It runs on the **batch** pool only, at most 2 searches at a time, so a
game pass keeps the rest of the batch pool. One prewarm per app: calling it again for the same game returns the running
(or finished) one; another game cancels the previous one (its state becomes `cancelled` right away, also when it was
still `queued`; the cancellation reaches the engine) and starts once every earlier prewarm task has finished. A finished
task has sent its search cancellations, but the UCI `stop` itself may land on the engine loop a moment later, so for a
beat the new prewarm's first searches can overlap the old one's last. `state` is `queued` · `running` · `done` ·
`cancelled` · `failed`; a single failing ply is logged and skipped. Errors: 404 unknown game, 400 `not_analyzable`,
503 `engine_unavailable` without engines, 503 `shutting_down` once shutdown has begun. Shutdown cancels it before the
pools close, and no new prewarm task is created after that. The single-flight registry keeps one slot per pool for each
key, so a queued batch search never hides a running chat search from the next chat caller. No LLM.

**Mainline evals** (`GET /api/games/{id}/mainline-evals`). Reads the cached `chat` evaluation of every mainline
position in one query, without engines, so the eval graph can fill without visiting each move.
`points` = `[{ply, score, mate}]` sorted by ply, for plies 0..n whose position after move N (0 = the start position, or the
`[FEN]` start) has a `chat` row (or a shared `base` row) in `evals` for the running engine (`root_moves_key` empty). Each value goes through the same
conversion as the stream's `done` event for that position (`Analysis.multipv[0]`: pawn score rounded to 2 decimals, mate
count), from the viewer's perspective: `color` = `games.my_color`, White when unknown — the colour the review page passes
to `/positions/stream`. Plies without a cached row are left out (not warmed yet). Optional `capped: true` marks the
draw-cap point whose value the cap changed (see "Game facts"). Each value is the **effective eval**
of the game facts (`GameFacts.effective_for`): the final ply of a finished game always has a point, the result
in the viewer's view (±10 with `mate` 0 for a checkmate, 0.0 for a draw), cached or not, so a claimed draw never shows
the engine's raw eval and a mate is never missing. Ply n−1 of a game whose last move claimed a draw is capped
for the side that allowed it (`facts.draw_cap`), the same value as that move's judgement after-score. The review page
keeps these two points over a live-stream value. `total` = number of mainline plies. `prewarm` = this
game's prewarm status (same shape as the `POST` response) or `null` when the current prewarm is for another game or none
was started. The review page re-reads every 1.5 s while `prewarm.state` is `queued`/`running` and stops otherwise; the
`POST /prewarm` response triggers the first re-read. Errors: 404 unknown game, 400 `not_analyzable`, 503
`engine_unavailable` without engines (the engine id is part of the cache key). No LLM.

### Chat

```
POST /api/chat/sessions {game_id, ply, line}      -> {session_id}
POST /api/chat/sessions/{id}/messages {text}      -> SSE            ← the only app path that calls the LLM
```

### Play style

```
GET /api/style/status[?time_class=]                  -> {state: "idle"|"running"|"done", done, total, version}
GET /api/style/report?time_class=bullet|blitz|rapid  -> StyleReport
GET /api/style/examples?time_class=&kind=&scope=latest|all&limit=12 -> StyleExample[]
```

Engine-free and LLM-free. Per-game features are precomputed into `style_features` (section 4) by a background
**indexer**; the report only aggregates rows that are already computed. Definitions, statistics and blind spots:
`docs/PLAYSTYLE.md`; thresholds: `shared/style_rules.json` (== `backend/chess_tutor/style/rules.py`).

- `status`: `total` = my finished, analyzable games (every time class, rated or not); `done` = rows computed with the
  current `version` (`STYLE_FEATURES_VERSION`). `state` is `running` while the indexer runs, `done` when every row is
  current, `idle` otherwise. **`status` and `report` start the indexer when rows are missing** (it never runs at startup).
  The first visit indexes the whole history (about 2 min for 3,000 games); later visits only add new games (~40 ms each).
  The page polls `status` (not `report`) while `state` is `running`. The answer does not depend on a time class;
  `time_class` is optional, but when sent it is checked like everywhere else (unknown → 400 `bad_time_class`).
- Every style route (`status`, `report`, `examples`, `deep/*`) reads `time_class` with one validator
  (`deps.time_class_from_str`): case and surrounding spaces are ignored; `detail` is the value as sent.
- `report`: one time class, **rated games only**, standard start, never pooled across classes. Bad or missing
  `time_class` (including `daily`) → 400 `bad_time_class`. A class with fewer than `min_games` (150) eligible games
  returns 200 with `available: false` and empty sections. The body (except `indexing`/`partial`) is cached per class
  until a feature row is added or rewritten: repeated loads take ~60 ms end to end instead of 210–310 ms.
- `partial: true` while indexing is incomplete (`indexing.done < indexing.total`). `changes` is then always `[]`, so the
  UI never shows a new or fixed habit from half-indexed data. The other sections are shown and may still move.

```
StyleReport = {
  time_class, available: bool, min_games: 150,
  partial: bool,                                                 // indexing incomplete → changes is []
  available_classes: [{time_class, games, available}],          // bullet, blitz, rapid in that order
  indexing: {state, done, total, version},                       // same as /status at request time
  overview: {games, from, to, score, expected, score_minus_expected,          // from/to: end_time epoch s
             median_rating, median_rating_latest, window, latest_games} | null,
  metrics: Metric[],                                             // fixed order, see below
  periods: [{from, to, n, median_rating, metrics: {key: {value, ci}}}],       // oldest first, newest last
  changes: Change[],
  openings: {white: Opening[], black: Opening[]},
  highlights: [{key, verdict, value, opp_value}],                // ≤3 weaknesses then ≤3 strengths
  loss_causes: {me: LossSide, opp: LossSide} | null              // null when available is false
}
LossSide = {games, losses, by: [{termination, count, share}]}    // most first; share of `losses`
Metric = {key, family: "time"|"tactics"|"conversion"|"habits", unit: "share"|"per100"|"score"|"seconds"|"count",
          value, ci: [lo, hi]|null, n, events, opp: {value, ci, n, detail?}, gap_z: float|null, rel: float|null,
          verdict: "strength"|"weakness"|"neutral", has_examples: bool, detail?}
Change = {key, kind: "improved"|"worsened", level: "finding"|"watch", before, after, z, rel,
          n_before, n_after, events_after, gap_before, gap_after}
Opening = {family, n, score, ci: [lo, hi], expected, diff, claim: bool}
```

- Metric keys (in this order): `timeout_loss`, `time_trouble`, `score_in_tt`, `score_in_tt_not_behind`,
  `opening_clock_share`, `seconds_by_phase`, `hang_episodes`, `material_loss`, `missed_capture`, `missed_mate1`,
  `allowed_mate1`, `conversion`, `comeback`, `conversion_leaks`, `castled`, `kingside_pawn_push_after_castle`,
  `uncastled_open_center` (the last two: family `habits`, unit `share`, bad habits).
- Units: `share` is a fraction 0–1 (Wilson CI; `opening_clock_share` is a median with an order-statistic CI);
  `per100` is events per 100 own moves (game-clustered ratio CI); `score` is a mean score 0–1;
  `seconds_by_phase.value` = `{opening, middlegame, endgame}` median seconds per move (`ci: null`);
  `conversion_leaks.value` = `{termination: count}` of non-wins after a sustained +3 (`unit: "count"`, `ci: null`).
  `n` is the denominator (games; own moves for `per100`; mate-in-1 positions for `missed_mate1`), `events` the numerator
  (games for `score`). `opp` is the same metric for **the opponents in the same games**. `detail` appears on both sides
  (`detail` and `opp.detail`) for these metrics:
  - `castled`: `{kingside, median_move}`.
  - `hang_episodes`, `material_loss`, `allowed_mate1`: `{unavoidable}`, the moves left out of the rate because every legal
    move had the same result (`docs/PLAYSTYLE.md`).
  - `hang_episodes`, `material_loss` also: `subtypes: {n, moved_into_attack, ignored_threat, other}`, each
    `{k, share, ci}`. `share` is `null` when `n` is 0; `ci` (Wilson) is `null` below 20 events. Descriptive only.
  - `missed_capture`: `{decided}`, flags left out of the rate because the mover was already ≥ +5 material.
  - `kingside_pawn_push_after_castle`: `{outcome}`; `uncastled_open_center`: `{loss}`. Both are
    `GroupDiff = {flagged: {n, mean}, unflagged: {n, mean}, diff, ci}` over the games where the habit could be measured:
    `mean` is score − Elo expectation (`outcome`) or the share of games that lost ≥ 2 material in the next 10 moves
    (`loss`); `diff` = flagged − unflagged with a Welch 95% interval, `null` unless both groups have ≥ 20 games.
    **Context, never a verdict**: the verdict compares the owner's share with the opponents' share like every other
    metric. The page words the link as "they show up together", never as a cause.
- `gap_z`: owner − opponents (two-proportion z for shares/scores, combined-SE z for rates, paired z for
  `opening_clock_share`, `null` for `seconds_by_phase`/`conversion_leaks`). `rel` = (owner − opp) / opp (`null` when opp
  is 0). `verdict` ≠ `neutral` only when |`gap_z`| ≥ 2.58 **and** |`rel`| ≥ 0.25; descriptive metrics
  (`opening_clock_share`, `seconds_by_phase`, `conversion_leaks`) are always `neutral`. For bad habits a higher owner
  value is a weakness; for `score_in_tt*`, `conversion`, `comeback`, `castled` a higher value is a strength. The two
  habits are bad habits (lower is better). `n` of a habit is the games where it could be measured (castled short with
  10 more own moves played; reached own move 13), `events` the flagged games.
- `periods`: windows of `window` games (bullet 300, blitz/rapid 150) cut from the newest game backwards; an oldest
  remainder under half a window joins the next window.
- `changes`: the latest window against **all earlier rated games** of the class (needs at least one full earlier
  window). Only `finding`/`watch` rows are listed. `finding`: |z| ≥ 2.58, |rel| ≥ 0.25, and ≥ 20 events in the latest
  window (rates) or a denominator ≥ 50 (shares); `watch`: any other |z| ≥ 1.96. `worsened` on a bad habit = a new bad
  habit, `improved` = a fixed habit (direction flips for good metrics). `gap_*` = owner − opponents before/after.
  Tested keys: `timeout_loss`, `time_trouble`, `hang_episodes`, `material_loss`, `missed_capture`, `missed_mate1`,
  `allowed_mate1`, `conversion`, `castled`. The two habits are in neither `periods` nor `changes` (not placebo-tested).
- `openings`: lichess family (opening name before ":") per colour, shown at n ≥ 30, ranked by `diff` =
  score − Elo-expected; `claim` = n ≥ 100 or the CI excludes the colour's overall score.
- `highlights`: from non-neutral metrics, by |`rel`| (2 decimals) descending; ties put time-management weaknesses
  first, then metric order. One card per theme (`HIGHLIGHT_THEMES`: `score_in_tt` + `score_in_tt_not_behind`,
  `hang_episodes` + `material_loss`, `castled` + `uncastled_open_center`), counted per verdict side: the larger effect wins and the next metric fills the
  slot; a strength and a weakness of the same group can both appear. No text — the page
  writes the copy.
- `loss_causes`: how the games ended, not an opponent comparison. `me` = my losses in the class (same scope as the
  report: rated, standard, this class), `opp` = the opponents' losses in the same games (my wins); draws are nobody's
  loss. `termination` is the stored value (`timeout`, `checkmate`, `resign`, `abandon`, …, `unknown` when missing).
  The page uses it only for timeouts (see the page section): a card when timeout is the top kind or ≥ 25% of my losses,
  with the opponents' timeout share and the timeout share of `conversion_leaks` as context, and no card when
  `timeout_loss` is already a weakness.
- `examples`: my events in the class (rated only), newest game first, plies ascending within a game. A class the report
  marks `available: false` (< 150 games) returns `[]`. Unavoidable hangs, material losses and forced allowed mates are
  never examples, nor are missed captures in an already decided (≥ +5) position. A non-integer `limit` is rejected
  by validation with 422 `bad_request`.
  `kind` ∈ `hang|material_loss|missed_capture|missed_mate1|allowed_mate1|kingside_pawn_push|uncastled_open_center|`
  `moved_into_attack|ignored_threat` (else 400 `bad_kind`). The two subtype kinds are my hanging episodes and material
  losses of that subtype, one example per ply when both flags share it. `kingside_pawn_push` is the push itself;
  `uncastled_open_center` is my 12th move (its `fen_before` + `played_uci` give the measured position). `scope` ∈
  `latest|all` (latest = the newest window; else 400 `bad_scope`), `limit` clamped to 1..48 (default 12).
  A value that was sent and is wrong is named before a value that is missing: `?kind=zzz` → `bad_kind` and
  `?scope=zzz` → `bad_scope` even without a `time_class`. Sent values are checked in the order `time_class`, `kind`,
  `scope`; then a missing `time_class` → `bad_time_class`, a missing `kind` → `bad_kind` (no `detail`).
  `StyleExample = {game_id, ply, end_time, fen_before, played_uci, better_uci|null, my_color, opp_rating,`
  `lost_square|null, attacker_square|null}`. The two squares are set for `hang`, `material_loss` and the subtype
  kinds: the lost (or threatened) piece and the opponent piece that takes it (hanging: its best SEE capture after the
  move; material loss: the actual capture on the next ply, null when that ply was not a capture). The page marks the
  lost square (palette `squares.hanging`) and draws a `threat` arrow from the attacker;
  `better_uci` is the mating move for `missed_mate1`, the best capture for `missed_capture`, `null` otherwise.

#### Engine deep check

```
GET  /api/style/deep/status?time_class=bullet   -> StyleDeepStatus
POST /api/style/deep   {time_class, games: 50|100|200}   -> StyleDeepJob (returns at once)
POST /api/style/deep/cancel                      -> {job: StyleDeepJob|null}
GET  /api/style/deep/report?time_class=bullet   -> StyleDeepReport
```

- **User-started only.** Opening `/style` or starting the server never starts it. One job per app; a second `POST` for
  the same class returns the running job, another class is `409 deep_busy`; no engines → `503 engine_unavailable`;
  after shutdown began → `503 shutting_down`. `games` outside 50/100/200 or an unknown class → 400.
- Games: the newest `games` of the class in the report scope (rated, standard start, finished, current feature row;
  `deep.CANDIDATES_SQL` == `aggregate.eligible` + `class_games`, tested). Per game, the position before and after every
  owner move is searched with budget `style_deep` (`d16/t3/mpv1`) on the **batch pool, at most 2 searches at a time**,
  through `cache.analyse_cached` (cache + single-flight: already searched positions are free). Judged with the base
  pass's rule (`jobs.runner.judge_played`); inaccuracies or worse outside the best set are classified with the fact
  sheet's `tactics_section` (same `explain_line` rules and gates). One transaction per game (rows + game marker).
- `StyleDeepStatus = {engine, job: StyleDeepJob|null, version, budget_key, workers, seconds_per_position,
  reclassify_seconds_per_game, estimate}`; `estimate = {eligible, pending, choices: [{requested, games, todo, positions,
  searches, seconds, pending, kind}]}` only while no job is live (`null` while one runs). Over the games not yet done: `positions` =
  distinct positions to classify, `searches` = those **not in the cache** under `style_deep` for the current engine
  (= `positions` without engines), `seconds` = `searches` × `seconds_per_position` ÷ `workers` + `todo` ×
  `reclassify_seconds_per_game`. A game without stored keys (`style_deep_keys`; never deep-checked) counts its plies in
  both. `searches = 0` with `todo > 0` means the run only re-classifies (after a `version` bump); the page says
  "reclassifying without engine searches (a few seconds)".
  - The status call never replays a game. A game measured before but without keys of the current plan
    version (`style_deep_keys.plan_version` = `deep.PLAN_VERSION`) counts its plies, `estimate.pending` counts such
    games and a choice holding one has `pending: true`; the keys are built in the background and the page re-reads the
    status every 1.5 s while `estimate.pending > 0`. A game whose replay failed, or whose read/write failed 3 times, is
    not retried in this process (plies, not pending). The newest status call's games are filled first.
  - `kind`: `done` (todo 0) · `pending` · `reclassify` (searches 0) · `few_searches` (searches ≤ 5 or search time below
    the re-classify time) · `search`. It picks the chip text. With `few_searches` and searches ≤ 5, `seconds` costs each
    search at the `style_deep` time cap (3 s).
- `StyleDeepJob = {id, time_class, requested, state: queued|running|done|cancelled|failed, games_total, games_done,
  games_skipped, positions_total, positions_done, failed, games_failed, created_at, started_at, finished_at, elapsed_s,
  eta_s, eta_basis: measured|prior|null, error}`. `positions_*` count **distinct** positions that were not cached at the
  start (openings repeat across games); `games_skipped` were already done. `eta_s` uses this run's measured throughput
  after 10 positions (`measured`), before that the prior plus the re-classify cost of the games left. Memory only (the
  rows are the durable part).
- `StyleDeepReport`: `{available: false, games: 0, …}` without data, otherwise `{available: true, time_class, version,
  budget_key, games, from, to, moves, unjudged, failed, errors, labels, phases, clock, suffered, missed, quiet,
  min_named}` over **every** current deep-checked game of the class (the page always shows `games` and `from`–`to`).
  - `labels.{inaccuracy,mistake,blunder,errors,serious}` and `phases.{opening,middlegame,endgame}.{errors,serious}` and
    `clock.{low,ok}.{errors,serious}` are `{k, n, games, per100, ci, se}` per 100 judged owner moves (game-clustered).
    `serious` = mistake + blunder. `clock.comparable` needs ≥ 30 judged moves on both sides; `clock.z` = low − ok
    (the two groups share games, so z treats them as independent — an approximation).
  - `suffered` (refutation) / `missed` (best line) = `{n, motifs: [{motif, name, k, share, ci, by_label, examples,
    subtypes?}], rare: {k, kinds, share}, abstain: {why: {k, share, ci}}}`. **A motif with fewer than `min_named` (10)
    cases is never named** — it only adds to `rare`. `name` is the active pack's motif name (`coach_text().motif_name`). Examples (newest first,
    ≤ 6) are `{game_id, ply, end_time, label, drop, san, key_san}`; the page links them to `/games/<id>?ply=<ply>` (the
    card of that move).
  - `quiet = {k, n, share, ci, examples}`: errors whose refutation and best line both move no material in the 8-ply
    window — the review card's `positional_note` condition.

#### Page: `/style`

- Route `/style?tc=bullet|blitz|rapid`, nav entry **Playstyle** after the game list. Without `tc` the page shows the
  available class with the most rated games; a click writes `tc` (replace). An unknown `tc` is ignored.
- Requests: `status` (polled every 1.5 s while `running`) and `report` for the class (re-read every 8 s while
  `partial`, invalidated once `status` turns `done`). Examples are fetched only when a row is opened
  (`limit=12`, `scope=all`); the mate-in-1 puzzles fetch `missed_mate1` once with `limit=48` and show 12 at a time.
- "At a glance" also shows a loss-cause card from `loss_causes` (dashed, "i", never a verdict word), **only for timeouts**
  (the clock is practisable; resign/mate are how a loss ends, not why): "you lose most often on time" when timeout is
  the top cause, "losses on time are N% of your losses" when it is ≥ 25% of losses, otherwise no card. It sits below the weaknesses
  (or alone), says it is not a peer comparison and links to time management / finishing. No card when `timeout_loss` is itself a
  weakness (that card already says it, as a peer comparison).
- "recently" is used only while the class's last game is within 183 days; otherwise findings and improvement cards name the
  last window's months ("in the 150 games of 2023-01~2023-06 …") and "recently" becomes "last". `watch` titles read "there are signs
  of …", never like findings.
- Period charts number their points (①②…); one list above the charts gives each window's months, median rating and
  game count. CI bands have a 1 px edge in `--text-faint` (≥ 3:1).
- When "doing well" is empty and the report is not partial, up to 2 `improved` **findings** from `changes` show there
  under "↗ better recently" ("in your last N games …", before → after, link to changes over time), marked as change over time.
- States: indexing (determinate bar "looked at M of N games"; screen readers hear it only at each quarter and at
  the end), partial report (one note in the indexing panel; the period section says the comparison comes after all games
  are read and never says "no new bad habits"), `available: false` while reading ("…reading your games", not
  "too few games"), `available: false` when done (games vs `min_games`), no games, API error (banner + retry),
  empty example lists.
- Copy: every sentence per metric key × verdict lives in `frontend/src/lib/styleCopy.ts`. Strength/weakness words
  appear only for a server verdict; a neutral metric with |`gap_z`| ≥ 1.96 reads "slightly …, not a big difference", otherwise
  "similar to your peers". `score_in_tt` is phrased as what happens **after** time trouble starts, so it can be a strength next
  to a `time_trouble` weakness. Period findings always read "in your last N games …" and a finding with |z| < 3 or |rel| < 0.3
  is marked as near the threshold. Changes show before → after and the opponent gap before → after.
- The score of games without time trouble is derived on the page:
  `(overview.score·overview.games − score_in_tt.value·score_in_tt.n) / (overview.games − score_in_tt.n)`.
- Example and puzzle boards are oriented to `my_color` and link to `/games/<id>?ply=<ply − 1>`, the review position
  that equals `fen_before`. The played move is a grey long-dash arrow (role `played` dash), the better/mating move a
  solid blue arrow (`MiniBoard` takes `arrows[]`).
- Charts are hand-made HTML/SVG (`pages/style/StyleCharts.tsx`): me = filled bar and dot, opponents = hatched bar and
  ring; every chart has a visually hidden table or text values.
- Subtypes: hanging pieces and pieces actually lost each show a one-line split bar ("moved onto an attacked square N% ·
  missed the opponent's threat M% · other K%"; filled / hatched / empty, names and values as text). Right after the two rows,
  one "two ways to practise keeping your pieces" block gives each subtype its tip ("before moving, check once whether an
  opponent piece aims at the target square" / "first see what your opponent's last move is aiming at") and its own [see examples] (`kind=moved_into_attack|ignored_threat`).
- Habits: the two habits are rows under castling with bars, the verdict sentence, the measured-games line, a
  "what shows up together" box (the tendency, the owner's own `GroupDiff` — "not yet distinguishable from chance" when the interval
  crosses 0 — and the opponents' as a replication line) and [see examples]. The tendency sentence starts with "across your whole record" (it comes from pooled data) and
  adds "in this time class alone it is not clear yet" when the class's own interval does not show it.
- The subtype split bar uses fill / dots / empty (never the opponent hatch) and widths by `flex-grow`; the labels use
  largest-remainder rounding so they add to 100%.

- "Look deeper with the engine": a panel right after tactical mistakes. Before a run: three chips (last 50/100/200 games with
  "about N min" or "already checked") and one button that says what it does: "check the last N games" (none of them checked yet),
  "check up to the last N games (M more)" (part done), or disabled "already checked". While running: a determinate bar (distinct positions),
  "checked M of N new games", "about N min left" and [stop]; no spinner; screen readers hear it at each quarter.
  `status` is polled every 1.5 s only while the job is live; the report is re-read every 5 finished games and at the
  end. Results: mistake frequency + by phase, under time pressure (descriptive, "what shows up together"), tactics I suffered / tactics I missed
  (named motifs with examples, "other tactics N times (M kinds) · too few to judge", abstentions with their counts), mistakes where no
  material changed hands ("no line within 4 moves lost a piece and no tactic was missed. The engine rated the position after that move worse" —
  never "a positional problem"). Copy: `DEEP_COPY` in
  `lib/styleCopy.ts`; component `pages/style/StyleDeep.tsx`.

### Developer (mounted only when `CHESS_TUTOR_DEV=1`)

```
GET  /api/dev/health        -> {engine:{...pools}, llm:{provider,model}, db:{...}, procs:{stockfish:n}}
GET  /api/dev/perf[?route=&min_total_ms=&limit=]
                            -> {routes:[{route,n,p50,p95,p99,max,errors}], recent:[...], totals, filtered?}
GET  /api/dev/bench/artifacts[?name=&include_rows=false]  -> docs/bench/*.json + private/bench/*.json viewer
GET  /api/dev/experiments                                 -> experiment kinds and bench scripts
POST /api/dev/experiments {kind, params, budget_s}        -> {job_id}   (reuses the job system)
GET  /api/dev/experiments/{id}/events                     -> SSE
POST /api/dev/experiments/{id}/cancel                     -> {state}
POST /api/dev/engine/search {fen, threads, hash_mb, nodes|depth, time_s, multipv, isolated}
                                                          -> Analysis (engine lab, for A/B comparison)
POST /api/dev/llm/probe {confirm: true, provider?, model?} -> {ttft_ms, total_ms, chunks, text}
GET  /api/dev/factsheet?fen=&budget=                      -> FactSheet + lint results
POST /api/dev/sim {latency_ms?, error_rate?, fake_llm?}   -> sim state + last_prompt: latency/error injection, fake LLM
```

`/api/dev/perf`: `totals` (`requests`, `buffered`, `buffer_max`, `routes`, `errors`, `since`, `uptime_s`) always covers
the whole recorder. `filtered` is present only with `route` or `min_total_ms`: `routes`, `requests` and `errors` follow
`route` (per-route aggregates), `recent` counts the matching ring-buffer rows before `limit`.

### Settings

```
GET  /api/settings                          -> {auto_sync, appearance: {preset, bg, board, accent},
                                                engine: {path, active: {path, name, custom} | null,
                                                         restart_needed, fallback},
                                                llm: {provider: str|null, model, source: "settings"|"env",
                                                      removed: str|null},
                                                providers: [{id, needs_key, key_set, key_source, key_hint}]}
POST /api/settings {auto_sync?, provider?, model?, use_env?, appearance?, engine_path?}
                                            -> same shape (unknown provider: 400 bad_provider;
                                               unusable engine path: 400 bad_engine_path)
POST /api/settings/keys/{provider} {key}    -> same shape; "" forgets the key. Keys are write-only.
POST /api/settings/test/{provider}          -> {ok, models: [...], message}
POST /api/settings/engine/test {path}       -> {ok, name: str|null, message}
POST /api/accounts/sync {force?}            -> as above; `force` (Sync now) skips the 5-minute cooldown
```

`provider` is one of `anthropic`, `gemini`, `openai`, `ollama`. The Settings page's choice beats
`LLM_PROVIDER`/`LLM_MODEL`, and a key typed there beats the same `.env` variable; `get_llm()` reads both. No response
ever carries a whole key (`key_hint` is the last four characters of keys of 12+). The connection test is **not an LLM
call**: it lists the provider's models (`GET …/models`, Ollama `/api/tags`), runs only when the user presses Test,
and never on page load. `auto_sync: false` stops the game list's own checks (on open, on focus, and every 15 minutes
while it is open).

`llm.removed` names a provider the app does not offer (`claude_code`) that the saved choice or `LLM_PROVIDER` still
names; such a choice counts as none (`source: "env"`). `llm.provider` is then `null` and the coach answers with the
`llm.provider_removed` error, unless `LLM_PROVIDER` names a valid provider under a removed saved choice. The saved
entry stays until the user picks a provider or `use_env`, so other settings changes keep the note.

`appearance` is the Settings › Appearance choice: a preset id plus optional background / board / accent
overrides, each a short lowercase id or `null`. A POST replaces it whole. The server checks only the shape; the option
list lives in `frontend/src/lib/appearance.ts`, and the frontend ignores ids it does not know.

`engine` is the Settings › Engine choice: the bundled Stockfish (`path: null`, the default) or the user's
own UCI engine (`path`: an absolute path). `engine_path` in the POST changes it: absent leaves it, `null` goes back to
the bundled engine, a string must be an absolute path to an existing file (else 400 `bad_engine_path`, with a
`message` saying which). The pools read the choice **once at startup** — there is no hot swap:

- `active` is the engine this server runs: its path, its UCI `id name` from the handshake (or `null`), and whether it
  is the user's (`custom`). `null` when no engine started.
- `restart_needed` is true when the saved `path` differs from the engine that runs (with no engine running: from the
  one tried at startup); the new choice applies after restarting the app.
- `fallback` is true when the saved `path` is the custom engine read at startup but it could not be used (missing
  file, or it did not start as a UCI engine), so the bundled engine runs instead. The server logs why. `fallback` and
  `restart_needed` are never both true.

The engine's content hash is part of the cache key (`engine_fingerprint`), so another engine's results never mix
with Stockfish's. The judgement thresholds are calibrated on Stockfish, so another engine can grade moves differently.

`POST /api/settings/engine/test` starts the file at `path`, does the UCI handshake (`uci` → `uciok`, at most 5 s)
and quits it; the process never outlives the request (quit → kill → wait). `ok: true` carries the engine's `id name`.
A bad path, a file that cannot run, a timeout or a non-UCI answer give `ok: false` with a `message` to show as is
(200, not an error status). It runs only when the user presses the button.

---

## 3. SSE

`text/event-stream`, headers `Cache-Control: no-cache, no-store, no-transform`,
`X-Accel-Buffering: no`, `Connection: keep-alive`. A `: hb` comment line every 15 s.
Every event carries `id:` (a monotonically increasing seq).

### Analysis stream (`/api/positions/stream`)
```
event: depth   data: {depth, nodes, time_ms, multipv:[Line...], recommended, no_recommendation}
event: done    data: Analysis + {recommended, no_recommendation}
event: error   data: {code, message}
```
In `depth` and `done` the lines keep the engine's MultiPV order; lines carry `depth` when the
engine reports it and `stale: true` when they are stale ("Recommended move" in section 5; the `Line.score` values are in
the requested `color`'s view, so a Black-to-move position seen as White is compared by the negated score).
`recommended` is MultiPV 1 (`{uci, san, score, mate, pv_san, pv_uci, reason: "top"}`, scores in the requested `color`'s
view) or null with `no_recommendation` = `"terminal"` (the board is over, `gamefacts.board_terminal`) or `"no_lines"`.
The review page's eval bar, "my eval" and the live eval-graph point read `recommended` — MultiPV 1, the same value as the
judgement and the graph.
Depth events are sent only at **d6, d10, d14 and the last one** (the server swallows those in between).
The stream is FEN-only and does not know about games: the review page does not open it for the final position of a
finished game (`GameDetail.facts.final`) and shows the result instead.
If the same search is already running (for example the fact sheet's `after_played` or the prewarm; single-flight,
section 0), the stream does not start another one: it waits for that result and sends only `done`.

### Job stream (`/api/jobs/{id}/events`)
```
event: snapshot data: {state, done, total, started_at, eta_s:[lo,hi]|null}
event: progress data: {done, total, ply, seconds, eta_s:[lo,hi]|null, label?, heartbeat?:true}
event: done     data: {state:"done"|"cancelled"|"failed", done, total, elapsed_s}
event: error    data: {code, message}
```
- `seconds` is the **cumulative** time since the job started (not a per-position duration); never multiply it by the
  remaining count.
- `eta_s` is the server's remaining-time range in seconds, sent on every `progress` (and in `snapshot` while running);
  the screen only formats it (`formatEta`: "8–14 s" up to 90 s, then minutes with the upper end rounded up, "about 2–4 min", or "within 2 min" when the lower end is under a minute). It is `null` until 8 positions have
  been searched fresh **and** 2 s separate the first and the latest of them (the 4 engines finish in lockstep, so one round
  under-reads the rate). The upper end also uses the rate measured from the pass start. Failed searches are not counted in the rate. It is throughput-based (`jobs/eta.py`): the pass queues every search at once on the batch pool,
  so per-position times do not add up.
  - The rate counts only fresh searches. Cache hits resolve at the start and would make a prewarmed prefix look instant.
  - Each search is weighted by √(piece count): an 800k-node search takes about 0.22·√pieces s (527 stored searches), so
    endgames finish 3–4× faster than the opening.
  - The rate is measured from the first completion, which leaves out engine start-up. There are two rates, overall and
    the last 16 searches, giving remaining weight × [min rate × 0.8, max rate × 1.35].
  - **Wait rule.** Every running search has been running at least as long as the time since the last search
    completion (`wait`), because the pool starts a search only when another one ends. The range is therefore at least
    [0.25 × wait, 2 × wait]. While no search completes, both ends only grow.
  - `[0, 0]` means every search is done. While searches remain, the upper end is at least 0.1 s (`MIN_HI_S`), so a very
    fast pass never rounds to `[0, 0]` early.
- `done` and `seconds` in published `progress` events never decrease. The DB writes finish in any order, so a
  ply counted earlier can be published later; it carries the highest `done` already sent, and its own `ply`.
- **Heartbeat (additive).** When no `progress` has been sent for 2 s (`HEARTBEAT_S`), the server sends a
  `progress` with `heartbeat: true`. It repeats the last `done`/`total`, has `ply: null` and no `label`, and carries an
  `eta_s` re-computed at the current time, so a pass waiting on its last slow search does not keep a stale range. The heartbeat is not a completion: it writes nothing to the DB, and the client leaves it out
  of the gaps between completions. It is skipped while `eta_s` would be `null`, and it stops before `done`, including on
  cancel. A client without heartbeat support sees the same `done` again with a fresher `eta_s`.
- The screen's label (`lib/jobEta.ts` `etaLabel`) says "finishing…" only when no position is left or `eta_s` is `[0, 0]`
  (every search done). An upper end under 1 s reads "within 1 s". If the client-side time since the last `eta_s` exceeds its
  upper end while positions remain, the label is "N left · calculating" instead of a stale number. The label sits
  at the end of the position-count row under the progress bar and wraps below the count when the row is too narrow.
- The "slow position" note is client-side (`lib/jobEta.ts`). It appears when the time since the last non-heartbeat
  `progress` exceeds 3× the recent mean gap between completions, and at least 8 s.
The latest 512 are kept in a ring buffer and replayed via `Last-Event-ID`. Outside the buffer → `error{code:"stream_gap"}` → `snapshot`.

### Import stream (`/api/imports/{id}/events`)
```
event: snapshot data: ImportSnapshot           ← first event for a new subscriber
event: progress data: ImportSnapshot           ← at most ~4/s (phase changes are sent at once)
event: error    data: {code, message}       ← only on failure, right before done (also stream_gap)
event: done     data: ImportSnapshot           ← state done|cancelled|failed; the stream closes after this
```
Same replay rules as the job stream (512-event ring, `Last-Event-ID` header or `?last_event_id=`). A subscriber that arrives after the
end gets `snapshot` + `done`.

### Chat stream (**no replay**)
```
event: open         data: {message_id}
event: factsheet    data: FactSheet          ← updates the board and fact panel immediately
event: template     data: {text}             ← the pack's deterministic answer (≤0.2 s), shown as "summary"
event: status       data: {phase:"llm", note, expect_ms}
event: thinking     data: {chars, deltas, elapsed_s}   ← every 0.25 s while the model is thinking. The raw text is not sent
event: delta        data: {text}
event: verification data: {ok, issues:[{kind, detail, token}], partial?, opponent_moves?}   ← kind includes "unsupported_tactic", "material_mismatch"; token = the answer text the issue is about, or null
event: done         data: {latency:{ttft_ms,total_ms}, chunks}
```
On disconnect, do not reconnect. Keep the partial text and offer only a "Resend" button (= a user click).
In `thinking`, `chars` counts the thinking text received so far: the summaries the Claude API sends with
`ANTHROPIC_THINK=true`, the thinking text Ollama sends with `OLLAMA_THINK=true`. Thinking is off by default, so the
event is rare. Only DEV builds show the
`chars`/`deltas` counts and latency numbers (`ttft_ms`, `total_ms`); users see "the coach is thinking".

The chat panel keeps the `template` text as **"summary"** and appends the `delta` text below it as **"coach"** — the LLM
answer never overwrites the summary the user is reading. Until `expect_ms` the wait shows a determinate progress bar;
after it the bar is dropped and the panel shows the elapsed seconds plus "usually takes 10–60 seconds". The question chips
[Why was it bad?] [What should I have played?] [What is my opponent aiming at?] send that exact question when clicked — still a user action;
nothing is sent on mount, focus or navigation.

The `verification` result shows under each answer. A pass is a plain status label ("✓ Checked") with nothing to expand
and no note on what the check covers. Issues are a button chip ("! N points to check"): tap, click,
Enter or Space expands its details inline below the answer (`aria-expanded` / `aria-controls`; collapsed by default, one
state per answer): one line per issue with its `detail`, led by the `token` when it is a move or square. The token is
a playable SAN chip only for the move kinds (`unsupported_move`, `illegal_move`, `role_mismatch`), only when the move is
legal for the side to move in the base position, and never when it is in `opponent_moves`; otherwise it is a plain
chip. The details are never only in a tooltip. When the expanded list is scrolled into view, the collapse
chip stays visible above it: in the coach panel's scroll area (desktop, landscape) and below the phone's sticky board.

**`verification.opponent_moves` (additive).** Optional; present only when non-empty. The normalized SANs (no
`+`/`#`) that the answer names as the other side's move — the opponent's best move, reply or threat, or the move the
opponent played — **and** that the side to move could also play in the base position. Such a token is not a playable
chip, in the issue list or in the answer body (for the coach answer, or for the summary when there is no coach answer):
tapping it would play the opponent's move as the user's move. Tokens the side to move cannot play are left out, because
they are never chips anyway. Under `partial` the field is never sent.

**Chips before `verification` arrives.** `opponent_moves` comes only after the whole answer. While the
coach answer streams, its SAN chips are drawn in their final shape but are **not playable** (`aria-disabled`, dimmed,
no click), and become playable in place when `verification` arrives, so the text does not move. A small client rule
(`frontend/src/lib/opponentRoles.ts`) reads the verifier's role phrasings in the answer as it streams (the opponent's
best move, reply or threat, the move the opponent played; Korean and English; "my/opponent's" resolved with
`factsheet.context.mover_is_viewer` as the verifier does) and never makes those tokens chips. The panel blocks the
union of that rule and `opponent_moves`, in the answer body, the summary and the issue list. The rule is wider than
the verifier (it also blocks "reply" tokens, which the verifier does not role-check, and "your opponent
threatens/wants to play X"), so a token it blocks stays plain text after `verification`. A role named after the token
("Bg5 is your opponent's best reply", in either language) is read by both; while the answer streams, that
token is an inert chip until its role words arrive, then plain text — never playable. The client rule's after-token
form needs the same ending as the verifier's, and `backend/tests/test_opponent_roles_parity.py` runs
both over one sentence table. If the stream ends without a `verification` event, the chips become playable with the
client rule alone.

**`verification.partial` (additive).** An optional field, not a new value of `ok`: `ok` stays a boolean.
It is present, and `true`, only when the active locale pack has no verifier lexicon of its own (`locales.has_lexicon`;
today only the `keys` pseudo-locale). Then the answer is not read with another language's lexicon: only the word-free
move checks run (a SAN in the answer is in the fact sheet, or is legal on the board), and bare squares (`e4`) and
piece-letter names (`Rd1`) are skipped. The issue texts come from the pack's short messages
(`chat.verify.illegal_move`, `chat.verify.unsupported_move`). Under `ko` the field is never sent, so the bytes are
unchanged. For `partial && ok` the chat panel shows no check label; `partial && !ok` shows the usual "! N points to
check" issues view. Nothing says "checked" under `partial`. The `template` event's `source` is the pack's renderer: `render_ko`,
`render_en` under `en`, or `render_keys` under the `keys` locale. The `llm_failed` error's `message` is the pack's
rendering of an `llm.*` key; the field and its code are unchanged.

**Dev-only prompt capture.** With `CHESS_TUTOR_DEV=1` and the fake LLM on, the chat route records the exact
prompt it would have sent (system prompt and messages, built by the same function as the real provider path).
`POST /api/dev/sim` returns it as `last_prompt: {locale, system, messages:[{role, content}], at}` or `null`. Without `CHESS_TUTOR_DEV=1` the dev router is not mounted and nothing is
recorded.

### Local-only guard (all responses)

- If `Host` is not `127.0.0.1`, `localhost` or `::1` (any port), 400 `bad_host` — defends against DNS rebinding.
- If a request to `/api/*` arrives with `Sec-Fetch-Site: cross-site`, 403 `cross_site` — so another site's `<img>` or form
  cannot run the engine or the LLM. Same-site requests (including the vite :5173 → :8000 proxy) pass.
  Origins listed in `CHESS_TUTOR_ALLOW_ORIGINS` are exempt.
- `X-Frame-Options: DENY`, `Content-Security-Policy: frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`.
- The SPA fallback looks only within the `frontend/dist` file list built at startup. It never hits the file system with the request path
  (this blocks SMB connections via Windows UNC paths `\\host\share` → NTLM hash leaks).

### Frontend caching

- `/assets/*`: `Cache-Control: public, max-age=31536000, immutable`. Vite puts a content hash in every file name there,
  so a new build gets new URLs.
- Files at the `frontend/dist` root (`index.html`, `favicon.svg`) and every SPA route: `Cache-Control: no-cache`. The
  browser revalidates each use, and a matching `If-None-Match` gets 304, so a rebuilt icon or `index.html` shows on the
  next load without a manual refresh.
- `/api/*` responses get no `Cache-Control` from this; SSE streams send their own (see above).

---

## 4. SQLite (`data/tutor.db`, WAL)

```sql
CREATE TABLE IF NOT EXISTS games (
  id TEXT PRIMARY KEY, source TEXT NOT NULL, source_id TEXT NOT NULL, url TEXT,
  end_time INTEGER, time_class TEXT, time_control TEXT, rated INTEGER,
  white_name TEXT, white_rating INTEGER, black_name TEXT, black_rating INTEGER,
  my_color TEXT, result TEXT, termination TEXT,
  eco TEXT, opening_family TEXT, opening_name TEXT,
  plies INTEGER, pgn TEXT, analyzable INTEGER DEFAULT 1,
  UNIQUE(source, source_id));
CREATE INDEX IF NOT EXISTS games_end_time ON games(end_time DESC);
CREATE INDEX IF NOT EXISTS games_filter ON games(time_class, opening_family, my_color);

CREATE TABLE IF NOT EXISTS evals (
  pos_key TEXT NOT NULL, engine_id TEXT NOT NULL, budget_key TEXT NOT NULL,
  root_moves_key TEXT NOT NULL DEFAULT '',
  depth INTEGER, seldepth INTEGER, nodes INTEGER, time_ms INTEGER,
  exact INTEGER NOT NULL DEFAULT 1,      -- 1 if the time cap did not fire and there is no bound
  multipv_json TEXT NOT NULL, created_at INTEGER NOT NULL,
  PRIMARY KEY (pos_key, engine_id, budget_key, root_moves_key));
-- The app never deletes rows here; `python -m chess_tutor.dev.evals_cache` reports the size and prunes rows no
-- budget or engine the app runs can read (dry run by default, backup first).

CREATE TABLE IF NOT EXISTS judgements (
  game_id TEXT NOT NULL, ply INTEGER NOT NULL, engine_id TEXT NOT NULL, budget_key TEXT NOT NULL,
  wc_before REAL, wc_after REAL, drop REAL, label TEXT,   -- wc_*: legacy win chance, NULL in new rows
  near_threshold INTEGER, best_san TEXT, played_san TEXT, played_rank INTEGER,
  ok_moves_json TEXT,
  score_before REAL, score_after REAL, mate_before INTEGER, mate_after INTEGER,  -- pawns, mover POV
  PRIMARY KEY (game_id, ply, engine_id, budget_key));
-- Older databases get the score columns via ALTER TABLE at startup (db.ADDED_COLUMNS / _migrate, re-checked under the write lock). Rows that still carry
-- only win-chance values are re-judged once at startup (jobs/rejudge.py): from the cached engine evals (evals table,
-- same function as the baseline pass) when both positions are cached, otherwise by inverting the stored win chance
-- (±1 cp; a stored mate becomes ±10 with an unknown mate count). Idempotent: re-judged rows have wc_* = NULL.

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, target TEXT, params_json TEXT,
  state TEXT NOT NULL, done INTEGER DEFAULT 0, total INTEGER DEFAULT 0,
  created_at INTEGER, started_at INTEGER, finished_at INTEGER, error TEXT);

CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, game_id TEXT, ply INTEGER, line_json TEXT, created_at INTEGER);

CREATE TABLE IF NOT EXISTS messages (
  id TEXT PRIMARY KEY, session_id TEXT NOT NULL, role TEXT NOT NULL,
  content TEXT, template TEXT, verification_json TEXT,
  provider TEXT, model TEXT, ttft_ms INTEGER, total_ms INTEGER, chunks INTEGER,
  created_at INTEGER);
CREATE INDEX IF NOT EXISTS messages_session ON messages(session_id, created_at);

CREATE TABLE IF NOT EXISTS accounts (
  platform TEXT NOT NULL, username TEXT NOT NULL, username_lc TEXT NOT NULL,
  added_at INTEGER, last_import_at INTEGER, cursor_json TEXT,
  fetched_from INTEGER, fetched_until INTEGER,   -- older DBs get them via ALTER TABLE on start
  PRIMARY KEY (platform, username_lc));

-- markers of one-off startup passes, e.g. key 'rejudge_book'
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER);

-- book plies of a game (comma-joined) for the list's accuracy; a row is used while `digest` = the loaded book's
CREATE TABLE IF NOT EXISTS book_plies (game_id TEXT PRIMARY KEY, digest TEXT NOT NULL, plies TEXT NOT NULL);

-- engine-free play-style features, one row per game (style/extract.py). Rows whose version differs from
-- STYLE_FEATURES_VERSION or whose stored my_color differs are recomputed by the indexer.
CREATE TABLE IF NOT EXISTS style_features (
  game_id TEXT PRIMARY KEY, version INTEGER NOT NULL, computed_at INTEGER, features_json TEXT NOT NULL);

-- engine deep check: one row per owner move; the game marker is written in the same transaction
CREATE TABLE IF NOT EXISTS style_deep (
  game_id TEXT NOT NULL, ply INTEGER NOT NULL, budget_key TEXT NOT NULL, version INTEGER NOT NULL,
  label TEXT, "drop" REAL, motif_refutation TEXT, motif_missed TEXT, subtype TEXT,
  phase TEXT, clock_state TEXT, detail_json TEXT,
  PRIMARY KEY (game_id, ply, budget_key));
CREATE TABLE IF NOT EXISTS style_deep_games (
  game_id TEXT NOT NULL, budget_key TEXT NOT NULL, version INTEGER NOT NULL, engine_id TEXT,
  computed_at INTEGER, moves INTEGER, failed INTEGER, my_color TEXT,
  PRIMARY KEY (game_id, budget_key));
-- the cache keys a deep check searches in a game, newline-joined: lets the start estimate count only
-- uncached positions without replaying the PGN; ignored when my_color differs from the game's now
-- plan_version: keys of another deep.PLAN_VERSION (or NULL) are stale and rebuilt
CREATE TABLE IF NOT EXISTS style_deep_keys (
  game_id TEXT PRIMARY KEY, my_color TEXT, pos_keys TEXT NOT NULL, computed_at INTEGER, plan_version INTEGER);
```

`style_deep.label` is NULL when a search failed; `motif_*` hold a motif name, an abstention (`no_material`,
`material_unexplained`, `not_the_difference`, `also_won_by_played`, `same_capture_played`, and `short_line` = a
`no_material` line shorter than the 8-ply window, which cannot claim "no material") or NULL (not measured: not an error, in the best set,
or no line); `clock_state` = `low`/`ok` (clock **before** the move vs 10% of base) or NULL. A game is done when its marker
has the current `version` and `budget_key`, `failed = 0` and the same `my_color` as the game now.

`pos_key` = the first 5 fields of `board.fen()` (fullmove removed).
`budget_key` = the `n800000/t15/mpv3` format (`Budget.key`).
`accounts.username` is as typed; `cursor_json` = Lichess `{"since_ms": int}` / Chess.com `{"months_done": ["YYYY-MM", ...], "partial"?: {"YYYY-MM": epoch_s}, "gone"?: ["YYYY-MM", ...]}`.

---

## 5. Fact Sheet (`factsheet/v1.5`)

Versions: v1.2 made every evaluation a pawn score (`Line.score`, `engine.played.score`, `judgement.drop` /
`score_before` / `score_after` / `mate_before` / `mate_after` / `decided`, `threats.*.gain`, `counterfactual.score` /
`vs_best` / `vs_played`; no `wc`, `drop_wc` or `gain_wc` keys). v1.3 filled the `tactics` block ("Tactics" below,
`docs/TACTICS.md`). v1.4 added the `positional` block and dropped the `features.delta` row `pawn_weakness`
("Positional" below, `docs/POSITIONAL.md`). v1.5 gave the human-text fields locale-neutral names: `judgement.label_text`
/ `honesty_text`, `material.text`, `castled_text`, the worst piece's `type_text` / `reason`, `delta[].feature_text`,
`fact_lines[].text`, `motif.name` and `positional.tag`. The rest of the API dropped the `_ko` suffix in the same step:
error bodies carry `message`, `ImportSnapshot` `phase_text`, the chat `status` event `note`, verification issues
`detail` and the deep-check motifs `name` (sections 2 and 3). A field ends in `_text` where the bare name already
holds the key it is rendered from (`label`, `castled`, `type`, `feature`, `phase`).

The schema is **total**: arrays are never `null` but `[]` (= the engine reported nothing),
and anything not computed is `null` + its section id in `coverage.not_computed`.

Sections **actually filled** in this scope:
`context`, `engine` (multipv/played/judgement), `threats`, `features.now` (material, bishop pair, pawn structure, king safety, space, development),
`features.delta` (best vs played move, 0~4 items), `tactics.hanging`, `tactics.refutation`, `tactics.missed`,
`tactics.pins`, `tactics.mate_threats`, `positional`, `engine_plan.trades`, `depth_width`

In this scope, `null` + `not_computed`:
`principles`, `notes`, advanced items of `features.*_line`, `tactics.forks_available` (deliberately never built: a
static "fork possible" list is mostly false at this level), `context.structure_types`, `context.opening.wikibooks_key`.
`tactics.refutation` / `tactics.missed` are `null` (and listed) when they are not measured for this move (see below).

**Tactics (v1.3).** Built by `analysis/factsheet.tactics_section` from lines the sheet already has (no engine
call; ~1.5 ms per line):
```
tactics = {
  hanging: [...],                 // attacked and undefended (no SEE) on the board the review shows
  hanging_basis: "after_played" | "before",   // that board: after the played move, else the sheet's position
  refutation: Motif | Abstain | null,   // the opponent's best line after the played move
  missed: Motif | Abstain | null,       // the best line before the move (what the best move did)
  pins: [{pinned_color, absolute, pinner_square, pinner_piece, pinned_square, pinned_piece,
          behind_square, behind_piece, against: "mover"|"opponent"}],   // always an array
  mate_threats: [{color, to_move, san, uci, by: "mover"|"opponent"}],   // exact mate in 1; always an array
  forks_available: null
}
Motif = {motif, reason_key, piece_square, target_squares[], target_pieces[], line_plies, gain, start_ply,
         key_ply, move_uci, move_san, pre_uci[], captured, piece?, sub?, mate_in?, moved_square?}
Abstain = {motif: "none", why, gain, line_plies, exchanged?, material_gap?}
```
- `hanging` (`factsheet.review_hanging`) is what the viewer has to deal with now: measured after the played move,
  empty on a finished board. The piece that just captured is left out while its capture is an even or better trade
  (SEE ≥ 0: Bxf6 with gxf6 to come is an exchange in progress). An attacker counts only if it can really take: not an
  absolutely pinned piece off its line, and not a piece pinned to a more valuable one (the `motifs.line_pieces` relative
  pin, e.g. a knight in front of its queen).
- `motif` ∈ fork, discovered_attack, discovered_check, pin, skewer, pinned_defender, removal_of_defender, overload,
  recapture_allows_mate, trapped, hanging, loose_material, promotion, threatens_mate, mate, back_rank_mate.
  A name is given only when the "explains" rule verifies it on the line (`analysis/motifs.explain_line`: the motif starts
  on an attacker move at ply 0/2/4, the line gains ≥ 2 pawns of material within 8 plies or mates, and the targeted piece
  is actually captured by a clean capture).
- `reason_key` refines the name (`pin_absolute`/`pin_relative`, `double_check`, `mate_engine`, `mate_far`,
  `hanging_moved_into_attack` / `hanging_ignored_threat` / `hanging_defender_moved_away` / `hanging_line_opened`).
  `sub` carries the hanging subtype (refutation only).
- Pieces are python-chess symbols (uppercase = White). `gain` is the attacker's material gain in pawns (integers).
  `key_ply` is the index of the key move in the line, `pre_uci` the moves before it, `move_uci`/`move_san` the key move
  (the board draws it in the position reached by `pre_uci` from the line's start: after the played move for
  `refutation`, before it for `missed`). `captured` is the most valuable target actually taken.
- `why` ∈ `no_material` (the line moves less than 2 pawns of material), `material_unexplained` (it does, but no motif
  explains it), `not_the_difference` (refutation: the best line loses the same material, `material_gap` < 2),
  `also_won_by_played` (missed: the played line wins the same material), `same_capture_played` (missed: the played move
  captured on one of the motif's target squares, or the played line captures the same piece there within the window).
- Measured only for `inaccuracy`/`mistake`/`blunder` outside the best set; otherwise both are `null`.


**Positional (v1.4).** Built by `analysis/positional.positional_section` (python-chess only, ~0.15 ms):
```
positional = {
  basis: "after_played" | "before",   // the board measured: after the played move (the review board), or the
                                       // sheet's position when there is no played move
  viewer: "white" | "black",          // context.viewer_color, else the mover
  decided: bool,                      // |eval of that board| >= 5 (mate counts); without an eval |material| >= 5
  game_over: bool,                    // mate, stalemate or insufficient material: no items
  items: [Item],                      // at most 2, ordered; [] when decided or nothing qualifies
  none: bool                          // items == []
}
Item = {kind, owner: "me"|"opponent", color: "white"|"black", square, ...facts}
  weak_pawn:     type: "isolated"|"backward", doubled, attackers, defenders, heavy_file, heavy_piece, heavy_square
  king_shelter:  damaged (shield files advanced or missing), files[], heavy: [{file, piece, square}] (strongest first:
                 the king's file, then a queen, then the nearer piece), colour: "light"|"dark"|null
  passed_pawn:   to_go (squares to promotion)
  outpost_piece: piece: "knight"|"bishop", rank (the piece side's rank 4..6)
  rook_seventh:  pawns_on_rank, pawn_squares[], king_back
```
- `owner`/`color` = the side whose **weakness** it is: for `passed_pawn`, `outpost_piece` and `rook_seventh` the
  piece belongs to the other side. Definitions, order (king shelter > passed pawn > outpost > weak pawn > rook on the
  7th; viewer's own first; at most one weak pawn per side) and evidence: `docs/POSITIONAL.md`.
- Facts about the current board only — never the reason for the judgement. An asset (`passed_pawn`, `outpost_piece`,
  `rook_seventh`) is left out when the side to move can win it now (legal capture, SEE gain ≥ 2, ≥ 1 for a pawn).

`judgement` = `{drop, label, label_text, badge, near_threshold, label_band:[str,str], ok_moves[], honesty_text, confidence,
score_before, score_after, mate_before, mate_after, decided, best_san, played_san, played_rank, best_set[], in_best_set,
book, book_run?, draw?, draw_outcome?, allowed_draw?}`
(pawns, mover POV; `ok_moves` = MultiPV moves within 0.5 pawn of the best; `best_set` = MultiPV moves less than 0.2 pawn
below the best, top move first; `decided` = `"winning"` | `"losing"` | null; `book_run` (additive, only with `book`) =
whether every earlier move from the start of the board's move stack was a book move too, `factsheet.in_book_run`). `best_set`/`in_best_set` are additive in
v1.2: screens and the coach prompt recompute them with the same rule when an older sheet lacks them.
`book` (`{eco, name}` or null) is additive too; an older sheet without it is treated as not a book move.
`draw` is present only when the judged move was the game's final move and made a claimed draw:
`"repetition"` (threefold or fivefold) or `"fifty"` (50- or 75-move rule); absent otherwise. `draw_outcome` comes with
it: `"gave_up"` (before-score ≥ +0.5 for the mover), `"saved"` (≤ −0.5) or `"level"`. The card's "why" line then says how the game
ended; the `honesty` sentence of the chat summary also says who was ahead before (e.g. "It became a draw by repeating the same moves. Before that you were ahead (my eval
+5.2).", "Your opponent saved a draw by repeating the same moves. …"), never calls the move the engine's best, and (for `gave_up`) names the
recommended move (a move other than the played one that beats the draw) as the way to keep playing. For
`saved` there is no recommended move (`no_recommendation: "saved_draw"`): the card has no best, alternatives, delta, plan
or width line, the "why" line says "…saved a worse game as a draw.", the fact panel drops the best move from the card header and the
best-line strip, and the board draws no best arrow (the played move is the only solid arrow). The node context carries `claimed_draw` for that ply
only (`api/deps.node_from_row`, not part of the sheet).
**Recommended move** (additive): `engine.recommended`, `engine.no_recommendation`, `engine.alternatives`,
and `stale: true` on stale `engine.multipv` lines. One source for "which move do we recommend here"
(`analysis/recommend.py`); the card, the best move in the fact panel's header and its best-line strip, the board's best
arrow and its faint "other decent move" arrows and the coach FACTS all read these fields, never `multipv[0]`.
```
recommended = null | {uci, san, score, mate, pv_san, pv_uci, reason: "top" | "avoids_draw"}
no_recommendation = null | "played_best" | "played_equal" | "saved_draw" | "no_better" | "terminal" | "no_lines"
alternatives = [{uci, san, score, mate}]
Line += {depth?, stale?}
```
- Units and view: pawns, the **mover's** view (like `Line.score`). Lines stay in the **engine's MultiPV order**, and a
  position's eval is MultiPV 1 everywhere (judgement, eval graph, eval bar, stream) — nothing is re-ranked by score.
- **Stale lines.** A node-limited search that stops mid-iteration leaves the lines it has not re-searched with the
  previous, shallower depth's score, so such a line can score above MultiPV 1 without being a better move (re-running 49
  such positions at the same budget: 47 had depth = MultiPV-1 depth − 1). New cache rows keep each line's `depth`
  (additive; older rows have none). The pitfall is a shallow line that looks as good as or better than MultiPV 1, so a
  line is stale when its depth is below MultiPV 1's **and** it scores at least MultiPV 1 − `SAME_SEARCH_EPS` (0.05 pawn)
  for the side to move, or — without depths — when it scores more than 0.05 above MultiPV 1. A shallow line clearly below
  MultiPV 1 is not stale and can be an alternative (real searches at the chat budget: about 20% of lower lines
  are one depth shallower, all of them below line 1). Comparisons use the unclamped value (`cp / 100` when the line has a
  cp, not the ±10-clamped score); a mate for the side to move ranks above any cp and a mate against it below. MultiPV 1 is
  never stale. Older cache rows carry no per-line depths, so the score rule decides there. Stale lines are never promoted, recommended, listed as alternatives or named as "good move", and screens never show
  their score against the recommended move (the dev fact-sheet tab marks it "value from a shallower search").
- `recommended` is MultiPV 1 (`reason: "top"`), or null when:
  `played_best` — the played move is MultiPV 1 (the card calls it "the engine's best move", the board "best = played");
  `played_equal` — the played move's same-search line is not stale and within 0.05 of MultiPV 1 (the card says "no
  difference from the best move", the board "no difference from best", and no other move is offered as best);
  `saved_draw` — the move saved a lost game by a claimed draw (`draw_outcome: "saved"`);
  `no_better` — at a claimed draw (`judgement.draw`) or an allowed draw (`judgement.allowed_draw`) the first
  line that is neither the played move nor a `draw_allowing` move, and is not stale, does not beat the game result
  (`score_after`, 0.0) by more than 0.05 (else that line is recommended: `"top"` when it is MultiPV 1, else
  `"avoids_draw"`);
  `terminal` — the sheet's board is over (`gamefacts.board_terminal`); `no_lines` — no engine line.
  A stale played line (or a played move outside the MultiPV) is not evidence: MultiPV 1 is recommended and the judgement
  (the after-search) says how much the move lost.
- A recommended move is MultiPV 1 (`best_san`, the first member of `best_set`) or, at draw plies, `best_set` is empty.
- **A move that ends the game** (checkmate, stalemate, too little material, or a draw by rule on its last move) gets
  `engine.played.ends_game = {kind, winner}` (`kind` as in `facts.final`). The sheet then keeps the result and the
  judgement only: no null-move probe and no after-best threat (`threats.*` null and in `not_computed`), `tactics.hanging`,
  `pins` and `mate_threats` empty, no `features.delta`, an empty `engine_plan`, no width or revealed depth
  (`depth_width.width_ok_moves` / `revealed_depth_plies` null), no `positional.items` and no `alternatives`. The
  recommended move stays (a stalemate that throws a win away names the move that kept it). The card has the judgement and
  the why line (`why.game_over`: "Nf3# is checkmate.", "Kxg2 is stalemate, so the game is a draw.", plus the better move
  for a bad one; a claimed draw keeps `why.claimed_draw`), and the template answer is the result (`conclusion.game_over`)
  and the judgement, with no evidence, principle or next step.
- `alternatives`: the MultiPV moves in `judgement.ok_moves`, in engine order, minus the recommended move, the played move,
  the `draw_allowing` moves and stale lines, and no more than 0.5 pawn below the recommended move (else below the played
  move's value). The card's "similarly decent move" line and the board's faint arrows use them.
- The sheet's "best line" for explanations (the `features.delta` comparison, `engine_plan`, `threats.after_best`,
  `tactics.missed`) is the recommended line; when there is none it is the played move's line for
  `played_best`/`played_equal`, otherwise none (those sections are then not computed).
- Stored rows are not changed by the recommendation: the judgement is MultiPV 1.
- Older sheets without these fields (hand-made test sheets, frozen snapshots) are measured by the card with the same
  function from `multipv`, `played`, `judgement` and `draw_allowing`.

`allowed_draw` is present only on the first ply of a draw cap (ply n−1 unless the moves after it were forced; the side that let the
opponent claim the draw), and only when the cap binds: the engine's after-score for the mover was above 0.0, so
`score_after` is 0.0 (`mate_after` null) instead. The move is then judged like a claimed draw: the drop to 0.0 with the
normal thresholds, without the decided-position softening, the best-move set, the MultiPV rank or the book rule (the
history-blind engine may rank the move that allows the repetition first). `ok_moves` leaves out the played move,
`engine.played.score` is the capped value, and the `tactics.refutation` line is not built from the after-search (the
drop came from the claim, not from that line). The honesty reason key is `allowed_draw`. When the engine already rated
the position at or below 0.0 for the mover, the move keeps its normal judgement. The node context carries
`allowed_draw` for that ply only. Both keys come from `GameFacts.judge_rules`.
With `allowed_draw` the sheet also has `engine.draw_allowing` (additive): the UCI of every MultiPV move after which the
opponent could claim the same draw (`gamefacts.allows_draw_claim`, from the node's move stack). The texts say why: the
`honesty` sentence (chat summary only) "After this move your opponent made a draw by repeating the same moves. Before that you were ahead (my eval +6.3).", the "why"
line "…let your opponent reach the same position a third time. You lost 6.3 points with that draw." (or "It was a level game, so it was not
a big loss." under 0.5), the conclusion "…a blunder that opened the way to a draw for your opponent (6.3-point drop).", a principle (bad labels
only) and a "what to look for next" (`honesty.allowed_draw`, `why.allowed_draw`, `conclusion.allowed_draw`,
`principle.allowed_draw`, `next.allowed_draw`; numbers are the sheet's `score_before` and `drop`, invariant C2). The best
line, the panel's "best" box, the best-line strip and the "a move that keeps the game going" clause name the recommended move:
the first line that is neither the played move nor in `draw_allowing` and beats the draw the move got (`score_after`) by
more than 0.05; otherwise there is none (`no_recommendation: "no_better"`). `alternatives` leave out `draw_allowing`
moves, so the card and the board's faint "other decent move" arrows do too. The plan and width lines are dropped when the
recommendation skipped the first line (`reason: "avoids_draw"`) or there is none (`card.select.blind_top_line`).
Screens show an `ok` book move as "theory" (neutral grey badge, `viz_palette.judgement.book`, its word from the
frontend pack's `judgement.bookBadge`) instead of no badge, while the game is still in its run of book moves from the
start (`/judgements` `book`; the card header follows that row on the main line); a book mistake/blunder keeps its `?`/`??` badge and the card
says it is theory but loses N points. The card and chat text call a move theory under the same rule (`judgement.book_run`;
`card.select.book_shown`); a move back in the book by another move order keeps its book grade but is told as an ordinary
move.
`honesty_text` is an **instruction for the LLM** (raw drop values, "… do not state flatly") and is only used in the coach
prompt and the verifier. The fact panel shows neither it nor the `honesty` line of `fact_lines`: the card states the
judgement (label, drop, evals, best move, lines) and never explains the judging rules or qualifies its own judgement
(no near-threshold, decided-position or noise notes, no `≈` marker on badges; a move left `unjudged` shows no grade at
all). The `honesty` line is the pack's honesty renderer: a plain polite sentence in pawn scores, from the viewer's
side (e.g. "A 1.1-point drop is on the border between 'inaccuracy' and 'mistake'. …", "The game is already decided here
(my eval −6.3). …"). Of it, only the claimed- and allowed-draw sentences reach a screen (they head the chat `template`
answer).
A drop is always written as a change ("3.3-point drop", "you lose 1.0 point"), never as "eval −3.3": an evaluation value
("my eval +0.7") and a drop must not share a label.
The honesty line comes first in `fact_lines` for near-threshold judgements and for both decided cases.

`features.delta[]` = `{feature, feature_text, best, played, best_data, played_data, changed}` compares the positions
at the end of the best line and of the played line (`factsheet.walk_quiet`): each line is followed at least
`DELTA_PLIES` (4) plies, then on until it is quiet (side to move not in check, the line's next move no capture or
promotion; where the line ends, no SEE-winning capture), at most 12 plies. The table is built only for a bad move
outside the best set (a move as good as the best has no difference to explain), only when both lines reach a quiet
position, and never when either line mates (the recommended line or the after-move line has a mate score, or the move
mates): then it is `[]` and `features.delta` is in `coverage.not_computed`. `features.delta_info.quiet` says whether each
line got there. Rows are `material`, `bishop_pair`, `passed_pawns`, `king_safety` and `development`, each only when the
two values differ by at least `features.DELTA_MIN` (1, except 2 for king safety's aimed pieces and for development:
on the audit corpus a difference of 1 showed up on about a third of the moves that lost nothing, a difference of 2 on
3–4% of them); `changed` is always true. Space, the least active piece and hanging pieces at the end of a line are not
rows: their differences were spread the same on bad moves as on moves that lost nothing. There is no
`pawn_weakness` row (compared between the best and the played line it reads as "this move weakened the pawns", which
the data does not support); screens skip such a row in an older sheet.
`best`/`played` are the mover-POV strings; `best_data`/`played_data` are the same values as structured data
(e.g. `{"diff": -2}`, `{"has": true}`), so the text can be re-rendered for the viewer.

`depth_width.revealed_depth_plies` (`factsheet.revealed_depth`) is set only for a bad move outside the best set: the
refutation ply (1 = the opponent's reply) from which the mover stays at least 1 point below the material **before the
move** until the line's quiet end (at least `DELTA_PLIES` plies; at a line's end what the side to move can still take
back counts for the mover). A recapture that only finishes the played move's own exchange is therefore no loss. The
card's width line ("There is only one decent move in this position.") gets its tail ("The loss shows up as material
about N moves later." / "The difference is positional: …") only for such a bad move.

**Perspective ("me" vs "opponent").** `context.my_color` is the side that **plays the judged move** (the mover),
not the game owner: the judgement asks "how much did the mover lose". `context.viewer_color` is the game owner's
colour and `context.mover_is_viewer` says whether the viewer played this move. `context.viewer_known` (default true) says whether
the owner's colour is known; when false the viewer is taken to be White and every sentence of `fact_lines` and the
`template` answer names the sides by colour ("White's eval", "White's rook on a1", "Black takes it") instead of
"my eval" / "you" / "your opponent" (`locales.pack_common.viewing`; the coach FACTS keep the viewer's person). All numbers (`cp`, `score`, `drop`,
`score_before/after`, threat gains) are mover-POV. A few sheet strings are mover-POV too — `features.*.material.text`,
`features.delta[].best/played` and the decided-position `judgement.honesty_text` ("an already lost position (eval −6.0)");
`worst_piece.*.reason` names blockers neutrally ("a piece of the same side"). The sibling key `fact_lines`
(`render_fact_lines`) is always **viewer-relative**: "my/opponent's" means the viewer's / the opponent's side,
material and scores are the viewer's. `fact_lines` are screen text: every sentence is polite and free of developer
terms (no "SEE", "heuristic", activity ratios or plies — depths are converted to full moves, 1 move = one white and
one black move). They are rebuilt from the structured values (`material.diff`, `delta[].best_data/played_data`,
`worst_piece.mobility`), so the mover-POV sheet strings — which also feed the LLM prompt — stay unchanged.
Korean particles after SAN, squares and piece names are chosen by `locales/ko/josa.py` (by the final sound of tokens such as `Rf8`, `O-O`, `e8=Q`,
`Rf1`); a piece with its square is written square-first ("my g8 knight") so no particle follows a parenthesis.
Screens show `fact_lines` (except the `honesty` line), never the mover-POV strings directly.
Only a bad move outside the best set has `delta` lines; the card drops rows of other features from an older sheet.

`fact_lines[]` = `{kind, text, squares[], moves[{san, uci, role}]}`. The fact panel lifts two kinds into its
summary card at the top and lists the rest under a collapsed "details" section:
- `judgement` — the card heading (badge, label, the drop as a change, e.g. "3.3-point drop" / "opponent's 3.3-point drop", and the
  viewer-POV evaluation before → after, e.g. "my eval +4.0 → +0.7") is built from `engine.judgement`; the line itself is not
  repeated in the list.
- `why` (right after `judgement`) — one plain polite sentence built only from sheet facts: for an inaccuracy /
  mistake / blunder, the opponent's best reply after the played move (`threats.after_played`, the first refutation
  move), the piece that reply moves and the pieces standing on its `targets` squares (read from `context.fen` +
  the played move), then the best move; for the best move or an `ok` move, that fact (and, when the played move is
  the best move, what happened to the pre-move threat **after the played move** — `threat_prevented` /
  `threat_defused` follow `threats.after_played`, the line the board draws, not `after_best`). No `why` line for
  `unjudged`. Without `context.fen` no piece names are given.
Threat lines name the targeted pieces the same way ("a move aiming at my e7 queen") instead of the generic kind when the
targets are known.
The chat `template` event (`render_answer`) follows the same rules: viewer-relative "my/opponent's", polite register,
principles phrased without "my/opponent's" (they read as general advice at the opponent's moves too), and no judging
rules. It opens with the conclusion; a decided position opens instead with who is well ahead and the pre-move eval
(`conclusion.decided`: "You're well behind (−9.0).", "Black is well ahead (White's eval −9.0)." when the owner's colour is
unknown), and only a claimed or allowed draw puts its `honesty` sentence first.
- `motif` / `motif_missed` — short card lines ("tactic: fork · opponent's move Nf6+", "missed tactic: pin · my move d5"; the board
  arrow label says the same, "fork · opponent's move") with an extra
  `motif = {which, key, name, semantic, base: "after"|"before", pre_uci[], move_uci, move_san, piece_square,
  target_squares[]}`. The card shows them under `why` with the palette glyph of `semantic` (`threat` ✕, `best` ●,
  `pin` ⊘); hovering or focusing one moves the board to `base` + `pre_uci` and draws the key move as the solid arrow,
  the motif piece as a `motif_piece` square (outline) and the targets as `motif_target` squares (135° hatch).
  When a verified refutation motif exists the `why` sentence names it ("after Bc4, your opponent's Nf6+ is a fork hitting your king and the d7
  queen — you lose the queen."); hanging pieces are split ("…a move onto an attacked square", "you missed your opponent's threat. …").
  A missed motif adds "the better move X had a Y instead". A material clause ("— you lose the queen") needs a judgement drop
  ≥ 1.5. For a bad move whose refutation moves no material against the mover (gain ≤ 0, full 8-ply line) and whose best
  line wins nothing either, only the coach prompt gets a non-causal note (`positional_note`; neither the card nor the
  chat summary shows it): "No line within 4 moves loses a piece." (or
  "The exchanges within 4 moves are even, so material stays the same.") + "The engine rates the position after this move worse." (blunder: "The engine's reason lies in a deeper
  line.")). Other abstentions say nothing about tactics.
- `pin` / `mate_threat` — detail lines for `tactics.pins` / `tactics.mate_threats`.
- `positional` — at most 2 card lines in a "weaknesses and key squares" group, one per `positional.items` entry, at most two
  short polite sentences of facts ("Your opponent's b5 pawn is an isolated weak pawn with no friendly pawn on the next files. 2 of your pieces,
  including your rook on the b-file, aim at it, and 1 of your opponent's pieces defends it."), with an extra `positional = {key, owner, favours: "me"|"opponent", tag
  ("my weakness"|"opponent's weakness" for king_shelter/weak_pawn, "my strength"|"opponent's strength" for the asset kinds), semantic ("best" ● when it favours the viewer, "threat" ✕ otherwise), basis, marks:
  [{square, mark: "weak_point"|"key_square"|"passed_path"|"open_file", part?: "pawn"|"path"}]}`. The board draws the marks
  on the after-move board **only while the line is hovered or focused**; there are no marks otherwise.
The template answer's principle line is said only for an inaccuracy or worse and only when it follows from the reason
for the drop: a threat still there, the refutation motif's own principle (a motif without one, such as a mate, gets
none), a piece given away (`card.select.gave_away`), a forcing refutation, the only decent move, or a quiet loss whose better move frees a
stuck piece; a move that allows mate gets none, and there is no default principle. The answer also says each move once
(a reply the refutation names is not repeated as a threat; a missed tactic that names the better move replaces "the
best move is"), leads with the mate when the move allows one, and names the card's grade, never a nearby one. Only
an allowed draw has a "next" line. The question picks which evidence comes first (`select.ANSWER_FOCUS`: the
better move, or the opponent's threat), from the pack's question words.
The fact panel leaves out default lines (a king no piece aims at, equal material), names the least active piece only
when it is stuck (`card.select.stuck_piece`: at most 2 squares to go to, and not a piece that has not moved yet), says
a count of decent moves only for the only decent move (larger counts are the engine's three-line cap), lists no
trades, drops a manoeuvre that comes back to a square it left, and does not repeat a threat the "why" line names.
The coach prompt (`llm/coach_prompt.trim_facts`) gives the LLM the viewer-relative sheet sentences (material
`text`, delta `best/played`, `honesty_text` via `honesty_for_viewer`) and renames the mover's keys (`mover_color`,
`clock.mover_remaining_s`, `threats.before_move`). Scores go in as pawns, with display strings
(`judgement.score_before_text` / `score_after_text`, e.g. "+1.2", "M3") so the model does no arithmetic; the system
prompt tells it never to convert to win % (the verifier flags win-chance-like `%` numbers (`61%p`, "win chance 61%", "dropped 61%"; not "100% sure") and checks pawn drops / signed scores
against the sheet with a 0.2 tolerance, 0.5 for whole numbers).
The FACTS also carry `tactics.refutation` / `tactics.missed` (`motif`, `name`, `move_san`, the card's
`sentence`, `habit` when a principle follows from the motif; or `{motif: "none", why}` plus `note`, the screen's
no-material note), `tactics.pins` and `tactics.mate_threats`; a threat's `kind: "fork"` is passed as `"double_attack"`
(the threat classifier does not verify forks). The system prompt (persona: an amateur player) says
to name a tactic only when the sheet has it and a principle only when the sheet supports it, and the verifier flags tactic
names (fork, pin, skewer, discovered, double check, overload, removal of the defender, back rank, trapped piece, in Korean and English) that no
verified motif or pin backs (`unsupported_tactic`; a name negated right after, "it is not a fork", passes).
The FACTS carry `positional = {basis, decided, items: [{kind, owner, square, …facts, sentence}], none}`
(the card sentences), not the broad `features.now.pawns.isolated/doubled/backward/holes` lists. The system
prompt says to name a weakness or key square only from `positional.items`, never as the reason for the move's drop, and
to say there is no clear structural weakness when the list is empty. The verifier flags isolated/backward/weak pawn,
outpost/hole, 7th rank, passed pawn and king shield/king-area weakness claims that no item backs (`unsupported_positional`; a negation
right after passes; "passed pawn" is also backed by the sheet's own passed-pawn facts).
The verifier reads an illegal piece-letter + square token ("the most stuck piece is Rd1") as a piece name: it
passes when that piece stands there on a reference board or on a board along the engine lines, and is `piece_mismatch`
("Rd1: there is no rook on d1.") when the words around it name a piece; otherwise it stays `illegal_move`. A legal "Rd1" is still
a move, as is a token followed by move words ("to Rd1", "play Rd1"). Net-material claims ("I am 4 points up in material",
"4 points down in material", "3 points more material", "material is equal") are checked against the 1/3/3/5/9 balance, with no tolerance, from
the side attached to the claim (default the viewer; an unattached side word skips the claim). Questions, negations,
hypotheticals and changes ("losing material", "by giving up") are skipped; a claim after a later or conditional cue, or in a change
form ("becomes equal"), is checked against the engine-line boards (skipped without lines). A wrong one is
`material_mismatch`.

`message` in every error body, import phase/notice texts and verification `detail` are user-facing and
written in the active locale, politely ("could not find that game.").


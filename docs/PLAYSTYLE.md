# Play-style report — design note

A report over the owner's whole game history: recurring mistakes, good habits, and how each changed over time.
This note covers the backend (`backend/chess_tutor/style/`, `api/style.py`). The HTTP shapes are in
`docs/WEBAPP_CONTRACT.md` section 2 "Play style"; the thresholds are in `shared/style_rules.json`
(the Python constants in `style/rules.py` are the source of truth, a parity test keeps them equal).

## Why no engine

A typical history has thousands of games and almost none of them engine-judged; a `base` pass over every position would
take many hours. Everything below is computed with python-chess only, deterministically, in about 40 ms per game for
both sides. No LLM is involved anywhere: the report is numbers, the page writes the copy. An optional engine deep check
(below) adds what static rules cannot see.

## Scope

- My games only (`my_color` set), finished, `analyzable`, standard start.
- **Rated only.** Unrated games (a frozen rating, much weaker opponents) produce false findings such as "fixed time
  trouble" that disappear on rated games.
- **One live time class at a time** (bullet, blitz or rapid), never pooled. Daily is excluded: its clock resets every move.
- A class needs at least 150 rated games for a report.
- Features are computed for every finished, analyzable owner game (any class, rated or not), so changing the scope
  never needs a re-index.

## Definitions (per move, for the side that moved; owner view for material)

| Name | Definition |
|---|---|
| Material | P1 N3 B3 R5 Q9. `mats[k]` = balance after ply k. |
| SEE (`swap`) | Least-valuable-attacker exchange on one square. Occupancy is updated each step, so batteries and x-rays count. Either side may stop. A king captures only onto an undefended square. The first capture must be a legal move; pins are ignored after it. |
| Threat after a move | Max over the opponent's legal captures of (captured value − our best swap recapture). |
| Hanging episode (`hang_episodes`) | Immediate gain − threat ≤ −2 (not mate, not a forced mate in 2). Consecutive flagged moves by the same side form one run. The run counts as **one** episode, at its first **avoidable** move: some other legal move nets more than −2 by the same measure. A run with no avoidable move is counted as `hang_unavoidable`, which is not part of the rate and has no example. |
| Material loss (`material_loss`, `sw3`) | Material after the mover's **next** move − material before this move ≤ −2. A trade the opponent starts and the mover completes is 0. A forced mate in 2 is excluded. A move where every legal move nets ≤ −2 is counted as `material_loss_unavoidable` instead. |
| Missed free capture (`missed_capture`) | The best legal capture nets ≥ 2, and that is ≥ 2 more than the net of the move played. Net = gain − the opponent's best SEE capture afterwards. A mating capture counts 99; a capture after which the opponent has a mate in 1 counts −99. The flag is not raised when the move played is mate or a forced mate in 2. A flag where the mover was already ≥ +5 material before the move is counted as `missed_capture_decided` instead (not in the rate, no example). |
| Subtype of a lost piece (`subtype`) | The lost piece of a hanging episode is the target of the opponent's best SEE capture after the move (ties: the moved piece, then the more valuable piece, then the lower square). The lost piece of a material loss is the piece the opponent actually captured on the next ply. `moved_into_attack`: it is the piece this move placed (for castling, king or rook). `ignored_threat`: it did not move and was already en prise before the move (the opponent's SEE on its square ≥ 2); usually the opponent's last move created the threat. `other`: everything else, e.g. a defender moved away, a line was opened, or the next ply was not a capture. Events also keep `lost_square` and `attacker_square` (the opponent piece of that best SEE capture, or the piece that actually captured). Example boards mark both. |
| King-side pawn push (`kingside_pawn_push_after_castle`) | Per game and side: castled short, and within the next 10 own moves an f- or g-pawn moved without capturing while the enemy queen was on the board. Measured only when the 10 own moves after castling were played: a game that ends sooner is left out of the share and of the outcome comparison, even if a push happened. The example is the first such push. |
| King in an open centre (`uncastled_open_center`) | Per game and side, after the side's own 12th move: not castled, the king still on the c–f files (a king walked to g/h without castling is not "in the centre"), no own pawn on the d-file or none on the e-file, and the enemy queen on the board. Measured only when the side's 13th move was played. `loss`: the side's material dropped by ≥ 2 within the next 10 moves (20 plies or to the end). The example is the 12th move. |
| Mate in 1 | Exact: every legal checking move is tried with `is_checkmate`. `missed_mate1` = share of positions with a mate-in-1 where it was not played. `allowed_mate1` = our move left the opponent a mate in 1 (per 100 moves), counted only when some legal alternative did not. Forced cases go to `allowed_mate1_forced`. |
| Forced mate in 2 | The move is mate, or every legal reply leaves the mover a mate in 1. Checked only on flagged moves. |
| Time trouble (`time_trouble`) | The clock after a move < 10% of the base time. Entry = first such ply; the material balance after it is recorded. `score_in_tt` = score of games with an entry; `score_in_tt_not_behind` = the same when the balance at entry was ≥ 0. |
| Phases | Endgame if ≤ 6 non-pawn, non-king pieces; otherwise opening if the ply before the move < 20; otherwise middlegame. `seconds_by_phase` = median seconds per own move. |
| Opening clock share | Seconds spent on the first 10 own moves ÷ base time (games where all 10 have clocks). Median over games. |
| Sustained material | The same side is ±3 or more in 3 consecutive positions. `conversion` = win share when I was up; `comeback` = not-lost share when I was down; `conversion_leaks` = how the non-wins ended. |
| Castling (`castled`) | Read from the move (`board.is_castling`), games of ≥ 30 plies only; side and move number are kept. |
| Book | `analysis/book.py`: the initial run of book moves, the last book ply, who left first, and the lichess family (opening name before ":"). Chess.com `opening_family` is too fragmented to group by. |
| Expected score | `1 / (1 + 10^((opp − me) / 400))`. |

Each event keeps `{ply, fen_before, played_uci, better_uci}` (the mating move for missed mates, the best capture for
missed captures, otherwise null) for examples and puzzles. Hanging and material-loss events also keep `subtype`.

**Feature version.** `STYLE_FEATURES_VERSION` (in `style/extract.py`) changes whenever a definition above changes. The
indexer then recomputes every row of another version. The unavoidable, decided and mating exclusions all run only on
flagged moves, so they add little cost.

## Statistics

- **Opponent baseline.** Every metric is computed for the opponents in the same games: matchmaking gives a
  rating-matched reference, so "my habit" can be told apart from "everybody at this level".
- **Proportions:** Wilson intervals (also for scores, with fractional successes).
- **Per-move rates:** game-clustered ratio estimator, `Var(r) = Σ(x_i − r·m_i)² / (n(n−1)·m̄²)`. Moves inside one game are
  not independent (mistakes cluster in time trouble).
- **Comparisons:** two-proportion z (pooled) for shares and scores; `(b − a) / √(se_a² + se_b²)` for rates; a paired z on
  per-game differences for the opening clock share.
- **Verdict** (owner vs opponents): `strength`/`weakness` only when |z| ≥ 2.58 **and** the relative gap ≥ 25%; otherwise
  `neutral`. Descriptive metrics (opening clock share, seconds by phase, conversion leaks) are always neutral.
- **Periods:** windows of a fixed game count (bullet 300, blitz/rapid 150) cut from the newest game backwards; an oldest
  remainder smaller than half a window joins the next window. Calendar quarters are too uneven.
- **Change rule:** the latest window against all earlier rated games of the class (at least one full earlier window).
  - `finding`: |z| ≥ 2.58, relative change ≥ 25%, and ≥ 20 events in the latest window (rates) or a denominator ≥ 50
    (shares).
  - `watch`: any other |z| ≥ 1.96. Never presented as a finding.
  - A bad habit getting worse is a **new bad habit**; getting better is a **fixed habit**; the direction flips for good
    metrics (conversion, castling). Each change carries the owner − opponent gap before and after, so a stronger pool is
    not mistaken for improvement.
  - Placebo check: random 300-vs-rest splits fire the full rule well under 1% of the time.
- **Openings:** shown at n ≥ 30, claimed at n ≥ 100 or when the Wilson CI excludes the colour's overall score; ranked by
  score − expected (raw scores sit near 50% because of matchmaking).
- **Highlights:** at most 3 weaknesses and 3 strengths from non-neutral metrics, by |relative gap| (2 decimals);
  time-management weaknesses first on a tie. Metrics that state the same fact share a theme and only the larger effect
  is shown per verdict side: the two time-trouble scores, hanging episodes with realised material loss, and castling
  with the uncastled king in an open centre.
- **Habits:** the verdict is the usual owner-vs-opponents comparison of the share of measured games. The link to
  the result is shown as context only: for the pawn push, score − Elo expectation in flagged vs unflagged games; for the
  open centre, the share of games losing ≥ 2 material in the next 10 moves. Both are differences of means with a Welch
  95% interval, reported when both groups have ≥ 20 games. They are correlations ("they show up together"): a king can
  stay in the centre *because* it is under attack. Neither habit is in `periods` or `changes` (not placebo-tested).
- **Subtype shares** are descriptive, with a Wilson interval from 20 events. Events inside a game are treated as
  independent there; no verdict uses them.
- **Loss causes** (`loss_causes`): my losses and the opponents' losses in the same games, counted by termination.
  Descriptive, no test: a cause can be the biggest leak without being worse than peers. The page labels it "not a peer
  comparison" and shows it for timeouts only (the clock is practisable; resignation and mate are how a lost game ends,
  not why).

## Known blind spots

- **No static flag catches 1–2 pawn mistakes, forks, pins or positional errors.** Against engine-judged games,
  `material_loss` flags only gross losses (without false alarms), hanging episodes catch gross blunders only (about
  half precision), and plain mistakes go unflagged. The page says this and never presents flags as engine judgements.
- Missed captures include some checks that may be as good, so the page says "a capture was available", not "you missed
  the best move".
- A capture that mates also counts as a missed capture when not played (it is a missed mate too).
- "Avoidable" is static: some legal move nets more than −2 one ply deep. A move that avoids the immediate loss but loses
  later still counts as an alternative.
- "Decided" is material (≥ +5), not an engine evaluation, so it misses positional and mating advantages.
- A 2-ply swing rule and a "newly created threat only" hanging rule were rejected (the first misfires on every
  opponent-started trade, the second had very low recall). Tilt, session index, time of day, early queen moves,
  captures per game and flank pawns showed nothing beyond noise and are not reported.
- Opponent comparisons treat owner and opponent samples as independent although they share games; the per-game pairing
  would tighten some intervals.

## Storage and indexing

- `style_features(game_id, version, computed_at, features_json)`; a row is stale when its `version` differs from
  `STYLE_FEATURES_VERSION` or its stored `my_color` differs from the game's. A game whose extraction fails gets an error
  row (not retried until the version changes) and is left out of the report.
- The indexer starts when `/api/style/status` or `/api/style/report` sees missing rows (never at startup), indexes the
  newest games first in chunks of 25 committed per chunk, re-checks for games imported meanwhile, and is cancelled in
  the lifespan before the engine pools and the DB close (it waits for the game in progress, at most ~130 ms).
- The report is cached per class until a feature row is added or rewritten. The key is the class, version, DB path,
  row count, max `computed_at` and in-process write count; the row count uses the same condition as `load_records`.
  `indexing` is attached per request.
- While indexing is incomplete (`done < total`), the report says `partial: true` and `changes` is empty. Indexing runs
  newest first, so a half-indexed class would compare a full latest window with a partial past.
- More than 25 missing games are computed in **one spawned worker process** (spawn context, imports no engine or API
  module; `CHESS_TUTOR_STYLE_WORKER=0` forces the thread path, which the test harness sets). Extraction in a thread
  holds the GIL and makes `/api/games` many times slower during indexing; the worker keeps it near idle latency. The
  worker exits when the server process dies.

## Engine deep check

An optional, user-started tier: "look deeper with the engine" re-checks the owner's moves in the newest 50, 100 or 200
games of the selected class with Stockfish. It finds what the static rules miss (1–2 pawn mistakes, forks, pins, moves
that lose no material) and names a tactic only when the engine's line proves it. Code: `style/deep.py` (job,
classification, tables), `style/deep_aggregate.py` (pure report), `api/style_deep.py`; contract: section 2 "Engine deep
check".

**What it does per game.** The position before and after every owner move is searched with budget `style_deep`
(depth 16, time cap 3 s, MultiPV 1) on the batch pool, at most 2 searches at a time, through the evals cache and
single-flight, so a cancelled or repeated run only searches what is missing. Moves are judged with the base pass's rule
(`jobs.runner.judge_played`: `severity.judge` thresholds, best set, book, claimed and allowed draws). Inaccuracies or
worse are classified with the fact sheet's own `tactics_section` (`motifs.explain_line` on the refutation and on the
best line, the same conservative material rules and gates, see `docs/TACTICS.md`); abstentions are stored as such. The
rows of a game and its marker are written in one transaction (`style_deep`, `style_deep_games`, versioned by
`STYLE_DEEP_VERSION`). A game with a failed search is re-done by the next run; a classifier error leaves the move's
judgement and stays silent about the tactic.

**Why depth, not nodes.** With MultiPV 1 a node-limited search stops in the middle of an iteration, and many PVs come
back cut to 2 plies. The motif rules look at an 8-ply window, so a cut line can only abstain. Depth 16 finishes its
iteration: about 1% of PVs are that short, at a median of 0.15 s per search, and the time cap is almost never hit.

**Scope of the report.** Every deep-checked game of the class (several runs add up); the page always shows the number of
games and the date range. Rates are per 100 judged owner moves (positions already ≤ −5 are `unjudged` and left out),
game-clustered as elsewhere. Motif shares are of the errors (inaccuracy or worse) with a refutation / best line, with a
Wilson interval from n = 20; they are descriptive, no verdict. **A motif with fewer than 10 cases is never named**: it
only adds to "other tactics N times (M kinds)". The "mistakes where no material changed hands" share
uses exactly the review card's condition (`positional_note`): both lines move no material in the full 8-ply window; the
page says what was not seen and that the engine rates the position worse, never "a positional problem". A `no_material`
line shorter than the window is counted as `short_line`. Abstentions are counted in the report but the page draws no
rows for them (a reason would explain the tactic rules, not the moves). Clock: the clock
**before** the move below 10% of base vs the rest, shown only with ≥ 30 judged moves on both sides, as co-occurrence;
its z treats both groups as independent although they share games. The done marker keeps `my_color`; a game whose owner
colour changed is re-checked.

**Against the review page.** Example links open the move's card, which searches at the deeper `chat` budget
(800k nodes, MultiPV 3), so the review can drop a name the deep check gave. The page says so.

**Estimate and re-runs.** The start chips count only the distinct positions that are **not cached** under
`style_deep` for the current engine, plus a re-classify cost per game (`RECLASSIFY_SECONDS_PER_GAME`). The position keys
of a game come from replaying its PGN, so they are stored in `style_deep_keys` (with `PLAN_VERSION`) when the job plans a
game. The status call never replays games: stale games are counted by their plies and marked `pending` while
`KeyFiller` rebuilds their keys one game at a time with a short pause, and the page polls until the estimate settles.
The class being viewed is filled first. Games never deep-checked count their plies (a slight overcount: their opening
positions are often cached). When nothing needs the engine (a `STYLE_DEEP_VERSION` bump), the chip says
"reclassifying without engine searches (a few seconds)". A choice that needs ≤ 5 searches, each costed at the 3 s cap,
says so. Positions that hit the 3 s cap at depth 16 are never stored and are searched by every run.

Known limit: a cache row with broken JSON counts as cached both in the estimate and in the job's `positions_total`
(`cache.cached_keys`); `get` then searches it again, so such a run can take a little longer than shown.

**Blind spots.** Depth 16 is shallower than the review (`chat`); deeper material behind a "quiet" error is not seen.
The selection uses the report scope at the time of the run; games indexed later are not in the set until the next run.

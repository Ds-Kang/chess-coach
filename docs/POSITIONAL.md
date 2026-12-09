# Weaknesses and key squares in the review

The review card shows structural weaknesses and strategic key squares for **both sides**, with the same rules for
each: what is weak for the opponent, what is weak for me, and where a piece holds a key square. Most positions have
none, so the group stays silent unless something clear is there.

Code: `backend/chess_tutor/analysis/positional.py` (detectors, `select`, decided gate), `analysis/factsheet.py`
(`positional` block), `card/select.py` (line plans, `positional_marks`), `locales/<tag>/render.py` (card copy),
`llm/coach_prompt.py`, `llm/verify.py` (`unsupported_positional`). Frontend: the fact panel's positional rows and
`board/viz.ts` (board marks). Contract: section 5 of `WEBAPP_CONTRACT.md` ("Positional").

## What the card shows

- One position: the board the review page shows by default, i.e. the position **after** the played move (the root
  position at ply 0). The fact sheet itself is measured before the move; the block records `basis: "after_played"`.
- At most **2 lines** in a "weaknesses and key squares" group, ordered by importance. No line when nothing qualifies.
- Each line: a glyph (● = it favours the viewer, ✕ = it favours the opponent), a tag and at most two short polite
  sentences of facts. The weakness kinds (king shelter, weak pawn) say whose weakness it is ("my weakness" /
  "opponent's weakness"); the asset kinds (passed pawn, outpost piece, rook on the 7th) say whose strength it is ("my
  strength" / "opponent's strength"), since "opponent's weakness" on my own passed pawn confuses readers.
- The board draws the line's squares **only while the line is hovered or keyboard-focused** (tap on a phone). There
  are no marks otherwise, so the tactical arrows stay clean.
- Never linked to the judged move: no "with this move", no "newly", no advice. The coach prompt says the same.

## Definitions

S = the side whose weakness it is (the item's `color` / `owner`); E = the other side. rr = the rank counted from
that side's back rank (1 = back rank below). A **hole for E** is a square without an S pawn that no S pawn can ever
attack: no S pawn on an adjacent file is still behind it (seen from S).

| Kind | Definition |
|---|---|
| `king_shelter` | E has a queen. S's king is on files a–c or g–h, rr ≤ 2. Shield files = the king's file ± 1. A file is intact with an S pawn from the king's rank (neighbouring files only — a pawn level with the king shields it) up to two ranks in front of the king, advanced with S pawns only further up, missing with none. **Any of:** (a) ≥ 2 shield files advanced or missing; (b) a shield file without S pawns where an E rook or queen has no pawn of either colour between it and the king's rank; (c) S's fianchetto pawn (g2/g7, or b2/b7 for a queenside king) has left its square, S has no bishop of that square colour, and E has one. |
| `passed_pawn` | An E passed pawn (no S pawn ahead on its file or the adjacent files) on rr 6 or 7. |
| `outpost_piece` | An E knight or bishop on a hole for E, on E's rr 4–6, files b–g, attacked (supported) by an E pawn. |
| `weak_pawn` | An S pawn, not passed, isolated (no S pawn on the adjacent files) or backward (the S pawns on the adjacent files are all further up, and an E pawn attacks the square in front of it), unopposed (no E pawn ahead on its file) or doubled-and-isolated, **and attacked by ≥ 1 E unit now**. Extra fact `heavy_file`: an E rook or queen attacks it directly along the file. |
| `rook_seventh` | An E rook on S's rr 2 with S's king on its back rank or S pawns on that rank. |

**Selection.** Order `king_shelter` > `passed_pawn` > `outpost_piece` > `weak_pawn` > `rook_seventh`; within a kind
the viewer's own weakness first, then more attackers, then the more advanced piece, then the square as seen from its
side (so a colour-mirrored board gives the mirrored list). When a rook and a queen stand on the same clear file, the
piece nearest the king is named (for a weak pawn: the rook first, then the nearer piece). At most 2 items in total and
at most one weak pawn per side.

**Not shown.** A game-over board (mate, stalemate, insufficient material) has no items (`game_over: true`). An asset
(passed pawn, outpost piece, rook on the 7th) is dropped when the side to move can win that unit now: a legal capture
whose gain minus the recapture exchange (shared SEE, `analysis/see.swap`) is ≥ 2, or ≥ 1 for a pawn — the card must
not praise the a2 rook while the "why" sentence says Rxa2 wins it.

**Decided gate.** Nothing is shown when the shown position is decided: |eval| ≥ 5 pawns (mate counts), or, without an
evaluation, |material| ≥ 5.

**Owner.** `owner: "me"` is the game owner's weakness (`context.viewer_color`); without an owner (a one-off position)
it is relative to the side to move of the fact sheet.

**Not in the card.** Broad isolated/doubled/backward counts fire on most positions and, compared between the best and
the played line, read as "this move weakened your pawns", which the data does not support. So there is no such detail
line or `features.delta` row, and the coach prompt does not receive those lists.

## Card copy

| Kind | Example (viewer = White) |
|---|---|
| weak pawn | Your opponent's b5 pawn is an isolated weak pawn with no friendly pawn on the next files. 2 of your pieces, including your rook on the b-file, aim at it, and 1 of your opponent's pieces defends it. |
| weak pawn (backward) | Your g3 pawn lags behind its neighbours, so no pawn can defend it — a weak pawn. Your opponent's rook on the g-file aims at it, and none of your pieces defends it. |
| king shelter | The area around your king is weak — your opponent's rook is on the c-file, where you have no pawn. Your opponent's queen is on the board. |
| king shelter (queen on the file) | The area around your king is weak — your opponent's queen is on the g-file, where you have no pawn. |
| king shelter (colour) | The area around your king is weak — the b-file pawn in front of your king has left, and only your opponent has a dark-squared bishop. Your opponent's queen is on the board. |
| passed pawn | Your opponent's c3 pawn is a passed pawn. It is 2 squares from promoting, and you have no pawn to stop or take it. |
| outpost | Your knight is on the b5 outpost. Your opponent's pawns cannot chase it away, and your pawn supports it. |
| rook on the 7th | Your opponent's f2 rook has reached your second rank. Your king is on the back rank. |

- "aims at" is used only for direct attacks (`attackers` counts units attacking the square now); the king line states
  only the file fact, never that the piece aims at the king. "with no pawn" names the king's side ("your opponent's
  queen is on the g-file, where you have no pawn"): the attacker's own pawn is often still on that file (Qg3 with its g2
  pawn), so a bare "the g-file with no pawns" would often be false.
- A king line has at most two reasons (the strongest file — the king's own file, then a queen, then the nearer piece —
  then the damaged shield, then the colour hole) and drops "your opponent's queen is on the board" when it already
  named the queen. The board stripes only that one file, and the screen-reader summary calls it "a line to the king",
  not "open file".
- The colour clause names the file, not the square: the fianchetto square is empty now, so "my g2 pawn" would be wrong.
- Korean particles come from `locales/ko/josa.py`.

## Board marks (palette `squares`, drawn only on pointing)

| Mark | Shape | Used for |
|---|---|---|
| `weak_point` | four corner brackets (`corner_ticks`) | weak pawn, the king of a weak shelter, the S pawns on a rook's 7th rank |
| `key_square` | inset ring (`inset_ring`) | outpost knight or bishop, the rook on the 7th |
| `passed_path` | chevron in the pawn square's corner pointing to promotion + a centre dot on each square to promotion (`chevron`) | passed pawn |
| `open_file` | vertical stripes | the clear file from the rook/queen to the king's rank |

The stroke colour is the role colour of the side the item favours (blue `#0072B2` = the viewer, vermillion `#D55E00` =
the opponent); every stroke sits on a `#000000AA` border (6.6:1 on light squares, 4.2:1 on dark squares — the role
colours alone are 1.2–1.7:1 on dark squares). The board colours do not change with the app theme, so the numbers hold in
light and dark mode. Shape carries the kind, the card tag and glyph carry whose it is; meaning never depends on colour
alone. When a mark coincides with `hanging` on a square, `hanging` wins. The board summary for screen readers reads the
marked squares out.

## Evidence

A feasibility study on a few thousand rated live games (both colours, two independent engine samples at depth 16, cp
against a same-material baseline) chose the kinds:

| Kind | Engine | Exploitation |
|---|---|---|
| King shelter weakened (enemy queen on) | −84 cp | mated within 10 moves 9.2% vs 3.8% |
| Passed pawn on rank 6–7 | +101 cp | promotes within 20 moves 41% |
| Knight or bishop on a pawn-supported hole | +88 cp [+62, +113] (pawn-attackable control: +7 to +13) | a bishop stays ≥ 10 moves 35% vs 15% |
| Weak pawn (as defined) | −61 cp; −73 with a heavy piece on its file | lost within 10 moves 23.9% vs 6.6% |
| Rook on the opponent's 2nd rank | +31 cp | captures on that rank within 5 moves 28.5% |

Dropped with measurements: generic holes and outposts (47–87% of positions, 0 cp), undefended pieces (70%), plain
isolated or doubled pawns (0 cp), open-file rooks, rooks or queens on holes, empty reachable outposts (no different from
the control, and they flicker with the side to move), empty strong centre squares (−33 cp), a queen on the 7th (−33 cp).

**Not causal.** A move that creates one of these weaknesses is an engine mistake about as often as any other move, so
the feature describes the current position only.

About three quarters of positions show no item, a fifth show one. A colour-mirrored board gives the mirrored items on
every measured position, and a hand check of 60 random items found every claim true. Cost: about 0.16 ms per position
for both sides.

## Blind spots

- **Correlation, not cause.** The engine numbers partly reflect who is playing better. The copy states geometry only.
- **Flicker.** Median item runs are 2–3 plies; a pressed weak pawn switches with every attacker move.
- **Low-value but true lines.** A bare king-and-pawn ending ("1 of your opponent's pieces aims at it" = the king),
  king lines whose heavy piece sits behind its own pieces on a pawnless file (the file fact is true, the piece is not
  aiming), and king lines in positions that are already a direct attack. Pieces other than pawns do not block the
  "clear file" rule by design (the study measured the pawn-only rule).
- **Attackers include pinned pieces** (`attackers` is the direct attack count, not legal captures).
- **Decided gate** uses the evaluation of the shown position; without one it falls back to material, which misses
  positions decided by an attack.
- Engine-based plans, play-style aggregates, "newly" tags and a bad-bishop reason are out of scope.

# Tactical motifs in the review

The per-move review names the tactic behind a mistake (what the refutation does and what the best move had) only
when the engine's own line proves it. A wrongly named tactic is worse than silence, so the module abstains often and
says so explicitly.

Code: `backend/chess_tutor/analysis/motifs.py` (detectors, "explains" rule), `analysis/see.py` (static exchange,
material, exact mate-in-1), `analysis/factsheet.tactics_section` (fact sheet block), `card/select.py` (what the card
says), `locales/<tag>/render.py` (card text), `llm/coach_prompt.py`, `llm/verify.py`. Contract: section 5 of
`WEBAPP_CONTRACT.md` ("Tactics").

Structural weaknesses and key squares (weak pawns, king shelter, outposts, passed pawns, rooks on the 7th) are a
separate, engine-free group on the same card: `docs/POSITIONAL.md`.

## Detectors

All are python-chess only and deterministic. Values: P 1, N 3, B 3, R 5, Q 9, K 100 (for "more valuable than").

| Motif | Static test (on one attacker move) |
|---|---|
| fork | The moved piece attacks ≥ 2 enemy units, each a king, a piece worth more than the attacker, or a non-pawn piece SEE wins (≥ 2). If the defender can take the forking piece at once with a gain (SEE ≥ 1), only a capture **by the forking piece itself** realises the fork; otherwise the other labels decide (usually a discovered attack). |
| discovered attack / check | Another own slider newly attacks a valuable target through the moved piece's from-square. For a discovered check the moved piece's own targets also count (the classic "check, then take the queen"). Two checkers → double check. |
| pin (absolute / relative) | Slider → non-pawn piece → king (absolute) or a more valuable piece worth at least the slider (relative). Pawns are never "pinned". |
| skewer | Slider → more valuable piece (or king) → a non-pawn piece behind. |
| pinned defender | Every defender of a captured unit is absolutely pinned off the line (SEE ignores pins), also for a capture netting ≥ 2. One pinned defender among others that can recapture is not the reason. |
| removal of the defender | The attacker captured the target's defender two plies earlier. The captured piece really defended (not pinned off the line), the target could not be won (SEE ≥ 2) before the removal, and the removal plus the target capture gain ≥ 2 by themselves. |
| overload | The target's defender was forced away on the previous defender move (a recapture or a check response), and the target could not be won before. |
| recapture allows mate | Every recapture on the square allows mate in 1. |
| trapped | A defender piece (≥ 3, not pinned, side not in check) is en prise by ≥ 2 and every move of it loses ≥ 2. |
| hanging | A unit en prise by ≥ 2 (SEE, first capture legal) **at the start of the line** and taken by a clean capture in the window. A capture netting ≥ 2 of a unit that only became capturable later in the line is not "hanging". |
| loose material | Several small grabs (each +1, one per square) at plies 0–4 adding up to ≥ 2; no grab in the window nets ≥ 2 (taking back a piece the defender has just captured, e.g. …Rxg7 Rxg7, is not a grab), and the window's small grabs account for the gain (≥ gain − 1). |
| promotion, mate, back-rank mate | A promotion in the window; the line mates; or the engine reports mate in ≤ 3. Back rank is a luft test: the king is on its first rank, the mating move checks along that rank with a rook or queen, every square in front of the king holds one of the king's own pieces (attacked or not), and one of those blockers is a pawn whose one-square push (into an empty square) would have broken the mate — the same mating move no longer mates. Then "make luft" is the right lesson. Otherwise (a front square already empty but covered, no pawn that could move, or every luft square guarded) the line is reported as a plain mate. |
| threatens mate | A quiet move after which a null move would allow mate in 1. It is shown on the threatened king. |

## The "explains" rule

Given a line from a position, with the side to move as the attacker:

1. **Window.** 8 plies. A motif must start on an attacker move at ply 0, 2 or 4.
2. **Gain.** Attacker material where the window ends, minus a baseline. If the engine's PV continues with captures right
   after the window, the exchange is followed to its end (at most 4 more plies, only moves that are in the PV). The
   material is then taken **conservatively**: the smaller of the actual material and the material after a one-ply SEE
   stand-pat. So a capture the defender can make at once is deducted, but a capture the attacker has not played is never
   added. The motif needs a gain ≥ 2, or a mate within 5 plies, or an engine mate in ≤ 3.
   - Best line ("missed"): the baseline is the material before the move.
   - Refutation: the material **before the played move**, minus the played move's own SEE gain when it was a capture.
     So a trade the mover started (Nxc6 Kxc6) is 0, and a recapture that completes the opponent's trade (…bxc6) does not
     hide the pawns lost afterwards.
3. **Realisation.** The motif's target must be taken by a *clean* capture that is in the line: SEE ≥ 2, not a recapture
   of a piece that just captured, and not a pay-back (the defender's move just before did not take something of similar
   value elsewhere). A truncated PV (hash hits leave 2 plies) gets no imagined next capture. A fork, pin, skewer,
   discovered attack or trapped piece is not realised by a unit that was already en prise at the start for at least as
   much; the hanging unit explains that. Realisation follows the **piece**, not only the square (below).
4. **One label.** Mate first; then a unit en prise from the start that accounts for (nearly) all of the gain — refined to
   pinned defender or recapture-allows-mate when they apply; then the earliest realised motif (ties: fork > discovered >
   skewer > pinned defender > pin > removal > overload > trapped > hanging; equal candidates: the more valuable unit,
   then the one taken first, then the target square seen from the attacker's side, so both colours get the same label);
   then loose material, promotion, threatens mate or a far mate. Otherwise an honest abstention:
   `material_unexplained` (gain ≥ 2) or `no_material`.

Further rules, each covered by a unit test for both colours:

- En prise uses the first **legal** capture (a pinned attacker cannot take).
- Overload needs a forced departure; a defender that simply moved is not "overloaded". A one-square exchange is not
  overload.
- Capturing a piece that entered the square during the line is not "hanging" (an exchange's last recapture, or a
  defender forced onto a losing square — the reason is elsewhere).
- A "hanging" piece that the defender immediately answers by taking something of similar value elsewhere is a trade.
- A quiet mate threat counts only when it pays off: the threatening piece later captures cleanly, or the defender piece
  that moved to stop the mate is captured cleanly (Qe5 … Qf6 Qxf6).

### Realisation follows the piece

- **An escaped target.** When the target of a fork, discovered attack, skewer or trapped piece moves **once** and is
  captured cleanly on that square **on the very next attacker move**, the motif is realised. This includes a desperado:
  the trapped queen takes a knight and is taken. A target that moves twice, or is captured later, fell to something
  else. The capture's net minus whatever the target took while fleeing must still be ≥ 2, so a queen that takes the
  enemy queen and dies is a trade. For a pin only the pinned piece is followed, and only along the pin line (it took the
  pinner and was taken).
- **A target that captured its way in before the motif.** It counts when the piece was not en prise right after it
  landed (SEE < 2), i.e. the motif made it capturable (Bxb7 Rxb7, then Nd6+ forks the king and the b7 rook). If it was
  en prise on landing, the capture is still the end of an exchange and stays excluded.
- **A mate threat parried by a capture.** The defender piece that captured to stop the mate (…Nb4 threatens …Qa2#,
  Qxb4) and is then captured on that square realises the threat. A piece that captured to answer a **check** and is
  then taken there is not followed (a check can be answered in several ways).
- Every capture from the three rules above must be clean, the span from the motif to that capture must win ≥ 2 by
  itself, and the defender's next move must not take back something of similar value elsewhere. An escaped target must
  not be a unit that was en prise from the start for as much.
- **A trade the played move started.** When the played move took a piece worth at least its own value and the attacker
  could take back at once with a gain (SEE ≥ 1), the attacker's first capture on that square is the end of the trade: it
  is not a clean capture, the piece is not "hanging, moved onto an attacked square", and the card never says "you lose
  the queen" for it. When attacker moves are inserted before that recapture (an intermezzo, `…Qxd3 Nxe7+ Kd7 cxd3`), a
  hanging unit taken before the recapture is not named when its SEE exceeds the gain by more than a pawn; the line
  abstains. When the inserted capture explains the gain (a rook taken with check, then the recapture), it stays
  "hanging". A capture that SEE said was free, won back later by a pin, is not a trade and keeps its name. A capture of a
  cheaper piece (a queen taking a defended pawn) is not a trade either.

### Fact-sheet gates

`tactics_section` measures both lines only for inaccuracies, mistakes and blunders outside the best set. It then
compares the mover's material on the best line and on the played line (both from before the move, same window). If the
difference is below 2 pawns the motif is not "this move's fault": the refutation becomes `not_the_difference` and a
missed motif `also_won_by_played`. Mates are never filtered, and the comparison is skipped when either PV is shorter
than the window (a cut-off exchange makes it unreliable). A short best line is still checked directly: if it also loses
the refutation's target (same square, same piece), the refutation is `not_the_difference`.

A missed motif also abstains with `same_capture_played` when the played move already captured on one of the motif's
target squares (with any piece: Bxf3 played, Nxf3 best; Kxf3 vs gxf3), or when the played line (played move +
refutation) has the mover capture the same piece on the same target square within the 8-ply window. Kings are ignored.
Without this gate, a played move that took the piece and then lost something else (Kxf3 Ne5+ forks) would be told
"missed: take the hanging piece".

**Hanging subtypes** (refutation only, when the captured piece stood on that square since before the played move):
moved into an attacked square; ignored a threat that already existed (SEE ≥ 2 before the move); a defender moved away;
the moved piece was blocking a line. The start is the position the line starts from: before the best move (missed) or
after the played move (refutation).

## Screen and coach text

- The card's "why" sentence names a verified refutation motif ("after Bc4, your opponent's Nf6+ is a fork hitting your
  king and the queen on d7 — you lose the queen.") and a missed one ("the better move d5 had a pin — you could have won
  the knight."). Motif names live in one table per pack (`locales/<tag>/render.py`). Korean particles go through
  `locales/ko/josa.py`, which follows the reading (`Nf6+` read as "six" for the particle).
- A bad move whose refutation moves no material against the mover (`no_material`, gain ≤ 0, the full 8-ply window) and
  whose best line wins nothing either gets a non-causal note: "No line within 4 moves loses a piece." (or "The
  exchanges within 4 moves are even, so material stays the same."), followed by "The engine rates the position after
  this move worse." — or, for a blunder (drop ≥ 2), "The engine's reason lies in a deeper line.". The note never names
  a cause: a deeper search finds material behind a fair share of these cards. Every other abstention says nothing about
  tactics.
- A material clause ("— you lose the queen", "— you could have won 3 points of material") needs a judgement drop ≥ 1.5;
  otherwise the motif is named without it.
- Motif sentences use the key move as subject or as means, never two subjects in one clause; a test checks every motif
  sentence.
- Card lines `motif` / `motif_missed` ("tactic: hanging piece · opponent's move Rxa2") carry the board's role glyph (the
  viewer's move ●, the opponent's move ✕, pins ⊘ — the same as the arrow pill). Hovering one moves the board to the
  motif's start and draws the key move with the same wording on its label, the motif piece (`motif_piece`, outline
  only) and its targets (`motif_target`, 135° hatch with a `#000000AA` border, 4.2:1 on dark squares). Shape, not
  colour, separates them; the board summary reads the squares out. The role goes on the move ("opponent's move"), not
  on the name: "opponent's hanging piece" would read as the opponent's piece.
- The template answer's principle comes from the motif ("before moving a piece, check whether your opponent attacks
  that square") or another supporting fact; there is no default principle.
- The coach prompt passes the motif facts and forbids tactic names, principles and causes that are not in the sheet;
  the verifier flags unsupported tactic names and their common synonyms (double attack, skewer, discovered attack, …;
  x-ray and desperado are never verified), unless negated right after ("there is no tactic like a fork").

## Precision

A hand audit of every named label other than hanging and fork, on about 1,300 errors from 200 games at depth 16, found
72 of 77 right before the pay-back, single-defender and one-grab-per-square rules, and 72 of 72 after. A mutation run
that removes one guard of the piece-following rules at a time fails at least one test for each of the 20 guards. A
colour-mirror check gives the same motif, target and subtype for both colours. Cost: about 1.5 ms per 12-ply line, two
lines per sheet.

## Blind spots

- Positional mistakes (the majority at club level) get no tactic name by design.
- Tactics that win material after 8 plies, or start after the attacker's third move, are not named.
- A truncated PV (2 plies) shortens the evidence: no material is claimed beyond its moves, and the no-material note needs
  the full 8-ply window. Material after the window is not seen, which is why the note does not name a cause.
- Static pins (`tactics.pins`) are geometry only; a pin is not claimed to win anything.
- There is no static "forks available" list. Intermezzo, interference, smothered mate and lead-in themes (sacrifice,
  attraction) have no name yet.
- Overload, skewer, discovered check, promotion and removal of the defender have few real cases, so their precision is
  thinly measured.

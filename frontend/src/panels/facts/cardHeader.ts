/** What the summary card's header says about the move: label, glyph style, score trail and drop. Pure. */

import { m } from '../../i18n'
import { formatDrop, formatScore, isNum, tenthsOf } from '../../lib/format'
import { isBookOk, playedInBestSet, playedIsBest as playedIsEngineBest, recommendedOf } from '../../lib/judgement'
import { judgementStyle, judgementStyleOf } from '../../lib/palette'
import type { FactSheet } from '../../types'
import { BAD_LABELS, moverIsViewerOf, sideOf } from './factLines'

/** Flips the sign (mover's side to opponent's). Mate 0 has no sign; the score carries it. */
function flipped(value: number | null | undefined): number | null {
  if (!isNum(value)) return null
  return value === 0 ? 0 : -value
}

/** `bookShown`: the game record's theory mark for the move (`/judgements` `book`), when it has one; the card's theory
 * label follows it, so the card and the move list agree. */
export function cardHeaderOf(factsheet: FactSheet, myColorKnown: boolean, bookShown?: boolean) {
  const judgement = factsheet.engine?.judgement ?? null
  const best = recommendedOf(factsheet.engine)
  const played = factsheet.engine?.played ?? null
  const moverIsViewer = moverIsViewerOf(factsheet)
  const playedIsBest = playedIsEngineBest(factsheet.engine)
  const label = judgement?.label ?? null
  // Best set: every move within 0.2 pawns of rank 1; no drop number is shown for it.
  const inBestSet = playedInBestSet(factsheet)
  // A best move judged bad outside the set is not hidden (same as the game-record badge); inside the set it is noise.
  // A fine theory move says "theory"; one judged a mistake or blunder keeps that label. Past the game record's run of
  // theory moves it says nothing of theory, but still shows no drop.
  const theory = isBookOk(judgement)
  const isBook = theory && bookShown !== false
  const showBest = !isBook && (inBestSet || (playedIsBest && label !== 'unjudged' && !BAD_LABELS.has(label ?? '')))

  const style = showBest ? judgementStyle('best') : judgementStyleOf(isBook ? judgement : { label })
  // The pack's judgement name, as the move list and the mistake navigation show it (not the sheet's `label_text`,
  // which is worded for sentences). A move left unjudged in a decided game gets no grade, and no word for its absence.
  const unjudged = label === 'unjudged'
  const labelText = showBest
    ? playedIsBest
      ? m.review.facts.engineBest
      : m.review.facts.sameAsBest
    : unjudged
      ? ''
      : style.name
  // Before → after scores are from the viewer's side (flipped for the opponent's move), as the evaluation bar and the
  // eval graph show them.
  const scoreName = m.review.evalStatus.eval(myColorKnown)
  const scoreTrail = (() => {
    if (!judgement || typeof judgement.score_before !== 'number' || typeof judgement.score_after !== 'number') {
      return null
    }
    const pov = (v: number | null | undefined) => (moverIsViewer ? (v ?? null) : flipped(v))
    return {
      before: formatScore(pov(judgement.score_before), pov(judgement.mate_before)),
      after: formatScore(pov(judgement.score_after), pov(judgement.mate_after)),
    }
  })()
  // The drop is worded as a change ("3.3 drop"), not "my evaluation −3.3", which would clash with the evaluation bar.
  // Inside the best set the raw value is search noise, so no number; theory and unjudged moves show none either.
  // "No drop" is written only when the two evals shown are the same, never next to evals that differ.
  const dropValue = label && !unjudged && !theory ? judgement?.drop : null
  const dropShown = isNum(dropValue) && !inBestSet && dropValue > 0 && tenthsOf(dropValue) > 0
  const drop = dropShown
    ? moverIsViewer
      ? formatDrop(dropValue)
      : m.review.facts.theirDrop(formatDrop(dropValue), sideOf(factsheet, myColorKnown, true))
    : isNum(dropValue) && (scoreTrail === null || scoreTrail.before === scoreTrail.after)
      ? formatDrop(0)
      : null
  const showScoreRow = Boolean(drop) || scoreTrail !== null

  return {
    judgement,
    best,
    played,
    moverIsViewer,
    playedIsBest,
    label,
    inBestSet,
    isBook,
    showBest,
    style,
    labelText,
    drop,
    scoreName,
    scoreTrail,
    showScoreRow,
  }
}

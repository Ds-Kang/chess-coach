/**
 * Facts that come free without the engine, as one strip above the board: material, the move that led here with its
 * judgement, check, time left. Never empty. Items wrap as whole units on narrow screens.
 */

import { useMemo, type ReactNode } from 'react'

import { m } from '../../i18n'
import { isCheck, legalMoves, type MaterialDiff } from '../../lib/chess'
import { formatClock, formatSpent, moveLabel } from '../../lib/format'
import { theirsMove } from '../../lib/mistakes'
import { JudgementBadge } from '../../panels/JudgementBadge'
import MaterialBalance from '../../panels/MaterialBalance'
import type { Color, GameDetail, Judgement } from '../../types'

function ClockIcon(): ReactNode {
  return (
    <svg className="position-strip-icon" viewBox="0 0 16 16" width="13" height="13" aria-hidden="true" focusable="false">
      <circle cx="8" cy="8" r="6.25" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M8 4.5V8l2.5 1.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  )
}

export function PositionStrip({
  material,
  myColor,
  myColorKnown,
  currentPly,
  plyOffset,
  san,
  judgement,
  fen,
  analyzable,
  plyRecord,
}: {
  material: MaterialDiff
  myColor: Color
  myColorKnown: boolean
  currentPly: number
  plyOffset: number
  /** SAN of the move that led here. */
  san: string
  judgement: Judgement | undefined
  /** The board shown, for check and mate. */
  fen: string
  analyzable: boolean
  /** The mainline record of this move (clock); undefined on a variation. */
  plyRecord: GameDetail['plies'][number] | undefined
}): ReactNode {
  const say = m.review.instant
  const check = useMemo(
    () => (isCheck(fen) ? (legalMoves(fen).length === 0 ? say.mate : say.check) : null),
    [fen, say],
  )
  const spent = plyRecord ? formatSpent(plyRecord.spent_s) : ''
  return (
    <div className="position-strip" role="group" aria-label={say.label}>
      <span className="position-strip-item">
        {/* The extra pieces of each side are drawn next to "+3", so "a knight against two pawns" is visible at a glance. */}
        <MaterialBalance diff={material} myColor={myColor} myColorKnown={myColorKnown} afterMove={currentPly > 0} />
      </span>
      <span className="position-strip-item">
        {currentPly > 0 ? (
          <>
            <span className="visually-hidden">{say.lastMove} </span>
            <span className="san">{moveLabel(currentPly + plyOffset, san)}</span>
            <JudgementBadge
              judgement={judgement}
              theirs={theirsMove(currentPly, plyOffset, myColor, myColorKnown)}
              showLabel
            />
          </>
        ) : (
          <span className="text-muted">{m.review.page.startPosition}</span>
        )}
        {check ? <span className="position-strip-tag">{check}</span> : null}
      </span>
      {plyRecord ? (
        <span className="position-strip-item">
          <ClockIcon />
          <span className="visually-hidden">{say.clock} </span>
          <span className="num">{formatClock(plyRecord.clock_s)}</span>
          <span className="text-faint" title={say.spent(spent)}>
            <span aria-hidden="true">{say.spentShort(spent)}</span>
            <span className="visually-hidden">{say.spent(spent)}</span>
          </span>
        </span>
      ) : null}
      {!analyzable ? <span className="position-strip-note text-muted">{say.notAnalyzable}</span> : null}
    </div>
  )
}

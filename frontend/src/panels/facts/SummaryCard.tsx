/** The summary card: judgement and best move (opening the best line), score, why with numbered notes. */

import { useId, useMemo, useState, type CSSProperties, type ReactNode } from 'react'

import { LineStrip, type LinePlayMoves } from '@/board/LineStrip'

import { m } from '../../i18n'
import { playedInBestSet, recommendedOf } from '../../lib/judgement'
import { inkOn } from '../../lib/palette'
import type { FactSheet, San, Uci } from '../../types'
import { cx } from '../../ui/cx'
import {
  hoverProps,
  moverIsViewerOf,
  sideOf,
  type FactHover,
  type FactLine,
  type Notes,
} from './factLines'
import { cardHeaderOf } from './cardHeader'
import { EvidenceRows, MotifRows, NoteRefs, PositionalRows } from './NoteRows'

type LineSpec = { title: string; san: San[]; uci: Uci[] }

/** The best line, folded under the best move in the title. The played move and the reply to it are on the board (arrows
 * and the line stepper), and the next move's card has the reply's own line, so the card does not write them out. */
function bestLineOf(factsheet: FactSheet, myColorKnown: boolean): LineSpec | null {
  const best = recommendedOf(factsheet.engine)
  if (!best?.pv_uci?.length) return null
  const played = factsheet.engine?.played ?? null
  // The best move belongs to the mover, even at the root; if the played move is in the best set it is not "play instead".
  const title = m.review.facts.bestLine(
    playedInBestSet(factsheet) ? 'top' : moverIsViewerOf(factsheet) && played ? 'instead' : 'best',
    sideOf(factsheet, myColorKnown, true),
  )
  return { title, san: best.pv_san, uci: best.pv_uci }
}

export function SummaryCard({
  factsheet,
  why,
  motifs,
  positional,
  evidence = [],
  beforeFen,
  onHover,
  onPlayLine,
  lineStepper,
  myColorKnown = true,
  bookShown,
}: {
  myColorKnown?: boolean
  /** The game record's theory mark for this move (`cardHeaderOf`). */
  bookShown?: boolean
  factsheet: FactSheet
  why: FactLine | undefined
  motifs: FactLine[]
  positional: FactLine[]
  /** Numbered notes under the "why" (`evidenceLines`). */
  evidence?: FactLine[]
  beforeFen: string
  onHover?: (hover: FactHover) => void
  onPlayLine?: (fen: string | null, step: number, moves?: LinePlayMoves) => void
  lineStepper?: ReactNode
}): ReactNode {
  const say = m.review.facts
  const {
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
  } = cardHeaderOf(factsheet, myColorKnown, bookShown)
  const title = judgement || playedIsBest ? labelText : say.notJudged

  // Memoized per sheet: a new array each render makes LineStrip see a changed line and restart playback from 1/N.
  const line = useMemo(() => bestLineOf(factsheet, myColorKnown), [factsheet, myColorKnown])
  // Folded until asked for; each move's card starts folded.
  const [lineOpen, setLineOpen] = useState(false)
  const lineId = `fact-best-line${useId()}`

  // Playback is tied to this sheet and start position.
  const [playing, setPlaying] = useState<{ sheet: FactSheet; fen: string } | null>(null)
  const isPlaying = playing !== null && playing.sheet === factsheet && playing.fen === beforeFen
  // Clear a stale state during render, or returning to a cached sheet would replay by itself.
  if (playing && !isPlaying) setPlaying(null)

  const whyHover = why ? hoverProps(why, onHover) : null
  const [activeNote, setActiveNote] = useState<number | null>(null)
  const notes: Notes = { active: activeNote, setActive: setActiveNote, idBase: `fact-note${useId()}` }
  const noteLines = [...motifs, ...positional, ...evidence]

  // The card's left stripe and glyph circle share the judgement colour with the board badge.
  const cardStyle = { '--k': style.glyph ? style.color : undefined } as CSSProperties
  const bestSan = best?.san ?? null
  // In the best set, rank 1 is "engine's top", not "best", which would read as if the played move were not best.
  const bestLabel = say.bestLabel(inBestSet, sideOf(factsheet, myColorKnown, true))
  const bestText = (
    <>
      <span className="fact-best-label">{bestLabel}</span> <span className="san">{bestSan}</span>
    </>
  )
  // With a line, the best move is the button that opens it.
  const bestMove = !bestSan ? null : line ? (
    <button
      type="button"
      className="fact-best"
      aria-expanded={lineOpen}
      aria-controls={lineOpen ? lineId : undefined}
      onClick={() => setLineOpen((open) => !open)}
    >
      {bestText}
      <span className="fact-best-caret" aria-hidden="true">
        {lineOpen ? '▾' : '▸'}
      </span>
    </button>
  ) : (
    <span className="fact-best">{bestText}</span>
  )

  return (
    <article
      className="fact-card"
      data-label={showBest ? 'best' : isBook ? 'book' : (label ?? undefined)}
      style={cardStyle}
    >
      {played ? (
        <div className={cx('fact-card-head', style.glyph && 'has-glyph')}>
          {style.glyph ? (
            <span
              className={cx('fact-card-glyph', !moverIsViewer && 'is-theirs', isBook && 'is-book')}
              style={moverIsViewer ? { background: style.color, color: inkOn(style.color) } : { borderColor: style.color }}
              aria-hidden="true"
            >
              {style.glyph}
            </span>
          ) : null}
          <div className="fact-card-title">
            {title ? <span className="fact-card-label">{title}</span> : null}
            <span className="san">{played.san}</span>
            {moverIsViewer ? null : (
              <span className="chip">{m.review.theirMove(m.review.owner[sideOf(factsheet, myColorKnown, true)])}</span>
            )}
            {bestMove}
          </div>
          {/* Score: "−2.1 → −4.5 · 2.4 drop"; the best set shows the evals without a drop number. */}
          {showScoreRow ? (
            <div className="fact-card-score num">
              {scoreTrail ? (
                <>
                  <span className="visually-hidden">{say.scoreBefore(scoreName)}</span>
                  <span className="fact-card-score-from">{scoreTrail.before}</span>
                  <span className="fact-card-score-arrow" aria-hidden="true">
                    →
                  </span>
                  <span className="visually-hidden">{say.scoreAfter}</span>
                  <span className="fact-card-score-to">{scoreTrail.after}</span>
                </>
              ) : null}
              {drop ? <span className="fact-card-drop">{drop}</span> : null}
            </div>
          ) : null}
        </div>
      ) : bestMove ? (
        <div className="fact-card-head">
          <div className="fact-card-title">{bestMove}</div>
        </div>
      ) : null}

      {played && showScoreRow && scoreTrail ? (
        <span className="fact-card-score-who" aria-hidden="true">
          {say.scoreTrail(scoreName)}
        </span>
      ) : null}

      {why ? (
        <p className="fact-why">
          {/* Siblings, so pointing at a number never re-fires the sentence's own hover. */}
          <span className="fact-why-text" {...whyHover?.props}>
            {why.text}
            {whyHover?.hoverable ? <span className="visually-hidden">{say.hoverNote}</span> : null}
          </span>
          <NoteRefs lines={noteLines} notes={notes} onHover={onHover} />
        </p>
      ) : null}

      <MotifRows lines={motifs} onHover={onHover} notes={notes} />

      <PositionalRows lines={positional} onHover={onHover} notes={notes} start={motifs.length + 1} />

      <EvidenceRows
        lines={evidence}
        onHover={onHover}
        notes={notes}
        start={motifs.length + positional.length + 1}
      />

      {lineStepper}

      {line && lineOpen ? (
        <div className="fact-card-strip" id={lineId}>
          <LineStrip
            key={`${beforeFen} ${line.uci.join(' ')}`}
            playing={isPlaying}
            onPlayingChange={(next) => setPlaying(next ? { sheet: factsheet, fen: beforeFen } : null)}
            startFen={beforeFen}
            pvSan={line.san}
            pvUci={line.uci}
            label={line.title}
            onPlay={onPlayLine}
          />
        </div>
      ) : null}
    </article>
  )
}

/**
 * Draws the server's `fact_lines` as is, with no LLM and no requests. A summary card on top (judgement, drop, "why",
 * line strips) and the rest under a folded "details". Lines with `squares`/`moves` highlight the board on hover. The
 * `honesty` line and `judgement.honesty_text` are for the coach and never shown: the card states the judgement, not
 * the rules behind it. Internal ids and FENs never reach users.
 */

import { useMemo, useState, type ReactNode } from 'react'

import type { LinePlayMoves } from '@/board/LineStrip'

import { m } from '../i18n'
import type { FactSheet } from '../types'
import { ErrorBanner, SkeletonList } from '../ui/Feedback'
import { Panel } from '../ui/Panel'
import {
  CARD_KINDS,
  evidenceLines,
  fallbackLines,
  MAX_NOTES,
  type FactHover,
  type FactLine,
} from './facts/factLines'
import { FactRow } from './facts/NoteRows'
import { SummaryCard } from './facts/SummaryCard'

export type { FactHover, FactLine } from './facts/factLines'

/** Phones draw the card outside the tabs and the details inside one, so the same sheet is drawn twice. */
export type FactPanelPart = 'all' | 'card' | 'details'

const say = m.review.facts

type FactPanelProps = {
  part?: FactPanelPart
  factsheet: FactSheet | null | undefined
  /** Not arrived yet; hiding it under 250ms is the parent's call. */
  pending?: boolean
  error?: string | null
  /** The position just **before** the move (`selectBeforeFen`); the post-move one shifts every line by a move and makes them illegal. */
  beforeFen: string
  onHover?: (hover: FactHover) => void
  /** The position for the main board while a line plays; `(null, -1)` goes back. No play button without it. */
  onPlayLine?: (fen: string | null, step: number, moves?: LinePlayMoves) => void
  /** `Line ◀ k/N ▶` for the explained line on the main board; shown with the card's lines. */
  lineStepper?: ReactNode
  /** If false (pasted game) scores are White's, so the card says "evaluation (White)" rather than "my evaluation". */
  myColorKnown?: boolean
  /** The game record's theory mark for this move (`/judgements` `book`); undefined without a judgement row. */
  bookShown?: boolean
}

export function FactPanel({
  part = 'all',
  factsheet,
  pending = false,
  error = null,
  beforeFen,
  onHover,
  onPlayLine,
  lineStepper,
  myColorKnown = true,
  bookShown,
}: FactPanelProps): ReactNode {
  const lines: FactLine[] = useMemo(() => {
    if (!factsheet) return []
    const carried = (factsheet as unknown as { fact_lines?: FactLine[] }).fact_lines
    if (Array.isArray(carried) && carried.length > 0) return carried
    return fallbackLines(factsheet)
  }, [factsheet])
  /** Stays open while stepping through moves (the panel stays mounted). */
  const [detailsOpen, setDetailsOpen] = useState(false)

  const why = lines.find((line) => line.kind === 'why')
  const motifs = lines.filter((line) => line.kind === 'motif' || line.kind === 'motif_missed')
  const positional = lines.filter((line) => line.kind === 'positional').slice(0, 2)
  const evidence = evidenceLines(lines, MAX_NOTES - motifs.length - positional.length)
  const detailLines = lines.filter((line) => !CARD_KINDS.has(line.kind) && !evidence.includes(line))

  // Internal section ids are shown only in dev builds.
  const notComputed = import.meta.env.DEV ? (factsheet?.coverage?.not_computed ?? []) : []

  const showCard = part !== 'details'
  const showDetails = part !== 'card'
  const pendingNow = !factsheet && pending && !error
  const devBudget = import.meta.env.DEV ? factsheet?.engine?.budget : undefined
  const hasDetails = Boolean(factsheet) && (detailLines.length > 0 || notComputed.length > 0)
  // Wide screens draw the panel only when it holds something; the phone's details tab says there is nothing more.
  const emptyTab = part === 'details' && !hasDetails && !pendingNow

  return (
    <>
      {showCard && (error || factsheet || pendingNow) ? (
        <section className="fact-summary" aria-labelledby={`fact-summary-title-${part}`}>
          <h2 className="visually-hidden" id={`fact-summary-title-${part}`}>
            {say.summaryTitle}
          </h2>
          {error ? <ErrorBanner>{error}</ErrorBanner> : null}

          {factsheet ? (
            <SummaryCard
              factsheet={factsheet}
              why={why}
              motifs={motifs}
              positional={positional}
              evidence={evidence}
              beforeFen={beforeFen}
              onHover={onHover}
              onPlayLine={onPlayLine}
              lineStepper={lineStepper}
              myColorKnown={myColorKnown}
              bookShown={bookShown}
            />
          ) : null}

          {pendingNow ? (
            // A skeleton, no spinner.
            <SkeletonList className="fact-card defer-indicator" count={3} label={say.pending} />
          ) : null}
        </section>
      ) : null}

      {showDetails && (hasDetails || devBudget || emptyTab) ? (
        // No visible header row: the card above already says what this is; the title names the region.
        <Panel className="fact-panel" title={say.title} hideTitle>
          {devBudget || emptyTab ? (
            <div className="panel-body">
              {devBudget ? <span className="depth-chip">{say.devBudget(String(devBudget))}</span> : null}
              {emptyTab ? <p className="text-muted text-sm">{say.nothingMore}</p> : null}
            </div>
          ) : null}

          {hasDetails ? (
            <details
              className="fact-details"
              open={detailsOpen}
              onToggle={(event) => setDetailsOpen(event.currentTarget.open)}
            >
              <summary>
                {say.details} <span className="depth-chip">{say.lines(detailLines.length)}</span>
              </summary>
              <div className="fact-details-body panel-scroll">
                <ul className="fact-rows">
                  {detailLines.map((line, i) => (
                    <FactRow key={`${line.kind}-${i}`} line={line} onHover={onHover} />
                  ))}
                </ul>

                {/* `import.meta.env.DEV &&` must sit directly in the JSX so the production bundle drops the block. */}
                {import.meta.env.DEV && notComputed.length ? <NotComputedList ids={notComputed} /> : null}
              </div>
            </details>
          ) : null}
        </Panel>
      ) : null}
    </>
  )
}

/** Dev only: sections not computed in this budget, which is not the same as "the engine reported none". */
function NotComputedList({ ids }: { ids: readonly string[] }): ReactNode {
  return (
    <div style={{ marginTop: 'var(--sp-4)' }}>
      <h3 className="text-sm text-muted">{say.notComputedTitle}</h3>
      <p className="text-sm text-faint">
        {say.notComputedNote.lead}
        <strong>{say.notComputedNote.strong}</strong>
        {say.notComputedNote.rest}
      </p>
      <div className="legend">
        {ids.map((id) => (
          <span className="legend-item chip" key={id}>
            {say.notComputed[id] ?? id}
          </span>
        ))}
      </div>
    </div>
  )
}

export default FactPanel

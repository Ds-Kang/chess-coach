/**
 * The playstyle screen's board pictures: rows of tactical-mistake examples, and mate-in-1 puzzles from my games.
 *
 * - Boards have my side at the bottom (`my_color`); puzzles have the side to move (= me) at the bottom.
 * - The two arrows are never told apart by colour alone: my move is a grey long dash (the `played` role pattern), the
 *   better move a blue solid line.
 * - Clicking a board opens the review screen at that scene (`fen_before`). An event's `ply` is that move's ply number
 *   (from 1), so the spot before the move is `?ply=ply-1`.
 */

import { useId, useState, type ReactNode } from 'react'
import { Link } from 'react-router'

import { MiniBoard, type MiniBoardArrow, type MiniBoardMark } from '../../board/MiniBoard'
import { useStyleExamples } from '../../lib/api'
import { sanOf, sideToMove, uciSquares } from '../../lib/chess'
import { formatDate } from '../../lib/format'
import { reviewPath } from '../../lib/routes'
import { roleLegendItem } from '../../lib/palette'
import { moveWhere, PUZZLE_COPY, TACTIC_COPY } from '../../lib/styleCopy'
import type { StyleExample, StyleExampleKind, StyleTimeClass } from '../../types'
import { Button } from '../../ui/Button'
import { EmptyState, ErrorBanner, SkeletonList } from '../../ui/Feedback'

const PLAYED_DASH = roleLegendItem('played').ghostDash

/** The review spot just before the move (an event's `ply` is the move's own ply). */
function reviewHref(example: StyleExample): string {
  return reviewPath(example.game_id, Math.max(0, example.ply - 1))
}

function arrowsOf(example: StyleExample, withBetter: boolean): MiniBoardArrow[] {
  const out: MiniBoardArrow[] = []
  // Opponent pieces that target (capture) the lost piece: solid vermilion. Drawn first so my move ends up on top.
  if (example.attacker_square && example.lost_square && example.attacker_square !== example.lost_square) {
    out.push({ from: example.attacker_square, to: example.lost_square, kind: 'threat' })
  }
  const played = uciSquares(example.played_uci)
  if (played) out.push({ ...played, kind: 'played', dash: PLAYED_DASH })
  const better = withBetter ? uciSquares(example.better_uci) : null
  if (better) out.push({ ...better, kind: 'best' })
  return out
}

/** Square mark for the lost piece: the palette's `hanging` square (vermilion fill + dot + border). */
function marksOf(example: StyleExample): MiniBoardMark[] | null {
  return example.lost_square ? [{ square: example.lost_square, kind: 'hanging' }] : null
}

/**
 * Legend swatches sit on the panel background, not the board. The shape (long dash vs solid) matches the board, and the
 * colour is a theme token that keeps 3:1 or more against the background in the dark theme too (the board grey #595959
 * as is gives 2.54:1 on a dark panel).
 */
function ArrowSwatch({ kind }: { kind: 'played' | 'best' | 'threat' }): ReactNode {
  const played = kind === 'played'
  return (
    <svg
      className={`legend-arrow legend-arrow-${kind}`}
      viewBox="0 0 28 10"
      width={28}
      height={10}
      aria-hidden="true"
      focusable="false"
    >
      <line
        x1={1}
        y1={5}
        x2={21}
        y2={5}
        stroke="currentColor"
        strokeWidth={3}
        strokeDasharray={played ? '7 3' : undefined}
      />
      <polygon points="20,0 28,5 20,10" fill="currentColor" />
    </svg>
  )
}

function ArrowLegend({
  better,
  lost = false,
  playedLabel = TACTIC_COPY.legendPlayed,
  betterLabel = TACTIC_COPY.legendBetter,
}: {
  better: boolean
  /** Lost-piece square and the arrow of the opponent piece targeting it. */
  lost?: boolean
  playedLabel?: string
  betterLabel?: string
}): ReactNode {
  return (
    <ul className="legend">
      <li>
        <ArrowSwatch kind="played" />
        {playedLabel}
      </li>
      {better ? (
        <li>
          <ArrowSwatch kind="best" />
          {betterLabel}
        </li>
      ) : null}
      {lost ? (
        <>
          <li>
            <span className="legend-square legend-square-lost" aria-hidden="true" />
            {TACTIC_COPY.legendLost}
          </li>
          <li>
            <ArrowSwatch kind="threat" />
            {TACTIC_COPY.legendAttacker}
          </li>
        </>
      ) : null}
    </ul>
  )
}

function BoardSkeletons({ count, label }: { count: number; label: string }): ReactNode {
  return <SkeletonList className="defer-indicator style-board-skeletons" kind="board" count={count} label={label} />
}

// Tactic example row

export function ExampleStrip({
  id,
  timeClass,
  kind,
  name,
}: {
  id: string
  timeClass: StyleTimeClass
  kind: StyleExampleKind
  name: string
}): ReactNode {
  const query = useStyleExamples(timeClass, kind, 12, true)
  const withBetter = kind === 'missed_capture' || kind === 'missed_mate1'
  const items = query.data ?? []
  const withLost = items.some((ex) => ex.lost_square)

  return (
    <div className="examples" id={id}>
      <h4 className="visually-hidden">{TACTIC_COPY.examplesTitle(name)}</h4>
      <p className="examples-why">
        {TACTIC_COPY.exampleWhy[kind]} {TACTIC_COPY.examplesNewest}
      </p>
      {query.isError ? (
        <ErrorBanner onRetry={() => void query.refetch()} retryLabel={TACTIC_COPY.retry}>
          {query.error.messageKo}
        </ErrorBanner>
      ) : query.isPending ? (
        <BoardSkeletons count={4} label={TACTIC_COPY.examplesLoading} />
      ) : items.length === 0 ? (
        <p className="examples-empty">{TACTIC_COPY.examplesEmpty}</p>
      ) : (
        <>
          <ArrowLegend better={withBetter} lost={withLost} />
          <ul className="line-strip examples-strip">
            {items.map((ex) => {
              const san = sanOf(ex.fen_before, ex.played_uci)
              const better = withBetter && ex.better_uci ? sanOf(ex.fen_before, ex.better_uci) : null
              const label = [
                TACTIC_COPY.gameAt(formatDate(ex.end_time), moveWhere(ex.ply)),
                san ? TACTIC_COPY.playedSpoken(san) : '',
                better ? TACTIC_COPY.betterSpoken(better) : '',
                ex.lost_square ? TACTIC_COPY.lostSpoken(ex.lost_square, ex.attacker_square) : '',
                TACTIC_COPY.openReview,
              ]
                .filter(Boolean)
                .join(', ')
              return (
                <li key={`${ex.game_id}-${ex.ply}`}>
                  <Link className="example-card" to={reviewHref(ex)} aria-label={label}>
                    <MiniBoard
                      decorative
                      className="mini-board example-board"
                      fen={ex.fen_before}
                      orientation={ex.my_color === 'black' ? 'black' : 'white'}
                      arrows={arrowsOf(ex, withBetter)}
                      marks={marksOf(ex)}
                    />
                    <span className="example-cap">
                      <span className="num">{formatDate(ex.end_time)}</span>
                      <span>{moveWhere(ex.ply)}</span>
                      {san ? (
                        <span>
                          {TACTIC_COPY.capPlayed} <span className="san">{san}</span>
                          {better ? (
                            <>
                              {' '}
                              · {TACTIC_COPY.capBetter} <span className="san">{better}</span>
                            </>
                          ) : null}
                        </span>
                      ) : null}
                    </span>
                  </Link>
                </li>
              )
            })}
          </ul>
        </>
      )}
    </div>
  )
}

// Mate-in-one puzzle

const PUZZLE_PAGE = 12
const PUZZLE_MAX = 48

function Puzzle({ example, index }: { example: StyleExample; index: number }): ReactNode {
  const [revealed, setRevealed] = useState(false)
  const answer = example.better_uci ? sanOf(example.fen_before, example.better_uci) : null
  const played = sanOf(example.fen_before, example.played_uci)
  // Side to move is read from the FEN: events are always my moves, but the screen should not rely on that.
  const color = sideToMove(example.fen_before)
  const liveId = useId()

  return (
    <li className="puzzle">
      <button
        type="button"
        className="puzzle-board"
        aria-pressed={revealed}
        aria-label={PUZZLE_COPY.boardLabel(index, color, revealed)}
        aria-describedby={liveId}
        onClick={() => setRevealed((v) => !v)}
      >
        <MiniBoard
          decorative
          className="mini-board puzzle-mini"
          fen={example.fen_before}
          orientation={color === 'black' ? 'black' : 'white'}
          arrows={revealed ? arrowsOf(example, true) : null}
        />
        <span className="puzzle-to-move">
          <span className={`puzzle-side puzzle-side-${color === 'black' ? 'black' : 'white'}`} aria-hidden="true" />
          {PUZZLE_COPY.toMove(color)}
        </span>
        <span className="puzzle-cta" aria-hidden="true">
          {revealed ? PUZZLE_COPY.hide : PUZZLE_COPY.reveal}
        </span>
      </button>
      <p className="puzzle-answer" id={liveId} aria-live="polite">
        {revealed ? (
          <>
            {answer ? (
              <strong>
                {PUZZLE_COPY.answer} <span className="san">{answer}</span>
              </strong>
            ) : null}
            {played ? (
              <span>
                {PUZZLE_COPY.played} <span className="san">{played}</span>
              </span>
            ) : null}
          </>
        ) : null}
      </p>
      <Link className="puzzle-link" to={reviewHref(example)}>
        {PUZZLE_COPY.openGame}
        <span className="visually-hidden">
          {' '}
          ({TACTIC_COPY.gameAt(formatDate(example.end_time), moveWhere(example.ply))})
        </span>
      </Link>
    </li>
  )
}

export function MatePuzzles({ timeClass }: { timeClass: StyleTimeClass }): ReactNode {
  const query = useStyleExamples(timeClass, 'missed_mate1', PUZZLE_MAX, true)
  const [shown, setShown] = useState(PUZZLE_PAGE)
  const items = query.data ?? []
  const visible = items.slice(0, shown)
  const rest = Math.max(0, items.length - shown)

  if (query.isError) {
    return (
      <ErrorBanner onRetry={() => void query.refetch()} retryLabel={TACTIC_COPY.retry}>
        {query.error.messageKo}
      </ErrorBanner>
    )
  }
  if (query.isPending) return <BoardSkeletons count={6} label={PUZZLE_COPY.loading} />
  if (items.length === 0) {
    return (
      <EmptyState icon="♔">
        <p>{PUZZLE_COPY.empty}</p>
      </EmptyState>
    )
  }
  return (
    <>
      <ArrowLegend better playedLabel={PUZZLE_COPY.legendPlayed} betterLabel={PUZZLE_COPY.legendAnswer} />
      <ul className="puzzle-grid">
        {visible.map((ex, i) => (
          <Puzzle key={`${timeClass}-${ex.game_id}-${ex.ply}`} example={ex} index={i + 1} />
        ))}
      </ul>
      <div className="puzzle-more">
        {rest > 0 ? (
          <Button onClick={() => setShown((v) => v + PUZZLE_PAGE)}>
            {PUZZLE_COPY.more(Math.min(PUZZLE_PAGE, rest))}
          </Button>
        ) : items.length >= PUZZLE_MAX ? (
          <p className="puzzle-cap">{PUZZLE_COPY.cap(PUZZLE_MAX)}</p>
        ) : null}
      </div>
    </>
  )
}

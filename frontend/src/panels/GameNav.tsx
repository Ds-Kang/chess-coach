/**
 * All game navigation in one row under the board: [◀?] [|‹] [‹ previous] [next ›] [›|] [?▶]. The outer buttons jump
 * between my mistakes (`lib/mistakes`, keys p / n); the joined middle group steps moves. Held move buttons repeat
 * (`useHoldRepeat`); the shortcuts (← → Home End p n) are announced with `aria-keyshortcuts`. Every button has a
 * tooltip, since the previous / next words are hidden when the row is narrow (`.board-toolbar` in board.css).
 */

import { useId, type ReactNode } from 'react'

import { m } from '../i18n'
import { useHoldRepeat } from '../lib/holdRepeat'
import { Button } from '../ui/Button'

/** The mistake jump buttons; left out until the game has judgements. */
export type MistakeJump = {
  /** A missing one disables that button. */
  hasPrev: boolean
  hasNext: boolean
  /** At the start position the next button reads "to the first mistake". */
  atStart: boolean
  /** "my" or "White's" (not my game). */
  owner: string
  onGo: (dir: 1 | -1) => void
}

type GameNavProps = {
  /** Disables the first and previous buttons. */
  atStart: boolean
  /** Disables the next and last buttons. */
  atEnd: boolean
  onFirst: () => void
  onLast: () => void
  /** Returns true if it moved; false at an end stops the repeat. */
  onPrev: () => boolean
  onNext: () => boolean
  mistakes?: MistakeJump | null
}

function NavIcon({ kind }: { kind: 'first' | 'prev' | 'next' | 'last' }): ReactNode {
  const flip = kind === 'next' || kind === 'last'
  return (
    <svg
      className="game-nav-icon"
      viewBox="0 0 16 16"
      width="16"
      height="16"
      aria-hidden="true"
      focusable="false"
      style={flip ? { transform: 'scaleX(-1)' } : undefined}
    >
      <path
        d={kind === 'first' || kind === 'last' ? 'M11.5 3.5 7 8l4.5 4.5' : 'M10 3.5 5.5 8l4.5 4.5'}
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {kind === 'first' || kind === 'last' ? (
        <path d="M4 3.5v9" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      ) : null}
    </svg>
  )
}

/** A mistake glyph with a pointer in the jump direction; the button's name is its `aria-label`. */
function MistakeIcon({ dir }: { dir: 1 | -1 }): ReactNode {
  const arrow = (
    <span className="mistake-jump-arrow" aria-hidden="true">
      {dir < 0 ? '◀' : '▶'}
    </span>
  )
  return (
    <>
      {dir < 0 ? arrow : null}
      <span className="mistake-jump-glyph" aria-hidden="true">
        ?
      </span>
      {dir > 0 ? arrow : null}
    </>
  )
}

const say = m.review.nav
const sayMistake = m.review.mistakes

export function GameNav({ atStart, atEnd, onFirst, onLast, onPrev, onNext, mistakes }: GameNavProps): ReactNode {
  const hintId = useId()
  const prev = useHoldRepeat(onPrev)
  const next = useHoldRepeat(onNext)
  return (
    <div className="game-nav-row">
      {mistakes ? (
        <Button
          className="mistake-jump"
          aria-label={sayMistake.prev}
          aria-keyshortcuts="p"
          title={sayMistake.prevTitle(mistakes.owner)}
          disabled={!mistakes.hasPrev}
          onClick={() => mistakes.onGo(-1)}
        >
          <MistakeIcon dir={-1} />
        </Button>
      ) : null}
      <div className="game-nav" role="group" aria-label={say.group} aria-describedby={hintId}>
        <Button
          className="game-nav-btn game-nav-end"
          aria-label={say.first}
          title={say.first}
          aria-keyshortcuts="Home"
          disabled={atStart}
          onClick={onFirst}
        >
          <NavIcon kind="first" />
        </Button>
        <Button className="game-nav-btn" title={say.prev} aria-keyshortcuts="ArrowLeft" disabled={atStart} {...prev}>
          <NavIcon kind="prev" />
          <span className="game-nav-text">{say.prev}</span>
        </Button>
        <Button className="game-nav-btn" title={say.next} aria-keyshortcuts="ArrowRight" disabled={atEnd} {...next}>
          <span className="game-nav-text">{say.next}</span>
          <NavIcon kind="next" />
        </Button>
        <Button
          className="game-nav-btn game-nav-end"
          aria-label={say.last}
          title={say.last}
          aria-keyshortcuts="End"
          disabled={atEnd}
          onClick={onLast}
        >
          <NavIcon kind="last" />
        </Button>
        <span id={hintId} className="visually-hidden">
          {say.hint}
        </span>
      </div>
      {mistakes ? (
        <Button
          variant="primary"
          className="mistake-jump"
          aria-label={mistakes.atStart ? sayMistake.first : sayMistake.next}
          aria-keyshortcuts="n"
          title={sayMistake.nextTitle(mistakes.owner)}
          disabled={!mistakes.hasNext}
          onClick={() => mistakes.onGo(1)}
        >
          <MistakeIcon dir={1} />
        </Button>
      ) : null}
    </div>
  )
}

export default GameNav

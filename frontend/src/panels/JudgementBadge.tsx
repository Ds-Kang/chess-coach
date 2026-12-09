/**
 * The judgement glyph next to a move. Never colour alone (the glyph is the second cue). Opponent moves are hollow.
 * No `title` tooltip (unreachable by finger or keyboard): the glyph is `aria-hidden` and off-screen text carries the meaning.
 */

import type { ReactNode } from 'react'

import { judgementSpoken } from '../lib/format'
import { judgementStyleOf } from '../lib/palette'
import type { Judgement } from '../types'
import { cx } from '../ui/cx'

export function JudgementBadge({
  judgement,
  theirs,
  showLabel = false,
}: {
  judgement: Judgement | undefined
  /** For an opponent's move, its name ("opponent move"), appended to the off-screen text; empty for mine. */
  theirs?: string
  /** Shows the label text next to the badge. */
  showLabel?: boolean
}): ReactNode {
  if (!judgement) return null
  const style = judgementStyleOf(judgement)
  // An empty glyph (ok) draws no badge.
  if (!style.glyph) return null
  const badge = (
    <span className={cx('badge', `badge-${style.label}`, theirs && 'badge-theirs')} aria-hidden="true">
      {style.glyph}
    </span>
  )
  if (showLabel) {
    return (
      <span className="badge-with-label">
        {badge}
        <span>{style.name}</span>
        {theirs ? <span className="visually-hidden"> · {theirs}</span> : null}
      </span>
    )
  }
  return (
    <>
      {badge}
      <span className="visually-hidden">{judgementSpoken(judgement, theirs)}</span>
    </>
  )
}

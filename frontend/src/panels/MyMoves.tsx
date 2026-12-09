/**
 * "My moves": how my judged moves split by label, the good ones too (best, ok, theory, then the three mistake kinds).
 * Only one side is counted; the opponent's mistakes are never listed here.
 *
 * - Two halves side by side: the good moves, then the mistakes. Each row is badge · label · count, all in text.
 * - The glyph is the same badge the move list and the board use.
 * - Nothing is drawn before the first judgement arrives (analysis not run yet).
 */

import type { ReactNode } from 'react'

import { m } from '../i18n'
import { MOVE_LABELS, type MoveCounts } from '../lib/mistakes'
import { judgementStyle } from '../lib/palette'
import { cx } from '../ui/cx'

const HALVES = [MOVE_LABELS.slice(0, 3), MOVE_LABELS.slice(3)]

/** `owner` is an owner word ("my", "White's"). */
export function MyMoves({ counts, owner }: { counts: MoveCounts; owner: string }): ReactNode {
  if (counts.total === 0) return null
  return (
    <section className="my-moves" aria-labelledby="my-moves-title">
      <h2 className="my-moves-title" id="my-moves-title">
        {m.review.ownerMoves(owner)} <span className="num my-moves-total">{m.review.myMoves.judged(counts.total)}</span>
      </h2>
      <div className="my-moves-halves">
        {HALVES.map((labels) => (
          <ul key={labels[0]} className="my-moves-list">
            {labels.map((label) => {
              const style = judgementStyle(label)
              const n = counts[label]
              return (
                <li key={label} className={cx('my-moves-row', n === 0 && 'is-zero')} data-label={label}>
                  <span className={`badge badge-${label} my-moves-glyph`} aria-hidden="true">
                    {style.glyph || '·'}
                  </span>
                  <span className="my-moves-label">{style.name}</span>
                  <span className="num my-moves-count">{n}</span>
                </li>
              )
            })}
          </ul>
        ))}
      </div>
    </section>
  )
}

export default MyMoves

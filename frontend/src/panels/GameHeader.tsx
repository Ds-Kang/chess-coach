/**
 * The review screen's title row above the board columns: the players on a large title line, everything else on one
 * small meta line.
 *
 *   My game:          "vs opponent (1234)"          / "Loss · Rapid · as Black · Caro-Kann Defense · 2026-09-20"
 *   Someone's game:   "White name vs Black name"    / "White won · Rapid · Caro-Kann Defense · 2026-09-20"
 *
 * - `result` is stored from my view (win/loss/draw) for my games and from White's view otherwise. The reason
 *   (resigned, on time) is left out; the game list shows it.
 * - The opening shows its family only; the full name is the tooltip.
 * - Missing values (—) drop their whole item, so no empty "· — ·" is left.
 * - It is the screen's `<h1>` and starts with the same "vs opponent" as the tab title (`useDocumentTitle`).
 */

import { Fragment, type ReactNode } from 'react'

import { m } from '../i18n'
import { formatColor, formatDate, formatRating, formatTimeClass } from '../lib/format'
import { opponentOf, resultOf } from '../lib/gameFacts'
import { openingFamily } from '../lib/opening'
import type { GameDetail } from '../types'

export function GameHeader({ game }: { game: GameDetail }): ReactNode {
  const { mine, text: result } = resultOf(game)
  const opponent = opponentOf(game)
  const white = game.white.name || m.format.color.white
  const black = game.black.name || m.format.color.black

  let title: ReactNode
  if (mine) {
    const rating = formatRating(opponent.rating)
    title = (
      <>
        vs <strong>{opponent.name || m.review.header.opponent}</strong>
        {rating !== '—' ? ` (${rating})` : ''}
      </>
    )
  } else {
    title = (
      <strong>
        {white} vs {black}
      </strong>
    )
  }

  const meta: ReactNode[] = []
  if (result !== '—') meta.push(result)

  const timeClass = formatTimeClass(game.time_class)
  if (timeClass !== '—') meta.push(timeClass)

  if (mine) meta.push(m.review.header.myColor(formatColor(game.my_color)))

  const opening = game.opening_name || game.opening_family || ''
  const family = openingFamily(opening)
  if (family) {
    meta.push(
      <span title={family !== opening ? opening : undefined}>
        {family}
      </span>,
    )
  }

  const date = formatDate(game.end_time)
  if (date !== '—') meta.push(<span className="num">{date}</span>)

  return (
    <h1 className="review-header">
      <span className="review-header-main">{title}</span>
      {meta.length > 0 ? (
        <span className="review-header-meta">
          {meta.map((part, i) => (
            // A fixed-order list of slots, so index keys are enough.
            <Fragment key={i}>
              {i > 0 ? (
                <>
                  {' '}
                  <span className="sep" aria-hidden="true">
                    ·
                  </span>
                  {/* Keeps the dot on the line of the item it introduces. */}
                  {' '}
                </>
              ) : null}
              {part}
            </Fragment>
          ))}
        </span>
      ) : null}
    </h1>
  )
}

export default GameHeader

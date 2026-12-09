/**
 * One material row: "material −1  me +♟♟  opponent +♞", with "(after the move · my view)" as its tooltip.
 *
 * - "+3" alone does not show which pieces make up the difference, so extra pieces are shown as images by kind
 *   (`materialDiff`'s `byPiece`, `theirs`). Up to 3 images of the same kind are lined up; beyond that one image + "×4".
 * - The sentence states the balance on the board, never who gave what: a game set up from a position may start
 *   unbalanced. Right after a capture whose recapture is still due, the row counts the board after that exchange.
 * - Whose share it is comes from the leading word ("me"/"opponent", or "White"/"Black" if not my game), not piece
 *   colour.
 * - Images are drawn on the board's light-square colour so Black pieces do not melt into the background in the dark
 *   theme (black vs #F0D9B5 13:1).
 * - Images and text are `aria-hidden`; off-screen text reads a sentence (`materialTrade`).
 */

import type { ReactNode } from 'react'

import { pieceNode } from '../board/pieces'
import { m } from '../i18n'
import { otherColor, type MaterialDiff } from '../lib/chess'
import { formatMaterial, MATERIAL_ORDER, materialTrade } from '../lib/format'
import { BOARD_COLORS } from '../lib/palette'
import type { Color } from '../types'

/** Cap for lining up the same kind as images. Beyond it, one image + "×N". */
const REPEAT_MAX = 3

function PieceRun({ counts, color }: { counts: Readonly<Record<string, number>>; color: Color }): ReactNode {
  const side = color === 'white' ? 'w' : 'b'
  return (
    <span className="material-pieces" style={{ background: BOARD_COLORS.light }}>
      {MATERIAL_ORDER.filter((k) => (counts[k] ?? 0) > 0).map((k) => {
        const n = counts[k]
        const icons = n <= REPEAT_MAX ? n : 1
        return (
          <span key={k} className="material-piece-group">
            {Array.from({ length: icons }, (_, i) => (
              <span key={i} className="material-piece">
                {pieceNode(`${side}${k.toUpperCase()}`)}
              </span>
            ))}
            {n > REPEAT_MAX ? <span className="material-times">×{n}</span> : null}
          </span>
        )
      })}
    </span>
  )
}

export function MaterialBalance({
  diff,
  myColor,
  myColorKnown,
  afterMove,
}: {
  diff: MaterialDiff
  /** Point-of-view colour (my colour; White if it is not my game). */
  myColor: Color
  myColorKnown: boolean
  /** Whether this is the board after a move (not the root). The tooltip becomes "(after the move · my view)". */
  afterMove: boolean
}): ReactNode {
  const other = otherColor(myColor)
  const say = m.review.material
  const mineWho = say.who[myColorKnown ? 'me' : myColor]
  const theirsWho = say.who[myColorKnown ? 'opponent' : other]
  const hasMine = Object.keys(diff.byPiece).some((k) => k !== 'k')
  const hasTheirs = Object.keys(diff.theirs).some((k) => k !== 'k')
  // Material on the current board (after this move, or after the recaptures still due on its square). The fact lines'
  // material is the pre-move position, so the tooltip says which.
  return (
    <span className="material-row" title={say.basis(afterMove, myColorKnown, diff.settled)}>
      <span className="text-muted">{say.title}</span>{' '}
      <strong className="num">{formatMaterial(diff.mine)}</strong>
      {hasMine || hasTheirs ? (
        <span className="material-sides" aria-hidden="true">
          {hasMine ? (
            <span className="material-side">
              <span className="material-who">{mineWho}</span>+
              <PieceRun counts={diff.byPiece} color={myColor} />
            </span>
          ) : null}
          {hasTheirs ? (
            <span className="material-side">
              <span className="material-who">{theirsWho}</span>+
              <PieceRun counts={diff.theirs} color={other} />
            </span>
          ) : null}
        </span>
      ) : null}
      <span className="visually-hidden">
        {' '}
        {materialTrade(diff.byPiece, diff.theirs, myColorKnown, myColor)}
      </span>
    </span>
  )
}

export default MaterialBalance

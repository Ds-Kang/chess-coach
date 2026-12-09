/**
 * A shape mark on one square (weaknesses and key squares), shared by `BoardOverlay` and the dev boards.
 *
 * - `corner_ticks` (weakness): L-shaped brackets in the four corners, never covering the middle of the piece.
 * - `inset_ring` (key square): a second border inside the square.
 * - `chevron` (passed pawn): a chevron on the pawn's square pointing towards promotion, centre dots on the squares left.
 *
 * Each line gets a black border first (`border`, 3:1 or more even on dark squares), then the role-colour line on top,
 * like arrow outlines. Colour never carries meaning alone: the shape says the kind, and the card line's tag and glyph
 * say who benefits.
 */

import type { ReactNode } from 'react'

import { withAlpha, type ShapeDef } from '../lib/palette'
import type { Rect } from './coords'

type ShapeMarkProps = {
  /** Square rectangle (square side = 1.0 units). */
  rect: Rect
  /** Palette `squares[*].pattern` name (corner_ticks, inset_ring, chevron). */
  name: string
  def: ShapeDef
  color: string
  /** Black border (hex with alpha); none when absent. */
  border: string | null
  /** `chevron` only: a chevron on the pawn square, a dot on a path square. */
  part?: 'pawn' | 'path'
  /** `chevron` pawn squares only: points up (-1) or down (+1) on screen. */
  screenDir?: 1 | -1
}

/** Draws the same path twice: a thick black border, then the coloured line. */
function Stroked({ d, def, color, border }: { d: string; def: ShapeDef; color: string; border: string | null }) {
  return (
    <>
      {border ? (
        <path
          d={d}
          fill="none"
          stroke={withAlpha(border, 1)}
          strokeWidth={def.stroke_width + def.border_width * 2}
          strokeLinecap="square"
          strokeLinejoin="miter"
        />
      ) : null}
      <path d={d} fill="none" stroke={color} strokeWidth={def.stroke_width} strokeLinecap="square" strokeLinejoin="miter" />
    </>
  )
}

export function ShapeMark({ rect, name, def, color, border, part, screenDir = -1 }: ShapeMarkProps): ReactNode {
  const { x, y, w } = rect
  const i = def.inset
  if (name === 'corner_ticks') {
    const l = def.length ?? 0.22
    const a = x + i
    const b = x + w - i
    const t = y + i
    const u = y + w - i
    const d = [
      `M${a} ${t + l}L${a} ${t}L${a + l} ${t}`,
      `M${b - l} ${t}L${b} ${t}L${b} ${t + l}`,
      `M${b} ${u - l}L${b} ${u}L${b - l} ${u}`,
      `M${a + l} ${u}L${a} ${u}L${a} ${u - l}`,
    ].join('')
    return <Stroked d={d} def={def} color={color} border={border} />
  }
  if (name === 'inset_ring') {
    const r = def.radius ?? 0
    const s = w - i * 2
    return (
      <>
        {border ? (
          <rect
            x={x + i}
            y={y + i}
            width={s}
            height={s}
            rx={r}
            fill="none"
            stroke={withAlpha(border, 1)}
            strokeWidth={def.stroke_width + def.border_width * 2}
          />
        ) : null}
        <rect x={x + i} y={y + i} width={s} height={s} rx={r} fill="none" stroke={color} strokeWidth={def.stroke_width} />
      </>
    )
  }
  if (name === 'chevron') {
    if (part === 'path') {
      const r = def.dot_radius ?? 0.09
      return (
        <>
          {border ? <circle cx={x + w / 2} cy={y + w / 2} r={r + def.border_width} fill={withAlpha(border, 1)} /> : null}
          <circle cx={x + w / 2} cy={y + w / 2} r={r} fill={color} />
        </>
      )
    }
    // The chevron sits in the left corner it points to; top right is the judgement badge's spot.
    const s = def.size ?? 0.26
    const cx = x + i + s / 2
    const cy = screenDir < 0 ? y + i + s / 2 : y + w - i - s / 2
    // The middle vertex is on the side it points to.
    const h = (s / 4) * screenDir
    const d = `M${cx - s / 2} ${cy - h}L${cx} ${cy + h}L${cx + s / 2} ${cy - h}`
    return <Stroked d={d} def={def} color={color} border={border} />
  }
  return null
}

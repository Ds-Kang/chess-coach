/**
 * A read-only SVG board and mini-board strip for /dev only, shared by the engine lab, fact sheet and overlay gallery.
 * Colours and sizes come from `lib/palette.ts` (shared/viz_palette.json) and square coordinates from `board/coords.ts`.
 *
 * It is separate from the regular board (`board/BoardOverlay`) because the overlay gallery draws palette values changed
 * on the fly and so needs a board that takes the whole `style` injected, while the regular one reads a fixed palette.
 */

import { useId, useMemo, type ReactNode } from 'react'

import { squareRect, type Point } from '../../board/coords'
import {
  BOARD_COLORS,
  OUTLINE,
  arrowStyle,
  shapeColor,
  squareStyle,
  withAlpha,
  type ArrowStyle,
  type PatternDef,
  type SquareStyle,
} from '../../lib/palette'
import { ShapeMark } from '../../board/ShapeMark'
import type { Color, Sq } from '../../types'

/** Square name to viewBox coordinates (top-left corner); null for an invalid square. */
function squareXY(square: Sq, orientation: Color = 'white'): Point | null {
  return squareRect(square, orientation === 'black')
}

type PlacedPiece = { square: Sq; piece: string }

/** Reads only the first FEN field. An invalid FEN gives an empty array so the dev page does not crash. */
function piecesFromFen(fen: string): PlacedPiece[] {
  const board = (fen ?? '').trim().split(/\s+/)[0] ?? ''
  const rows = board.split('/')
  if (rows.length !== 8) return []
  const out: PlacedPiece[] = []
  for (let r = 0; r < 8; r += 1) {
    let file = 0
    for (const ch of rows[r]) {
      if (ch >= '1' && ch <= '8') {
        file += Number(ch)
        continue
      }
      if (file > 7) break
      out.push({ square: `${String.fromCharCode(97 + file)}${8 - r}`, piece: ch })
      file += 1
    }
  }
  return out
}

const PIECE_GLYPH: Record<string, string> = {
  k: '♚',
  q: '♛',
  r: '♜',
  b: '♝',
  n: '♞',
  p: '♟',
}

export type DevArrowSpec = {
  from: Sq
  to: Sq
  /** Palette `semantic` key; ignored when `style` is given. */
  kind?: string
  /** Draws with this style instead of the palette (live editing in the overlay gallery). */
  style?: ArrowStyle
  /** Text label next to the arrow, drawn together with the glyph. */
  label?: string
  id?: string
  /** Dimmed, to push one side back in an A/B comparison. */
  faded?: boolean
}

export type DevMarkSpec = {
  square: Sq
  /** Palette `squares` key. */
  kind?: string
  style?: SquareStyle
  id?: string
}

type DevBadgeSpec = {
  square: Sq
  /** An empty string draws nothing (an ok judgement). */
  glyph: string
  color: string
  text: string
}

type DevBoardProps = {
  fen: string
  orientation?: Color
  arrows?: DevArrowSpec[]
  marks?: DevMarkSpec[]
  badges?: DevBadgeSpec[]
  /** Side in px. */
  size?: number
  coords?: boolean
  caption?: ReactNode
  className?: string
}

type PatternUse = { id: string; def: PatternDef; color: string }

function patternKey(name: string, color: string): string {
  return `${name}|${color}`
}

/**
 * Read-only SVG board with no dragging or move input. Arrows are drawn in the order outline, main line, glyph; without
 * the outline, lines melt into dark squares (palette `outline.note_ko`).
 */
export function DevBoard({
  fen,
  orientation = 'white',
  arrows = [],
  marks = [],
  badges = [],
  size = 320,
  coords = true,
  caption,
  className,
}: DevBoardProps): ReactNode {
  const rawId = useId()
  const uid = rawId.replace(/[^a-zA-Z0-9]/g, '')
  const placed = useMemo(() => piecesFromFen(fen), [fen])

  const resolvedMarks = useMemo(
    () => marks.map((m) => ({ spec: m, style: m.style ?? squareStyle(m.kind ?? 'last_move') })),
    [marks],
  )

  // Each (pattern, colour) pair is defined once.
  const patternUses = useMemo(() => {
    const map = new Map<string, PatternUse>()
    for (const { style } of resolvedMarks) {
      if (!style.pattern || !style.patternName) continue
      const key = patternKey(style.patternName, style.fill)
      if (map.has(key)) continue
      map.set(key, {
        id: `${uid}-pat-${map.size}`,
        def: style.pattern,
        color: style.fill,
      })
    }
    return map
  }, [resolvedMarks, uid])

  const resolvedArrows = useMemo(
    () => arrows.map((a) => ({ spec: a, style: a.style ?? arrowStyle(a.kind ?? 'alt') })),
    [arrows],
  )

  return (
    <figure className={className} style={{ margin: 0, display: 'inline-block' }}>
      <svg
        viewBox="0 0 8 8"
        width={size}
        height={size}
        role="img"
        aria-label="position board"
        style={{ display: 'block', borderRadius: 4, cursor: 'default' }}
      >
        <defs>
          {[...patternUses.values()].map((p) => (
            <PatternDefNode key={p.id} use={p} />
          ))}
        </defs>

        {Array.from({ length: 64 }, (_, i) => {
          const x = i % 8
          const y = Math.floor(i / 8)
          const light = (x + y) % 2 === 0
          return (
            <rect
              key={`sq-${i}`}
              x={x}
              y={y}
              width={1}
              height={1}
              style={{ fill: light ? BOARD_COLORS.light : BOARD_COLORS.dark }}
            />
          )
        })}

        {/* Square marks: fill, pattern, border. */}
        {resolvedMarks.map(({ spec, style }, i) => {
          const at = squareXY(spec.square, orientation)
          if (!at) return null
          const pat = style.patternName
            ? patternUses.get(patternKey(style.patternName, style.fill))
            : undefined
          return (
            <g key={spec.id ?? `mk-${i}-${spec.square}`}>
              <rect x={at.x} y={at.y} width={1} height={1} fill={style.fillRgba} />
              {pat ? <rect x={at.x} y={at.y} width={1} height={1} fill={`url(#${pat.id})`} /> : null}
              {style.shape && style.patternName ? (
                <ShapeMark
                  rect={{ x: at.x, y: at.y, w: 1, h: 1 }}
                  name={style.patternName}
                  def={style.shape}
                  color={shapeColor(style, 'opponent')}
                  border={style.border}
                />
              ) : null}
              {style.outline ? (
                <rect
                  x={at.x + 0.03}
                  y={at.y + 0.03}
                  width={0.94}
                  height={0.94}
                  fill="none"
                  stroke={style.outline}
                  strokeWidth={0.06}
                />
              ) : null}
              <title>{`${style.name} · ${spec.square}`}</title>
            </g>
          )
        })}

        {placed.map(({ square, piece }) => {
          const at = squareXY(square, orientation)
          if (!at) return null
          const white = piece === piece.toUpperCase()
          const glyph = PIECE_GLYPH[piece.toLowerCase()]
          if (!glyph) return null
          return (
            <text
              key={`pc-${square}`}
              x={at.x + 0.5}
              y={at.y + 0.5}
              textAnchor="middle"
              dominantBaseline="central"
              fontSize={0.82}
              fill={white ? '#FFFFFF' : '#1A1A1A'}
              stroke={white ? '#1A1A1A' : '#F2F2F2'}
              strokeWidth={0.022}
              paintOrder="stroke"
              style={{ pointerEvents: 'none' }}
            >
              {glyph}
            </text>
          )
        })}

        {resolvedArrows.map(({ spec, style }, i) => (
          <ArrowNode
            key={spec.id ?? `ar-${i}-${spec.from}${spec.to}`}
            spec={spec}
            style={style}
            orientation={orientation}
          />
        ))}

        {badges.map((b, i) => {
          if (!b.glyph) return null // an ok judgement puts nothing on the board
          const at = squareXY(b.square, orientation)
          if (!at) return null
          const cx = at.x + 0.78
          const cy = at.y + 0.22
          const wide = b.glyph.length > 1
          return (
            <g key={`bg-${i}-${b.square}`}>
              <rect
                x={cx - (wide ? 0.34 : 0.22)}
                y={cy - 0.2}
                width={wide ? 0.68 : 0.44}
                height={0.4}
                rx={0.2}
                fill={b.color}
                stroke={withAlpha(OUTLINE.color, OUTLINE.alpha)}
                strokeWidth={0.04}
              />
              <text
                x={cx}
                y={cy}
                textAnchor="middle"
                dominantBaseline="central"
                fontSize={0.26}
                fontWeight={700}
                fill={b.text}
              >
                {b.glyph}
              </text>
            </g>
          )
        })}

        {coords
          ? Array.from({ length: 8 }, (_, i) => {
              const fileChar = String.fromCharCode(97 + (orientation === 'white' ? i : 7 - i))
              const rankChar = String(orientation === 'white' ? 8 - i : i + 1)
              return (
                <g key={`co-${i}`} style={{ pointerEvents: 'none' }}>
                  <text x={i + 0.06} y={7.96} fontSize={0.2} fill="#00000099">
                    {fileChar}
                  </text>
                  <text x={0.04} y={i + 0.22} fontSize={0.2} fill="#00000099">
                    {rankChar}
                  </text>
                </g>
              )
            })
          : null}
      </svg>
      {caption ? (
        <figcaption className="mini-caption" style={{ maxWidth: size }}>
          {caption}
        </figcaption>
      ) : null}
    </figure>
  )
}

function PatternDefNode({ use }: { use: PatternUse }): ReactNode {
  const { def, color, id } = use
  const period = def.period > 0 ? def.period : 0.25
  if (def.kind === 'dot') {
    const [ox, oy] = def.offset ?? [period / 2, period / 2]
    return (
      <pattern id={id} width={period} height={period} patternUnits="userSpaceOnUse">
        <circle cx={ox} cy={oy} r={def.radius ?? 0.05} fill={color} />
      </pattern>
    )
  }
  // line: the base tile is one vertical line (angle_deg 90), so the rotation is angle - 90.
  const rotate = (def.angle_deg ?? 90) - 90
  return (
    <pattern
      id={id}
      width={period}
      height={period}
      patternUnits="userSpaceOnUse"
      patternTransform={`rotate(${rotate})`}
    >
      <line
        x1={0}
        y1={-period}
        x2={0}
        y2={period * 2}
        stroke={color}
        strokeWidth={def.stroke_width ?? 0.05}
      />
    </pattern>
  )
}

function ArrowNode({
  spec,
  style,
  orientation,
}: {
  spec: DevArrowSpec
  style: ArrowStyle
  orientation: Color
}): ReactNode {
  const a = squareXY(spec.from, orientation)
  const b = squareXY(spec.to, orientation)
  if (!a || !b) return null

  const x1 = a.x + 0.5
  const y1 = a.y + 0.5
  const x2 = b.x + 0.5
  const y2 = b.y + 0.5
  const dx = x2 - x1
  const dy = y2 - y1
  const len = Math.hypot(dx, dy)
  if (len < 1e-6) return null
  const ux = dx / len
  const uy = dy / len

  const head = Math.min(0.34, len * 0.45)
  const halfWidth = Math.max(style.width * 1.6, 0.14)
  const sx = x1 + ux * 0.28
  const sy = y1 + uy * 0.28
  const ex = x2 - ux * head
  const ey = y2 - uy * head
  const headPoints = [
    `${x2 - ux * 0.02},${y2 - uy * 0.02}`,
    `${ex - uy * halfWidth},${ey + ux * halfWidth}`,
    `${ex + uy * halfWidth},${ey - ux * halfWidth}`,
  ].join(' ')

  const gx = x1 + dx * 0.62 - uy * 0.3
  const gy = y1 + dy * 0.62 + ux * 0.3
  const opacity = spec.faded ? 0.55 : 1

  return (
    <g opacity={opacity}>
      {/* Outline: do not turn it off. */}
      <line
        x1={sx}
        y1={sy}
        x2={ex}
        y2={ey}
        stroke={style.outline.color}
        strokeOpacity={style.outline.alpha}
        strokeWidth={style.outline.width}
        strokeLinecap="round"
        strokeDasharray={style.dash ?? undefined}
      />
      <polygon
        points={headPoints}
        fill="none"
        stroke={style.outline.color}
        strokeOpacity={style.outline.alpha}
        strokeWidth={style.outline.width}
        strokeLinejoin="round"
      />
      <line
        x1={sx}
        y1={sy}
        x2={ex}
        y2={ey}
        stroke={style.color}
        strokeWidth={style.width}
        strokeLinecap="round"
        strokeDasharray={style.dash ?? undefined}
      />
      <polygon points={headPoints} fill={style.color} />
      {/* The glyph, not the colour, carries the meaning. */}
      {style.glyph ? (
        <text
          x={gx}
          y={gy}
          textAnchor="middle"
          dominantBaseline="central"
          fontSize={0.3}
          fontWeight={700}
          fill={style.color}
          stroke="#FFFFFF"
          strokeWidth={0.07}
          paintOrder="stroke"
        >
          {style.glyph}
        </text>
      ) : null}
      {spec.label ? (
        <text
          x={gx}
          y={gy + 0.32}
          textAnchor="middle"
          dominantBaseline="central"
          fontSize={0.22}
          fill="#111111"
          stroke="#FFFFFF"
          strokeWidth={0.06}
          paintOrder="stroke"
        >
          {spec.label}
        </text>
      ) : null}
      <title>{`${style.name} · ${spec.from}→${spec.to}`}</title>
    </g>
  )
}

/** Mini-board strip: shows the PV as pictures rather than a list of SAN (contract section 0). */
export function DevLineStrip({
  fens,
  captions,
  size = 108,
}: {
  fens: string[]
  captions?: string[]
  size?: number
}): ReactNode {
  if (!fens.length) return <p className="mini-caption">No line to draw.</p>
  return (
    <div className="line-strip" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
      {fens.map((fen, i) => (
        <DevBoard
          key={`${i}-${fen}`}
          fen={fen}
          size={size}
          coords={false}
          caption={captions?.[i]}
          className="mini-board"
        />
      ))}
    </div>
  )
}

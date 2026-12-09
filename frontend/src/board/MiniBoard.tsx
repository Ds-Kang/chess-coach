/**
 * One small board in pure SVG. It avoids react-chessboard because strips and lists show dozens at once and
 * react-chessboard sets up a drag-and-drop context (dnd-kit) per instance.
 *
 * Moves are never shown as text only (the user cannot read notation); SAN is added small as a `caption`.
 */

import { memo, useMemo, type CSSProperties, type ReactNode } from 'react'

import { m } from '../i18n'
import { arrowStyle, BOARD_COLORS, CONVERGE, squareStyle } from '../lib/palette'
import { FILES, RANKS } from '../lib/squares'
import type { Sq, SquarePair } from '../types'
import { arrowPath, convergeEndGaps, squareRect } from './coords'
import { pieceGlyph, piecesFromFen } from './pieces'

export type MiniBoardArrow = {
  from: Sq
  to: Sq
  /** Palette `semantic` key; 'best' by default. */
  kind?: string
  /**
   * Dash pattern (viewBox units); the palette value when omitted. When two arrows share a board, the played move uses
   * its role dash (`roles.played.ghost_dash`) so they are not told apart by colour alone.
   */
  dash?: string | null
}

export type MiniBoardMark = { square: Sq; kind: string }

/**
 * Judgement badge in the square's top-right corner. Same colour, glyph and black outline as the main board badge; on a
 * small board the circle and text grow relative to the square. The glyph (??, ?, ?!) and the text under the board carry
 * the meaning, not the colour.
 */
export type MiniBoardBadge = { square: Sq; glyph: string; color: string; text: string }

type MiniBoardProps = {
  fen: string
  /** Side in px; follows the `.mini-board` CSS width when omitted. */
  size?: number
  arrow?: MiniBoardArrow | null
  /** Several arrows, drawn in order with the important one last (on top). Replaces `arrow` when present. */
  arrows?: readonly MiniBoardArrow[] | null
  lastMove?: SquarePair | null
  /** Square marks (palette `squares` key, e.g. `hanging`): fill, outline and dot pattern under the pieces. */
  marks?: readonly MiniBoardMark[] | null
  /** Judgement badge in the destination square's corner. */
  badge?: MiniBoardBadge | null
  /** Small text under the board; SAN goes here. */
  caption?: ReactNode
  /** 'black' when Black is at the bottom. */
  orientation?: 'white' | 'black'
  className?: string
  /** For screen readers; falls back to the caption or a default text. */
  ariaLabel?: string
  /**
   * A picture inside a button: rendered with `span` instead of `figure`/`figcaption` and `aria-hidden`, so the wrapping
   * button's `aria-label` gives the name.
   */
  decorative?: boolean
}

/** On small boards lines are 1-2px and vanish, so only the stroke width is raised slightly. */
const MINI_STROKE_SCALE = 1.2
/**
 * Badge radius and font on small boards (square ratio). Larger than on the main board (0.17, 0.24): squares are
 * ~20px.
 */
const MINI_BADGE_RADIUS = 0.3
const MINI_BADGE_FONT = 0.4
const MINI_BADGE_FONT_WIDE = 0.34

type Cell = { key: string; x: number; y: number; light: boolean }

function buildCells(flip: boolean): Cell[] {
  const cells: Cell[] = []
  for (let f = 0; f < 8; f += 1) {
    for (let r = 0; r < 8; r += 1) {
      const name = FILES[f] + RANKS[r]
      const rect = squareRect(name, flip)
      if (!rect) continue
      cells.push({ key: name, x: rect.x, y: rect.y, light: (f + r) % 2 === 1 })
    }
  }
  return cells
}

const CELLS_WHITE = buildCells(false)
const CELLS_BLACK = buildCells(true)

export const MiniBoard = memo(function MiniBoard({
  fen,
  size,
  arrow,
  arrows,
  lastMove,
  marks,
  badge = null,
  caption,
  orientation = 'white',
  className,
  ariaLabel,
  decorative = false,
}: MiniBoardProps) {
  const flip = orientation === 'black'
  const cells = flip ? CELLS_BLACK : CELLS_WHITE

  const pieces = useMemo(() => piecesFromFen(fen), [fen])

  const geoms = useMemo(() => {
    const list = arrows ?? (arrow ? [arrow] : [])
    const styled = list.map((a) => {
      const base = arrowStyle(a.kind ?? 'best')
      return { a, style: a.dash === undefined ? base : { ...base, dash: a.dash } }
    })
    // Ordering is the opposite of BoardOverlay (which re-sorts `viz.arrows` with `byImportance`): here the important
    // arrow is last (drawn on top), while `convergeEndGaps` treats the first as most important, so pass the list
    // reversed and reverse the gaps back.
    const gaps = convergeEndGaps(
      styled
        .map(({ a, style }) => ({ from: a.from, to: a.to, headLength: Math.max(0.26, style.width * MINI_STROKE_SCALE * 2.6) }))
        .reverse(),
      CONVERGE,
    ).reverse()
    return styled.flatMap(({ a, style }, i) => {
      const path = arrowPath(a.from, a.to, flip, {
        width: style.width * MINI_STROKE_SCALE,
        startGap: 0.26,
        endGap: gaps[i],
      })
      return path ? [{ key: `${i}-${a.from}${a.to}`, path, style }] : []
    })
  }, [arrow, arrows, flip])
  const badgeAt = badge ? squareRect(badge.square, flip) : null
  const firstArrow = arrows?.[0] ?? arrow ?? null

  const lastStyle = squareStyle('last_move')
  // Clears the figure's default margin. No height: the viewBox is 1:1, so a width alone makes the SVG square.
  const boxStyle: CSSProperties = {
    margin: 0,
    ...(size === undefined ? {} : { width: size }),
  }

  const label =
    ariaLabel ??
    (typeof caption === 'string' ? caption : null) ??
    (firstArrow ? m.board.mini.arrowScene(m.board.fromTo(firstArrow.from, firstArrow.to)) : m.board.mini.board)

  const Box = decorative ? 'span' : 'figure'
  const Caption = decorative ? 'span' : 'figcaption'

  return (
    <Box className={className ?? 'mini-board'} style={decorative ? { display: 'block', ...boxStyle } : boxStyle}>
      {/* Height is pinned with CSS because some browsers drop to 150px with the viewBox alone. */}
      <svg
        viewBox="0 0 8 8"
        width="100%"
        style={{ display: 'block', width: '100%', height: 'auto', aspectRatio: '1 / 1' }}
        role={decorative ? undefined : 'img'}
        aria-label={decorative ? undefined : label}
        aria-hidden={decorative ? true : undefined}
        focusable="false"
      >
        {decorative ? null : <title>{label}</title>}

        <g shapeRendering="crispEdges">
          {cells.map((c) => (
            <rect
              key={c.key}
              x={c.x}
              y={c.y}
              width={1}
              height={1}
              style={{ fill: c.light ? BOARD_COLORS.light : BOARD_COLORS.dark }}
            />
          ))}
        </g>

        {/* Last-move squares, under the pieces. */}
        {lastMove && (
          <g>
            {[lastMove.from, lastMove.to].map((sq) => {
              const r = squareRect(sq, flip)
              if (!r) return null
              return (
                <rect
                  key={`lm-${sq}`}
                  x={r.x}
                  y={r.y}
                  width={1}
                  height={1}
                  fill={lastStyle.fill}
                  fillOpacity={lastStyle.alpha}
                />
              )
            })}
          </g>
        )}

        {/* Square marks: fill, outline and dot pattern, under the pieces. */}
        {marks?.length ? (
          <g>
            {marks.map((mark) => {
              const r = squareRect(mark.square, flip)
              if (!r) return null
              const spec = squareStyle(mark.kind)
              const dots = spec.pattern?.kind === 'dot' ? spec.pattern : null
              const period = dots?.period ?? 0
              const [ox, oy] = dots?.offset ?? [period / 2, period / 2]
              const count = dots && period > 0 ? Math.floor(1 / period) : 0
              return (
                <g key={`mk-${mark.kind}-${mark.square}`}>
                  <rect x={r.x} y={r.y} width={1} height={1} fill={spec.fill} fillOpacity={spec.alpha} />
                  {Array.from({ length: count * count }, (_, i) => (
                    <circle
                      key={i}
                      cx={r.x + ox + (i % count) * period}
                      cy={r.y + oy + Math.floor(i / count) * period}
                      r={dots?.radius ?? 0.05}
                      fill={spec.fill}
                    />
                  ))}
                  {spec.outline ? (
                    <rect
                      x={r.x + 0.03}
                      y={r.y + 0.03}
                      width={0.94}
                      height={0.94}
                      fill="none"
                      stroke={spec.outline}
                      strokeWidth={0.06}
                    />
                  ) : null}
                </g>
              )
            })}
          </g>
        ) : null}

        <g>
          {pieces.map((p) => {
            const r = squareRect(p.square, flip)
            if (!r) return null
            return pieceGlyph(p.piece, r.x, r.y, 1, `${p.piece}-${p.square}`)
          })}
        </g>

        {/* Arrows: outline first, main line on top, so they do not melt into dark squares. */}
        {geoms.map((geom) => (
          <g key={geom.key}>
            <path
              d={geom.path.shaft}
              fill="none"
              stroke={geom.style.outline.color}
              strokeOpacity={geom.style.outline.alpha}
              strokeWidth={geom.style.outline.width * MINI_STROKE_SCALE}
              strokeDasharray={geom.style.dash ?? undefined}
              strokeLinecap="round"
            />
            <polygon
              points={geom.path.head}
              fill={geom.style.outline.color}
              fillOpacity={geom.style.outline.alpha}
              stroke={geom.style.outline.color}
              strokeOpacity={geom.style.outline.alpha}
              strokeWidth={geom.style.outline.width * 0.6}
              strokeLinejoin="round"
            />
            <path
              d={geom.path.shaft}
              fill="none"
              stroke={geom.style.color}
              strokeWidth={geom.style.width * MINI_STROKE_SCALE}
              strokeDasharray={geom.style.dash ?? undefined}
              strokeLinecap="round"
            />
            <polygon points={geom.path.head} fill={geom.style.color} />
          </g>
        ))}

        {/* Judgement badge in the square's top-right corner; the black outline shows on light and dark squares. */}
        {badge && badgeAt ? (
          <g>
            <circle
              cx={badgeAt.x + 1 - MINI_BADGE_RADIUS - 0.02}
              cy={badgeAt.y + MINI_BADGE_RADIUS + 0.02}
              r={MINI_BADGE_RADIUS}
              fill={badge.color}
              stroke="#000000"
              strokeOpacity={0.85}
              strokeWidth={0.05}
            />
            <text
              x={badgeAt.x + 1 - MINI_BADGE_RADIUS - 0.02}
              y={badgeAt.y + MINI_BADGE_RADIUS + 0.02}
              textAnchor="middle"
              dominantBaseline="central"
              fontSize={[...badge.glyph].length > 1 ? MINI_BADGE_FONT_WIDE : MINI_BADGE_FONT}
              fontWeight={800}
              fontFamily="var(--font-sans, system-ui), system-ui, sans-serif"
              fill={badge.text}
              textLength={[...badge.glyph].length > 1 ? MINI_BADGE_RADIUS * 1.5 : undefined}
              lengthAdjust={[...badge.glyph].length > 1 ? 'spacingAndGlyphs' : undefined}
            >
              {badge.glyph}
            </text>
          </g>
        ) : null}
      </svg>

      {caption && (
        <Caption className="mini-caption" style={decorative ? { display: 'block' } : undefined}>
          {caption}
        </Caption>
      )}
    </Box>
  )
})

export default MiniBoard

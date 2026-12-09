/**
 * The meaning overlay SVG on top of the board: `viz.ts` decides what to draw, this file sizes and places it.
 *
 * Arrows put their opacity on the outline+line group, and the outline (`width x 1.6`) must stay on: some colours are
 * only 1.2-1.7:1 on dark squares. Label pills avoid piece centres and the badge (`placeLabel`).
 */

import { memo, useEffect, useId, useMemo, useRef, useState, type RefObject } from 'react'

import { CONVERGE, EMPHASIS, inkOn, shapeColor } from '../lib/palette'
import {
  arrowPath,
  byImportance,
  convergeEndGaps,
  placeLabel,
  polyline,
  squareRect,
  type ArrowGeom,
  type Point,
  type Rect,
} from './coords'
import { ShapeMark } from './ShapeMark'
import { shapeMarks, vizSummary, type VizArrow, type VizSpec } from './viz'

type BoardOverlayProps = {
  viz: VizSpec
  /** Black at the bottom. */
  flip?: boolean
  labels?: boolean
  /** Occupied squares that label pills avoid; empty board when omitted. */
  occupied?: readonly string[]
}

// Sizes are in square sides (one square = 1.0).
const LABEL_FONT = 0.22
const LABEL_PADDING = 0.09
/** Minimum on-screen text size (px); the ratio alone gives 9px on a phone board. */
const LABEL_MIN_PX = 11
const LABEL_FONT_MAX = 0.32

/** On-screen px of one board square; 0 on the first render, when the default ratio is used. */
function useSquarePx(ref: RefObject<SVGSVGElement | null>): number {
  const [px, setPx] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => setPx(el.getBoundingClientRect().width / 8))
    observer.observe(el)
    return () => observer.disconnect()
  }, [ref])
  return px
}
/** Badge circle radius, tucked into the corner clear of the piece's middle and head. */
const BADGE_RADIUS = 0.17
const BADGE_INSET = 0.02
const BADGE_FONT = 0.24
/** Two or more characters ('??'): the circle stays, the text is squeezed into `BADGE_TEXT_MAX`. */
const BADGE_FONT_WIDE = 0.22
const BADGE_TEXT_MAX = 0.28
/** Minimum on-screen text size (px); `BADGE_FONT_MAX` keeps the text inside the circle. */
const BADGE_MIN_PX = 11
const BADGE_FONT_MAX = 0.3
const WAYPOINT_RADIUS = 0.15
const WAYPOINT_FONT = 0.2

const FONT_STACK = "var(--font-sans, system-ui), system-ui, sans-serif"

// About 1em per Hangul character, 0.58em per other.
function textWidth(text: string, fontSize: number): number {
  let units = 0
  for (const ch of text) units += ch.charCodeAt(0) > 0x2fff ? 1 : 0.58
  return units * fontSize
}

export const BoardOverlay = memo(function BoardOverlay({
  viz,
  flip = false,
  labels = true,
  occupied,
}: BoardOverlayProps) {
  const uid = useId().replace(/:/g, '')
  const summary = useMemo(() => vizSummary(viz), [viz])
  const svgRef = useRef<SVGSVGElement | null>(null)
  const squarePx = useSquarePx(svgRef)
  const labelFont = squarePx > 0 ? Math.min(LABEL_FONT_MAX, Math.max(LABEL_FONT, LABEL_MIN_PX / squarePx)) : LABEL_FONT

  // Of arrows converging on one square, the most important reaches the centre; the rest stop outside it.
  const arrows = useMemo(() => {
    const sized = viz.arrows.map((a) => {
      const scale = a.emphasis === 'ghost' ? EMPHASIS.ghost.head_scale : EMPHASIS.solid.head_scale
      const w = a.style.width
      return {
        arrow: a,
        width: w,
        headLength: Math.max(0.26, w * 2.6) * scale,
        headWidth: Math.max(0.2, w * 2.2) * scale,
      }
    })
    // `viz.arrows` is in drawing order (faint first), so re-sort by importance.
    const ordered = byImportance(sized.map((x) => ({ ...x, emphasis: x.arrow.emphasis, priority: x.arrow.priority })))
    const gaps = convergeEndGaps(ordered.map((x) => ({ from: x.arrow.from, to: x.arrow.to, headLength: x.headLength })), CONVERGE)
    const gapOf = new Map(ordered.map((x, i) => [x.arrow.id, gaps[i]]))
    return sized
      .map(({ arrow, width, headLength, headWidth }) => ({
        arrow,
        geom: arrowPath(arrow.from, arrow.to, flip, { width, headLength, headWidth, endGap: gapOf.get(arrow.id) }),
      }))
      .filter((x): x is { arrow: VizArrow; geom: ArrowGeom } => x.geom !== null)
  }, [viz.arrows, flip])

  const badgeGeom = useMemo(() => (viz.badge ? badgeLayout(viz.badge, flip) : null), [viz.badge, flip])

  const pills = useMemo(() => {
    if (!labels) return []
    const placed: Rect[] = []
    const avoid: Rect[] = badgeGeom ? [badgeGeom.rect] : []
    const soft: Rect[] = arrows.map(({ geom }) => headBox(geom))
    const out: { arrow: VizArrow; at: Point; w: number; h: number; text: string }[] = []
    for (const { arrow, geom } of arrows) {
      if (!arrow.pill) continue
      const text = `${arrow.glyph} ${arrow.label}`.trim()
      if (!text) continue
      const w = textWidth(text, labelFont) + LABEL_PADDING * 2
      const h = labelFont + LABEL_PADDING * 1.6
      const others = arrows.filter((x) => x.arrow.id !== arrow.id).map((x) => ({ a: x.geom.tail, b: x.geom.tip }))
      const at = placeLabel(geom, { w, h }, arrow.style.width, flip, {
        occupied: occupied ?? [],
        avoid: [...avoid, ...placed],
        soft,
        lines: others,
      })
      if (!at) continue
      placed.push({ x: at.x - w / 2, y: at.y - h / 2, w, h })
      out.push({ arrow, at, w, h, text })
    }
    return out
  }, [labels, arrows, badgeGeom, occupied, flip, labelFont])

  const lines = useMemo(
    () =>
      viz.polylines
        .map((p) => ({ line: p, geom: polyline(p.squares, flip, { width: p.style.width }) }))
        .filter((x) => x.geom.points.length >= 2),
    [viz.polylines, flip],
  )

  const shapes = useMemo(() => shapeMarks(viz), [viz])

  const patternKinds = useMemo(() => {
    const seen = new Map<string, VizSpec['squares'][number]>()
    for (const sq of viz.squares) {
      if (sq.style.pattern && !seen.has(sq.kind)) seen.set(sq.kind, sq)
    }
    return [...seen.values()]
  }, [viz.squares])

  return (
    <svg
      ref={svgRef}
      className="board-overlay"
      viewBox="0 0 8 8"
      role="img"
      aria-label={summary}
      focusable="false"
    >
      <title>{summary}</title>

      <defs>
        {patternKinds.map((sq) => {
          const def = sq.style.pattern
          if (!def) return null
          const id = `${uid}-pat-${sq.kind}`
          const period = def.period > 0 ? def.period : 0.25
          if (def.kind === 'dot') {
            const [ox, oy] = def.offset ?? [period / 2, period / 2]
            return (
              <pattern
                key={id}
                id={id}
                width={period}
                height={period}
                patternUnits="userSpaceOnUse"
              >
                <circle cx={ox} cy={oy} r={def.radius ?? period * 0.2} fill={sq.style.fill} />
              </pattern>
            )
          }
          // angle_deg 90 = vertical stripes (rotation 0), 45 = diagonal (rotation -45).
          const rotate = (def.angle_deg ?? 90) - 90
          return (
            <pattern
              key={id}
              id={id}
              width={period}
              height={period}
              patternUnits="userSpaceOnUse"
              patternTransform={`rotate(${rotate})`}
            >
              <line
                x1={period / 2}
                y1={-period}
                x2={period / 2}
                y2={period * 2}
                stroke={sq.style.fill}
                strokeWidth={def.stroke_width ?? 0.05}
              />
            </pattern>
          )
        })}
      </defs>

      {/* Patterns: on dark squares fills fade to 1.00:1, so only patterns survive. */}
      <g>
        {viz.squares.map((sq) => {
          if (!sq.style.pattern) return null
          const r = squareRect(sq.square, flip)
          if (!r) return null
          return (
            <rect
              key={`pat-${sq.kind}-${sq.square}`}
              x={r.x}
              y={r.y}
              width={r.w}
              height={r.h}
              fill={`url(#${uid}-pat-${sq.kind})`}
            />
          )
        })}
      </g>

      {/* Square shapes drawn over pieces, leaving the middle clear. */}
      <g>
        {shapes.map((sq) => {
          const r = squareRect(sq.square, flip)
          if (!r || !sq.style.shape || !sq.style.patternName) return null
          // Rank direction (+1 = towards rank 8) to screen direction (rank 8 is up with White at the bottom).
          const screenDir = sq.dir ? ((sq.dir === 1) !== flip ? -1 : 1) : -1
          return (
            <g key={`shape-${sq.kind}-${sq.square}`} data-mark={sq.kind} data-role={sq.role}>
              <ShapeMark
                rect={r}
                name={sq.style.patternName}
                def={sq.style.shape}
                color={shapeColor(sq.style, sq.role)}
                border={sq.style.border}
                part={sq.part}
                screenDir={screenDir}
              />
            </g>
          )
        })}
      </g>

      <g>
        {lines.map(({ line, geom }) => (
          <g key={line.id}>
            {geom.path && (
              <path
                d={geom.path}
                fill="none"
                stroke={line.style.outline.color}
                strokeOpacity={line.style.outline.alpha}
                strokeWidth={line.style.outline.width}
                strokeDasharray={line.style.dash ?? undefined}
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            )}
            {geom.lastArrow && <ArrowOutline geom={geom.lastArrow} style={line.style} />}
            {geom.path && (
              <path
                d={geom.path}
                fill="none"
                stroke={line.style.color}
                strokeWidth={line.style.width}
                strokeDasharray={line.style.dash ?? undefined}
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            )}
            {geom.lastArrow && <ArrowCore geom={geom.lastArrow} style={line.style} />}
            {geom.waypoints.map((p, i) => (
              <g key={`${line.id}-wp-${i}`}>
                <circle
                  cx={p.x}
                  cy={p.y}
                  r={WAYPOINT_RADIUS}
                  fill={line.style.color}
                  stroke={line.style.outline.color}
                  strokeOpacity={line.style.outline.alpha}
                  strokeWidth={0.04}
                />
                <text
                  x={p.x}
                  y={p.y}
                  textAnchor="middle"
                  dominantBaseline="central"
                  fontSize={WAYPOINT_FONT}
                  fontWeight={700}
                  fontFamily={FONT_STACK}
                  fill={inkOn(line.style.color)}
                >
                  {i + 1}
                </text>
              </g>
            ))}
          </g>
        ))}
      </g>

      {arrows.map(({ arrow, geom }) => (
        <g
          key={arrow.id}
          opacity={arrow.opacity < 1 ? arrow.opacity : undefined}
          data-emphasis={arrow.emphasis}
          data-role={arrow.role}
        >
          <ArrowOutline geom={geom} style={arrow.style} />
          <ArrowCore geom={geom} style={arrow.style} />
        </g>
      ))}

      {viz.badge && badgeGeom && <JudgementBadge badge={viz.badge} geom={badgeGeom} squarePx={squarePx} />}

      {pills.map((pill) => (
        <LabelPill key={`lb-${pill.arrow.id}`} {...pill} fontSize={labelFont} />
      ))}
    </svg>
  )
})

type StrokeStyle = {
  color: string
  dash: string | null
  width: number
  outline: { color: string; alpha: number; width: number }
}

function ArrowOutline({ geom, style }: { geom: ArrowGeom; style: StrokeStyle }) {
  return (
    <g>
      <path
        d={geom.shaft}
        fill="none"
        stroke={style.outline.color}
        strokeOpacity={style.outline.alpha}
        strokeWidth={style.outline.width}
        strokeDasharray={style.dash ?? undefined}
        strokeLinecap="round"
      />
      <polygon
        points={geom.head}
        fill={style.outline.color}
        fillOpacity={style.outline.alpha}
        stroke={style.outline.color}
        strokeOpacity={style.outline.alpha}
        strokeWidth={style.outline.width - style.width}
        strokeLinejoin="round"
      />
    </g>
  )
}

function ArrowCore({ geom, style }: { geom: ArrowGeom; style: StrokeStyle }) {
  return (
    <g>
      <path
        d={geom.shaft}
        fill="none"
        stroke={style.color}
        strokeWidth={style.width}
        strokeDasharray={style.dash ?? undefined}
        strokeLinecap="round"
      />
      <polygon points={geom.head} fill={style.color} />
    </g>
  )
}

type BadgeGeom = { cx: number; cy: number; rect: Rect }

function badgeLayout(badge: NonNullable<VizSpec['badge']>, flip: boolean): BadgeGeom | null {
  const r = squareRect(badge.square, flip)
  if (!r) return null
  const cx = r.x + r.w - BADGE_RADIUS - BADGE_INSET
  const cy = r.y + BADGE_RADIUS + BADGE_INSET
  const pad = 0.03
  const half = BADGE_RADIUS + pad
  return { cx, cy, rect: { x: cx - half, y: cy - half, w: half * 2, h: half * 2 } }
}

function headBox(geom: ArrowGeom): Rect {
  const pts = geom.head.split(' ').map((p) => p.split(',').map(Number))
  const xs = pts.map((p) => p[0])
  const ys = pts.map((p) => p[1])
  const x = Math.min(...xs)
  const y = Math.min(...ys)
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y }
}

function JudgementBadge({
  badge,
  geom,
  squarePx,
}: {
  badge: NonNullable<VizSpec['badge']>
  geom: BadgeGeom
  squarePx: number
}) {
  const text = badge.text
  const wide = [...text].length > 1
  const base = wide ? BADGE_FONT_WIDE : BADGE_FONT
  const fontSize = squarePx > 0 ? Math.min(BADGE_FONT_MAX, Math.max(base, BADGE_MIN_PX / squarePx)) : base
  const squeeze = textWidth(text, fontSize) > BADGE_TEXT_MAX
  return (
    <g>
      <circle
        cx={geom.cx}
        cy={geom.cy}
        r={BADGE_RADIUS}
        fill={badge.style.color}
        stroke="#000000"
        strokeOpacity={0.85}
        strokeWidth={0.035}
      />
      <text
        x={geom.cx}
        y={geom.cy}
        textAnchor="middle"
        dominantBaseline="central"
        fontSize={fontSize}
        fontWeight={800}
        fontFamily={FONT_STACK}
        fill={badge.style.text}
        textLength={squeeze ? BADGE_TEXT_MAX : undefined}
        lengthAdjust={squeeze ? 'spacingAndGlyphs' : undefined}
      >
        {text}
      </text>
    </g>
  )
}

function LabelPill({
  arrow,
  at,
  w,
  h,
  text,
  fontSize,
}: {
  arrow: VizArrow
  at: Point
  w: number
  h: number
  text: string
  fontSize: number
}) {
  return (
    <g data-pill={arrow.role}>
      <rect
        x={at.x - w / 2}
        y={at.y - h / 2}
        width={w}
        height={h}
        rx={h / 2}
        fill={arrow.style.color}
        stroke="#000000"
        strokeOpacity={0.85}
        strokeWidth={0.03}
      />
      <text
        x={at.x}
        y={at.y}
        textAnchor="middle"
        dominantBaseline="central"
        fontSize={fontSize}
        fontWeight={700}
        fontFamily={FONT_STACK}
        fill={inkOn(arrow.style.color)}
      >
        {text}
      </text>
    </g>
  )
}

export default BoardOverlay

/**
 * Board coordinates in a `0 0 8 8` viewBox (one square side = 1.0); pure geometry. The palette's widths and dashes
 * are in this unit, so never convert to px. `flip` means Black at the bottom.
 */

import { FILES, isSquareName, RANKS } from '../lib/squares'

const BOARD_UNITS = 8

export type Point = { x: number; y: number }
export type Rect = { x: number; y: number; w: number; h: number }

// Rounds to 4 decimal places to keep SVG path strings short.
function n(v: number): number {
  return Math.round(v * 10000) / 10000
}

function fileIndex(sq: string): number {
  return isSquareName(sq) ? sq.charCodeAt(0) - 97 : -1
}

function rankIndex(sq: string): number {
  return isSquareName(sq) ? sq.charCodeAt(1) - 49 : -1
}

export function squareColumn(sq: string, flip = false): number {
  const f = fileIndex(sq)
  if (f < 0) return -1
  return flip ? 7 - f : f
}

export function squareRow(sq: string, flip = false): number {
  const r = rankIndex(sq)
  if (r < 0) return -1
  return flip ? r : 7 - r
}

export function squareCenter(sq: string, flip = false): Point | null {
  const f = fileIndex(sq)
  const r = rankIndex(sq)
  if (f < 0 || r < 0) return null
  return { x: 0.5 + (flip ? 7 - f : f), y: 0.5 + (flip ? r : 7 - r) }
}

export function squareRect(sq: string, flip = false): Rect | null {
  const c = squareCenter(sq, flip)
  if (!c) return null
  return { x: c.x - 0.5, y: c.y - 0.5, w: 1, h: 1 }
}

export function squareAtPoint(x: number, y: number, flip = false): string | null {
  if (x < 0 || y < 0 || x >= BOARD_UNITS || y >= BOARD_UNITS) return null
  const col = Math.floor(x)
  const row = Math.floor(y)
  const f = flip ? 7 - col : col
  const r = flip ? row : 7 - row
  return FILES[f] + RANKS[r]
}

type ArrowOptions = {
  /** Main stroke width; arrowhead size is based on it. Default 0.12. */
  width?: number
  /** Offset from the origin square's centre, so the piece stays uncovered. Default 0.30. */
  startGap?: number
  /** Tip offset from the target square's centre. Default `END_GAP`; converging arrows back off further. */
  endGap?: number
  /** Default max(0.26, width * 2.6). */
  headLength?: number
  /** Default max(0.20, width * 2.2). */
  headWidth?: number
}

/** Length kept between the tail and the target even for a large end gap (arrowhead + short shaft). */
const MIN_SHAFT_AND_HEAD = 0.4

/** Default tip offset: the arrow stops short so the target piece stays readable. */
export const END_GAP = 0.2

export type ArrowGeom = {
  tail: Point
  tip: Point
  /** Middle of the arrowhead base, where the shaft ends. */
  neck: Point
  /** Middle of the shaft; the label pill attaches here. */
  mid: Point
  dir: Point
  /** Left normal of the direction of travel. */
  normal: Point
  /** `<path d>` of the shaft only. */
  shaft: string
  /** `<polygon points>` of the arrowhead. */
  head: string
}

/** Arrow geometry; null for an invalid name or equal squares. Shaft and head are separate so the outline can go under. */
export function arrowPath(
  from: string,
  to: string,
  flip = false,
  opts: ArrowOptions = {},
): ArrowGeom | null {
  const a = squareCenter(from, flip)
  const b = squareCenter(to, flip)
  if (!a || !b) return null

  const dx = b.x - a.x
  const dy = b.y - a.y
  const dist = Math.hypot(dx, dy)
  if (dist < 1e-6) return null

  const ux = dx / dist
  const uy = dy / dist

  const width = opts.width ?? 0.12
  const headLength = opts.headLength ?? Math.max(0.26, width * 2.6)
  const headWidth = opts.headWidth ?? Math.max(0.2, width * 2.2)
  // Capped by ratio so the head does not swallow the tail; a large converging gap is granted only while a head and
  // short shaft remain (never below dist*0.2).
  const startGap = Math.min(opts.startGap ?? 0.3, dist * 0.35)
  const endGap = Math.min(opts.endGap ?? END_GAP, Math.max(dist * 0.2, dist - startGap - MIN_SHAFT_AND_HEAD))

  const tailDist = startGap
  const tipDist = dist - endGap
  const usable = tipDist - tailDist
  const head = Math.min(headLength, Math.max(usable * 0.8, 0.08))
  const neckDist = tipDist - head

  const tail = { x: n(a.x + ux * tailDist), y: n(a.y + uy * tailDist) }
  const tip = { x: n(a.x + ux * tipDist), y: n(a.y + uy * tipDist) }
  const neck = { x: n(a.x + ux * neckDist), y: n(a.y + uy * neckDist) }
  const mid = { x: n((tail.x + neck.x) / 2), y: n((tail.y + neck.y) / 2) }

  const px = -uy
  const py = ux
  const half = headWidth / 2
  const p1 = { x: n(neck.x + px * half), y: n(neck.y + py * half) }
  const p2 = { x: n(neck.x - px * half), y: n(neck.y - py * half) }

  return {
    tail,
    tip,
    neck,
    mid,
    dir: { x: n(ux), y: n(uy) },
    normal: { x: n(px), y: n(py) },
    shaft: `M ${tail.x} ${tail.y} L ${neck.x} ${neck.y}`,
    head: `${tip.x},${tip.y} ${p1.x},${p1.y} ${p2.x},${p2.y}`,
  }
}

type ConvergeArrow = {
  from: string
  to: string
  headLength: number
}

type ConvergeOptions = {
  /** Arrowheads overlap when their directions differ by less than this (degrees). */
  maxAngleDeg: number
  /** Gap between the front arrowhead's base and the rear arrowhead's tip. */
  spacing: number
  /** A backed-off tip stays this far inside the target square, or the head reads as a move to the next square. */
  tipInside: number
  /** End gap when nothing overlaps. Default `END_GAP`. */
  baseGap?: number
}

/** Arrows by importance, solid first then `priority` (smaller first): the order `convergeEndGaps` expects. */
export function byImportance<T extends { emphasis: string; priority: number }>(arrows: readonly T[]): T[] {
  return [...arrows].sort(
    (x, y) => Number(x.emphasis !== 'solid') - Number(y.emphasis !== 'solid') || x.priority - y.priority,
  )
}

/**
 * End gaps (`ArrowOptions.endGap`) for arrows ending on one square, in input order (= importance). The earlier arrow
 * reaches the centre; a later one within `maxAngleDeg` stops outside its head plus `spacing`, but its tip stays
 * `tipInside` the square. Other targets, diverging directions and invalid names keep `baseGap`; `arrowPath` may trim.
 */
export function convergeEndGaps(arrows: readonly ConvergeArrow[], opts: ConvergeOptions): number[] {
  const base = opts.baseGap ?? END_GAP
  const cosLimit = Math.cos((opts.maxAngleDeg * Math.PI) / 180)
  const placed: { to: string; ux: number; uy: number; gap: number; head: number }[] = []
  return arrows.map((arrow) => {
    const a = squareCenter(arrow.from)
    const b = squareCenter(arrow.to)
    if (!a || !b) return base
    const dist = Math.hypot(b.x - a.x, b.y - a.y)
    if (dist < 1e-6) return base
    const ux = (b.x - a.x) / dist
    const uy = (b.y - a.y) / dist
    let gap = base
    // Back off outside an overlapping earlier head; the new spot may overlap another, so repeat.
    for (let guard = 0; guard <= placed.length; guard += 1) {
      const clash = placed.find(
        (p) =>
          p.to === arrow.to &&
          p.ux * ux + p.uy * uy > cosLimit &&
          gap < p.gap + p.head + opts.spacing &&
          p.gap < gap + arrow.headLength + opts.spacing,
      )
      if (!clash) break
      gap = clash.gap + clash.head + opts.spacing
    }
    const edge = 0.5 / Math.max(Math.abs(ux), Math.abs(uy))
    gap = Math.max(base, Math.min(gap, edge - opts.tipInside))
    placed.push({ to: arrow.to, ux, uy, gap, head: arrow.headLength })
    return n(gap)
  })
}

function overlapArea(a: Rect, b: Rect): number {
  const w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)
  const h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)
  return w > 0 && h > 0 ? w * h : 0
}

function containsPoint(r: Rect, p: Point, margin: number): boolean {
  return p.x >= r.x - margin && p.x <= r.x + r.w + margin && p.y >= r.y - margin && p.y <= r.y + r.h + margin
}

type LabelBlockers = {
  /** Occupied square names; their centres are never covered. */
  occupied: readonly string[]
  /** Rectangles that must not be overlapped (badge, placed pills). */
  avoid: readonly Rect[]
  /** Rectangles whose overlap only raises the cost (arrowheads). */
  soft?: readonly Rect[]
  /** Other arrows' shafts; covering them raises the cost. */
  lines?: readonly { a: Point; b: Point }[]
}

const PIECE_CENTRE_MARGIN = 0.14
/** Inset of the inner box of a square that counts as the piece's body. */
const PIECE_BOX_INSET = 0.12

/**
 * Centre point for an arrow's label pill, or null (no pill). Candidates covering a piece centre, the badge or another
 * pill are dropped; the lowest cost wins: piece-body overlap (heaviest), covered shafts, distance from the shaft middle.
 */
export function placeLabel(
  geom: ArrowGeom,
  size: { w: number; h: number },
  strokeWidth: number,
  flip: boolean,
  blockers: LabelBlockers,
): Point | null {
  const { w, h } = size
  const hw = w / 2
  const hh = h / 2
  const centres = blockers.occupied.map((sq) => squareCenter(sq, flip)).filter((p): p is Point => p !== null)
  const boxes = blockers.occupied
    .map((sq) => squareRect(sq, flip))
    .filter((r): r is Rect => r !== null)
    .map((r) => ({ x: r.x + PIECE_BOX_INSET, y: r.y + PIECE_BOX_INSET, w: r.w - 2 * PIECE_BOX_INSET, h: r.h - 2 * PIECE_BOX_INSET }))

  const support = hw * Math.abs(geom.normal.x) + hh * Math.abs(geom.normal.y)
  const away = support + strokeWidth / 2 + 0.05

  const along = (t: number): Point => ({
    x: geom.tail.x + (geom.neck.x - geom.tail.x) * t,
    y: geom.tail.y + (geom.neck.y - geom.tail.y) * t,
  })
  const candidates: { p: Point; bias: number }[] = []
  for (const [t, bias] of [
    [0.5, 0],
    [0.35, 0.05],
    [0.65, 0.05],
    [0.2, 0.1],
    [0.8, 0.1],
    [0, 0.2],
  ] as const) {
    const base = along(t)
    for (const side of [1, -1]) {
      candidates.push({
        p: { x: base.x + geom.normal.x * away * side, y: base.y + geom.normal.y * away * side },
        bias,
      })
    }
  }
  const behind = { x: geom.tail.x - geom.dir.x * (0.35 + hw * Math.abs(geom.dir.x) + hh * Math.abs(geom.dir.y)), y: geom.tail.y - geom.dir.y * (0.35 + hw * Math.abs(geom.dir.x) + hh * Math.abs(geom.dir.y)) }
  candidates.push({ p: behind, bias: 0.3 })
  const taken = new Set(blockers.occupied)
  for (let col = 0; col < BOARD_UNITS; col += 1) {
    for (let row = 0; row < BOARD_UNITS; row += 1) {
      const name = squareAtPoint(col + 0.5, row + 0.5, flip)
      if (!name || taken.has(name)) continue
      const p = { x: col + 0.5, y: row + 0.5 }
      const d = Math.hypot(p.x - geom.mid.x, p.y - geom.mid.y)
      if (d <= 1.6) candidates.push({ p, bias: 0.1 + d * 0.1 })
    }
  }
  // On a border a pill (height ~0.38) touches neither square's centre, which works in crowded spots.
  for (let row = 1; row < BOARD_UNITS; row += 1) {
    for (let dx = -1.5; dx <= 1.5; dx += 0.5) {
      const p = { x: geom.mid.x + dx, y: row }
      const d = Math.hypot(p.x - geom.mid.x, p.y - geom.mid.y)
      if (d <= 1.6) candidates.push({ p, bias: 0.15 + d * 0.1 })
    }
  }
  candidates.push({ p: along(0.5), bias: 0.6 })

  let best: { p: Point; cost: number } | null = null
  for (const { p, bias } of candidates) {
    const x = Math.min(Math.max(p.x, hw + 0.02), BOARD_UNITS - hw - 0.02)
    const y = Math.min(Math.max(p.y, hh + 0.02), BOARD_UNITS - hh - 0.02)
    const rect = { x: x - hw, y: y - hh, w, h }
    if (centres.some((c) => containsPoint(rect, c, PIECE_CENTRE_MARGIN))) continue
    if (blockers.avoid.some((r) => overlapArea(rect, r) > 0)) continue
    let cost = bias + Math.hypot(x - geom.mid.x, y - geom.mid.y) * 0.25
    for (const box of boxes) cost += overlapArea(rect, box) * 8
    for (let t = 0; t <= 1.0001; t += 0.1) if (containsPoint(rect, along(t), 0)) cost += 0.12
    for (const line of blockers.lines ?? []) {
      for (let t = 0; t <= 1.0001; t += 0.1) {
        const q = { x: line.a.x + (line.b.x - line.a.x) * t, y: line.a.y + (line.b.y - line.a.y) * t }
        if (containsPoint(rect, q, 0.04)) cost += 0.15
      }
    }
    for (const r of blockers.soft ?? []) cost += overlapArea(rect, r) * 4
    if (!best || cost < best.cost) best = { p: { x: n(x), y: n(y) }, cost }
  }
  return best ? best.p : null
}

type PolylineGeom = {
  points: Point[]
  /** `<path d>` of everything but the last segment, which is drawn as an arrow. */
  path: string
  /** Centres of the squares between first and last, where numbered circles go. */
  waypoints: Point[]
  lastArrow: ArrowGeom | null
}

/** Engine plan (one piece's squares) to polyline geometry; unrecognised squares are skipped. */
export function polyline(
  squares: readonly string[],
  flip = false,
  opts: ArrowOptions = {},
): PolylineGeom {
  const names = squares.filter(isSquareName)
  const points: Point[] = []
  for (const sq of names) {
    const c = squareCenter(sq, flip)
    if (c) points.push({ x: n(c.x), y: n(c.y) })
  }
  if (points.length < 2) {
    return { points, path: '', waypoints: [], lastArrow: null }
  }

  const upto = points.slice(0, points.length - 1)
  const path = upto.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x} ${p.y}`).join(' ')
  const lastArrow = arrowPath(names[names.length - 2], names[names.length - 1], flip, {
    ...opts,
    startGap: 0,
  })

  return {
    points,
    path,
    waypoints: points.slice(1, points.length - 1),
    lastArrow,
  }
}

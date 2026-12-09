/**
 * Fact sheet and live analysis to board picture (`VizSpec`); `BoardOverlay` only draws. One solid arrow per screen
 * (the next move of the line being explained), up to 2 faint ones, one pill. Roles (mine, opponent, played) are from
 * the viewer's view. The sheet is measured before the move, so `after` (default) shows its refutation line and
 * `before` the move to play instead; mixing the two would start arrows from empty squares.
 */

import type { CSSProperties } from 'react'

import { fensAlongUci, isLegalUci, nullMoveFen, pieceColorAt, sanOf, uciSquares } from '../lib/chess'
import { m } from '../i18n'
import { isNum } from '../lib/format'
import { bestSetSans, playedIsBest, playedIsTop, recommendedOf, THRESHOLDS } from '../lib/judgement'
import {
  arrowStyle,
  displayLabelOf,
  EMPHASIS,
  judgementStyle,
  OUTLINE,
  roleArrowStyle,
  roleLegendItem,
  roleOpacity,
  squareStyle,
  squareStyleCss,
  type ArrowRole,
  type ArrowStyle,
  type Emphasis,
  type JudgementStyle,
  type SquareStyle,
} from '../lib/palette'
import type { Color, FactSheet, Line, San, Sq, SquarePair, Uci } from '../types'
import { isSquareName } from '../lib/squares'

const MAX_SOLID = EMPHASIS.maxSolid
const MAX_GHOST = EMPHASIS.maxGhost
const MAX_PILLS = EMPHASIS.maxPills
/** Max score gap (pawns) for a faint "decent alternative": the backend's `severity.ok_move_threshold`. */
const DECENT_GAP = THRESHOLDS[THRESHOLDS.length - 1]?.[0] ?? 0.5

export type VizArrow = {
  id: string
  /** Palette `semantic` key (best, counterfactual, alt, threat, played). */
  kind: string
  role: ArrowRole
  emphasis: Emphasis
  from: Sq
  to: Sq
  san: San | null
  /** Pill text; for faint arrows only used in the off-screen summary. */
  label: string
  glyph: string
  style: ArrowStyle
  opacity: number
  pill: boolean
  /** Smaller survives first. */
  priority: number
}

type VizPolyline = {
  id: string
  kind: string
  role: ArrowRole
  squares: Sq[]
  label: string
  glyph: string
  style: ArrowStyle
}

type VizSquare = {
  square: Sq
  kind: string
  style: SquareStyle
  /** Higher draws on top and wins the fill when several marks share a square. */
  priority: number
  label: string
  /** Whom a shape mark favours; the stroke colour follows it. */
  role?: ArrowRole
  /** `passed_path` only: the pawn's square or a square on its way to promotion. */
  part?: 'pawn' | 'path'
  /** `passed_path` pawn only: +1 towards rank 8, -1 towards rank 1. */
  dir?: 1 | -1
}

type VizBadge = {
  square: Sq
  style: JudgementStyle
  text: string
  label: string
}

export type VizLegendItem = {
  /** Role name (mine, opponent, played). */
  kind: string
  glyph: string
  label: string
  color: string
  dash: string | null
  width: number
  shape: 'arrow' | 'square' | 'badge'
}

export type VizSpec = {
  /** At most `MAX_SOLID` solid and `MAX_GHOST` faint, in drawing order (faint first, solid last). */
  arrows: VizArrow[]
  /** At most one, only while a plan line is pointed at. */
  polylines: VizPolyline[]
  squares: VizSquare[]
  badge: VizBadge | null
  legend: VizLegendItem[]
  dropped: { arrows: number; polylines: number }
}

// Lenient reading: backend responses differ from `types/factsheet.ts` (threat probe, counterfactual shape).
type Loose = Record<string, unknown>

function rec(v: unknown): Loose | null {
  return typeof v === 'object' && v !== null && !Array.isArray(v) ? (v as Loose) : null
}

function arr(v: unknown): unknown[] {
  return Array.isArray(v) ? v : []
}

function str(v: unknown): string | null {
  return typeof v === 'string' && v.length > 0 ? v : null
}

function num(v: unknown): number | null {
  return isNum(v) ? v : null
}

function uciList(v: unknown): Uci[] {
  return arr(v).filter((x): x is string => typeof x === 'string' && x.length >= 4)
}

// Compares placement and side to move only; python-chess and chess.js differ on en passant and move numbers.
function samePosition(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a || !b) return false
  const pa = a.trim().split(/\s+/)
  const pb = b.trim().split(/\s+/)
  return pa[0] === pb[0] && pa[1] === pb[1]
}

const SQUARE_PRIORITY: Record<string, number> = {
  // Interaction on top, then facts (hanging wins over weaknesses, see `shapeMarks`), then background.
  selected: 60,
  legal_target: 50,
  hanging: 40,
  weak_point: 38,
  key_square: 37,
  passed_path: 36,
  worst_piece: 30,
  last_move: 20,
  open_file: 10,
}

const HOVER_SQUARE_PRIORITY = 90

function makeSquare(square: Sq, kind: string, priority?: number, label?: string): VizSquare {
  const style = squareStyle(kind)
  return {
    square,
    kind,
    style,
    priority: priority ?? SQUARE_PRIORITY[kind] ?? 0,
    label: label ?? style.name,
  }
}

export function emptyViz(): VizSpec {
  return {
    arrows: [],
    polylines: [],
    squares: [],
    badge: null,
    legend: [],
    dropped: { arrows: 0, polylines: 0 },
  }
}

type InteractionOptions = {
  lastMove?: SquarePair | null
  selected?: Sq | null
  legalTargets?: readonly Sq[]
}

export function interactionViz(options: InteractionOptions = {}): VizSpec {
  const squares: VizSquare[] = []
  const push = (square: unknown, kind: string) => {
    if (!isSquareName(square)) return
    if (squares.some((x) => x.square === square && x.kind === kind)) return
    squares.push(makeSquare(square, kind))
  }
  if (options.lastMove) {
    push(options.lastMove.from, 'last_move')
    push(options.lastMove.to, 'last_move')
  }
  push(options.selected, 'selected')
  for (const t of options.legalTargets ?? []) push(t, 'legal_target')
  squares.sort((a, b) => a.priority - b.priority)
  return { ...emptyViz(), squares }
}

type ArrowSeed = {
  kind: string
  role: ArrowRole
  emphasis: Emphasis
  from: Sq
  to: Sq
  san?: San | null
  label: string
}

/** Seeds to arrows; input order is priority, one arrow per square pair, extra solids become faint. */
function assembleArrows(seeds: readonly ArrowSeed[]): { arrows: VizArrow[]; dropped: number } {
  const seen = new Set<string>()
  const solid: VizArrow[] = []
  const ghost: VizArrow[] = []
  let dropped = 0
  let priority = 0
  for (const seed of seeds) {
    if (!isSquareName(seed.from) || !isSquareName(seed.to) || seed.from === seed.to) continue
    const key = `${seed.from}${seed.to}`
    if (seen.has(key)) continue
    let emphasis: Emphasis = seed.emphasis
    if (emphasis === 'solid' && solid.length >= MAX_SOLID) emphasis = 'ghost'
    if (emphasis === 'ghost' && ghost.length >= MAX_GHOST) {
      dropped += 1
      continue
    }
    seen.add(key)
    // The glyph follows the role (opponent ✕, mine ●); `kind` is kept for the summary and hover.
    const glyphKind =
      seed.kind === 'best' || seed.kind === 'threat' ? (seed.role === 'opponent' ? 'threat' : 'best') : seed.kind
    const style = roleArrowStyle(seed.role, emphasis, glyphKind)
    const pill = emphasis === 'solid' && EMPHASIS.solid.pill && solid.length < MAX_PILLS && seed.label !== ''
    const arrow: VizArrow = {
      id: `${seed.kind}:${key}`,
      kind: seed.kind,
      role: seed.role,
      emphasis,
      from: seed.from,
      to: seed.to,
      san: seed.san ?? null,
      label: seed.label,
      glyph: style.glyph,
      style,
      opacity: roleOpacity(seed.role, emphasis),
      pill,
      priority: priority++,
    }
    if (emphasis === 'solid') solid.push(arrow)
    else ghost.push(arrow)
  }
  return { arrows: [...ghost, ...solid], dropped }
}

function buildLegend(arrows: readonly VizArrow[], polylines: readonly VizPolyline[]): VizLegendItem[] {
  const roles: ArrowRole[] = []
  for (const role of [...arrows.map((a) => a.role), ...polylines.map((p) => p.role)]) {
    if (!roles.includes(role)) roles.push(role)
  }
  // Fixed order so the eye does not search again on each screen.
  const order: ArrowRole[] = ['mine', 'opponent', 'played']
  return order
    .filter((role) => roles.includes(role))
    .map((role) => {
      const item = roleLegendItem(role)
      return {
        kind: role,
        glyph: item.glyph,
        label: item.label,
        color: item.color,
        dash: item.ghostDash,
        width: EMPHASIS.solid.width,
        shape: 'arrow' as const,
      }
    })
}

function makeSpec(
  arrows: VizArrow[],
  squares: VizSquare[],
  badge: VizBadge | null,
  dropped: number,
  polylines: VizPolyline[] = [],
): VizSpec {
  squares.sort((a, b) => a.priority - b.priority)
  return {
    arrows,
    polylines,
    squares,
    badge,
    legend: buildLegend(arrows, polylines),
    dropped: { arrows: dropped, polylines: 0 },
  }
}

/** Adds squares to a picture and reapplies the arrow caps. */
export function mergeViz(base: VizSpec, extraSquares: readonly VizSquare[] = []): VizSpec {
  const seeds: ArrowSeed[] = [...base.arrows]
    .sort((a, b) => Number(a.emphasis === 'ghost') - Number(b.emphasis === 'ghost'))
    .map((a) => ({ ...a }))
  const { arrows, dropped } = assembleArrows(seeds)
  const squares = [...base.squares, ...extraSquares].sort(
    (a, b) => a.priority - b.priority,
  )
  return {
    ...base,
    arrows,
    squares,
    legend: buildLegend(arrows, base.polylines),
    dropped: { arrows: base.dropped.arrows + dropped, polylines: base.dropped.polylines },
  }
}

export type BoardView = 'after' | 'before'

/** What was pointed at in a fact line or the move list. */
export type SceneHover = {
  source: 'fact' | 'move'
  kind?: string
  squares: readonly Sq[]
  moves: readonly { uci: Uci; san: San | null; role: string }[]
  /** Shows the scene where a tactic starts (`motifScene`). */
  motif?: SceneMotif | null
  positional?: ScenePositional | null
}

export type ScenePositional = {
  key: string
  favours: 'me' | 'opponent'
  marks: readonly { square: Sq; mark: string; part?: 'pawn' | 'path' }[]
}

/** One tactic line: the scene is the `base` view after playing `pre`; `move` is the key move. */
export type SceneMotif = {
  base: BoardView
  pre: readonly Uci[]
  move: Uci | null
  san: San | null
  /** Palette `semantic` key (threat, best, pin); the colour is the role. */
  semantic: string
  nameKo: string
  piece: Sq | null
  targets: readonly Sq[]
}

type ScenePlayback = {
  fen: string
  prev: Uci | null
  next: Uci | null
}

export type SceneInput = {
  /** Measured on the position just before the move; the scene works without it. */
  sheet: FactSheet | null | undefined
  /** At the root `before` runs as `after`. */
  view: BoardView
  afterFen: string
  beforeFen: string | null
  /** Null at the root. */
  playedUci: Uci | null
  live: readonly Line[] | null
  viewer: Color
  /** Step in the explained line; 0 is the starting board. */
  step: number
  /** `Scene.lineKey` the step was set on; if the line changed the step resets to 0. Not compared if omitted. */
  stepLineKey?: string | null
  showGhosts: boolean
  /** The judgement badge is stamped only after the final depth. */
  finalized: boolean
  /** With `book` a "Theory" badge is stamped even for `ok` (`displayLabelOf`). */
  judgement: { label?: string | null; book?: unknown } | null
  hover?: SceneHover | null
  playback?: ScenePlayback | null
}

// `fens[i]` is the position after the (i+1)-th move; only the legal prefix is kept.
type SceneLine = {
  startFen: string
  uci: Uci[]
  fens: string[]
}

type SceneCaption = {
  role: ArrowRole
  glyph: string
  label: string
  san: San | null
}

export type Scene = {
  /** The view actually shown (a hover may switch it briefly). */
  view: BoardView
  mode: 'base' | 'step' | 'hover' | 'playback'
  fen: string
  /** Only at step 0; in the before-move view a move is a variation branching from the parent. */
  interactive: boolean
  lastMove: SquarePair | null
  line: SceneLine | null
  step: number
  /** Starting placement + first move; tells when the line changed. */
  lineKey: string
  viz: VizSpec
  /** The solid arrow as text for the step bar. */
  caption: SceneCaption | null
  beforeAvailable: boolean
  hoverKind?: 'positional'
}

function roleOfColor(color: Color | null, viewer: Color): ArrowRole {
  return color === viewer ? 'mine' : 'opponent'
}

function makeLine(startFen: string, uci: readonly Uci[]): SceneLine | null {
  if (!startFen || uci.length === 0) return null
  const fens = fensAlongUci(startFen, [...uci])
  if (fens.length === 0) return null
  return { startFen, uci: uci.slice(0, fens.length), fens }
}

function counterfactualOf(sheet: Loose): { uci: Uci; san: San | null; line: Uci[] } | null {
  const cf = rec(sheet.counterfactual)
  if (!cf || cf.legal === false) return null
  const move = rec(cf.move)
  const uci = str(cf.uci) ?? (move ? str(move.uci) : null)
  if (!uci) return null
  const san = str(cf.san) ?? (move ? str(move.san) : null)
  const line = uciList(cf.line_uci)
  return { uci, san, line }
}

function multipvOf(engine: Loose): Loose[] {
  return arr(engine.multipv)
    .map((x) => rec(x))
    .filter((x): x is Loose => x !== null)
}

/** Other lines within `DECENT_GAP` pawns (absolute difference) of the solid reference line; stale lines are skipped. */
function decentAlternatives(lines: readonly Loose[], ref: Loose | null | undefined): Loose[] {
  if (!ref) return []
  const refUci = str(ref.uci)
  const refScore = num(ref.score)
  return lines.filter((line) => {
    if (str(line.uci) === refUci || line.stale === true) return false
    const score = num(line.score)
    return refScore !== null && score !== null && Math.abs(refScore - score) <= DECENT_GAP
  })
}

/** The recommended line, else the played move's if nothing beats it; null (held draw) means no best arrow. */
function explainedLine(engine: Loose): Loose | null {
  const fields = engine as Parameters<typeof recommendedOf>[0]
  const recommended = recommendedOf(fields)
  if (recommended) return recommended as unknown as Loose
  return playedIsTop(fields) ? rec(engine.played) : null
}

function badgeOf(input: SceneInput, square: Sq | null): VizBadge | null {
  if (!input.finalized || !square) return null
  const sheetJudgement = rec(rec(rec(input.sheet)?.engine)?.judgement)
  const source = rec(input.judgement) ?? sheetJudgement
  const label = source ? displayLabelOf({ label: str(source.label), book: source.book }) : null
  if (!label) return null
  const style = judgementStyle(label)
  // `ok` has an empty glyph: no badge.
  if (!style.glyph) return null
  return { square, style, text: style.glyph, label: style.name }
}

function playedLabel(moverIsViewer: boolean): string {
  return m.board.label.played(moverIsViewer)
}

function bestLabel(role: ArrowRole): string {
  return m.board.label.best(role === 'mine')
}

function equalLabel(role: ArrowRole): string {
  return m.board.label.equal(role === 'mine')
}

function nextLabel(role: ArrowRole): string {
  return m.board.label.next(role === 'mine')
}

function seedFor(
  fen: string,
  uci: Uci,
  viewer: Color,
  opts: { emphasis: Emphasis; kind?: string; role?: ArrowRole; label?: (role: ArrowRole) => string; san?: San | null },
): ArrowSeed | null {
  const sq = uciSquares(uci)
  if (!sq) return null
  const role = opts.role ?? roleOfColor(pieceColorAt(fen, sq.from), viewer)
  const kind = opts.kind ?? (role === 'opponent' ? 'threat' : role === 'played' ? 'played' : 'best')
  return {
    kind,
    role,
    emphasis: opts.emphasis,
    from: sq.from,
    to: sq.to,
    san: opts.san !== undefined ? opts.san : sanOf(fen, uci),
    label: opts.label ? opts.label(role) : bestLabel(role),
  }
}

/**
 * First 4 UCI characters of the threat stopped at this node (null-move threat X before the move, not remaining after
 * the played move, and not the opponent's best reply after it). The reply check is needed because the backend also
 * sets `still_there_after_played` false when the reply is X but the loss is under the threshold or unmeasured.
 */
function preventedThreats(sheet: FactSheet | null | undefined): Set<string> {
  const out = new Set<string>()
  const threats = rec(rec(sheet)?.threats)
  if (!threats || threats.still_there_after_played === true) return out
  const probe = rec(threats.before_my_move)
  const threat = probe ? uciList(probe.moves_uci)[0]?.slice(0, 4) : undefined
  if (!threat) return out
  const afterPlayed = rec(threats.after_played)
  const reply = afterPlayed ? uciList(afterPlayed.moves_uci)[0]?.slice(0, 4) : undefined
  if (!reply || reply === threat) return out
  out.add(threat)
  return out
}

/** The explained line and faint candidates of the after-move view (minus stopped threats, `preventedThreats`). */
function afterFrame(input: SceneInput, s: Loose): { line: SceneLine | null; ghosts: Uci[] } {
  const engine = rec(s.engine) ?? {}
  const context = rec(s.context) ?? {}
  const multipv = multipvOf(engine)
  const played = rec(engine.played)
  const live = (input.live ?? []).map((x) => x as unknown as Loose)
  const prevented = preventedThreats(input.sheet)
  const isPrevented = (uci: string | null | undefined) => Boolean(uci) && prevented.has((uci as string).slice(0, 4))

  let line: SceneLine | null = null
  let alternatives: Loose[] = []
  const explained = explainedLine(engine)
  if (explained && samePosition(str(context.fen), input.afterFen)) {
    // Root: the sheet's position is the current board, so the solid arrow is the recommended move.
    line = makeLine(input.afterFen, uciList(explained.pv_uci).length ? uciList(explained.pv_uci) : [str(explained.uci) ?? ''])
    alternatives = decentAlternatives(multipv, explained)
  } else {
    // After the move: the refutation line matches the numbers of the judgement and fact lines.
    if (played && str(played.uci) === input.playedUci) {
      line = makeLine(input.afterFen, uciList(played.refutation_uci))
    }
    const liveLine = live[0]
      ? makeLine(input.afterFen, uciList(live[0].pv_uci).length ? uciList(live[0].pv_uci) : [str(live[0].uci) ?? ''])
      : null
    // The refutation PV is often short; live analysis with the same first move gives more steps.
    if (!line || (liveLine && liveLine.uci[0] === line.uci[0] && liveLine.uci.length > line.uci.length)) {
      line = liveLine ?? line
    }
    alternatives = decentAlternatives(live, live[0])
  }
  const first = line?.uci[0]
  const ghosts = alternatives
    .map((alt) => str(alt.uci))
    .filter(
      (uci): uci is Uci =>
        uci !== null && uci !== first && !isPrevented(uci) && isLegalUci(input.afterFen, uci),
    )
  return { line, ghosts }
}

function beforeLineOf(s: Loose, beforeFen: string): { line: SceneLine | null; counterfactual: boolean } {
  const engine = rec(s.engine) ?? {}
  const context = rec(s.context) ?? {}
  if (!samePosition(str(context.fen), beforeFen)) return { line: null, counterfactual: false }
  const cf = counterfactualOf(s)
  if (cf) {
    const line = makeLine(beforeFen, [cf.uci, ...cf.line])
    if (line) return { line, counterfactual: true }
  }
  const best = explainedLine(engine)
  if (!best) return { line: null, counterfactual: false }
  const pv = uciList(best.pv_uci)
  return { line: makeLine(beforeFen, pv.length ? pv : [str(best.uci) ?? '']), counterfactual: false }
}

/** Decides what to put on the board and what to draw. */
export function buildScene(input: SceneInput): Scene {
  const scene = buildSceneCore(input)
  if (!input.hover || scene.mode === 'hover') return scene
  // A move that fits no board only adds square marks.
  const extra = hoverSquaresOf(input.hover)
  if (extra.length === 0) return scene
  return { ...scene, viz: { ...scene.viz, squares: [...scene.viz.squares, ...extra].sort((a, b) => a.priority - b.priority) } }
}

function buildSceneCore(input: SceneInput): Scene {
  const s = (rec(input.sheet) ?? {}) as Loose
  const engine = rec(s.engine) ?? {}
  const threats = rec(s.threats) ?? {}
  const beforeAvailable = input.beforeFen !== null && input.playedUci !== null
  const view: BoardView = beforeAvailable ? input.view : 'after'
  const beforeFen = input.beforeFen ?? ''
  const playedSq = uciSquares(input.playedUci)
  const moverColor = beforeAvailable ? pieceColorAt(beforeFen, playedSq?.from ?? '') : null
  const moverIsViewer = moverColor === input.viewer

  const after = afterFrame(input, s)
  const before = beforeAvailable ? beforeLineOf(s, beforeFen) : { line: null, counterfactual: false }
  const line = view === 'after' ? after.line : before.line
  const baseFen = view === 'after' ? input.afterFen : beforeFen
  const steps = line ? line.uci.length : 0
  const lineKey = line ? `${line.startFen.split(' ').slice(0, 2).join(' ')}|${line.uci[0]}` : ''
  const sameLine = input.stepLineKey === undefined || input.stepLineKey === null || input.stepLineKey === lineKey
  const step = sameLine ? Math.max(0, Math.min(Math.floor(input.step) || 0, steps)) : 0

  if (input.playback) {
    const pb = input.playback
    const seeds: ArrowSeed[] = []
    if (pb.next) {
      const seed = seedFor(pb.fen, pb.next, input.viewer, { emphasis: 'solid', label: nextLabel })
      if (seed && isLegalUci(pb.fen, pb.next)) seeds.push(seed)
    }
    const { arrows, dropped } = assembleArrows(seeds)
    return {
      view,
      mode: 'playback',
      fen: pb.fen,
      interactive: false,
      lastMove: uciSquares(pb.prev),
      line,
      step,
      viz: makeSpec(arrows, [], null, dropped),
      caption: captionOf(arrows),
      beforeAvailable,
      lineKey,
    }
  }

  if (input.hover) {
    const hovered = hoverScene(input, view, beforeAvailable, beforeFen, moverIsViewer)
    if (hovered) return { ...hovered, line, step, beforeAvailable, lineKey }
  }

  if (line && step > 0) {
    const fen = line.fens[step - 1]
    const seeds: ArrowSeed[] = []
    const next = line.uci[step]
    if (next) {
      const seed = seedFor(fen, next, input.viewer, { emphasis: 'solid', label: nextLabel })
      if (seed) seeds.push(seed)
    }
    const { arrows, dropped } = assembleArrows(seeds)
    return {
      view,
      mode: 'step',
      fen,
      interactive: false,
      lastMove: uciSquares(line.uci[step - 1]),
      line,
      step,
      viz: makeSpec(arrows, [], null, dropped),
      caption: captionOf(arrows),
      beforeAvailable,
      lineKey,
    }
  }

  // Step 0.
  const seeds: ArrowSeed[] = []
  const badgeSquare = playedSq?.to ?? null

  if (view === 'after') {
    const first = line?.uci[0]
    if (first) {
      const seed = seedFor(baseFen, first, input.viewer, { emphasis: 'solid' })
      if (seed) seeds.push(seed)
    }
    if (input.showGhosts) {
      for (const uci of after.ghosts) {
        const seed = seedFor(baseFen, uci, input.viewer, { emphasis: 'ghost', kind: 'alt', label: () => m.board.label.alt })
        if (seed) seeds.push(seed)
      }
    }
    const { arrows, dropped } = assembleArrows(seeds)
    return {
      view,
      mode: 'base',
      fen: baseFen,
      interactive: true,
      lastMove: playedSq,
      line,
      step: 0,
      viz: makeSpec(arrows, [], badgeOf(input, badgeSquare), dropped),
      caption: captionOf(arrows),
      beforeAvailable,
      lineKey,
    }
  }

  // Before the move: the move to play instead (solid), the move played (grey), remaining threats and alternatives
  // (faint).
  const moverRole: ArrowRole = moverIsViewer ? 'mine' : 'opponent'
  const first = line?.uci[0] ?? null
  const playedUci = input.playedUci ?? ''
  const multipv = multipvOf(engine)
  const bestUci = str(recommendedOf(engine as Parameters<typeof recommendedOf>[0])?.uci) ?? null
  if (first) {
    const isCf = before.counterfactual
    const playedIsFirst = first === playedUci
    const seed = seedFor(beforeFen, first, input.viewer, {
      emphasis: 'solid',
      role: moverRole,
      kind: isCf ? 'counterfactual' : 'best',
      label: (role) =>
        isCf
          ? m.board.label.counterfactual
          : playedIsFirst
            ? playedIsBest(engine as Parameters<typeof playedIsBest>[0])
              ? m.board.label.bestIsPlayed(bestLabel(role))
              : equalLabel(role)
            : bestLabel(role),
    })
    if (seed) seeds.push(seed)
  }
  if (playedUci && playedUci !== first) {
    const seed = seedFor(beforeFen, playedUci, input.viewer, {
      // Without a line (before the fact sheet) the played move is solid.
      emphasis: first ? 'ghost' : 'solid',
      role: 'played',
      kind: 'played',
      label: () => playedLabel(moverIsViewer),
    })
    if (seed) seeds.push(seed)
  }
  if (before.counterfactual && bestUci && bestUci !== first && bestUci !== playedUci) {
    const seed = seedFor(beforeFen, bestUci, input.viewer, { emphasis: 'ghost', role: moverRole, kind: 'best' })
    if (seed) seeds.push(seed)
  }
  if (input.showGhosts && first) {
    const probe = rec(threats.before_my_move)
    const still = threats.still_there_after_played === true
    const threatUci = probe ? (uciList(probe.moves_uci)[0] ?? null) : null
    if (probe && still && threatUci && isLegalUci(nullMoveFen(beforeFen), threatUci)) {
      const seed = seedFor(nullMoveFen(beforeFen), threatUci, input.viewer, {
        emphasis: 'ghost',
        kind: 'threat',
        label: (role) => m.board.label.threat(role === 'mine'),
      })
      if (seed) seeds.push(seed)
    }
    // Best-set moves go first so the faint cap drops the rest.
    const judgement = rec(engine.judgement)
    const bestSet = new Set(bestSetSans(input.sheet))
    const alternatives = judgement
      ? arr(engine.alternatives).map((x) => rec(x)).filter((x): x is Loose => x !== null)
      : decentAlternatives(multipv, explainedLine(engine))
    const ordered = [
      ...alternatives.filter((alt) => bestSet.has(str(alt.san) ?? '')),
      ...alternatives.filter((alt) => !bestSet.has(str(alt.san) ?? '')),
    ]
    for (const alt of ordered) {
      const uci = str(alt.uci)
      if (!uci || uci === first || uci === playedUci) continue
      const inSet = bestSet.has(str(alt.san) ?? '')
      const seed = seedFor(beforeFen, uci, input.viewer, {
        emphasis: 'ghost',
        role: moverRole,
        kind: 'alt',
        label: () => (inSet ? m.board.label.similar : m.board.label.alt),
      })
      if (seed) seeds.push(seed)
    }
  }
  const { arrows, dropped } = assembleArrows(seeds)
  return {
    view,
    mode: 'base',
    fen: beforeFen,
    interactive: true,
    lastMove: null,
    line,
    step: 0,
    // Before the move its destination is empty (or holds the piece it takes): the badge marks the piece that moves.
    viz: makeSpec(arrows, [], badgeOf(input, playedSq?.from ?? null), dropped),
    caption: captionOf(arrows),
    beforeAvailable,
    lineKey,
  }
}

function captionOf(arrows: readonly VizArrow[]): SceneCaption | null {
  const solid = arrows.find((a) => a.emphasis === 'solid')
  if (!solid) return null
  return { role: solid.role, glyph: solid.glyph, label: solid.label, san: solid.san }
}

const HOVER_ROLE_KIND: Record<string, string> = {
  played: 'played',
  best: 'best',
  alt: 'alt',
  threat: 'threat',
}

/** Hover scene in the view where the pointed move makes sense (current first); null if none. */
function hoverScene(
  input: SceneInput,
  view: BoardView,
  beforeAvailable: boolean,
  beforeFen: string,
  moverIsViewer: boolean,
): Omit<Scene, 'line' | 'step' | 'beforeAvailable' | 'lineKey'> | null {
  const hover = input.hover
  if (!hover) return null
  if (hover.motif) return motifScene(input, hover.motif, view, beforeAvailable, beforeFen)
  if (hover.positional) return positionalScene(input, hover.positional, view)
  const boards: { view: BoardView; fen: string }[] = [{ view, fen: view === 'after' ? input.afterFen : beforeFen }]
  if (beforeAvailable) {
    const other: BoardView = view === 'after' ? 'before' : 'after'
    boards.push({ view: other, fen: other === 'after' ? input.afterFen : beforeFen })
  }
  const hoverSquares = hoverSquaresOf(hover)

  // Plan line: a polyline on a board with a piece on the start square (before-move first).
  if (hover.kind === 'plan' && hover.squares.length >= 2) {
    const route = hover.squares.filter(isSquareName)
    const order = beforeAvailable ? [boards.find((b) => b.view === 'before'), boards.find((b) => b.view === 'after')] : boards
    for (const board of order) {
      if (!board) continue
      const color = pieceColorAt(board.fen, route[0])
      if (!color) continue
      const role = roleOfColor(color, input.viewer)
      const planStyle = arrowStyle('plan')
      const solid = roleArrowStyle(role, 'solid', 'plan')
      // A plan is not yet played: it keeps the palette plan's dashes and width, the colour follows the role.
      const style: ArrowStyle = {
        ...solid,
        dash: planStyle.dash,
        width: planStyle.width,
        outline: { ...solid.outline, width: planStyle.width * OUTLINE.width_ratio },
      }
      const polyline: VizPolyline = {
        id: `plan:${route.join('-')}`,
        kind: 'plan',
        role,
        squares: route,
        label: m.board.label.plan(role === 'mine'),
        glyph: planStyle.glyph,
        style,
      }
      return {
        view: board.view,
        mode: 'hover',
        fen: board.fen,
        interactive: board.view === view && input.step === 0,
        lastMove: board.view === 'after' ? uciSquares(input.playedUci) : null,
        viz: makeSpec([], hoverSquares, null, 0, [polyline]),
        caption: { role, glyph: planStyle.glyph, label: polyline.label, san: null },
      }
    }
  }

  // A threat line's moves are not moves of one position, so only the first is drawn.
  let threatSeen = false
  const moves = hover.moves.filter((mv) => {
    if (mv.role === 'best_pv' || !uciSquares(mv.uci)) return false
    if (mv.role === 'threat') {
      if (threatSeen) return false
      threatSeen = true
    }
    return true
  })
  // Pass 1: moves legal as is. Pass 2: null-move threats, only on the sheet's own position (the probe means "if I
  // pass once"; elsewhere the actual reply would show as a threat). A 'threat' line tries the null-move pass first.
  const sheetFen = str(rec(rec(input.sheet)?.context)?.fen)
  const direct = boards.map((board) => ({ board, nullMove: false }))
  const viaNull = boards.filter((b) => samePosition(b.fen, sheetFen)).map((board) => ({ board, nullMove: true }))
  const passes = hover.kind === 'threat' ? [...viaNull, ...direct] : [...direct, ...viaNull]
  for (const { board, nullMove } of passes) {
    const seeds: ArrowSeed[] = []
    const fen = nullMove ? nullMoveFen(board.fen) : board.fen
    for (const move of moves) {
      if (nullMove && move.role !== 'threat') continue
      if (!isLegalUci(fen, move.uci)) continue
      const isPlayed = move.role === 'played' || hover.source === 'move'
      const playedByViewer =
        hover.source === 'move'
          ? pieceColorAt(fen, move.uci.slice(0, 2)) === input.viewer
          : moverIsViewer
      const seed = seedFor(fen, move.uci, input.viewer, {
        emphasis: seeds.length === 0 ? 'solid' : 'ghost',
        role: isPlayed ? 'played' : undefined,
        kind: isPlayed ? 'played' : HOVER_ROLE_KIND[move.role] ?? 'alt',
        san: move.san,
        label: (role) => {
          if (hover.source === 'move') return m.board.label.nextPlayed(playedByViewer)
          if (isPlayed) return playedLabel(playedByViewer)
          if (move.role === 'threat') return m.board.label.threat(role === 'mine')
          if (move.role === 'alt') return m.board.label.alt
          return bestLabel(role)
        },
      })
      if (seed) seeds.push(seed)
    }
    if (seeds.length === 0) continue
    const { arrows, dropped } = assembleArrows(seeds)
    const playedSq = uciSquares(input.playedUci)
    return {
      view: board.view,
      mode: 'hover',
      fen: board.fen,
      interactive: board.view === view && input.step === 0,
      lastMove: board.view === 'after' ? playedSq : null,
      viz: makeSpec(arrows, hoverSquares, badgeOf(input, playedSq?.to ?? null), dropped),
      caption: captionOf(arrows),
    }
  }
  return null
}

/** Tactic line scene: key move solid, attacker outlined, targets hatched; null if it fits no board. */
function motifScene(
  input: SceneInput,
  motif: SceneMotif,
  view: BoardView,
  beforeAvailable: boolean,
  beforeFen: string,
): Omit<Scene, 'line' | 'step' | 'beforeAvailable' | 'lineKey'> | null {
  if (motif.base === 'before' && !beforeAvailable) return null
  const baseFen = motif.base === 'before' ? beforeFen : input.afterFen
  const fens = fensAlongUci(baseFen, [...motif.pre])
  if (fens.length !== motif.pre.length) return null
  const fen = fens.length ? fens[fens.length - 1] : baseFen
  const seeds: ArrowSeed[] = []
  if (motif.move && isLegalUci(fen, motif.move)) {
    const seed = seedFor(fen, motif.move, input.viewer, {
      emphasis: 'solid',
      kind: motif.semantic,
      san: motif.san,
      label: (role) => m.board.label.motif(motif.nameKo, role === 'mine'),
    })
    if (seed) seeds.push(seed)
  }
  const { arrows, dropped } = assembleArrows(seeds)
  const squares: VizSquare[] = []
  // Just before the key move the piece is still on its origin square.
  const moveSq = uciSquares(motif.move)
  const piece = moveSq && motif.piece === moveSq.to ? moveSq.from : motif.piece
  if (piece && isSquareName(piece)) {
    squares.push(makeSquare(piece, 'motif_piece', HOVER_SQUARE_PRIORITY))
  }
  for (const target of motif.targets) {
    if (isSquareName(target) && target !== piece) {
      squares.push(makeSquare(target, 'motif_target', HOVER_SQUARE_PRIORITY))
    }
  }
  const lastPre = motif.pre.length ? uciSquares(motif.pre[motif.pre.length - 1]) : null
  const playedSq = uciSquares(input.playedUci)
  return {
    view: motif.base,
    mode: 'hover',
    fen,
    interactive: motif.pre.length === 0 && motif.base === view && input.step === 0,
    lastMove: lastPre ?? (motif.base === 'after' ? playedSq : null),
    viz: makeSpec(
      arrows,
      squares,
      motif.pre.length === 0 ? badgeOf(input, (motif.base === 'before' ? playedSq?.from : playedSq?.to) ?? null) : null,
      dropped,
    ),
    caption: captionOf(arrows),
  }
}

/** Weakness / key-square scene: square marks only, in the favoured side's role colour. */
function positionalScene(
  input: SceneInput,
  pos: ScenePositional,
  view: BoardView,
): Omit<Scene, 'line' | 'step' | 'beforeAvailable' | 'lineKey'> {
  const role: ArrowRole = pos.favours === 'me' ? 'mine' : 'opponent'
  const squares: VizSquare[] = []
  const pawn = pos.marks.find((x) => x.mark === 'passed_path' && x.part === 'pawn')
  const path = pos.marks.find((x) => x.mark === 'passed_path' && x.part === 'path')
  const dir: 1 | -1 | undefined =
    pawn && path ? (Number(path.square[1]) > Number(pawn.square[1]) ? 1 : -1) : undefined
  for (const mark of pos.marks) {
    if (!isSquareName(mark.square)) continue
    // Labelled "line to the king": the attacking side may still have a pawn on that file.
    const label = mark.mark === 'open_file' ? m.board.label.openFile : undefined
    const sq = makeSquare(mark.square, mark.mark, undefined, label)
    if (mark.mark !== 'open_file') sq.role = role
    if (mark.part) sq.part = mark.part
    if (mark.part === 'pawn' && dir) sq.dir = dir
    squares.push(sq)
  }
  const playedSq = uciSquares(input.playedUci)
  return {
    view: 'after',
    mode: 'hover',
    fen: input.afterFen,
    interactive: view === 'after' && input.step === 0,
    lastMove: playedSq,
    viz: makeSpec([], squares, badgeOf(input, playedSq?.to ?? null), 0),
    caption: null,
    hoverKind: 'positional',
  }
}

/** Shape marks per square; a square that also has `hanging` loses its shape. */
export function shapeMarks(viz: VizSpec): VizSquare[] {
  const hanging = new Set(viz.squares.filter((x) => x.kind === 'hanging').map((x) => x.square))
  return viz.squares.filter((x) => x.style.shape !== null && !hanging.has(x.square))
}

function hoverSquaresOf(hover: SceneHover | null | undefined): VizSquare[] {
  if (!hover) return []
  return hover.squares
    .filter(isSquareName)
    .map((square) => makeSquare(square, 'selected', HOVER_SQUARE_PRIORITY, m.board.label.hoveredSquare))
}

/** CSS for `squareStyles` (fills sit below the pieces); on one square the higher `priority` wins. */
export function vizSquareStyles(viz: VizSpec): Record<string, CSSProperties> {
  const winner = new Map<string, VizSquare>()
  for (const sq of viz.squares) {
    const cur = winner.get(sq.square)
    if (!cur || sq.priority >= cur.priority) winner.set(sq.square, sq)
  }
  const out: Record<string, CSSProperties> = {}
  for (const [square, spec] of winner) {
    // Shape-only marks have no fill; keep the square's other fill.
    if (spec.style.shape && spec.style.alpha === 0 && !spec.style.outline) {
      const below = viz.squares
        .filter((x) => x.square === square && !(x.style.shape && x.style.alpha === 0 && !x.style.outline))
        .sort((a, b) => b.priority - a.priority)[0]
      if (below) out[square] = squareStyleCss(below.kind) as CSSProperties
      continue
    }
    out[square] = squareStyleCss(spec.kind) as CSSProperties
  }
  return out
}

/** Summary for the overlay's `<title>`: the picture as text for screen readers. */
export function vizSummary(viz: VizSpec): string {
  const say = m.board.summary
  const parts: string[] = []
  const ordered = [...viz.arrows].sort((a, b) => Number(a.emphasis === 'ghost') - Number(b.emphasis === 'ghost'))
  for (const a of ordered) {
    parts.push(say.arrow(a.emphasis === 'ghost', a.label, m.board.fromTo(a.from, a.to), a.san ?? null))
  }
  for (const p of viz.polylines) {
    parts.push(say.path(p.label, p.squares.join(' - ')))
  }
  const lastMove = viz.squares.filter((x) => x.kind === 'last_move').map((x) => x.square)
  if (lastMove.length > 0) parts.push(say.lastMove(lastMove.join('-')))
  for (const kind of ['motif_piece', 'motif_target', 'weak_point', 'key_square', 'passed_path', 'open_file'] as const) {
    const marked = viz.squares.filter((x) => x.kind === kind)
    if (marked.length > 0) parts.push(`${marked[0].label} ${marked.map((x) => x.square).join(', ')}`)
  }
  if (viz.badge) parts.push(say.badge(viz.badge.square, viz.badge.label))
  if (viz.dropped.arrows > 0) parts.push(say.dropped(viz.dropped.arrows))
  return parts.length > 0 ? parts.join('. ') + '.' : say.empty
}

export function sceneSummary(scene: Scene): string {
  const say = m.board.summary
  const lead =
    scene.mode === 'playback'
      ? say.playback
      : scene.mode === 'hover'
        ? scene.hoverKind === 'positional'
          ? say.positional
          : scene.view === 'before'
            ? say.hoveredBefore
            : say.hovered
        : scene.mode === 'step'
          ? say.step(scene.step, scene.line?.uci.length ?? 0, scene.view === 'before')
          : scene.view === 'before'
            ? say.before
            : ''
  const body = vizSummary(scene.viz)
  return lead ? `${lead} ${body}` : body
}

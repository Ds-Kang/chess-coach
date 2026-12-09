/**
 * Typed access to the colour, line-shape and badge tables in `shared/viz_palette.json` (the backend reads it too).
 * Never add colours here: a value not in the JSON makes the backend and the web draw different pictures.
 * Meaning is never carried by colour alone: `dash`, `glyph`, `width` and square `pattern` do, and the shared `outline`
 * stays on (several colours are only 1.0-1.4:1 on dark squares). Sizes: one square side = 1.0.
 */

import raw from '@shared/viz_palette.json'

import { m } from '../i18n'
import { isBookOk } from './judgement'

type RawOutline = { color: string; alpha: number }

type RawSemantic = {
  color: string
  /** SVG `stroke-dasharray`; null is a solid line. */
  dash: string | null
  width: number
  glyph: string
  okabe_ito_ko?: string
  contrast_note_ko?: string
  /** Replaces the shared outline. */
  outline?: RawOutline
}

type RawSquare = {
  fill: string
  alpha: number
  /** Key into `patterns`; null is no pattern. */
  pattern: string | null
  /** Hex with alpha, like `#00000055`; null is no border. */
  outline: string | null
  /** The line colour of a `shape` pattern is the role colour rather than `fill`. */
  role_color?: boolean
  /** Black border laid under the shape lines (hex with alpha). */
  border?: string
  contrast_note_ko?: string
}

type RawJudgement = {
  /** Missing for `book`, whose badge is a word (`m.judgement.bookBadge`). */
  glyph?: string
  color: string
  text: string
  contrast_note_ko?: string
}

export type PatternDef = {
  kind: 'line' | 'dot'
  angle_deg?: number
  period: number
  stroke_width?: number
  radius?: number
  offset?: [number, number]
  note_ko?: string
}

/** A shape drawn per square (corner brackets, inset ring, chevron + dot) rather than filling it like a pattern. */
export type ShapeDef = {
  kind: 'shape'
  inset: number
  stroke_width: number
  border_width: number
  length?: number
  size?: number
  radius?: number
  dot_radius?: number
  note_ko?: string
}

type RawRole = {
  /** `semantic` key to take the colour from. */
  semantic: string
  /** Dash pattern of the ghost style; on a ghost without a pill it carries the role. */
  ghost_dash: string
  /** Defaults to `emphasis.ghost.opacity`. */
  ghost_opacity?: number
}

type RawEmphasisLevel = {
  opacity: number
  width: number
  pill: boolean
  head_scale: number
  /** Defaults to the shared `outline.alpha`. */
  outline_alpha?: number
  contrast_note_ko?: string
}

type RawEmphasis = {
  max_solid: number
  max_ghost: number
  max_pills: number
  solid: RawEmphasisLevel
  ghost: RawEmphasisLevel
}

type RawPalette = {
  version: number
  semantic: Record<string, RawSemantic>
  roles: Record<ArrowRole, RawRole> & { note_ko?: string }
  emphasis: RawEmphasis
  converge: { max_angle_deg: number; spacing: number; tip_inside: number; note_ko?: string }
  squares: Record<string, RawSquare>
  patterns: Record<string, PatternDef | ShapeDef | string>
  judgement: Record<string, RawJudgement | string>
  board: { light: string; dark: string; contrast_note_ko?: string }
  eval_bar: { white: string; black: string; contrast_note_ko?: string }
  outline: { color: string; alpha: number; width_ratio: number; note_ko?: string }
  units_ko?: string
  note_ko?: string
}

export const palette = raw as unknown as RawPalette

/** Keys of JSON `semantic`. */
export const ArrowKind = {
  best: 'best',
  played: 'played',
  alt: 'alt',
  threat: 'threat',
  plan: 'plan',
  break: 'break',
  pin: 'pin',
  counterfactual: 'counterfactual',
} as const
export type ArrowKind = (typeof ArrowKind)[keyof typeof ArrowKind]

/** Keys of JSON `squares`. */
export const SquareKind = {
  last_move: 'last_move',
  worst_piece: 'worst_piece',
  hanging: 'hanging',
  open_file: 'open_file',
  selected: 'selected',
  legal_target: 'legal_target',
  motif_piece: 'motif_piece',
  motif_target: 'motif_target',
  weak_point: 'weak_point',
  key_square: 'key_square',
  passed_path: 'passed_path',
} as const
export type SquareKind = (typeof SquareKind)[keyof typeof SquareKind]

/** Relative to the viewer: `mine`, `opponent`, or the move actually `played` whoever played it. Keys of JSON `roles`. */
export type ArrowRole = 'mine' | 'opponent' | 'played'

/** Solid is the next move of the explained line (1 per screen); ghost is a secondary candidate (up to 2). */
export type Emphasis = 'solid' | 'ghost'

export type ArrowStyle = {
  kind: string
  color: string
  /** `stroke-dasharray`; null is a solid line. */
  dash: string | null
  /** `stroke-width`. */
  width: number
  /** Badge character next to the arrowhead; never empty. */
  glyph: string
  /** From the pack (`m.palette.arrow`). */
  name: string
  /** Drawn first under the main line; never turn it off. */
  outline: { color: string; alpha: number; width: number }
}

export type SquareStyle = {
  kind: string
  fill: string
  alpha: number
  /** Fill as `rgba()`, ready for `squareStyles`. */
  fillRgba: string
  patternName: string | null
  pattern: PatternDef | null
  /** If present, `pattern` is null. */
  shape: ShapeDef | null
  roleColor: boolean
  border: string | null
  outline: string | null
  /** From the pack (`m.palette.square`). */
  name: string
}

export type JudgementStyle = {
  label: string
  /** '?!' / '?' / '??' / ''; empty means no badge. */
  glyph: string
  color: string
  /** Text colour on the badge. */
  text: string
  /** From the pack (`m.judgement.name`). */
  name: string
}

/** The theme picks the colours (`--board-light/dark`); the palette's wood squares are the fallback. Use in `style`, not SVG attributes (no var()). */
export const BOARD_COLORS = {
  light: `var(--board-light, ${palette.board.light})`,
  dark: `var(--board-dark, ${palette.board.dark})`,
} as const

/** White's share is light and Black's dark regardless of theme; the bottom colour's share grows from the bottom. */
export const EVAL_BAR = palette.eval_bar

/** Shared outline; actual width = item width x width_ratio. */
export const OUTLINE = palette.outline

export const EMPHASIS = {
  maxSolid: palette.emphasis.max_solid,
  maxGhost: palette.emphasis.max_ghost,
  maxPills: palette.emphasis.max_pills,
  solid: palette.emphasis.solid,
  ghost: palette.emphasis.ghost,
} as const

/** Arrows converging on one square closer than `maxAngleDeg`: the less important stops outside the front arrowhead. */
export const CONVERGE = {
  maxAngleDeg: palette.converge.max_angle_deg,
  spacing: palette.converge.spacing,
  tipInside: palette.converge.tip_inside,
} as const

function isPatternDef(v: PatternDef | ShapeDef | string | undefined): v is PatternDef {
  return typeof v === 'object' && v !== null && 'kind' in v && v.kind !== 'shape'
}

function isShapeDef(v: PatternDef | ShapeDef | string | undefined): v is ShapeDef {
  return typeof v === 'object' && v !== null && 'kind' in v && v.kind === 'shape'
}

function isJudgementEntry(v: unknown): v is RawJudgement {
  return typeof v === 'object' && v !== null && 'color' in (v as object) && 'text' in (v as object)
}

/** The pack's word for a palette key; an unknown key takes the word of the entry it falls back to. */
function nameOf<K extends string>(names: Record<K, string>, key: string, fallback: K): string {
  return (names as Record<string, string>)[key] ?? names[fallback]
}

/** `#RRGGBB` or `#RRGGBBAA` + alpha -> `rgba()`. */
export function withAlpha(hex: string, alpha: number): string {
  const h = hex.replace('#', '')
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h
  const r = Number.parseInt(full.slice(0, 2), 16)
  const g = Number.parseInt(full.slice(2, 4), 16)
  const b = Number.parseInt(full.slice(4, 6), 16)
  if (!Number.isFinite(r) || !Number.isFinite(g) || !Number.isFinite(b)) return hex
  // A hex that already carries alpha is multiplied.
  const baseAlpha = full.length >= 8 ? Number.parseInt(full.slice(6, 8), 16) / 255 : 1
  const a = Math.max(0, Math.min(1, alpha * baseAlpha))
  return `rgba(${r}, ${g}, ${b}, ${a})`
}

const arrowCache = new Map<string, ArrowStyle>()
const squareCache = new Map<string, SquareStyle>()

/** Unknown kinds fall back to `alt` (the weakest mark) so the screen is never blank. */
export function arrowStyle(kind: ArrowKind | string): ArrowStyle {
  const hit = arrowCache.get(kind)
  if (hit) return hit
  const style = arrowStyleFrom(kind, palette.semantic[kind] ?? palette.semantic.alt)
  arrowCache.set(kind, style)
  return style
}

/** From one raw `semantic` entry (the dev gallery passes edited entries). */
export function arrowStyleFrom(kind: string, item: RawSemantic): ArrowStyle {
  const own = item.outline
  return {
    kind,
    color: item.color,
    dash: item.dash,
    width: item.width,
    glyph: item.glyph,
    name: nameOf(m.palette.arrow, kind, 'alt'),
    outline: {
      color: own ? own.color : OUTLINE.color,
      alpha: own ? own.alpha : OUTLINE.alpha,
      width: item.width * OUTLINE.width_ratio,
    },
  }
}

const roleCache = new Map<string, ArrowStyle>()

/**
 * Role + emphasis -> arrow style; every review-board arrow goes through this. Colour comes from the role, dashes from
 * the emphasis (ghost uses the role's `ghost_dash`), glyph and label from `kind` if given.
 */
export function roleArrowStyle(role: ArrowRole, emphasis: Emphasis, kind?: string): ArrowStyle {
  const key = `${role}:${emphasis}:${kind ?? ''}`
  const hit = roleCache.get(key)
  if (hit) return hit

  const spec = palette.roles[role]
  const base = arrowStyle(spec.semantic)
  const named = kind ? arrowStyle(kind) : base
  const level = emphasis === 'solid' ? EMPHASIS.solid : EMPHASIS.ghost
  const style: ArrowStyle = {
    kind: kind ?? spec.semantic,
    color: base.color,
    dash: emphasis === 'solid' ? null : spec.ghost_dash,
    width: level.width,
    glyph: named.glyph,
    name: named.name,
    outline: {
      color: base.outline.color,
      alpha: level.outline_alpha ?? base.outline.alpha,
      width: level.width * OUTLINE.width_ratio,
    },
  }
  roleCache.set(key, style)
  return style
}

/** Arrow group opacity. */
export function roleOpacity(role: ArrowRole, emphasis: Emphasis): number {
  if (emphasis === 'solid') return EMPHASIS.solid.opacity
  return palette.roles[role].ghost_opacity ?? EMPHASIS.ghost.opacity
}

type RoleLegendItem = {
  role: ArrowRole
  color: string
  glyph: string
  label: string
  ghostDash: string
}

export function roleLegendItem(role: ArrowRole): RoleLegendItem {
  const spec = palette.roles[role]
  const base = arrowStyle(spec.semantic)
  return { role, color: base.color, glyph: base.glyph, label: m.palette.legend[role], ghostDash: spec.ghost_dash }
}

/** If there is a `pattern`, the pattern must be drawn too. */
export function squareStyle(kind: SquareKind | string): SquareStyle {
  const hit = squareCache.get(kind)
  if (hit) return hit
  const style = squareStyleFrom(kind, palette.squares[kind] ?? palette.squares.last_move)
  squareCache.set(kind, style)
  return style
}

/** From one raw `squares` entry (the dev gallery passes edited entries). */
export function squareStyleFrom(kind: string, item: RawSquare): SquareStyle {
  const patternName = item.pattern
  const def = patternName ? palette.patterns[patternName] : undefined
  return {
    kind,
    fill: item.fill,
    alpha: item.alpha,
    fillRgba: withAlpha(item.fill, item.alpha),
    patternName,
    pattern: isPatternDef(def) ? def : null,
    shape: isShapeDef(def) ? def : null,
    roleColor: Boolean(item.role_color),
    border: item.border ?? null,
    outline: item.outline,
    name: nameOf(m.palette.square, kind, 'last_move'),
  }
}

/** The role's arrow colour if the mark uses the role colour, else `fill`. */
export function shapeColor(style: SquareStyle, role: ArrowRole | null | undefined): string {
  if (style.roleColor && role) return roleLegendItem(role).color
  return style.fill
}

/** For react-chessboard's `squareStyles`; patterns and badges are drawn by the overlay SVG. */
export function squareStyleCss(kind: SquareKind | string): Record<string, string> {
  const spec = squareStyle(kind)
  const css: Record<string, string> = { backgroundColor: spec.fillRgba }
  if (spec.outline) css.boxShadow = `inset 0 0 0 2px ${spec.outline}`
  return css
}

/**
 * Labels missing from the JSON. `unjudged` (the mover was already lost by 5 pawns or more) needs its own entry, or it
 * would fall back to `ok` and be named a decent move; it draws no badge.
 */
const JUDGEMENT_EXTRA: Record<string, RawJudgement> = {
  best: { glyph: '!', color: '#009E73', text: '#FFFFFF' },
  unjudged: { glyph: '', color: '#7F7F7F', text: '#FFFFFF' },
}

/** Badge style. An empty `glyph` (`ok`) draws no badge; the board is drawn only after the final budget (`analysis_final_ms`). */
export function judgementStyle(label: string | null | undefined): JudgementStyle {
  const key = label ?? 'ok'
  const entry = palette.judgement[key]
  const own = isJudgementEntry(entry) ? entry : JUDGEMENT_EXTRA[key]
  const item: RawJudgement = own ?? (palette.judgement.ok as RawJudgement)
  const nameKey = own ? key : 'ok'

  return {
    label: key,
    glyph: nameKey === 'book' ? m.judgement.bookBadge : (item.glyph ?? ''),
    color: item.color,
    text: item.text,
    name: nameOf(m.judgement.name, nameKey, 'ok'),
  }
}

/** The label shown on screen: `'book'` for an ok theory move, else the judgement's own. null without a judgement. */
export function displayLabelOf(
  judgement: { label?: string | null; book?: unknown } | null | undefined,
): string | null {
  if (!judgement?.label) return null
  return isBookOk(judgement) ? 'book' : judgement.label
}

/** `displayLabelOf` + `judgementStyle`, so badges, board and cards share the rule. */
export function judgementStyleOf(
  judgement: { label?: string | null; book?: unknown } | null | undefined,
): JudgementStyle {
  return judgementStyle(displayLabelOf(judgement))
}

/**
 * Black or white text for a small circle filled with a judgement colour, whichever contrasts more. The JSON's `text`
 * is for large board glyphs and can fall short at 13px (measured: white on #D55E00 3.9:1, black 5.4:1).
 */
export function inkOn(hex: string): '#000000' | '#FFFFFF' {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim())
  if (!m) return '#000000'
  const n = parseInt(m[1], 16)
  const lin = (v: number) => {
    const c = v / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }
  const lum = 0.2126 * lin((n >> 16) & 255) + 0.7152 * lin((n >> 8) & 255) + 0.0722 * lin(n & 255)
  // White and black contrast are equal at a luminance of about 0.179.
  return 1.05 / (lum + 0.05) >= (lum + 0.05) / 0.05 ? '#FFFFFF' : '#000000'
}

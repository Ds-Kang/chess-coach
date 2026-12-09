import { describe, expect, it } from 'vitest'

import palette from '../../../shared/viz_palette.json'
import themeCss from './theme.css?raw'

/**
 * Contrast of every background × board × accent combination in ui/theme.css, resolved the way the browser would
 * (cascade in source order, var() and `color-mix(in srgb, …)`).
 */

type Rgba = [number, number, number, number]
type Attrs = Record<string, string>

const RULES = [...themeCss.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({
  selectors: m[1].split(',').map((s) => s.trim()),
  decls: [...m[2].matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)].map((d) => [d[1], d[2].trim()] as const),
}))

function matches(selector: string, attrs: Attrs): boolean {
  if (!selector.startsWith(':root')) return false
  return [...selector.matchAll(/\[data-([\w-]+)(?:='([^']*)')?\]/g)].every(([, name, value]) =>
    value === undefined ? name in attrs : attrs[name] === value,
  )
}

function tokens(attrs: Attrs): Map<string, string> {
  const out = new Map<string, string>()
  for (const rule of RULES) {
    if (rule.selectors.some((s) => matches(s, attrs))) for (const [k, v] of rule.decls) out.set(k, v)
  }
  return out
}

function parseHex(hex: string): Rgba {
  const h = hex.replace('#', '')
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)).concat(1) as Rgba
}

function resolve(value: string, vars: Map<string, string>): Rgba {
  const v = value.trim()
  const ref = /^var\((--[\w-]+)(?:,\s*(.+))?\)$/.exec(v)
  if (ref) {
    const next = vars.get(ref[1]) ?? ref[2]
    if (next === undefined) throw new Error(`undefined ${ref[1]}`)
    return resolve(next, vars)
  }
  if (v === 'transparent') return [0, 0, 0, 0]
  if (v.startsWith('#')) return parseHex(v)
  const mix = /^color-mix\(in srgb,\s*(.+?)\s+(var\([^)]+\)|[\d.]+%),\s*(.+)\)$/.exec(v)
  if (mix) {
    const pct = mix[2].startsWith('var(') ? vars.get(mix[2].slice(4, -1)) ?? '' : mix[2]
    const p = parseFloat(pct) / 100
    const a = resolve(mix[1], vars)
    const b = resolve(mix[3], vars)
    const alpha = a[3] * p + b[3] * (1 - p)
    if (alpha === 0) return [0, 0, 0, 0]
    const ch = (i: number) => (a[i] * a[3] * p + b[i] * b[3] * (1 - p)) / alpha
    return [ch(0), ch(1), ch(2), alpha]
  }
  throw new Error(`cannot resolve ${v}`)
}

function over(top: Rgba, bottom: Rgba): Rgba {
  const a = top[3]
  return [0, 1, 2].map((i) => top[i] * a + bottom[i] * (1 - a)).concat(1) as Rgba
}

function luminance([r, g, b]: Rgba): number {
  const lin = (c: number) => {
    const s = c / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
}

function contrast(a: Rgba, b: Rgba): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

function optionValues(name: string): string[] {
  const found = new Set<string>()
  for (const rule of RULES)
    for (const s of rule.selectors) for (const m of s.matchAll(new RegExp(`\\[data-${name}='([^']*)'\\]`, 'g'))) found.add(m[1])
  return [...found]
}

/** Light backgrounds keep data-theme light; slate and night are dark. The default background has no attribute. */
const BACKGROUNDS: { bg: string; theme: 'light' | 'dark' }[] = [
  { bg: 'white', theme: 'light' },
  { bg: 'night', theme: 'dark' },
  ...optionValues('bg').map((bg) => {
    const light = tokens({ theme: 'light', bg })
    return { bg, theme: luminance(resolve(light.get('--bg')!, light)) < 0.2 ? ('dark' as const) : ('light' as const) }
  }),
]
const ACCENTS = ['orange', ...optionValues('accent')]
const BOARDS = ['grey', ...optionValues('board')]

const combos = BACKGROUNDS.flatMap(({ bg, theme }) => ACCENTS.map((accent) => ({ bg, theme, accent })))

describe('theme contrast', () => {
  it('finds every option group', () => {
    expect(BACKGROUNDS.map((b) => b.bg)).toEqual(['white', 'night', 'paper', 'mist', 'sage', 'slate'])
    expect(ACCENTS).toHaveLength(6)
    expect(BOARDS).toHaveLength(6)
  })

  it.each(combos)('text is readable on every surface: $bg / $accent', ({ bg, theme, accent }) => {
    const vars = tokens({ theme, bg, accent })
    const c = (name: string) => resolve(vars.get(name)!, vars)
    const surfaces = { bg: c('--bg'), raised: c('--bg-raised') }
    const all = { ...surfaces, sunken: over(c('--bg-sunken'), surfaces.bg), hover: over(c('--bg-hover'), surfaces.raised) }
    for (const [surface, colour] of Object.entries(all)) {
      for (const fg of ['--text', '--text-muted', '--text-faint', '--sem-good', '--sem-bad']) {
        expect(contrast(c(fg), colour), `${fg} on ${surface}`).toBeGreaterThanOrEqual(4.5)
      }
      expect(contrast(c('--accent-text'), colour), `--accent-text on ${surface}`).toBeGreaterThanOrEqual(4.5)
    }
    expect(contrast(c('--bg-raised'), c('--text')), 'ink button').toBeGreaterThanOrEqual(4.5)
    for (const kind of ['inaccuracy', 'mistake', 'blunder', 'best']) {
      const badge = over(c(`--badge-${kind}-bg`), surfaces.raised)
      expect(contrast(c(`--badge-${kind}-fg`), badge), `${kind} badge`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('judgement hues are the board and graph colours', () => {
    const vars = tokens({ theme: 'light' })
    for (const kind of ['inaccuracy', 'mistake', 'blunder'] as const) {
      expect(vars.get(`--judge-${kind}`)?.toUpperCase()).toBe(palette.judgement[kind].color)
    }
  })

  it.each(BOARDS)('judgement and role outlines stand out on both squares: %s', (board) => {
    const vars = tokens({ theme: 'light', board })
    const outline: Rgba = [0, 0, 0, 0.85]
    for (const square of ['--board-light', '--board-dark']) {
      const colour = resolve(vars.get(square)!, vars)
      expect(contrast(over(outline, colour), colour), square).toBeGreaterThanOrEqual(3)
    }
  })
})

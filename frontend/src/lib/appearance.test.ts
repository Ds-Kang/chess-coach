import { describe, expect, it } from 'vitest'

import themeCss from '../ui/theme.css?raw'
import {
  ACCENTS,
  BACKGROUNDS,
  BOARDS,
  DEFAULT_APPEARANCE,
  PRESETS,
  normalizeAppearance,
  resolveAppearance,
} from './appearance'

/** The value a `--name` gets inside the `:root[data-<attr>='<id>']` block (or the bare `:root` block). */
function declared(attr: string | null, id: string, name: string): string | undefined {
  const selector = attr ? `:root[data-${attr}='${id}'] {` : ':root {'
  const start = themeCss.indexOf(selector)
  if (start < 0) return undefined
  const body = themeCss.slice(start, themeCss.indexOf('}', start))
  return new RegExp(`${name}:\\s*(#[0-9a-f]{6});`).exec(body)?.[1]
}

describe('appearance options', () => {
  it('match the colour blocks in ui/theme.css', () => {
    for (const b of BACKGROUNDS) {
      const bg = b.id === 'white' ? declared(null, '', '--bg') : b.id === 'night' ? '#121212' : declared('bg', b.id, '--bg')
      expect(bg, b.id).toBe(b.swatch)
    }
    for (const b of BOARDS) {
      const attr = b.id === 'grey' ? null : 'board'
      expect([declared(attr, b.id, '--board-light'), declared(attr, b.id, '--board-dark')], b.id).toEqual([b.light, b.dark])
    }
    for (const a of ACCENTS) {
      expect(declared(a.id === 'orange' ? null : 'accent', a.id, '--accent'), a.id).toBe(a.swatch)
    }
  })

  it('resolves a preset with overrides, and drops ids it does not know', () => {
    expect(resolveAppearance(DEFAULT_APPEARANCE)).toEqual({ bg: 'white', board: 'grey', accent: 'orange' })
    const garden = normalizeAppearance({ preset: 'garden', board: 'wood', accent: 'neon', extra: 1 })
    expect(garden).toEqual({ preset: 'garden', bg: null, board: 'wood', accent: null })
    expect(resolveAppearance(garden)).toEqual({ bg: 'sage', board: 'wood', accent: 'gold' })
    expect(normalizeAppearance(null)).toEqual(DEFAULT_APPEARANCE)
    expect(normalizeAppearance({ preset: 'gone' }).preset).toBe('signal')
    expect(PRESETS.map((p) => p.id)).toEqual(['signal', 'classic', 'paper', 'garden', 'harbor', 'night'])
  })
})

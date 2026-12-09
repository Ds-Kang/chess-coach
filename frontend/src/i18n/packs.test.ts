/**
 * Language packs: English is complete, another pack may leave out any message but what it gives fits English's shape,
 * every message is a non-empty string or a function returning one, and `m` (what screens read) is the pack the build
 * picks (`ko` in the tests) with English where it has no translation. `tsc` already checks the shape against `Messages`
 * and `Translation`; this checks the values at run time, including message functions.
 */

import { describe, expect, it } from 'vitest'

import en from './en/index'
import { untranslated, withFallback } from './fallback'
import { m } from './index'
import ko from './ko/index'
import type { StyleMetricKey } from '../types'
import type { Messages, Translation } from './schema'

type Leaf = { path: string; value: unknown }

function leaves(value: unknown, path = ''): Leaf[] {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return Object.entries(value).flatMap(([key, inner]) => leaves(inner, path ? `${path}.${key}` : key))
  }
  return [{ path, value }]
}

/**
 * Keys a pack may give that English does not: the optional fields of `MetricText` in `schema.ts` (a pack without
 * `improvedWatch` falls back to `periods.watchOf(improved)`).
 */
const OPTIONAL = /^style\.metrics\.[^.]+\.(strength|weakness|improved|worsened|improvedWatch|worsenedWatch)(\.|$)/

/** Calls a message function with sample arguments until one shape works (numbers, words, lists, dates). */
function callMessage(fn: (...args: unknown[]) => unknown): unknown {
  const samples: unknown[] = [2, 'Nf3', 0, 1, true, ['blitz', 'rapid'], new Date(2025, 7, 15), { n: 1 }]
  let last: unknown = undefined
  for (const sample of samples) {
    try {
      last = fn(...Array.from({ length: Math.max(1, fn.length) }, () => sample))
      if (typeof last === 'string' && last.length > 0) return last
    } catch {
      // try the next sample shape
    }
  }
  return last
}

const TRANSLATIONS: Record<string, Translation> = { ko }

describe('language packs', () => {
  it('English is complete: every message is a non-empty string or returns one', () => {
    const bad: string[] = []
    const all = leaves(en)
    expect(all.length).toBeGreaterThan(100)
    for (const { path, value } of all) {
      const text = typeof value === 'function' ? callMessage(value as (...args: unknown[]) => unknown) : value
      if (typeof text !== 'string' || text.trim() === '') bad.push(path)
    }
    expect(bad).toEqual([])
  })

  for (const [tag, pack] of Object.entries(TRANSLATIONS)) {
    it(`${tag}: every message it gives is one English has, of the same kind and arity`, () => {
      const enByPath = new Map(leaves(en).map((leaf) => [leaf.path, leaf.value]))
      const bad: string[] = []
      for (const { path, value } of leaves(pack)) {
        if (OPTIONAL.test(path)) continue
        const base = enByPath.get(path)
        if (!enByPath.has(path)) bad.push(`${path}: not in English`)
        else if (typeof base !== typeof value) bad.push(`${path}: ${typeof value}, English has ${typeof base}`)
        else if (typeof value === 'function' && (value as () => unknown).length !== (base as () => unknown).length) {
          bad.push(`${path}: other arity`)
        }
      }
      expect(bad).toEqual([])
    })

    it(`${tag}: every message it gives is a non-empty string or returns one`, () => {
      const bad: string[] = []
      for (const { path, value } of leaves(pack)) {
        const text = typeof value === 'function' ? callMessage(value as (...args: unknown[]) => unknown) : value
        if (typeof text !== 'string' || text.trim() === '') bad.push(path)
      }
      expect(bad).toEqual([])
    })

    it(`${tag}: lists what English fills in (informational)`, () => {
      const missing = untranslated(en, pack)
      if (missing.length > 0) console.info(`[i18n] ${tag} leaves ${missing.length} messages to English:`, missing)
      expect(Array.isArray(missing)).toBe(true)
    })
  }

  it('screens read the pack the build picks over English: vitest.config.ts picks Korean', () => {
    expect(m).toEqual(withFallback(en, ko))
    expect(m.app.title).toBe(ko.app.title)
    expect(m.app.title).not.toBe(en.app.title)
  })

  it('formats plurals and numbers through the pack', () => {
    expect(en.settings.games(1)).not.toBe(en.settings.games(2))
    expect(ko.num.count(800000)).toBe('800,000')
    expect(ko.num.compact(99_994_999)).toBe('9,999만')
    expect(ko.num.compact(99_995_000)).toBe('1.0억')
    expect(ko.sync.minutesAgo(5)).toContain('5')
    expect(en.sync.minutesAgo(5)).toContain('5')
  })
})

describe('English fills what a pack leaves out', () => {
  /** Korean without one message, one function and a whole section. */
  function koWithout(): Translation {
    const { lost: _lost, kept: _kept, ...chat } = ko.review.chat
    const { importPgn: _importPgn, ...rest } = ko
    return { ...rest, review: { ...ko.review, chat } }
  }

  it('a message the pack lacks is the English one, the rest stays Korean', () => {
    const merged = withFallback(en, koWithout())
    expect(merged.review.chat.lost).toBe(en.review.chat.lost)
    expect(merged.review.chat.kept).toBe(en.review.chat.kept)
    expect(merged.review.chat.kept(merged.review.chat.lost)).toBe('The connection dropped. The answer so far is kept.')
    expect(merged.importPgn).toEqual(en.importPgn)
    expect(merged.review.chat.send).toBe(ko.review.chat.send)
    expect(merged.app.title).toBe('체스 코치')
    expect(untranslated(en, koWithout())).toEqual(['importPgn', 'review.chat.lost', 'review.chat.kept'])
  })

  it('a pack of one message is English everywhere else', () => {
    const merged = withFallback(en, { app: { title: 'T' } })
    expect(merged.app.title).toBe('T')
    expect(merged.app.loading).toBe(en.app.loading)
    expect(merged.review.facts.lines(1)).toBe('1 line')
    expect(withFallback(en, {})).toEqual(en)
  })

  it('functions and arrays are replaced whole, and English itself is never changed', () => {
    const before = en.review.material.list(['a', 'b', 'c'])
    const merged = withFallback(en, { review: { material: { list: (items) => items.join('/') } } })
    expect(merged.review.material.list(['a', 'b', 'c'])).toBe('a/b/c')
    expect(merged.review.material.pieces).toBe(en.review.material.pieces)
    expect(en.review.material.list(['a', 'b', 'c'])).toBe(before)
  })

  it("a metric's copy is a unit: its optional titles are never filled in from English", () => {
    const metrics: Messages['style']['metrics'] = en.style.metrics
    const keys = Object.keys(metrics) as StyleMetricKey[]
    const metric = keys.find((k) => metrics[k].improvedWatch)
    const other = keys.find((k) => k !== metric)
    if (!metric || !other) throw new Error('English has no metric with a watch title')
    const own = { name: 'N', what: 'W', more: 'M', less: 'L', improved: 'I' }
    const merged = withFallback(en, { style: { metrics: { [metric]: own } } })
    expect(merged.style.metrics[metric]).toEqual(own)
    expect(merged.style.metrics[metric].improvedWatch).toBeUndefined()
    expect(merged.style.metrics[other]).toBe(metrics[other])
  })
})

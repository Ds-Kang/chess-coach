/**
 * The palette holds no words: every name comes from the active pack by the palette key, so the Korean screen reads as
 * before and the English pack names every entry.
 */

import raw from '@shared/viz_palette.json'
import { describe, expect, it } from 'vitest'

import { arrowStyle, judgementStyle, judgementStyleOf, roleArrowStyle, roleLegendItem, squareStyle } from '../lib/palette'
import en from './en/index'
import { withFallback } from './fallback'
import koPack from './ko/index'

const ko = withFallback(en, koPack)

const HANGUL = /[가-힣]/

function keysWithSuffix(value: unknown, suffix: string, path = ''): string[] {
  if (!value || typeof value !== 'object') return []
  return Object.entries(value).flatMap(([key, inner]) => [
    ...(key.endsWith(suffix) && !key.endsWith('note_ko') ? [`${path}${key}`] : []),
    ...keysWithSuffix(inner, suffix, `${path}${key}.`),
  ])
}

describe('palette names', () => {
  it('the JSON carries no words: no label fields and no Hangul', () => {
    expect(keysWithSuffix(raw, 'label_ko')).toEqual([])
    expect(keysWithSuffix(raw, 'legend_ko')).toEqual([])
    expect(HANGUL.test(JSON.stringify(raw))).toBe(false)
  })

  it('every pack names every arrow, square and role of the JSON', () => {
    const roles = Object.keys(raw.roles).filter((k) => k !== 'note_ko')
    for (const pack of [ko, en]) {
      expect(Object.keys(pack.palette.arrow).sort()).toEqual(Object.keys(raw.semantic).sort())
      expect(Object.keys(pack.palette.square).sort()).toEqual(Object.keys(raw.squares).sort())
      expect(Object.keys(pack.palette.legend).sort()).toEqual(roles.sort())
    }
  })

  it('every badge entry of the JSON has a judgement name', () => {
    const badges = Object.entries(raw.judgement)
      .filter(([, v]) => typeof v === 'object' && 'color' in v)
      .map(([k]) => k)
    for (const pack of [ko, en]) {
      for (const key of badges) expect(pack.judgement.name).toHaveProperty(key)
    }
  })

  it('the Korean screen keeps its words', () => {
    expect(judgementStyle('inaccuracy').name).toBe('부정확')
    expect(judgementStyle('mistake').name).toBe('실수')
    expect(judgementStyle('blunder').name).toBe('큰 실수')
    expect(judgementStyle('ok').name).toBe('괜찮은 수')
    expect(judgementStyle('best').name).toBe('최선')
    expect(judgementStyle('unjudged').name).toBe('판정 보류')
    expect(arrowStyle('break').name).toBe('폰 브레이크')
    expect(roleArrowStyle('opponent', 'solid', 'pin').name).toBe('핀')
    expect(squareStyle('passed_path').name).toBe('통과한 폰의 길')
    expect(roleLegendItem('opponent').label).toBe('상대 쪽 수·위협')
  })

  it('the book badge is the pack word, the other badges the JSON glyphs', () => {
    const book = judgementStyleOf({ label: 'ok', book: { eco: 'C20', name: "King's Pawn" } })
    expect(book.label).toBe('book')
    expect(book.glyph).toBe('이론')
    expect(book.name).toBe('이론 수')
    // The card shows badge and name side by side, so they differ.
    expect(book.name).not.toBe(book.glyph)
    expect(book.color).toBe(raw.judgement.book.color)
    expect(judgementStyle('blunder').glyph).toBe('??')
    expect(judgementStyle('ok').glyph).toBe('')
  })

  it('unknown keys take the name of the entry they fall back to', () => {
    expect(arrowStyle('no_such_kind').name).toBe(arrowStyle('alt').name)
    expect(squareStyle('no_such_kind').name).toBe(squareStyle('last_move').name)
    const unknown = judgementStyle('no_such_label')
    expect(unknown.label).toBe('no_such_label')
    expect(unknown.name).toBe(judgementStyle('ok').name)
    expect(unknown.glyph).toBe('')
  })

  it('English names are short chess terms', () => {
    expect(en.judgement.name).toMatchObject({ inaccuracy: 'Inaccuracy', mistake: 'Mistake', blunder: 'Blunder' })
    expect(en.palette.arrow.alt).toBe(en.judgement.name.ok)
    expect(en.palette.square.open_file).toBe('Open file')
    expect(en.judgement.bookBadge.length).toBeLessThanOrEqual(2)
    expect(HANGUL.test(JSON.stringify([en.judgement, en.palette]))).toBe(false)
  })
})

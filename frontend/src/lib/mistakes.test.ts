import { describe, expect, it } from 'vitest'

import type { Judgement } from '../types'
import { evalCoverage } from './evalCoverage'
import {
  isMistakeLabel,
  isMoveBy,
  mistakePliesOf,
  moveCountsOf,
  moverOf,
  neighbourMistake,
  sideWords,
} from './mistakes'

function j(ply: number, label: string): Judgement {
  return { ply, label, drop: 1, near_threshold: false }
}

const JUDGEMENTS = [j(1, 'ok'), j(2, 'blunder'), j(3, 'inaccuracy'), j(4, 'mistake'), j(5, 'best'), j(7, 'blunder')]

describe('best-move counts', () => {
  it('counts a move in the best-move set as best, as the card shows it, whatever its engine rank', () => {
    const rows: Judgement[] = [
      { ply: 1, label: 'ok', drop: 0.1, near_threshold: false, played_rank: 3, in_best_set: true },
      { ply: 3, label: 'ok', drop: 0, near_threshold: false, played_rank: 1, in_best_set: false },
      { ply: 5, label: 'ok', drop: 0.1, near_threshold: false, played_rank: 1 },
    ]
    expect(moveCountsOf(rows, 'white', 0)).toMatchObject({ best: 2, ok: 1, total: 3 })
  })
})

describe('who moved', () => {
  it('counts sides by absolute ply parity', () => {
    expect(moverOf(1, 0)).toBe('white')
    expect(moverOf(2, 0)).toBe('black')
    // A FEN game where Black moves first: ply 1 is Black's.
    expect(moverOf(1, 1)).toBe('black')
    expect(isMoveBy(3, 0, 'white')).toBe(true)
    expect(isMoveBy(3, 1, 'white')).toBe(false)
  })
})

describe('my mistakes', () => {
  it('only counts inaccuracies or worse', () => {
    expect(isMistakeLabel('blunder')).toBe(true)
    expect(isMistakeLabel('inaccuracy')).toBe(true)
    expect(isMistakeLabel('ok')).toBe(false)
    expect(isMistakeLabel(null)).toBe(false)
  })

  it('picks the plies of one side, sorted', () => {
    expect(mistakePliesOf([...JUDGEMENTS].reverse(), 'white', 0)).toEqual([3, 7])
    expect(mistakePliesOf(JUDGEMENTS, 'black', 0)).toEqual([2, 4])
    // With an odd offset the sides swap.
    expect(mistakePliesOf(JUDGEMENTS, 'white', 1)).toEqual([2, 4])
  })

  it('finds the neighbouring mistake, also from a variation (half ply)', () => {
    const plies = [3, 7, 12]
    expect(neighbourMistake(plies, 3, 1)).toBe(7)
    expect(neighbourMistake(plies, 3, -1)).toBeNull()
    expect(neighbourMistake(plies, 12, 1)).toBeNull()
    expect(neighbourMistake(plies, 7.5, 1)).toBe(12)
    expect(neighbourMistake(plies, 7.5, -1)).toBe(7)
  })

  it('names sides as mine/theirs only for my own game', () => {
    expect(sideWords(true, 'black')).toEqual({ mine: '내', theirs: '상대' })
    expect(sideWords(false, 'white')).toEqual({ mine: '백의', theirs: '흑의' })
    expect(sideWords(false, 'black')).toEqual({ mine: '흑의', theirs: '백의' })
  })
})

describe('evalCoverage', () => {
  it('counts moves 1..N only, not the start position or duplicates', () => {
    expect(evalCoverage([{ ply: 0 }, { ply: 1 }, { ply: 1 }, { ply: 2 }, { ply: 9 }], 4)).toEqual({
      covered: 2,
      total: 4,
      complete: false,
    })
  })

  it('is complete when every move has a point', () => {
    expect(evalCoverage([{ ply: 1 }, { ply: 2 }], 2).complete).toBe(true)
  })

  it('counts a game-ending last move as covered once any other point exists', () => {
    expect(evalCoverage([{ ply: 1 }, { ply: 2 }], 3, true)).toEqual({ covered: 3, total: 3, complete: true })
    expect(evalCoverage([], 3, true)).toEqual({ covered: 0, total: 3, complete: false })
  })

  it('is never complete without moves', () => {
    expect(evalCoverage([], 0)).toEqual({ covered: 0, total: 0, complete: false })
  })
})

describe('my moves', () => {
  it('counts every label of one side, the good moves and theory too', () => {
    const book = { eco: 'B01', name: 'Scandinavian Defense' }
    const list: Judgement[] = [
      ...JUDGEMENTS,
      { ...j(9, 'ok'), book },
      { ...j(11, 'blunder'), book },
      j(13, 'unjudged'),
      // The engine's top move: best. A theory move stays theory even when it is the top move.
      { ...j(15, 'ok'), played_rank: 1 },
      { ...j(17, 'ok'), book, played_rank: 1 },
    ]
    expect(moveCountsOf(list, 'white', 0)).toEqual({
      best: 2,
      ok: 1,
      book: 2,
      inaccuracy: 1,
      mistake: 0,
      blunder: 2,
      total: 8,
    })
    // The opponent's moves stay out: Black has the mistake and one blunder.
    expect(moveCountsOf(list, 'black', 0)).toMatchObject({ mistake: 1, blunder: 1, total: 2 })
  })
})

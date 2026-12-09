import { describe, expect, it } from 'vitest'

import { m } from '../i18n'
import {
  dateOf,
  formatClock,
  formatCp,
  formatDate,
  formatDrop,
  formatEta,
  formatMaterial,
  formatPawns,
  formatProgress,
  formatResult,
  formatScore,
  formatSpent,
  formatTermination,
  fullMoves,
  isNum,
  materialTrade,
  moveLabel,
  moveNumberLabel,
  progressPercent,
  progressRatio,
  scoreToRatio,
  SCORE_FULL_SCALE,
  tenthsOf,
  terminationFor,
  formatWhiteResult,
} from './format'

describe('clock and time', () => {
  it('formats clocks with and without hours', () => {
    expect(formatClock(613)).toBe('10:13')
    expect(formatClock(61)).toBe('1:01')
    expect(formatClock(9.4)).toBe('0:09')
    expect(formatClock(3725)).toBe('1:02:05')
    expect(formatClock(-5)).toBe('0:00')
    expect(formatClock(null)).toBe('—')
    expect(formatClock(Number.NaN)).toBe('—')
  })

  it('formats time spent on a move', () => {
    expect(formatSpent(0.4)).toBe('0.4초')
    expect(formatSpent(38)).toBe('38초')
    expect(formatSpent(95)).toBe('1분 35초')
    expect(formatSpent(120)).toBe('2분')
    expect(formatSpent(undefined)).toBe('—')
  })

  it('formats ETA ranges in seconds up to 90 s, then in minutes rounding the top up', () => {
    expect(formatEta([8, 14])).toBe('8~14초')
    expect(formatEta([9, 9])).toBe('약 9초')
    expect(formatEta([180, 420])).toBe('약 3~7분')
    expect(formatEta([150, 170])).toBe('약 2~3분')
    expect(formatEta([120, 120])).toBe('약 2분')
    expect(formatEta([30, 95])).toBe('2분 안에')
    expect(formatEta(null)).toBe('—')
    expect(formatEta([1])).toBe('—')
  })
})

describe('scores', () => {
  it('rounds to tenths half away from zero, like the backend', () => {
    expect(tenthsOf(0.25)).toBe(3)
    expect(tenthsOf(-0.25)).toBe(3)
    expect(tenthsOf(1.04)).toBe(10)
  })

  it('formats scores, mates and mate on the board', () => {
    expect(formatScore(1.5)).toBe('+1.5')
    expect(formatScore(-0.3)).toBe('−0.3')
    expect(formatScore(0.04)).toBe('0.0')
    expect(formatScore(null)).toBe('—')
    expect(formatScore(10, 3)).toBe('M3')
    expect(formatScore(-10, -2)).toBe('−M2')
    expect(formatScore(10, 0)).toBe('#')
    expect(formatScore(-10, 0)).toBe('−#')
  })

  it('formats drops as a change, never as a negative evaluation', () => {
    expect(formatDrop(1.5)).toBe('1.5점 하락')
    expect(formatDrop(0)).toBe('하락 없음')
    expect(formatDrop(-0.4)).toBe('하락 없음')
    expect(formatDrop(0.04)).toBe('하락 없음')
    expect(formatPawns(2.25)).toBe('2.3')
  })

  it('maps scores to a bar ratio that is full at the decided threshold', () => {
    expect(scoreToRatio(0)).toBe(0.5)
    expect(scoreToRatio(SCORE_FULL_SCALE)).toBe(1)
    expect(scoreToRatio(-99)).toBe(0)
    expect(scoreToRatio(SCORE_FULL_SCALE / 2)).toBeCloseTo(0.75)
    expect(scoreToRatio(undefined)).toBe(0.5)
  })

  it('formats raw centipawns for dev screens', () => {
    expect(formatCp(35)).toBe('+0.35')
    expect(formatCp(-120)).toBe('−1.20')
    expect(formatCp(0)).toBe('0.00')
    expect(formatCp(null, 3)).toBe('M3')
    expect(formatCp(null, -2)).toBe('−M2')
  })

  it('formats material differences and trades', () => {
    expect(formatMaterial(3)).toBe('+3')
    expect(formatMaterial(-1)).toBe('−1')
    expect(formatMaterial(0)).toBe('같음')
    expect(materialTrade({ p: 2 }, { n: 1 }, true)).toBe('내가 폰 2개를 더 가졌고 상대가 나이트 1개를 더 가졌어요')
    expect(materialTrade({ p: 2 }, {}, true)).toBe('내가 폰 2개를 더 가졌어요')
    expect(materialTrade({}, { q: 1 }, false, 'black')).toBe('백이 퀸 1개를 더 가졌어요')
    expect(materialTrade({}, {}, true)).toBe('기물이 서로 같아요')
  })
})

describe('move numbers', () => {
  it('labels plies by full move and side', () => {
    expect(moveNumberLabel(1)).toBe('1.')
    expect(moveNumberLabel(2)).toBe('1...')
    expect(moveNumberLabel(17)).toBe('9.')
    expect(moveLabel(17, 'Bd6')).toBe('9. Bd6')
  })

  it('counts full moves from plies, with the start offset of a FEN game', () => {
    expect(fullMoves(97)).toBe(49)
    expect(fullMoves(0)).toBe(0)
    expect(fullMoves(1, 79)).toBe(40)
    expect(fullMoves(null)).toBeNull()
  })
})

describe('progress', () => {
  it('floors the percentage so 100 means finished', () => {
    expect(progressPercent(199, 200)).toBe(99)
    expect(progressPercent(29, 100)).toBe(29)
    expect(progressPercent(200, 200)).toBe(100)
    expect(progressPercent(5, 0)).toBe(0)
    expect(progressRatio(3, 4)).toBe(0.75)
    expect(progressRatio(9, 4)).toBe(1)
    expect(formatProgress(34, 116)).toBe('34 / 116 수 (29%)')
    expect(formatProgress(3, 0)).toBe('3 수')
  })
})

describe('game metadata from the language pack', () => {
  it('reads results and terminations from the pack, passing unknown values through', () => {
    expect(formatResult('win')).toBe(m.format.result.win)
    expect(formatResult('weird')).toBe('weird')
    expect(formatTermination('resign')).toBe(m.format.termination.resign)
    expect(formatTermination(null)).toBe('—')
  })

  it("says who resigned when I won, and the plain reason otherwise", () => {
    expect(terminationFor('win', 'resign', true)).toBe(m.format.opponentTermination.resign)
    expect(terminationFor('win', 'timeout', true)).toBe(m.format.opponentTermination.timeout)
    expect(terminationFor('loss', 'resign', true)).toBe(m.format.termination.resign)
    expect(terminationFor('win', 'resign', false)).toBe(m.format.termination.resign)
    expect(terminationFor('win', null, true)).toBe('')
  })

  it("names the winner by colour for someone else's game", () => {
    expect(formatWhiteResult('win')).toBe(m.format.whiteResult.win)
    expect(formatWhiteResult('loss')).toBe(m.format.whiteResult.loss)
  })
})

describe('shared number and date readers', () => {
  it('accepts only real numbers', () => {
    expect(isNum(0)).toBe(true)
    expect(isNum(-1.5)).toBe(true)
    for (const v of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY, '3']) expect(isNum(v)).toBe(false)
  })

  it('reads epoch seconds, treating missing, zero and invalid as none', () => {
    expect(dateOf(1_700_000_000)?.getTime()).toBe(1_700_000_000_000)
    expect(dateOf(0)).toBeNull()
    expect(dateOf(null)).toBeNull()
    expect(dateOf(Number.NaN)).toBeNull()
    expect(formatDate(null)).toBe('—')
  })
})

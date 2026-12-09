import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { GameSummary, Judgement } from '../types'
import { otherColor } from './chess'
import { platformName, quarterPercent } from './format'
import { isMyGame, opponentOf, resultOf } from './gameFacts'
import { useToggleSet } from './hooks'
import { judgementsByPly, theirsMove } from './mistakes'
import { reviewPath } from './routes'
import { isUciShape } from './squares'

const PLAYERS = { white: { name: 'W', rating: 1500 }, black: { name: 'B', rating: 1600 } } as Pick<
  GameSummary,
  'white' | 'black'
>

describe('shared screen helpers', () => {
  it('reviewPath encodes the id and adds the ply when given', () => {
    expect(reviewPath('a/b')).toBe('/games/a%2Fb')
    expect(reviewPath('g1', 0)).toBe('/games/g1?ply=0')
    expect(reviewPath('g1', 12)).toBe('/games/g1?ply=12')
  })

  it('isMyGame, opponentOf and resultOf read a game from my side or from White', () => {
    const mine = { ...PLAYERS, my_color: 'black', result: 'win', termination: null } as const
    expect(isMyGame(mine)).toBe(true)
    expect(opponentOf(mine).name).toBe('W')
    expect(resultOf(mine).mine).toBe(true)

    const other = { ...PLAYERS, my_color: null, result: 'win', termination: null }
    expect(isMyGame(other)).toBe(false)
    expect(opponentOf(other).name).toBe('W')
    const result = resultOf(other)
    expect(result.mine).toBe(false)
    expect(result.text).not.toBe(resultOf(mine).text)
  })

  it('otherColor and theirsMove name the sides', () => {
    expect(otherColor('white')).toBe('black')
    expect(otherColor('black')).toBe('white')
    // Ply 1 is White's move without an offset.
    expect(theirsMove(1, 0, 'white', true)).toBeUndefined()
    expect(theirsMove(2, 0, 'white', true)).toBe('상대 수')
    expect(theirsMove(2, 0, 'white', false)).toBe('흑의 수')
    expect(theirsMove(1, 1, 'white', true)).toBe('상대 수')
  })

  it('judgementsByPly indexes by ply (the later one wins)', () => {
    const list: Judgement[] = [
      { ply: 3, label: 'ok', drop: 0, near_threshold: false },
      { ply: 5, label: 'blunder', drop: 4, near_threshold: false },
    ]
    const map = judgementsByPly(list)
    expect(map.get(5)?.label).toBe('blunder')
    expect(map.has(4)).toBe(false)
  })

  it('quarterPercent, platformName and isUciShape', () => {
    expect([0, 0.24, 0.25, 0.74, 0.99, 1].map(quarterPercent)).toEqual([0, 0, 25, 50, 75, 100])
    expect(platformName('lichess')).toBe('Lichess')
    expect(platformName('chesscom')).toBe('Chess.com')
    expect(platformName('other')).toBe('other')
    expect(['e2e4', 'e7e8q'].every(isUciShape)).toBe(true)
    expect(['e2e', 'e7e8k', 'i2i4', 'e2e4 '].some(isUciShape)).toBe(false)
  })

  it('useToggleSet opens and closes keys with a stable toggle', () => {
    const { result } = renderHook(() => useToggleSet())
    const toggle = result.current[1]
    act(() => toggle('a'))
    expect(result.current[0].has('a')).toBe(true)
    act(() => toggle('b'))
    act(() => toggle('a'))
    expect([...result.current[0]]).toEqual(['b'])
    expect(result.current[1]).toBe(toggle)
  })
})

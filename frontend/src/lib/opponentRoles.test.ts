import { describe, expect, it } from 'vitest'

import { normalizeSan, opponentRoleList, opponentRoleTokens } from './opponentRoles'

describe('normalizeSan', () => {
  it('drops check marks and annotations and spells castling with O', () => {
    expect(normalizeSan('Qxf7#')).toBe('Qxf7')
    expect(normalizeSan('Nf3+!?')).toBe('Nf3')
    expect(normalizeSan('0-0')).toBe('O-O')
    expect(normalizeSan('0-0-0')).toBe('O-O-O')
  })
})

describe('opponentRoleTokens (English)', () => {
  it("catches the opponent's threat, reply and played move", () => {
    expect(opponentRoleList("Your opponent's threat is Nxe4.")).toEqual(['Nxe4'])
    expect(opponentRoleList('The best reply is dxe4+.')).toEqual(['dxe4'])
    expect(opponentRoleList('Your opponent played Kc7 here.')).toEqual(['Kc7'])
    expect(opponentRoleList("Bg5 is your opponent's best reply.")).toEqual(['Bg5'])
  })

  it('leaves my own best move as a chip', () => {
    expect(opponentRoleList('The best move is Bb5.')).toEqual([])
    expect(opponentRoleList('Play e4 and develop.')).toEqual([])
  })

  it("flips 'my' and 'opponent' when the viewer did not make the move", () => {
    expect(opponentRoleList('My best move is Bb5.', true)).toEqual([])
    expect(opponentRoleList('My best move is Bb5.', false)).toEqual(['Bb5'])
    expect(opponentRoleList("Your opponent's best move is Rxf7+.", false)).toEqual([])
  })

  it('returns an empty set for empty text', () => {
    expect(opponentRoleTokens('').size).toBe(0)
  })
})

describe('opponentRoleTokens (Korean)', () => {
  it("catches the opponent's threat and best reply", () => {
    expect(opponentRoleList('상대의 위협은 Nxe4예요.')).toEqual(['Nxe4'])
    expect(opponentRoleList('상대의 최선 응수는 dxe4예요.')).toEqual(['dxe4'])
    expect(opponentRoleList('Bg5가 상대의 최선 응수예요.')).toEqual(['Bg5'])
  })

  it('leaves my best move alone', () => {
    expect(opponentRoleList('최선수는 Bb5예요.')).toEqual([])
    expect(opponentRoleList('Bb5가 최선이에요.')).toEqual([])
  })
})

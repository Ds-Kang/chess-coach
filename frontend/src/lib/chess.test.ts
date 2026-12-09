import { describe, expect, it } from 'vitest'

import {
  fensAlongUci,
  legalMoves,
  materialDiff,
  movesAlongSan,
  pliesBefore,
  sansAlongUci,
  settledMaterialDiff,
  START_FEN,
  uciSquares,
} from './chess'
import { isSquareName } from './squares'

describe('lines', () => {
  it('plays a SAN line and stops at the first illegal move', () => {
    expect(movesAlongSan(START_FEN, ['e4', 'e5', 'Nf3']).map((m) => m.uci)).toEqual(['e2e4', 'e7e5', 'g1f3'])
    expect(movesAlongSan(START_FEN, ['e4', 'Ke2'])).toHaveLength(1)
  })

  it('expands a UCI line to FENs and SANs, stopping at an illegal move', () => {
    expect(sansAlongUci(START_FEN, ['e2e4', 'e7e5', 'e1e3'])).toEqual(['e4', 'e5'])
    const fens = fensAlongUci(START_FEN, ['e2e4', 'e7e5'])
    expect(fens).toHaveLength(2)
    expect(fens[1].split(' ')[1]).toBe('w')
  })
})

describe('positions and squares', () => {
  it('counts the plies before a position', () => {
    expect(pliesBefore(START_FEN)).toBe(0)
    expect(pliesBefore('8/8/8/8/8/8/8/K6k b - - 0 20')).toBe(39)
  })

  it('splits UCI into squares and checks square names', () => {
    expect(uciSquares('e7e8q')).toEqual({ from: 'e7', to: 'e8' })
    expect(uciSquares('e7')).toBeNull()
    expect(isSquareName('h8')).toBe(true)
    for (const v of ['i1', 'a9', 'e', 4, null]) expect(isSquareName(v)).toBe(false)
  })

  it('lists legal moves from a square, and none from a name that is not one', () => {
    expect(legalMoves(START_FEN)).toHaveLength(20)
    expect(legalMoves(START_FEN, 'e2').map((m) => m.uci).sort()).toEqual(['e2e3', 'e2e4'])
    for (const bad of ['', 'z9', 'e']) expect(legalMoves(START_FEN, bad)).toEqual([])
  })
})

describe('material after the move', () => {
  it('counts a capture whose recapture is still due as the exchange it starts', () => {
    // Tal–Larsen 12...Nxd4: White takes back on d4, so the knight is not an extra piece.
    const before = 'rqb2rk1/1p2bppp/p1nppn2/8/3NPPP1/2N1BQ2/PPP4P/2KR1B1R b - - 1 12'
    const after = 'rqb2rk1/1p2bppp/p2ppn2/8/3nPPP1/2N1BQ2/PPP4P/2KR1B1R w - - 0 13'
    expect(materialDiff(after, 'black')).toMatchObject({ mine: 3, byPiece: { n: 1 } })
    const settled = settledMaterialDiff(after, before, 'c6d4', 'black')
    expect(settled.settled).toBe(true)
    expect(Math.abs(settled.mine)).toBe(0)
    expect([settled.byPiece, settled.theirs]).toEqual([{}, {}])
  })

  it('keeps the board when nothing can take back, or the move was no capture', () => {
    // Tal–Larsen 17.exd5: no black piece can take on d5.
    const before = 'rqb2rk1/3nbppp/p2p4/3p2P1/1p1BPP2/3B1Q2/PPP4P/2KR3R w - - 0 17'
    const after = 'rqb2rk1/3nbppp/p2p4/3P2P1/1p1B1P2/3B1Q2/PPP4P/2KR3R b - - 0 17'
    expect(settledMaterialDiff(after, before, 'e4d5', 'black')).toMatchObject({
      byPiece: { n: 1 },
      theirs: { p: 1 },
      settled: false,
    })
    const quiet = 'rqb2rk1/3nbppp/p2pp3/3N2P1/1p1BPP2/3B1Q2/PPP4P/2KR3R b - - 1 16'
    const prev = 'rqb2rk1/3nbppp/p2pp3/6P1/1p1BPP2/2NB1Q2/PPP4P/2KR3R w - - 0 16'
    expect(settledMaterialDiff(quiet, prev, 'c3d5', 'black').settled).toBe(false)
    expect(settledMaterialDiff(after, null, null, 'black').settled).toBe(false)
  })
})

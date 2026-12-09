import { describe, expect, it } from 'vitest'

import { openingFamily } from './opening'

describe('openingFamily', () => {
  it('keeps the part before the first colon of a lichess name', () => {
    expect(openingFamily('Caro-Kann Defense: Advance Variation, Short Variation')).toBe('Caro-Kann Defense')
    expect(openingFamily('Ruy Lopez: Morphy Defense, Closed: Chigorin')).toBe('Ruy Lopez')
    expect(openingFamily("  Queen's Gambit Declined: Albin Countergambit ")).toBe("Queen's Gambit Declined")
  })

  it('returns a name without a colon whole when it is already a family', () => {
    expect(openingFamily('Sicilian Defense')).toBe('Sicilian Defense')
    expect(openingFamily('Ruy Lopez')).toBe('Ruy Lopez')
    expect(openingFamily("King's Gambit Accepted")).toBe("King's Gambit Accepted")
  })

  it('cuts a Chess.com slug name after the family word or before its moves', () => {
    expect(openingFamily('Caro Kann Defense Advance Variation Short Variation 4...Bf5 5.Nf3')).toBe('Caro Kann Defense')
    expect(openingFamily('Italian Game Two Knights Defense')).toBe('Italian Game')
    expect(openingFamily('Queens Gambit Declined Albin Countergambit')).toBe('Queens Gambit Declined')
    expect(openingFamily('Ruy Lopez Morphy 3...a6 4.Ba4')).toBe('Ruy Lopez Morphy')
  })

  it('gives an empty string for no name', () => {
    expect(openingFamily(null)).toBe('')
    expect(openingFamily('')).toBe('')
  })
})

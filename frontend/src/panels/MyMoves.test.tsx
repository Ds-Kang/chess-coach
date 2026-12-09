import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { MoveCounts } from '../lib/mistakes'
import MyMoves from './MyMoves'

const COUNTS: MoveCounts = { best: 9, ok: 13, book: 3, inaccuracy: 3, mistake: 0, blunder: 3, total: 31 }

describe('MyMoves', () => {
  it('lists the good moves in one half and the mistakes in the other', () => {
    render(<MyMoves counts={COUNTS} owner="내" />)
    const section = screen.getByRole('region', { name: /내 수/ })
    const halves = within(section).getAllByRole('list')
    expect(halves).toHaveLength(2)
    const texts = halves.map((half) => within(half).getAllByRole('listitem').map((r) => r.textContent))
    expect(texts).toEqual([
      ['!최선9', '·괜찮은 수13', '이론이론 수3'],
      ['?!부정확3', '?실수0', '??큰 실수3'],
    ])
    // Just the count: no word about the moves having been judged.
    expect(section.querySelector('.my-moves-total')).toHaveTextContent(/^31수$/)
  })

  it('gives every row a badge, a label and a count, and no share bar', () => {
    render(<MyMoves counts={COUNTS} owner="내" />)
    const section = screen.getByRole('region', { name: /내 수/ })
    for (const row of within(section).getAllByRole('listitem')) {
      expect(row.children).toHaveLength(3)
      const [badge, label, count] = row.children
      expect(badge).toHaveAttribute('aria-hidden', 'true')
      expect(label.textContent).not.toBe('')
      expect(count.textContent).toMatch(/^\d+$/)
    }
    expect(section.querySelector('[style]')).toBeNull()
  })

  it('keeps a label with no moves, greyed', () => {
    render(<MyMoves counts={COUNTS} owner="내" />)
    const zero = screen.getByText('실수').closest('li')
    expect(zero).toHaveClass('is-zero')
    expect(screen.getByText('부정확').closest('li')).not.toHaveClass('is-zero')
  })

  it('draws nothing before any move is judged', () => {
    const { container } = render(
      <MyMoves counts={{ best: 0, ok: 0, book: 0, inaccuracy: 0, mistake: 0, blunder: 0, total: 0 }} owner="내" />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})

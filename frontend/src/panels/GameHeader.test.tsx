import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { m } from '../i18n'
import { formatColor, formatDate, formatTimeClass } from '../lib/format'
import type { GameDetail } from '../types'
import GameHeader from './GameHeader'

const FULL_OPENING = 'Caro-Kann Defense: Advance Variation, Short Variation'
const END = 1_700_000_000

function detail(overrides: Partial<GameDetail> = {}): GameDetail {
  return {
    id: 'g1',
    source: 'lichess',
    url: null,
    end_time: END,
    time_class: 'blitz',
    rated: true,
    white: { name: 'me', rating: 1000 },
    black: { name: 'rival', rating: 935 },
    my_color: 'white',
    result: 'win',
    termination: 'resign',
    eco: 'B12',
    opening_family: 'Caro-Kann Defense',
    opening_name: FULL_OPENING,
    analyzable: true,
    analysis: { state: 'none', done: 0, total: 0, job_id: null },
    plies: [],
    ...overrides,
  }
}

/** The title line and the meta line, as the user reads them (separators included). */
function lines() {
  const heading = screen.getByRole('heading', { level: 1 })
  const [title, meta] = Array.from(heading.children)
  return { heading, title: title.textContent, meta: meta?.textContent?.replace(/ /g, ' ') }
}

describe('GameHeader', () => {
  it('puts my opponent on the title line and the rest on one meta line, without the result reason', () => {
    render(<GameHeader game={detail()} />)
    const { heading, title, meta } = lines()

    expect(heading.children).toHaveLength(2)
    expect(heading.querySelector('br')).toBeNull()
    expect(title).toBe('vs rival (935)')
    expect(meta).toBe(
      [
        m.format.result.win,
        formatTimeClass('blitz'),
        m.review.header.myColor(formatColor('white')),
        'Caro-Kann Defense',
        formatDate(END),
      ].join(' · '),
    )
    expect(heading).not.toHaveTextContent(m.format.opponentTermination.resign)
    expect(heading).not.toHaveTextContent(m.format.termination.resign)
    // The full opening name stays as the tooltip.
    expect(screen.getByText('Caro-Kann Defense')).toHaveAttribute('title', FULL_OPENING)
  })

  it("names both players of someone else's game and gives the result from White's side", () => {
    render(
      <GameHeader
        game={detail({
          my_color: null,
          white: { name: 'Alice', rating: 1500 },
          black: { name: 'Bob', rating: 1400 },
          result: 'loss',
          termination: 'timeout',
          opening_name: 'Caro Kann Defense Advance Variation 3...Bf5',
          opening_family: 'Caro Kann Defense Advance Variation',
        })}
      />,
    )
    const { heading, title, meta } = lines()

    expect(title).toBe('Alice vs Bob')
    expect(meta).toBe([m.format.whiteResult.loss, formatTimeClass('blitz'), 'Caro Kann Defense', formatDate(END)].join(' · '))
    expect(heading).not.toHaveTextContent(m.format.termination.timeout)
  })

  it('leaves out missing items and keeps a short opening without a tooltip', () => {
    render(
      <GameHeader
        game={detail({ result: '', time_class: '', end_time: null, opening_name: 'Ruy Lopez', opening_family: null })}
      />,
    )
    const { meta } = lines()
    expect(meta).toBe([m.review.header.myColor(formatColor('white')), 'Ruy Lopez'].join(' · '))
    expect(screen.getByText('Ruy Lopez')).not.toHaveAttribute('title')
  })
})

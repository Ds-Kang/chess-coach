import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { buildScene } from '../board/viz'
import { m } from '../i18n'
import type { Judgement } from '../types'
import { JudgementBadge } from './JudgementBadge'

const NEAR: Judgement = { ply: 3, label: 'inaccuracy', drop: 0.55, near_threshold: true, best_san: 'Nf3' }

describe('a judgement near a threshold', () => {
  it('shows the plain glyph and name, with no ≈ and no "small difference"', () => {
    const { container } = render(<JudgementBadge judgement={NEAR} />)
    expect(container.querySelector('.badge')).toHaveTextContent(/^\?!$/)
    expect(container.querySelector('.badge')).not.toHaveClass('badge-near')
    expect(container).toHaveTextContent(new RegExp(`^\\?!${m.judgement.name.inaccuracy}$`))
  })

  it('shows the plain name next to the badge', () => {
    const { container } = render(<JudgementBadge judgement={NEAR} showLabel />)
    expect(container).toHaveTextContent(new RegExp(`^\\?!${m.judgement.name.inaccuracy}$`))
  })

  it('stamps the plain glyph on the board', () => {
    // The game record's judgement still carries `near_threshold`; the board ignores it.
    const judgement = { label: 'inaccuracy', near_threshold: true }
    const scene = buildScene({
      sheet: null,
      view: 'after',
      afterFen: 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1',
      beforeFen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
      playedUci: 'e2e4',
      live: null,
      viewer: 'white',
      step: 0,
      showGhosts: false,
      finalized: true,
      judgement,
    })
    expect(scene.viz.badge?.text).toBe('?!')
    expect(scene.viz.badge?.label).toBe(m.judgement.name.inaccuracy)
    expect(scene.viz.badge?.square).toBe('e4')
  })

  it('marks the piece that moves on the board before the move, not its empty destination', () => {
    const scene = buildScene({
      sheet: null,
      view: 'before',
      afterFen: 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1',
      beforeFen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
      playedUci: 'e2e4',
      live: null,
      viewer: 'white',
      step: 0,
      showGhosts: false,
      finalized: true,
      judgement: { label: 'mistake' },
    })
    expect(scene.view).toBe('before')
    expect(scene.viz.badge?.square).toBe('e2')
    expect(scene.viz.badge?.text).toBe('?')
  })
})

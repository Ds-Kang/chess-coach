import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { m } from '../../i18n'
import { VerificationCheck } from './VerificationCheck'

const FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
const say = m.review.chat.check

describe('VerificationCheck', () => {
  it('lists the flagged parts and says nothing about how the check works', () => {
    const detail = 'Detail from the verifier.'
    render(
      <VerificationCheck
        verification={{ ok: false, issues: [{ kind: 'tone', detail, token: 'blunder' }] }}
        fen={FEN}
        answer="This is a blunder."
        moverIsViewer
        open
        onToggle={() => {}}
      />,
    )
    expect(screen.getByRole('button', { name: say.issues(1) })).toHaveAttribute('aria-expanded', 'true')
    const list = screen.getByRole('list')
    expect(list).toHaveTextContent(detail)
    // Only the heading and the list: no note on the checker itself.
    const details = list.parentElement as HTMLElement
    expect(details).toHaveTextContent(new RegExp(`^${say.issuesHeading}${detail}$`))
  })

  it('shows a passed check as a plain label with nothing to expand', () => {
    const { container } = render(
      <VerificationCheck
        verification={{ ok: true, issues: [] }}
        fen={FEN}
        answer="Play Nf3."
        moverIsViewer
        open={false}
        onToggle={() => {}}
      />,
    )
    expect(container).toHaveTextContent(new RegExp(`^${say.ok}$`))
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('shows nothing for a partial pass', () => {
    const { container } = render(
      <VerificationCheck
        verification={{ ok: true, issues: [], partial: true }}
        fen={FEN}
        answer="Play Nf3."
        moverIsViewer
        open={false}
        onToggle={() => {}}
      />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})

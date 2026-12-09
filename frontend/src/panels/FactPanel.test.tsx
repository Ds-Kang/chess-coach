import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { FactSheet } from '../types'
import { FactPanel, type FactLine } from './FactPanel'

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'

function line(kind: string, text: string, squares: string[] = []): FactLine {
  return { kind, text, squares, moves: [] } as FactLine
}

const SHEET = {
  fact_lines: [
    line('why', '나이트가 지켜지지 않은 칸으로 갔어요.', ['g5']),
    line('motif', '전술: 걸린 기물 · g5 나이트', ['g5', 'h6']),
    line('motif', '전술: 포크 · e5', ['e5']),
    // Evidence lines join the notes after the tactics; one without squares stays in the details.
    line('feature', '물량은 같아요.'),
    line('hanging', '내 c5 비숍은 지켜 주는 기물 없이 공격받고 있어요.', ['c5', 'e4']),
    line('pin', '핀 설명', []),
  ],
} as unknown as FactSheet

describe('FactPanel footnotes', () => {
  it('numbers the tactic and evidence rows and links the numbers after the why sentence to them', async () => {
    const onHover = vi.fn()
    const user = userEvent.setup()
    render(<FactPanel part="card" factsheet={SHEET} beforeFen={START} onHover={onHover} />)

    const refs = screen.getAllByRole('button', { name: /^주석 \d$/ })
    expect(refs.map((b) => b.textContent)).toEqual(['1', '2', '3'])
    expect(refs[2]).toHaveAccessibleDescription(expect.stringContaining('c5 비숍'))
    expect(screen.queryByText('핀 설명')).toBeNull()
    expect(refs[1]).toHaveAccessibleDescription(expect.stringContaining('포크 · e5'))

    const rows = screen.getAllByRole('listitem')
    await user.hover(refs[1])
    expect(rows[1]).toHaveClass('is-active')
    expect(rows[0]).not.toHaveClass('is-active')
    expect(onHover).toHaveBeenLastCalledWith(expect.objectContaining({ squares: ['e5'] }))

    await user.unhover(refs[1])
    expect(rows[1]).not.toHaveClass('is-active')
    expect(onHover).toHaveBeenLastCalledWith(null)

    await user.hover(rows[0])
    expect(refs[0]).toHaveClass('is-active')
  })
})

describe('FactPanel parts', () => {
  it('puts the remaining lines in the folded details', async () => {
    const user = userEvent.setup()
    const sheet = {
      fact_lines: [line('why', '이유'), line('feature', '물량은 같아요.'), line('plan', '킹사이드로 가요.')],
    } as unknown as FactSheet
    render(<FactPanel part="details" factsheet={sheet} beforeFen={START} />)
    const panel = screen.getByRole('region', { name: '사실' })
    expect(panel).not.toHaveTextContent('여기서 더 볼 내용은 없어요.')
    expect(screen.queryByRole('region', { name: '이 수 요약' })).toBeNull()
    const summary = panel.querySelector('details.fact-details > summary')!
    expect(summary).toHaveTextContent('자세히 2줄')
    await user.click(summary)
    expect(panel.querySelector('details.fact-details')).toHaveAttribute('open')
    expect(screen.getByText('물량은 같아요.').closest('li')).toHaveClass('fact-row')
    expect(screen.getByText('두기 전')).toHaveClass('chip')
    expect(screen.queryByText('이유')).toBeNull()
  })

  it('draws no empty panel beside the card, and says so in the phone tab', () => {
    const sheet = { fact_lines: [line('why', '이유')] } as unknown as FactSheet
    const { unmount } = render(<FactPanel part="all" factsheet={sheet} beforeFen={START} />)
    expect(screen.getByRole('region', { name: '이 수 요약' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: '사실' })).toBeNull()
    unmount()

    render(<FactPanel part="details" factsheet={sheet} beforeFen={START} />)
    expect(screen.getByRole('region', { name: '사실' })).toHaveTextContent('여기서 더 볼 내용은 없어요.')
  })

  it('states a judgement near a threshold plainly: no note, no ≈ on the glyph', () => {
    const sheet = {
      engine: {
        judgement: { label: 'mistake', near_threshold: true, drop: 1.2, score_before: 0.5, score_after: -0.7 },
        played: { san: 'e4', uci: 'e2e4', score: -0.7, mate: null },
        recommended: null,
      },
      context: { mover_is_viewer: true },
      threats: { before_my_move: { opp_best_if_null: ['Qh5'], targets: ['f7'] } },
    } as unknown as FactSheet
    render(<FactPanel part="card" factsheet={sheet} beforeFen={START} />)
    const card = screen.getByRole('region', { name: '이 수 요약' })
    expect(card.querySelector('.fact-card')).toHaveAttribute('data-label', 'mistake')
    expect(within(card).queryByRole('note')).toBeNull()
    expect(card.querySelector('.fact-card-glyph')).toHaveTextContent(/^\?$/)
    expect(card).not.toHaveTextContent('≈')
    // The fallback threat line has squares, so it becomes numbered note 1 on the card.
    const note = card.querySelector('.fact-evidence li')!
    expect(note).toHaveTextContent('상대가 노리는 수: Qh5.')
    expect(note.querySelector('.fact-note-num')).toHaveTextContent('1')
  })

  it("calls a fine theory move theory only while the game record's theory run lasts", () => {
    const sheet = {
      engine: {
        judgement: {
          label: 'ok',
          drop: 0.1,
          score_before: 0.2,
          score_after: 0.1,
          book: { eco: 'B82', name: 'Sicilian Defense: Scheveningen Variation' },
        },
        played: { san: 'Be7', uci: 'f8e7', score: 0.1, mate: null },
        recommended: null,
      },
      context: { mover_is_viewer: true },
    } as unknown as FactSheet
    const { rerender } = render(<FactPanel part="card" factsheet={sheet} beforeFen={START} bookShown />)
    const card = () => screen.getByRole('region', { name: '이 수 요약' })
    expect(card().querySelector('.fact-card')).toHaveAttribute('data-label', 'book')
    expect(card().querySelector('.fact-card-label')).toHaveTextContent('이론')

    rerender(<FactPanel part="card" factsheet={sheet} beforeFen={START} bookShown={false} />)
    expect(card().querySelector('.fact-card')).not.toHaveAttribute('data-label', 'book')
    expect(card().querySelector('.fact-card-label')).not.toHaveTextContent('이론')
  })

  it("never shows the server's honesty line, and gives a move unjudged in a decided game no grade", () => {
    const honesty = '이미 승부가 기운 포지션이에요(내 평가 −9.0). 그래서 이 수를 좋다 나쁘다로 가르지 않아요.'
    const sheet = {
      fact_lines: [line('honesty', honesty), line('judgement', '내가 둔 수: Qd2.'), line('feature', '물량은 같아요.')],
      engine: {
        judgement: { label: 'unjudged', decided: 'losing', near_threshold: false, drop: 4, score_before: -9, score_after: -13 },
        played: { san: 'Qd2', uci: 'd1d2', score: -13, mate: null },
        recommended: null,
      },
      context: { mover_is_viewer: true },
    } as unknown as FactSheet
    render(<FactPanel factsheet={sheet} beforeFen={START} />)
    expect(screen.queryByText(honesty, { exact: false })).toBeNull()
    expect(screen.queryByRole('note')).toBeNull()
    const card = screen.getByRole('region', { name: '이 수 요약' })
    expect(card.querySelector('.fact-card-label')).toBeNull()
    expect(card).not.toHaveTextContent('판정')
    expect(card.querySelector('.fact-card-score-from')).toHaveTextContent('−9.0')
    expect(card.querySelector('.fact-card-drop')).toBeNull()
  })

  it('puts the line stepper in the card, before the opened best line', async () => {
    const user = userEvent.setup()
    const sheet = {
      engine: {
        judgement: { label: 'mistake', near_threshold: false, drop: 1.2, score_before: 0.5, score_after: -0.7 },
        played: { san: 'e4', uci: 'e2e4', score: -0.7, mate: null, refutation_san: ['e5'], refutation_uci: ['e7e5'] },
        recommended: { san: 'd4', uci: 'd2d4', pv_san: ['d4', 'd5'], pv_uci: ['d2d4', 'd7d5'] },
      },
      context: { mover_is_viewer: true },
    } as unknown as FactSheet
    render(
      <FactPanel
        part="card"
        factsheet={sheet}
        beforeFen={START}
        lineStepper={<div role="group" aria-label="수순 단계" />}
      />,
    )
    const card = screen.getByRole('region', { name: '이 수 요약' })
    const stepper = within(card).getByRole('group', { name: '수순 단계' })
    await user.click(within(card).getByRole('button', { name: /최선 d4/ }))
    const strip = card.querySelector('.fact-card-strip')!
    expect(stepper.compareDocumentPosition(strip) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('shows the reason when the sheet failed and a skeleton while it is on its way', () => {
    const { rerender } = render(
      <FactPanel part="card" factsheet={null} error="못 불러왔어요" beforeFen={START} />,
    )
    expect(screen.getByRole('alert')).toHaveTextContent('못 불러왔어요')
    rerender(<FactPanel part="card" factsheet={null} pending beforeFen={START} />)
    const busy = screen.getByRole('region', { name: '이 수 요약' }).querySelector('[aria-busy="true"]')!
    expect(busy).toHaveClass('fact-card', 'defer-indicator')
    expect(busy.querySelectorAll('.skeleton-line')).toHaveLength(3)
  })
})

describe('FactPanel lines', () => {
  const sheet = {
    engine: {
      judgement: { label: 'blunder', near_threshold: false, drop: 3, score_before: 0.3, score_after: -2.7 },
      played: {
        san: 'f3',
        uci: 'f2f3',
        score: -2.7,
        mate: null,
        refutation_san: ['e5', 'g4', 'Qh4#'],
        refutation_uci: ['e7e5', 'g2g4', 'd8h4'],
      },
      recommended: { san: 'e4', uci: 'e2e4', pv_san: ['e4', 'e5', 'Nf3'], pv_uci: ['e2e4', 'e7e5', 'g1f3'] },
    },
    context: { mover_is_viewer: true },
  } as unknown as FactSheet

  it('folds the best line under the best move in the header, and writes no reply line', async () => {
    const user = userEvent.setup()
    render(<FactPanel part="card" factsheet={sheet} beforeFen={START} onPlayLine={vi.fn()} />)
    const card = screen.getByRole('region', { name: '이 수 요약' })
    const toggle = card.querySelector('.fact-card-head button.fact-best')!
    expect(toggle).toHaveTextContent(/^최선 e4▸$/)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    // Folded: only the best move itself, no line and no player; the refutation is never written out.
    expect(within(card).getAllByRole('button')).toEqual([toggle])
    expect(within(card).queryByRole('list')).toBeNull()
    expect(card).not.toHaveTextContent('Qh4#')

    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const best = within(card).getByRole('list', { name: '대신 둘 최선 수순' })
    expect(toggle).toHaveAttribute('aria-controls', best.closest('.fact-card-strip')!.id)
    expect(best).toHaveTextContent('1. e41... e52. Nf3')
    expect(card.querySelector('.mini-board, figure')).toBeNull()
    for (const button of within(card).getAllByRole('button')) {
      if (button !== toggle) expect(button.closest('.fact-card-strip')).not.toBeNull()
    }

    await user.click(toggle)
    expect(within(card).queryByRole('list')).toBeNull()
  })

  it("leaves the reply line off the opponent's move: the next move's card shows it", async () => {
    const user = userEvent.setup()
    const theirs = {
      engine: {
        judgement: { label: 'mistake', near_threshold: false, drop: 1.5, score_before: 0.2, score_after: -1.3 },
        played: {
          san: 'f6',
          uci: 'f7f6',
          score: -1.3,
          mate: null,
          refutation_san: ['Qh5+', 'g6'],
          refutation_uci: ['d1h5', 'g7g6'],
        },
        recommended: { san: 'e5', uci: 'e7e5', pv_san: ['e5', 'Nf3'], pv_uci: ['e7e5', 'g1f3'] },
      },
      context: { mover_is_viewer: false },
    } as unknown as FactSheet
    const AFTER_E4 = 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1'
    render(<FactPanel part="card" factsheet={theirs} beforeFen={AFTER_E4} />)
    const card = screen.getByRole('region', { name: '이 수 요약' })
    expect(card.querySelector('.fact-card-head .fact-best')).toHaveTextContent(/^상대의 최선 e5▸$/)
    await user.click(within(card).getByRole('button', { name: /상대의 최선 e5/ }))
    const strips = card.querySelectorAll('.fact-card-strip')
    expect(strips).toHaveLength(1)
    expect(within(card).getByRole('list', { name: '상대의 최선 수순' })).toBeInTheDocument()
    expect(card).not.toHaveTextContent('Qh5+')
  })

  it('counts the moves past the limit and plays the whole line on the main board, marking the move shown', async () => {
    const onPlayLine = vi.fn()
    const user = userEvent.setup()
    const long = {
      ...sheet,
      engine: {
        ...sheet.engine,
        played: null,
        recommended: {
          san: 'Nf3',
          uci: 'g1f3',
          pv_san: ['Nf3', 'Nf6', 'Ng1', 'Ng8', 'Nf3', 'Nf6', 'Ng1', 'Ng8', 'Nc3', 'Nc6'],
          pv_uci: ['g1f3', 'g8f6', 'f3g1', 'f6g8', 'g1f3', 'g8f6', 'f3g1', 'f6g8', 'b1c3', 'b8c6'],
        },
      },
    } as unknown as FactSheet
    render(<FactPanel part="card" factsheet={long} beforeFen={START} onPlayLine={onPlayLine} />)
    // No played move (start position): the best move gets a title line of its own.
    await user.click(screen.getByRole('button', { name: /최선 Nf3/ }))
    const line = screen.getByRole('list', { name: '최선 수순' })
    const items = within(line).getAllByRole('listitem')
    expect(items).toHaveLength(9)
    expect(items[8]).toHaveTextContent('이후 2단계 더')

    await user.click(screen.getByRole('button', { name: '재생' }))
    expect(onPlayLine).toHaveBeenCalledWith(expect.stringContaining('5N2'), 0, { prev: 'g1f3', next: 'g8f6' })
    expect(items[0]).toHaveClass('is-active')
    expect(screen.getByText('메인 보드에서 재생 중 1/10')).toBeInTheDocument()
  })
})

import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { materialDiff } from '../../lib/chess'
import type { Color, GameDetail, Judgement } from '../../types'
import { PositionStrip } from './PositionStrip'

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
const AFTER_E4 = 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1'
// 1. e4 f6 2. Qh5+: check, g6 still blocks.
const QH5_CHECK = 'rnbqkbnr/ppppp1pp/5p2/7Q/4P3/8/PPPP1PPP/RNB1KBNR b KQkq - 1 2'
// 1. f3 e5 2. g4 Qh4#.
const FOOLS_MATE = 'rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3'
// White has an extra knight (Black's g8 knight is gone).
const KNIGHT_UP = 'rnbqkb1r/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1'

const MISTAKE: Judgement = { ply: 1, drop: 1.5, label: 'mistake', near_threshold: false }

function strip({
  fen = AFTER_E4,
  ply = 1,
  san = 'e4',
  judgement,
  analyzable = true,
  clock = { clock_s: 78, spent_s: 2 },
  myColor = 'white',
}: {
  fen?: string
  ply?: number
  san?: string
  judgement?: Judgement
  analyzable?: boolean
  clock?: { clock_s: number; spent_s: number } | null
  myColor?: Color
} = {}) {
  const plyRecord = clock
    ? ({ ply, san, uci: '', fen_after: fen, side: 'white', ...clock } as GameDetail['plies'][number])
    : undefined
  render(
    <PositionStrip
      material={materialDiff(fen, myColor)}
      myColor={myColor}
      myColorKnown
      currentPly={ply}
      plyOffset={0}
      san={san}
      judgement={judgement}
      fen={fen}
      analyzable={analyzable}
      plyRecord={plyRecord}
    />,
  )
  return screen.getByRole('group', { name: '이 포지션' })
}

describe('PositionStrip', () => {
  it('lines up material, the move with its judgement and the clock in one strip', () => {
    const group = strip({ judgement: MISTAKE })
    const items = group.querySelectorAll(':scope > .position-strip-item')
    expect(items).toHaveLength(3)
    expect(items[0]).toHaveTextContent(/^물량\s*같음/)
    // The view note is the material's tooltip, not a line of its own.
    expect(items[0].querySelector('.material-row')).toHaveAttribute('title', '(둔 뒤 · 내 기준)')
    expect(group).not.toHaveTextContent('기준)')
    expect(items[1]).toHaveTextContent('직전 수 1. e4')
    expect(within(items[1] as HTMLElement).getByText('실수')).toBeInTheDocument()
    // The clock: time left, the time spent short on screen and in full for screen readers and the tooltip.
    expect(items[2].querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
    expect(items[2]).toHaveTextContent('남은 시간 1:18')
    expect(within(items[2] as HTMLElement).getByText('(2초)')).toHaveAttribute('aria-hidden', 'true')
    expect(within(items[2] as HTMLElement).getByText('(이 수에 2초)')).toHaveClass('visually-hidden')
    expect(within(group).queryByText('체크')).toBeNull()
  })

  it('shows the start position and leaves the clock out without a clock record', () => {
    const group = strip({ fen: START, ply: 0, san: '', clock: null })
    expect(within(group).getByText('시작 포지션')).toBeInTheDocument()
    expect(group.querySelectorAll(':scope > .position-strip-item')).toHaveLength(2)
    expect(group).not.toHaveTextContent('남은 시간')
    expect(group.querySelector('.material-row')).toHaveAttribute('title', '(내 기준)')
  })

  it('draws the extra pieces and reads them as a sentence', () => {
    const group = strip({ fen: KNIGHT_UP })
    expect(group).toHaveTextContent('+3')
    expect(group.querySelectorAll('.material-piece')).toHaveLength(1)
    expect(within(group).getByText(/내가 나이트 1개를 더 가졌어요/)).toHaveClass('visually-hidden')
  })

  it('tags check and checkmate inline with the move', () => {
    const check = strip({ fen: QH5_CHECK, ply: 3, san: 'Qh5+' })
    const tag = within(check).getByText('체크')
    expect(tag).toHaveClass('position-strip-tag')
    expect(tag.closest('.position-strip-item')).toHaveTextContent('2. Qh5+')
  })

  it('says checkmate rather than check when no move is left', () => {
    const group = strip({ fen: FOOLS_MATE, ply: 4, san: 'Qh4#', myColor: 'black' })
    expect(within(group).getByText('체크메이트')).toHaveClass('position-strip-tag')
    expect(within(group).queryByText('체크')).toBeNull()
  })

  it('keeps the note for a game that cannot be analysed', () => {
    const group = strip({ analyzable: false })
    expect(group).toHaveTextContent('표준 체스가 아닌 게임(체스960 등)이라 엔진 분석·판정·코치를 쓸 수 없어요.')
  })
})

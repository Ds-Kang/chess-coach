import { useState, type ReactNode } from 'react'
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Chess } from 'chess.js'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useBoardKeys } from '../lib/boardKeys'
import { judgementSpoken, moveLabel } from '../lib/format'
import { useGameStore } from '../store/gameStore'
import type { FactSheet, GameDetail, Judgement } from '../types'
import { MoveList, type MoveHover, type MoveListMode } from './MoveList'

const SANS = ['e4', 'e5', 'Nf3', 'Nc6', 'Bb5', 'a6']

/** A game detail as the API sends it: every ply with its FEN after the move. */
function gameDetail(sans: readonly string[]): GameDetail {
  const chess = new Chess()
  const plies = sans.map((san, index) => {
    const move = chess.move(san)
    return {
      ply: index + 1,
      san: move.san,
      uci: `${move.from}${move.to}${move.promotion ?? ''}`,
      fen_after: chess.fen(),
      clock_s: null,
      spent_s: null,
      side: index % 2 === 0 ? 'white' : 'black',
    }
  })
  return { id: 'game-1', my_color: 'white', plies } as unknown as GameDetail
}

const BLUNDER: Judgement = { ply: 2, label: 'blunder', drop: 2.5, near_threshold: false, best_san: 'd5' }

/** The review screen in small: the window keyboard shortcuts plus the move panel. */
function Review({
  initialMode = 'list',
  onHoverMove,
  children,
}: {
  initialMode?: MoveListMode
  onHoverMove?: (hover: MoveHover) => void
  children?: ReactNode
}): ReactNode {
  useBoardKeys()
  const [mode, setMode] = useState<MoveListMode>(initialMode)
  return (
    <>
      <MoveList mode={mode} onModeChange={setMode} judgements={[BLUNDER]} onHoverMove={onHoverMove} />
      {children}
    </>
  )
}

const currentPly = () => {
  const { nodes, currentId } = useGameStore.getState()
  return nodes[currentId]?.ply ?? 0
}

/** The list-mode button of one move. */
function moveButton(san: string): HTMLElement {
  const button = screen.getByText(san, { selector: '.san' }).closest('button')
  if (!button) throw new Error(`no button for ${san}`)
  return button
}

describe('MoveList', () => {
  beforeEach(() => {
    useGameStore.getState().loadGame(gameDetail(SANS))
  })

  it('puts a one-line summary under the current move when it is judged a mistake', async () => {
    const user = userEvent.setup()
    render(<Review />)
    expect(document.querySelector('.move-note')).toBeNull()
    await user.click(moveButton('e5'))
    const note = document.querySelector('.move-note')
    expect(note).toHaveTextContent('큰 실수 · 2.5점 하락 · 최선 d5')
    // Right under the row of that move.
    expect(note?.closest('tr')?.previousElementSibling).toContainElement(moveButton('e5'))
    await user.click(moveButton('Nf3'))
    expect(document.querySelector('.move-note')).toBeNull()
  })

  it("names the card's recommended move in the note, not the judging search's top move", async () => {
    const user = userEvent.setup()
    const sheet = { context: { ply: 2 }, engine: { recommended: { san: 'Nf6', uci: 'g8f6' } } } as unknown as FactSheet
    render(<MoveList mode="list" judgements={[{ ...BLUNDER, best_san: 'e5' }]} factsheet={sheet} />)
    await user.click(moveButton('e5'))
    expect(document.querySelector('.move-note')).toHaveTextContent('큰 실수 · 2.5점 하락 · 최선 Nf6')
  })

  it('names no best move in the note when the judging search ranked the played move first', async () => {
    const user = userEvent.setup()
    render(<MoveList mode="list" judgements={[{ ...BLUNDER, best_san: 'e5' }]} />)
    await user.click(moveButton('e5'))
    expect(document.querySelector('.move-note')).toHaveTextContent(/^큰 실수 · 2.5점 하락$/)
  })

  it('lists the moves in white/black rows, starting before the first move', () => {
    render(<Review />)
    const rows = screen.getAllByRole('row')
    expect(rows).toHaveLength(3)
    expect(within(rows[0]).getByText('e4')).toBeInTheDocument()
    expect(within(rows[0]).getByText('e5')).toBeInTheDocument()
    expect(within(rows[2]).getByText('a6')).toBeInTheDocument()
    expect(currentPly()).toBe(0)
    expect(document.querySelector('[aria-current="true"]')).toBeNull()
  })

  it('jumps to a move on click and marks it as current', async () => {
    const user = userEvent.setup()
    render(<Review />)

    await user.click(moveButton('Nf3'))
    expect(currentPly()).toBe(3)
    expect(moveButton('Nf3')).toHaveAttribute('aria-current', 'true')
    expect(moveButton('e4')).not.toHaveAttribute('aria-current')
  })

  it('steps with the arrow keys, Home and End', async () => {
    const user = userEvent.setup()
    render(<Review />)

    await user.keyboard('{ArrowRight}{ArrowRight}')
    expect(currentPly()).toBe(2)
    expect(moveButton('e5')).toHaveAttribute('aria-current', 'true')

    await user.keyboard('{ArrowLeft}')
    expect(currentPly()).toBe(1)
    expect(moveButton('e4')).toHaveAttribute('aria-current', 'true')

    await user.keyboard('{End}')
    expect(currentPly()).toBe(SANS.length)
    expect(moveButton('a6')).toHaveAttribute('aria-current', 'true')

    // Past the end nothing moves.
    await user.keyboard('{ArrowRight}')
    expect(currentPly()).toBe(SANS.length)

    await user.keyboard('{Home}')
    expect(currentPly()).toBe(0)
  })

  it('jumps between my mistakes with n and p, also with a Korean keyboard layout', async () => {
    useGameStore.getState().setMistakePlies([3, 5])
    const user = userEvent.setup()
    render(<Review />)

    await user.keyboard('n')
    expect(currentPly()).toBe(3)
    // With the Korean IME on, the N key arrives as 'ㅜ'; the physical key code still says KeyN.
    fireEvent.keyDown(document.body, { key: 'ㅜ', code: 'KeyN' })
    expect(currentPly()).toBe(5)
    await user.keyboard('p')
    expect(currentPly()).toBe(3)
  })

  it('leaves the keys alone while the user is typing', async () => {
    const user = userEvent.setup()
    render(
      <Review>
        <label>
          question
          <input />
        </label>
      </Review>,
    )

    await user.click(screen.getByLabelText('question'))
    await user.keyboard('{ArrowRight}n')
    expect(currentPly()).toBe(0)
    expect(screen.getByLabelText('question')).toHaveValue('n')
  })

  it('draws an arrow only for the move playable from the current position', async () => {
    const onHoverMove = vi.fn()
    const user = userEvent.setup()
    render(<Review onHoverMove={onHoverMove} />)

    await user.hover(moveButton('e4'))
    expect(onHoverMove).toHaveBeenLastCalledWith({ from: 'e2', to: 'e4', san: 'e4', ply: 1 })

    await user.hover(moveButton('Nf3'))
    expect(onHoverMove).toHaveBeenLastCalledWith(null)
  })

  it('in picture mode, names each thumbnail with its move and judgement and jumps on click', async () => {
    const user = userEvent.setup()
    render(<Review initialMode="strip" />)

    expect(screen.getByRole('button', { pressed: true })).toHaveTextContent('그림')
    const spoken = judgementSpoken(BLUNDER, '상대 수')
    expect(spoken).not.toBe('')
    const blunder = screen.getByRole('button', { name: `${moveLabel(2, 'e5')} · ${spoken}` })

    await user.click(blunder)
    expect(currentPly()).toBe(2)
    expect(blunder).toHaveAttribute('aria-current', 'true')

    await user.click(screen.getByRole('button', { name: '시작 포지션' }))
    expect(currentPly()).toBe(0)
  })

  it('switches between pictures and the text list', async () => {
    const user = userEvent.setup()
    render(<Review initialMode="strip" />)
    expect(screen.queryByRole('table')).toBeNull()

    await user.click(screen.getByRole('button', { name: '목록' }))
    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '목록' })).toHaveAttribute('aria-pressed', 'true')
  })
})

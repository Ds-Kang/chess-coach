import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Chess } from 'chess.js'
import { beforeEach, describe, expect, it } from 'vitest'

import { useGameStore } from '../store/gameStore'
import type { GameDetail } from '../types'
import { VariationTree } from './VariationTree'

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

describe('VariationTree', () => {
  beforeEach(() => {
    useGameStore.getState().loadGame(gameDetail(['e4', 'e5']))
  })

  it('writes a variation as one line of move buttons, without board pictures, and steps the board on click', async () => {
    const user = userEvent.setup()
    const { mainlineIds, goTo, playMove } = useGameStore.getState()
    goTo(mainlineIds[0])
    // 1... Nf6 instead of 1... e5, then 2. Nf3 Ng8; back at 1... Nf6 the line still reads to its end.
    for (const uci of ['g8f6', 'g1f3', 'f6g8']) expect(playMove(uci)).not.toBeNull()
    const nf3 = useGameStore.getState().nodes[useGameStore.getState().currentId].parent!
    goTo(useGameStore.getState().nodes[nf3].parent!)

    render(<VariationTree />)
    const line = screen.getByRole('list', { name: '1. e4 자리의 대신 Nf6' })
    const moves = within(line).getAllByRole('button')
    expect(moves.map((b) => b.textContent)).toEqual(['1... Nf6', '2. Nf3', '2... Ng8'])
    expect(document.querySelector('.mini-board, figure')).toBeNull()

    await user.click(within(line).getByRole('button', { name: '대신 둔 수 2... Ng8' }))
    const state = useGameStore.getState()
    expect(state.nodes[state.currentId].san).toBe('Ng8')
    expect(within(line).getByRole('button', { name: '대신 둔 수 2... Ng8' })).toHaveAttribute('aria-current', 'true')
  })

  it('unfolds a variation longer than 64 plies to the current move', () => {
    const { mainlineIds, goTo, playMove } = useGameStore.getState()
    goTo(mainlineIds[0])
    // 1... Nf6 instead of 1... e5, then both knights shuttle back and forth.
    const shuffle = ['g1f3', 'f6g8', 'f3g1', 'g8f6']
    const line = ['g8f6', ...Array.from({ length: 79 }, (_, i) => shuffle[i % shuffle.length])]
    for (const uci of line) expect(playMove(uci)).not.toBeNull()

    render(<VariationTree />)
    const moves = document.querySelectorAll('.line-moves .line-move')
    expect(moves).toHaveLength(80)
    expect(moves[moves.length - 1]).toHaveAttribute('aria-current', 'true')
  })
})

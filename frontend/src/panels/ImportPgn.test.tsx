import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { m } from '../i18n'
import { fakeApi, json } from '../test/fakeApi'
import { renderWithApp } from '../test/render'
import { ImportPgn } from './ImportPgn'

/** A finished seven-ply game (Scholar's mate). */
const PGN = '[Event "Test"]\n[Result "1-0"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0'
const SECOND = '[Event "Second"]\n[Result "0-1"]\n\n1. f3 e5 2. g4 Qh4# 0-1'

function input(): HTMLElement {
  return screen.getByLabelText(m.importPgn.inputLabel)
}

describe('ImportPgn', () => {
  it('asks for the whole game in one sentence, with no line about games in progress', () => {
    renderWithApp(<ImportPgn />)
    expect(screen.getByText(m.importPgn.intro)).toBeInTheDocument()
    // Unfinished games are refused by the server, which says why; the intro does not warn about them up front.
    expect(screen.queryByText(/in progress|진행 중/)).toBeNull()
  })

  it('cannot send an empty paste', () => {
    renderWithApp(<ImportPgn />)
    expect(screen.getByRole('button', { name: m.importPgn.submit })).toBeDisabled()
  })

  it('previews the final position and the move count before sending, without calling the server', async () => {
    const api = fakeApi({})
    const user = userEvent.setup()
    renderWithApp(<ImportPgn />)

    await user.click(input())
    await user.paste(PGN)
    expect(screen.getByText(m.importPgn.readMoves(4, false))).toBeInTheDocument()
    // The mini board of the final position, captioned.
    expect(screen.getByText(m.importPgn.lastPosition, { selector: 'figcaption' })).toBeInTheDocument()
    expect(api.fetch).not.toHaveBeenCalled()
  })

  it('says only the first of several pasted games is imported', async () => {
    const user = userEvent.setup()
    renderWithApp(<ImportPgn />)

    await user.click(input())
    await user.paste(`${PGN}\n\n${SECOND}`)
    expect(screen.getByText(m.importPgn.readMoves(4, true))).toBeInTheDocument()
    expect(screen.getByText(m.importPgn.manyGames(2))).toBeInTheDocument()
  })

  it('imports the trimmed PGN, clears the field and opens the game', async () => {
    const api = fakeApi({ 'POST /api/games/import/pgn': { game_id: 'g-42', plies: 7 } })
    const onImported = vi.fn()
    const user = userEvent.setup()
    renderWithApp(<ImportPgn onImported={onImported} />)

    await user.click(input())
    await user.paste(`\n  ${PGN}  \n`)
    await user.click(screen.getByRole('button', { name: m.importPgn.submit }))

    await waitFor(() => expect(onImported).toHaveBeenCalledWith('g-42'))
    expect(api.calls('POST /api/games/import/pgn')[0].body).toEqual({ pgn: PGN })
    expect(input()).toHaveValue('')
    expect(screen.getByText(m.importPgn.imported(4))).toBeInTheDocument()
  })

  it("shows the server's refusal and clears it once the text is edited", async () => {
    fakeApi({
      'POST /api/games/import/pgn': () =>
        json({ code: 'pgn_invalid', message: 'This game is still in progress.' }, 400),
    })
    const user = userEvent.setup()
    renderWithApp(<ImportPgn />)

    await user.click(input())
    await user.paste(PGN.replace(' 1-0', ' *'))
    await user.click(screen.getByRole('button', { name: m.importPgn.submit }))

    expect(await screen.findByRole('alert')).toHaveTextContent('This game is still in progress.')
    await user.type(input(), ' ')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows a network failure in the active language', async () => {
    fakeApi({ 'POST /api/games/import/pgn': () => Promise.reject(new TypeError('Failed to fetch')) })
    const user = userEvent.setup()
    renderWithApp(<ImportPgn />)

    await user.click(input())
    await user.paste(PGN)
    await user.click(screen.getByRole('button', { name: m.importPgn.submit }))
    expect(await screen.findByRole('alert')).toHaveTextContent(m.api.network)
  })
})

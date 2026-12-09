import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { m } from '../i18n'
import { useImportStore } from '../store/importStore'
import { fakeApi, json, sse } from '../test/fakeApi'
import { renderWithApp } from '../test/render'
import type { Account, ImportSnapshot } from '../types'
import { ImportAccounts } from './ImportAccounts'

const T = m.importAccounts

function snapshot(state: string, inserted: number, skipped: number): ImportSnapshot {
  return {
    import_id: 'imp-1',
    platform: 'lichess',
    username: 'test-player',
    state,
    phase: 'stream',
    phase_text: '',
    done: inserted + skipped,
    total: null,
    inserted,
    skipped,
    failed: 0,
    started_at: 1_700_000_000,
    finished_at: state === 'done' ? 1_700_000_060 : null,
    error: null,
  }
}

const SAVED: Account = {
  platform: 'lichess',
  username: 'test-player',
  added_at: 1_700_000_000,
  last_import_at: 1_700_000_060,
  fetched_from: null,
  fetched_until: 1_700_000_000,
  games: 5,
}

function lichessInput(): HTMLElement {
  return screen.getByLabelText(T.usernameLabel('Lichess'))
}

describe('ImportAccounts (import by username)', () => {
  beforeEach(() => {
    useImportStore.setState({ byPlatform: {}, autoChecks: {}, outcomes: {}, syncRound: null, clockS: 0 })
  })

  it('confirms re-import and removal inside the saved username row', async () => {
    fakeApi({
      'GET /api/accounts': { accounts: [SAVED] },
      'DELETE /api/accounts/lichess/test-player': () => json({ code: 'busy', message: 'Try again later.' }, 409),
    })
    const user = userEvent.setup()
    renderWithApp(<ImportAccounts />)

    await user.click(await screen.findByText(T.manage))
    const list = screen.getByRole('list', { name: T.saved })
    const row = within(list).getAllByRole('listitem')[0]
    expect(row).toHaveTextContent('test-player')
    expect(within(row).getByRole('button', { name: T.newOnly })).toBeInTheDocument()

    // Re-import from scratch asks once more; Escape keeps the row and returns focus to the button.
    await user.click(within(row).getByRole('button', { name: T.refetch }))
    const refetchGroup = within(row).getByRole('group', { name: /test-player/ })
    expect(refetchGroup).toHaveTextContent(T.refetchConfirm)
    expect(within(refetchGroup).getByRole('button', { name: T.keep })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(within(row).queryByRole('group')).toBeNull()
    expect(within(row).getByRole('button', { name: T.refetch })).toHaveFocus()

    // Removal: confirm, the server refuses, the reason shows in the row.
    await user.click(within(row).getByRole('button', { name: T.remove }))
    await user.click(within(row).getByRole('button', { name: T.removeGo }))
    expect(await within(row).findByRole('alert')).toHaveTextContent('Try again later.')
  })

  it('asks for a username when both fields are empty', async () => {
    const api = fakeApi({ 'GET /api/accounts': { accounts: [] } })
    const user = userEvent.setup()
    renderWithApp(<ImportAccounts />)

    await user.click(await screen.findByRole('button', { name: T.submit }))
    expect(await screen.findByText(T.needUsername)).toBeInTheDocument()
    expect(api.calls('POST /api/imports')).toHaveLength(0)
  })

  it('rejects a malformed username before calling any server', async () => {
    const api = fakeApi({ 'GET /api/accounts': { accounts: [] } })
    const user = userEvent.setup()
    renderWithApp(<ImportAccounts />)

    await user.type(lichessInput(), 'x!')
    await user.click(screen.getByRole('button', { name: T.submit }))
    expect(await screen.findByText(T.usernameHint.lichess)).toBeInTheDocument()
    expect(lichessInput()).toHaveAttribute('aria-invalid', 'true')
    expect(api.calls('POST /api/imports')).toHaveLength(0)
  })

  it('starts an import, follows its progress stream and shows the summary', async () => {
    let saved: Account[] = []
    const api = fakeApi({
      'GET /api/accounts': () => ({ accounts: saved }),
      'POST /api/imports': () => {
        saved = [SAVED]
        return { import_id: 'imp-1', state: 'queued' }
      },
      'GET /api/imports/imp-1/events': () =>
        sse([
          ['snapshot', snapshot('running', 0, 0)],
          ['done', snapshot('done', 5, 2)],
        ]),
    })
    const user = userEvent.setup()
    renderWithApp(<ImportAccounts />)

    await user.type(lichessInput(), ' test-player ')
    await user.click(screen.getByRole('button', { name: T.submit }))

    await waitFor(() => expect(api.calls('POST /api/imports')).toHaveLength(1))
    expect(api.calls('POST /api/imports')[0].body).toEqual({ platform: 'lichess', username: 'test-player' })

    const summary = T.doneCounts(T.done, T.counts(5, 2, 0))
    expect(await screen.findByText(summary)).toBeInTheDocument()
    expect(api.keys()).toContain('GET /api/imports/imp-1/events')
    // The username is saved: the card folds into the summary row with the saved account.
    await waitFor(() => expect(document.querySelector('.import-summary-list')).toHaveTextContent('test-player'))
    expect(useImportStore.getState().byPlatform.lichess?.snapshot?.state).toBe('done')
  })

  it("shows the server's reason when an import cannot start", async () => {
    fakeApi({
      'GET /api/accounts': { accounts: [] },
      'POST /api/imports': () => json({ code: 'bad_username', message: 'No such user.' }, 400),
    })
    const user = userEvent.setup()
    renderWithApp(<ImportAccounts />)

    await user.type(lichessInput(), 'test-player')
    await user.click(screen.getByRole('button', { name: T.submit }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Lichess: No such user.')
    // Nothing started, so the field can be corrected and sent again.
    expect(lichessInput()).not.toHaveAttribute('readonly')
  })
})

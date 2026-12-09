import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { m } from '../i18n'
import { fakeApi, json } from '../test/fakeApi'
import { renderWithApp } from '../test/render'
import GameListPage from './GameListPage'

const EMPTY_FACETS = { time_class: {}, opening_family: {}, color: {}, result: {}, analysis: { done: 0, partial: 0, none: 0 } }

function backend(items: unknown[]) {
  return fakeApi({
    'GET /api/games': { items, next_cursor: null, total_estimate: items.length },
    'GET /api/games/facets': EMPTY_FACETS,
    'GET /api/accounts': { accounts: [] },
    'GET /api/accounts/sync': { accounts: [] },
    'POST /api/accounts/sync': { accounts: [] },
  })
}

describe('GameListPage first run', () => {
  it('shows the welcome with three steps while there are no games', async () => {
    backend([])
    renderWithApp(<GameListPage />)
    const w = m.gameList.welcome
    expect(await screen.findByRole('heading', { level: 1, name: w.title })).toBeInTheDocument()
    const steps = screen.getByRole('list', { name: w.stepsLabel })
    expect(steps.querySelectorAll(':scope > li')).toHaveLength(3)
    expect(screen.getByRole('link', { name: w.step2Link })).toHaveAttribute('href', '/settings')
    // The import card sits in step 1; the filter bar and the empty list are not drawn.
    expect(screen.getByRole('heading', { name: w.step1 })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: m.gameList.title })).toBeNull()
  })

  it('shows the list instead once there is a game', async () => {
    backend([
      {
        id: 'g1',
        source: 'lichess',
        url: null,
        end_time: 1_700_000_000,
        time_class: 'blitz',
        rated: true,
        white: { name: 'me', rating: 1000 },
        black: { name: 'rival', rating: 1010 },
        my_color: 'white',
        result: 'win',
        termination: 'resign',
        eco: null,
        opening_family: null,
        opening_name: null,
        plies: 40,
        analyzable: true,
        analysis: { state: 'none', done: 0, total: 40, job_id: null },
      },
    ])
    renderWithApp(<GameListPage />)
    expect(await screen.findByRole('heading', { level: 1, name: m.gameList.title })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: m.gameList.welcome.title })).toBeNull()
    expect(await screen.findAllByText('rival')).not.toHaveLength(0)

    // One column (no matchMedia here): two folded rows — filters and imports — then the table.
    const filters = screen.getByRole('heading', { name: m.gameList.filters }).closest('details')!
    expect(filters).toHaveClass('list-tools')
    expect(filters).not.toHaveAttribute('open')
    expect(within(filters).getByLabelText(m.gameList.searchLabel)).toHaveAttribute('type', 'search')
    expect(within(filters).getByRole('group', { name: m.gameList.filterResult })).toBeInTheDocument()
    expect(screen.getByText(m.gameList.importTitle).closest('details')).toHaveClass('list-tools')

    const table = screen.getByRole('table', { name: m.gameList.tableCaption })
    const row = within(table).getAllByRole('row')[1]
    expect(within(row).getByRole('link', { name: 'rival' })).toHaveAttribute('href', '/games/g1')
    expect(row).toHaveTextContent(m.gameList.status.none)
    expect(row.querySelector('.result-pill')).toHaveAttribute('data-result', 'win')
    expect(screen.getByText(m.gameList.end)).toBeInTheDocument()
  })

  it('shows each side’s accuracy for analysed games and no number otherwise', async () => {
    const base = {
      source: 'lichess',
      url: null,
      end_time: 1_700_000_000,
      time_class: 'blitz',
      rated: true,
      result: 'win',
      termination: 'resign',
      eco: null,
      opening_family: null,
      opening_name: null,
      plies: 40,
      analyzable: true,
    }
    const done = { state: 'done', done: 40, total: 40, job_id: null }
    backend([
      {
        ...base,
        id: 'mine',
        white: { name: 'rival', rating: 1010 },
        black: { name: 'me', rating: 1000 },
        my_color: 'black',
        analysis: { ...done, accuracy: { white: 71.26, black: 86.6 } },
      },
      {
        ...base,
        id: 'other',
        white: { name: 'Anna', rating: 1500 },
        black: { name: 'Ben', rating: 1400 },
        my_color: null,
        analysis: { ...done, accuracy: { white: 90.4, black: null } },
      },
      {
        ...base,
        id: 'partial',
        white: { name: 'me', rating: 1000 },
        black: { name: 'third', rating: 1000 },
        my_color: 'white',
        analysis: { state: 'running', done: 12, total: 40, job_id: null, accuracy: null },
      },
    ])
    renderWithApp(<GameListPage />)
    const t = m.gameList.status
    const table = await screen.findByRole('table', { name: m.gameList.tableCaption })
    const [, mine, other, partial] = within(table).getAllByRole('row')

    // Black is mine: my accuracy first, rounded; the opponent's beside it. No ??/? counts.
    expect(within(mine).getByText(t.accuracyMine('87%'))).toHaveClass('chip')
    expect(within(mine).getByText(t.accuracyOpponent('71%'))).toBeInTheDocument()
    expect(mine.querySelector('.badge-blunder')).toBeNull()
    // Someone else's game: White then Black; a side without counted moves is "—", not 0.
    expect(within(other).getByText(t.accuracyWhite('90%'))).toBeInTheDocument()
    expect(within(other).getByText(t.accuracyBlack('—'))).toBeInTheDocument()
    // Not fully analysed: the state, no percentage.
    expect(partial).not.toHaveTextContent('%')
    expect(partial).toHaveTextContent(t.stalled)
  })

  it('says why the list failed', async () => {
    fakeApi({
      'GET /api/games': () => json({ code: 'boom', message: '목록을 못 읽었어요.' }, 500),
      'GET /api/games/facets': EMPTY_FACETS,
      'GET /api/accounts': { accounts: [] },
      'GET /api/accounts/sync': { accounts: [] },
      'POST /api/accounts/sync': { accounts: [] },
    })
    renderWithApp(<GameListPage />)
    expect(await screen.findByRole('alert')).toHaveTextContent('목록을 못 읽었어요.')
  })
})

/** /dev tabs: results stay tied to the request they answer. All network goes through `fakeApi`. */

import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { START_FEN } from '../lib/chess'
import { fakeApi, json } from '../test/fakeApi'
import EngineLabTab from './EngineLabTab'
import FactSheetTab from './FactSheetTab'
import PromptLabTab from './PromptLabTab'

const SEARCH = {
  pos_key: 'k',
  engine_id: 'sf-000000000000/T1',
  budget: 'lab',
  depth: 12,
  nodes: 800_000,
  time_ms: 500,
  exact: true,
  cached: false,
  multipv: [{ rank: 1, uci: 'e1g1', san: 'O-O', cp: 30, score: 0.3, mate: null, pv_uci: ['e1g1'], pv_san: ['O-O'] }],
}

describe('EngineLabTab', () => {
  it('hides a result once the FEN changes, so its arrows never land on another position', async () => {
    fakeApi({ 'POST /api/dev/engine/search': SEARCH })
    const user = userEvent.setup()
    render(<EngineLabTab />)

    await user.click(screen.getByRole('button', { name: 'A only' }))
    expect(await screen.findByText('A MultiPV')).toBeInTheDocument()

    const fen = screen.getByDisplayValue(/^r1bqk2r\//)
    fireEvent.change(fen, { target: { value: START_FEN } })
    expect(screen.queryByText('A MultiPV')).toBeNull()
    expect(screen.getByText(/Not run yet/)).toBeInTheDocument()
  })
})

describe('PromptLabTab', () => {
  it('labels provider and model "(default)" when neither the form nor the server names them', async () => {
    fakeApi({ 'POST /api/dev/llm/probe': { text: 'hi' } })
    const user = userEvent.setup()
    render(<PromptLabTab />)

    await user.click(screen.getByRole('button', { name: 'Call' }))
    await waitFor(() => expect(screen.getAllByText('(default)')).toHaveLength(2))
  })
})

describe('FactSheetTab', () => {
  it('drops the previous sheet when the next request fails', async () => {
    let calls = 0
    fakeApi({
      'GET /api/dev/factsheet': () => {
        calls += 1
        if (calls > 1) return json({ code: 'engine_down', message: 'engine down' }, 503)
        return {
          factsheet: {
            context: { fen: START_FEN, my_color: 'white' },
            engine: { multipv: [], played: null, judgement: null },
          },
          lint: { ok: true, issues: [] },
        }
      },
    })
    const user = userEvent.setup()
    render(<FactSheetTab />)

    await user.click(screen.getByRole('button', { name: 'Get fact sheet' }))
    expect(await screen.findByText('Linter')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Get fact sheet' }))
    expect((await screen.findAllByText(/engine down/)).length).toBeGreaterThan(0)
    expect(screen.queryByText('Linter')).toBeNull()
  })

  it('shows the detail of a server lint issue', async () => {
    fakeApi({
      'GET /api/dev/factsheet': {
        factsheet: {
          context: { fen: START_FEN, my_color: 'white' },
          engine: { multipv: [], played: null, judgement: null },
        },
        lint: { ok: false, issues: [{ kind: 'schema', detail: 'The schema is not factsheet/v1' }] },
      },
    })
    const user = userEvent.setup()
    render(<FactSheetTab />)

    await user.click(screen.getByRole('button', { name: 'Get fact sheet' }))
    expect(await screen.findByText('server · schema')).toBeInTheDocument()
    expect(screen.getByText('The schema is not factsheet/v1')).toBeInTheDocument()
  })
})

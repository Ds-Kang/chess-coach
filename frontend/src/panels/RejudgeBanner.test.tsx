import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { m } from '../i18n'
import { fakeApi, json } from '../test/fakeApi'
import { renderWithApp } from '../test/render'
import type { GameAnalysisProgress, JudgeEngine } from '../types'
import { RejudgeBanner } from './RejudgeBanner'

const copy = m.review.rejudge

const OLD = { engine_id: 'sf-old/T1', name: 'Old Fish 1' }
const NOW = { engine_id: 'sf-new/T1', name: 'Stockfish 17', fallback: false }

function engine(change: Partial<JudgeEngine> = {}): JudgeEngine {
  return { judged_by: OLD, running: NOW, other_plies: 7, differs: true, can_rejudge: true, declined: false, ...change }
}

const DONE: GameAnalysisProgress = { state: 'done', done: 7, total: 7, job_id: null }

function show(judgeEngine: JudgeEngine | undefined, analysis: GameAnalysisProgress = DONE, judgedPlies = 7) {
  return renderWithApp(
    <RejudgeBanner gameId="g1" engine={judgeEngine} analysis={analysis} judgedPlies={judgedPlies} />,
  )
}

function banner(): HTMLElement | null {
  return screen.queryByRole('region', { name: copy.label })
}

describe('RejudgeBanner', () => {
  it('asks only when another engine judged the shown moves', () => {
    fakeApi({})
    show(engine())
    expect(banner()).toHaveTextContent(copy.question('Old Fish 1', false))
    expect(screen.getByRole('button', { name: copy.accept })).toBeInTheDocument()

    for (const quiet of [
      engine({ differs: false, other_plies: 0, judged_by: NOW }),
      engine({ judged_by: null, differs: false, other_plies: 0 }),
      engine({ declined: true }),
      engine({ can_rejudge: false }),
      // The bundled engine stands in for a custom one that did not start: not the engine the user chose.
      engine({ running: { ...NOW, fallback: true } }),
      undefined,
    ]) {
      cleanup()
      show(quiet)
      expect(banner()).toBeNull()
    }
  })

  it('says when only some moves are old and leaves out a name shared with the running engine', () => {
    fakeApi({})
    show(engine({ judged_by: { engine_id: 'sf-other/T1/H128', name: 'Stockfish 17' }, other_plies: 3 }))
    const sentence = screen.getByText(copy.question(null, true))
    // The ids are on the sentence only, not on the buttons.
    expect(sentence).toHaveAttribute('title', copy.engineIds('sf-other/T1/H128', NOW.engine_id))
    expect(banner()).not.toHaveAttribute('title')
  })

  it('accept starts the base pass', async () => {
    const api = fakeApi({ 'POST /api/games/g1/jobs': { job_id: 'job_1' } })
    const user = userEvent.setup()
    show(engine())

    await user.click(screen.getByRole('button', { name: copy.accept }))
    await waitFor(() => expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(1))
    expect(api.calls('POST /api/games/g1/jobs')[0].body).toEqual({ budget: 'base' })
    expect(api.calls('POST /api/games/g1/judge-engine/decline')).toHaveLength(0)
  })

  it('shows the running pass instead of the question', () => {
    fakeApi({})
    show(engine(), { state: 'running', done: 2, total: 7, job_id: 'job_1' })
    expect(banner()).toHaveTextContent(copy.running)
    expect(screen.getByText(copy.running).closest('[aria-live="polite"]')).not.toBeNull()
    expect(screen.queryByRole('button', { name: copy.accept })).toBeNull()
  })

  it('decline hides the offer and stores it on the server', async () => {
    const api = fakeApi({
      'POST /api/games/g1/judge-engine/decline': { game_id: 'g1', engine_id: NOW.engine_id, declined: true },
    })
    const user = userEvent.setup()
    show(engine())

    await user.click(screen.getByRole('button', { name: copy.decline }))
    expect(banner()).toBeNull()
    await waitFor(() => expect(api.calls('POST /api/games/g1/judge-engine/decline')).toHaveLength(1))
    expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(0)
  })

  it('says so when the decline could not be stored', async () => {
    fakeApi({ 'POST /api/games/g1/judge-engine/decline': () => json({ code: 'engine_unavailable' }, 503) })
    const user = userEvent.setup()
    show(engine())

    await user.click(screen.getByRole('button', { name: copy.decline }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(copy.declineFailed)
    // Inside the region that was mounted from the start, so it is announced.
    expect(alert.closest('[aria-live="polite"]')).not.toBeNull()
    expect(banner()).toBeNull()
  })
})

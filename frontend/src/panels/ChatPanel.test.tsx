/**
 * The coach chat. The LLM stream is faked (`sse`), so nothing reaches a model: the test checks that the panel sends
 * only on a user action, renders the stream in order and keeps the partial answer when the stream breaks.
 */

import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { fakeApi, sse, type FakeRequest } from '../test/fakeApi'
import { ChatPanel } from './ChatPanel'

const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
const WHY = '왜 나빴어요?'
const WHAT = '뭘 뒀어야 했어요?'

const FULL_ANSWER: [string, unknown][] = [
  ['open', { message_id: 'm1' }],
  ['factsheet', { context: { mover_is_viewer: true } }],
  ['template', { text: 'Summary from the engine.' }],
  ['status', { phase: 'llm', note: 'Asking the coach', expect_ms: 5000 }],
  ['thinking', { chars: 0, deltas: 3, elapsed_s: 1 }],
  ['delta', { text: 'Play ' }],
  ['delta', { text: 'Nf3 instead.' }],
  ['verification', { ok: true, issues: [] }],
  ['done', { latency: { ttft_ms: 10, total_ms: 20 }, chunks: 2 }],
]

function chatBackend(answer: (request: FakeRequest) => Response | Promise<Response> = () => sse(FULL_ANSWER)) {
  return fakeApi({
    'POST /api/chat/sessions': { session_id: 's1' },
    'POST /api/chat/sessions/s1/messages': answer,
  })
}

function renderChat(props: Partial<Parameters<typeof ChatPanel>[0]> = {}) {
  return render(<ChatPanel gameId="game-1" ply={12} line="" fen={START_FEN} {...props} />)
}

describe('ChatPanel', () => {
  it('starts with a hint, the question chips and the input', () => {
    fakeApi({})
    renderChat()
    const panel = screen.getByRole('region', { name: '코치' })
    expect(panel.querySelector('.empty-state')).toHaveTextContent('이 수에 대해 물어보세요.')
    expect(screen.getByRole('group', { name: '자주 묻는 질문' }).querySelectorAll('button')).toHaveLength(3)
    expect(screen.getByRole('button', { name: '보내기' })).toBeDisabled()
  })

  it('sends nothing until the user asks', () => {
    const api = chatBackend()
    renderChat()
    expect(screen.getByRole('button', { name: WHY })).toBeEnabled()
    expect(api.fetch).not.toHaveBeenCalled()
  })

  it('a question chip opens a session, sends that question and renders the streamed answer', async () => {
    const api = chatBackend()
    const onFactSheet = vi.fn()
    const onPlaySan = vi.fn()
    const user = userEvent.setup()
    renderChat({ onFactSheet, onPlaySan })

    await user.click(screen.getByRole('button', { name: WHY }))

    expect(await screen.findByText('Summary from the engine.')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('log')).toHaveTextContent('Play Nf3 instead.'))
    expect(api.calls('POST /api/chat/sessions')[0].body).toEqual({ game_id: 'game-1', ply: 12, line: '' })
    expect(api.calls('POST /api/chat/sessions/s1/messages')[0].body).toEqual({ text: WHY })
    // The question shows as the user's turn, and the fact sheet reached the board for the asked spot.
    expect(screen.getByRole('log')).toHaveTextContent(WHY)
    expect(onFactSheet).toHaveBeenCalledWith({ context: { mover_is_viewer: true } }, 12, '')

    // A legal move in the answer becomes a chip that plays it on the board once verified.
    const chip = await screen.findByRole('button', { name: 'Nf3' })
    await waitFor(() => expect(chip).not.toHaveAttribute('aria-disabled'))
    await user.click(chip)
    expect(onPlaySan).toHaveBeenCalledWith('Nf3')

    // A passed check is a plain label, not a chip with details.
    expect(screen.getByText('✓ 확인했어요')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /확인했어요/ })).not.toBeInTheDocument()
  })

  it('reuses the session for the next question and keeps the typed draft when a chip is used', async () => {
    const api = chatBackend()
    const user = userEvent.setup()
    renderChat()

    const input = screen.getByLabelText('코치에게 물어볼 말')
    await user.type(input, 'my own draft')
    await user.click(screen.getByRole('button', { name: WHY }))
    await waitFor(() => expect(screen.getByRole('button', { name: WHAT })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: WHAT }))

    await waitFor(() => expect(api.calls('POST /api/chat/sessions/s1/messages')).toHaveLength(2))
    expect(api.calls('POST /api/chat/sessions')).toHaveLength(1)
    expect(api.calls('POST /api/chat/sessions/s1/messages')[1].body).toEqual({ text: WHAT })
    expect(input).toHaveValue('my own draft')
  })

  it('sends a typed question with Enter and clears the field', async () => {
    const api = chatBackend()
    const user = userEvent.setup()
    renderChat()

    const input = screen.getByLabelText('코치에게 물어볼 말')
    await user.type(input, 'Is Bc4 better?{Enter}')
    await waitFor(() => expect(api.calls('POST /api/chat/sessions/s1/messages')).toHaveLength(1))
    expect(api.calls('POST /api/chat/sessions/s1/messages')[0].body).toEqual({ text: 'Is Bc4 better?' })
    expect(input).toHaveValue('')
  })

  it('disables the chips while an answer is on its way', async () => {
    let release: (response: Response) => void = () => {}
    chatBackend(() => new Promise<Response>((resolve) => (release = resolve)))
    const user = userEvent.setup()
    renderChat()

    await user.click(screen.getByRole('button', { name: WHY }))
    await waitFor(() => expect(screen.getByRole('button', { name: WHAT })).toBeDisabled())
    expect(screen.getByRole('status')).toHaveTextContent('코치에게 물어보는 중…')
    // The wait block: a decorative bar up to the expected time and the stage + elapsed seconds beside it.
    const wait = screen.getByTestId('chat-wait')
    expect(wait).toHaveAttribute('aria-hidden', 'true')
    expect(wait.querySelector('.progress > .progress-bar')).not.toHaveAttribute('role')
    expect(wait.querySelector('.progress-label')).toHaveTextContent('코치에게 물어보는 중이에요')
    expect(screen.getByRole('log')).toHaveTextContent(WHY)

    release(sse(FULL_ANSWER))
    await waitFor(() => expect(screen.getByRole('button', { name: WHAT })).toBeEnabled())
  })

  it('keeps the partial answer when the stream breaks and offers to send again', async () => {
    let attempt = 0
    const api = chatBackend(() => {
      attempt += 1
      // The first stream closes without `done`; the second one is complete.
      return attempt === 1 ? sse(FULL_ANSWER.slice(0, 6)) : sse(FULL_ANSWER)
    })
    const user = userEvent.setup()
    renderChat()

    await user.click(screen.getByRole('button', { name: WHY }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('연결이 끊겼어요.')
    expect(screen.getByRole('log')).toHaveTextContent('Play')

    // Sending again re-asks the failed question; a draft typed meanwhile stays.
    const input = screen.getByLabelText('코치에게 물어볼 말')
    await user.type(input, 'my own draft')
    await user.click(screen.getByRole('button', { name: '다시 보내기' }))
    await waitFor(() => expect(api.calls('POST /api/chat/sessions/s1/messages')).toHaveLength(2))
    expect(api.calls('POST /api/chat/sessions/s1/messages')[1].body).toEqual({ text: WHY })
    expect(input).toHaveValue('my own draft')
  })

  it('shows why the session could not be opened', async () => {
    fakeApi({
      'POST /api/chat/sessions': () =>
        new Response(JSON.stringify({ code: 'no_game', message: 'That game is gone.' }), { status: 404 }),
    })
    const user = userEvent.setup()
    renderChat()

    await user.click(screen.getByRole('button', { name: WHY }))
    await waitFor(() => expect(screen.getAllByRole('alert').map((a) => a.textContent).join(' ')).toContain('That game is gone.'))
  })
})

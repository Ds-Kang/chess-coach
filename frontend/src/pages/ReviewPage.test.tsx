import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { m } from '../i18n'
import { useBoardKeys } from '../lib/boardKeys'
import { useGameStore } from '../store/gameStore'
import { useUiStore } from '../store/uiStore'
import { fakeApi, json, sse, type Route as FakeRoute } from '../test/fakeApi'
import ReviewPage from './ReviewPage'

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
const AFTER_E4 = 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1'
const AFTER_E5 = 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2'

function game(analyzable: boolean) {
  return {
    id: 'g1',
    source: 'lichess',
    url: null,
    end_time: null,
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
    analyzable,
    analysis: { state: 'none', done: 0, total: 2, job_id: null },
    start_fen: START,
    facts: null,
    plies: [
      { ply: 1, san: 'e4', uci: 'e2e4', fen_after: AFTER_E4, clock_s: 60, spent_s: 1, side: 'white' },
      { ply: 2, san: 'e5', uci: 'e7e5', fen_after: AFTER_E5, clock_s: 60, spent_s: 1, side: 'black' },
    ],
  }
}

/** A job stream that stays at "1 of 2 positions" (it closes without `done`, so the screen keeps the progress). */
const halfWay = () =>
  sse([
    ['snapshot', { state: 'running', done: 0, total: 2, started_at: 1, eta_s: null }],
    ['progress', { done: 1, total: 2, ply: 1, seconds: 0.5, eta_s: null }],
  ])

function backend(analyzable: boolean, extra: Record<string, FakeRoute> = {}) {
  return fakeApi({
    'GET /api/games/g1': game(analyzable),
    'POST /api/games/g1/jobs': { job_id: 'job_1' },
    'GET /api/jobs/job_1/events': halfWay,
    'GET /api/games/g1/judgements': [],
    'GET /api/games/g1/mainline-evals': { game_id: 'g1', color: 'white', budget: 'base', total: 2, points: [] },
    'POST /api/games/g1/prewarm': { state: 'queued' },
    'GET /api/games/g1/factsheet': () => json({ code: 'engine_unavailable', message: '엔진이 아직 준비 중이에요.' }, 503),
    'GET /api/positions/stream': () =>
      sse([['error', { code: 'engine_unavailable', message: '엔진이 아직 준비 중이에요.' }]]),
    ...extra,
  })
}

function renderReview(extra?: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } })
  return render(
    <QueryClientProvider client={client}>
      {extra}
      <MemoryRouter initialEntries={['/games/g1']}>
        <Routes>
          <Route path="/games/:gameId" element={<ReviewPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => {
  useGameStore.getState().reset()
  vi.unstubAllGlobals()
})

describe('ReviewPage layout', () => {
  it('draws the header, board controls, panels and the engine error with a retry', async () => {
    backend(true)
    renderReview()

    expect(await screen.findByRole('heading', { level: 1, name: /vs rival/ })).toBeInTheDocument()
    // Under the board only the navigation row and the settings gear; its popover starts closed.
    const board = document.querySelector('.review-stage') as HTMLElement
    expect(within(board).getByRole('button', { name: '보드 설정' })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('button', { name: '흐린 화살표 보기' })).toBeNull()
    expect(screen.queryByRole('group', { name: '설명하는 수순 단계' })).toBeNull()
    // The eval help lives in the closed popover only.
    expect(within(board).getByText(/평가는 폰 1/)).not.toBeVisible()
    const graph = screen.getByRole('region', { name: '평가 그래프' })
    expect(within(graph).getByRole('slider', { name: '평가 그래프에서 수 고르기' })).toBeInTheDocument()
    expect(await within(graph).findByRole('progressbar', { name: '분석 진행률' })).toBeInTheDocument()

    // Panels, each named by its title; the full analysis has no panel of its own.
    const moves = screen.getByRole('region', { name: '기보' })
    expect(within(moves).getByRole('group', { name: '기보 보기' })).toBeInTheDocument()
    expect(within(moves).getByRole('button', { name: '시작 포지션' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: '대신 둔 수' })).toHaveTextContent('보드에서 다른 수를 둬 보면')
    expect(screen.queryByRole('region', { name: '전체 분석' })).toBeNull()
    expect(screen.getByRole('region', { name: '코치' })).toBeInTheDocument()
    // The free facts are one strip over the board column, not a block in the fact panel.
    const strip = within(board).getByRole('group', { name: '이 포지션' })
    expect(within(strip).getByText('시작 포지션')).toBeInTheDocument()
    expect(strip.parentElement).toHaveClass('board-row-strip')
    expect(precedes(strip, board.querySelector('.board-frame')!)).toBe(true)
    expect(screen.queryByRole('region', { name: '사실' })).toBeNull()

    // The analysis stream failed: one alert under the board with "analyse again".
    const retry = await screen.findByRole('button', { name: '다시 분석' })
    expect(retry.closest('[role="alert"]')).toHaveTextContent('엔진이 아직 준비 중이에요.')
    // The fact sheet failed too: its reason sits in the summary.
    expect(await screen.findByRole('region', { name: '이 수 요약' })).toHaveTextContent('엔진이 아직 준비 중이에요.')
  })

  it('folds the engine and coach for a game that cannot be analysed', async () => {
    const api = backend(false)
    renderReview()
    expect(await screen.findByRole('heading', { level: 1, name: /vs rival/ })).toBeInTheDocument()
    const note = '표준 체스가 아닌 게임(체스960 등)이라 엔진 분석·판정·코치를 쓸 수 없어요. 기보만 볼 수 있어요.'
    expect(screen.getByRole('region', { name: '코치' })).toHaveTextContent(note)
    expect(screen.queryByRole('button', { name: '분석하기' })).toBeNull()
    expect(screen.queryByRole('progressbar', { name: '분석 진행률' })).toBeNull()
    expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(0)
  })
})

describe('ReviewPage full analysis', () => {
  it('starts the missing analysis once on open and shows its progress by the graph', async () => {
    const api = backend(true)
    renderReview()

    const graph = await screen.findByRole('region', { name: '평가 그래프' })
    expect(await within(graph).findByText(/1 \/ 2 포지션/)).toBeInTheDocument()
    expect(within(graph).getByText(/이 판을 분석하고 있어요/)).toBeInTheDocument()
    expect(within(graph).getByRole('progressbar', { name: '분석 진행률' })).toHaveAttribute('aria-valuenow', '1')
    expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(1)
    expect(api.calls('POST /api/games/g1/jobs')[0].body).toEqual({ budget: 'base', auto: true })
    // The start refetches the detail; the refetched (still unanalysed) detail does not start a second pass.
    await waitFor(() => expect(api.calls('GET /api/games/g1').length).toBeGreaterThan(1))
    expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(1)
    expect(screen.queryByRole('button', { name: '분석하기' })).toBeNull()
  })

  it('follows a job that is already running instead of starting one', async () => {
    const api = backend(true, {
      'GET /api/games/g1': { ...game(true), analysis: { state: 'running', done: 1, total: 2, job_id: 'job_1' } },
    })
    renderReview()

    const graph = await screen.findByRole('region', { name: '평가 그래프' })
    expect(await within(graph).findByText(/1 \/ 2 포지션/)).toBeInTheDocument()
    await waitFor(() => expect(api.calls('GET /api/jobs/job_1/events').length).toBeGreaterThan(0))
    expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(0)
  })

  it('refreshes the judgements when the pass ends', async () => {
    const api = backend(true, {
      'GET /api/jobs/job_1/events': () =>
        sse([
          ['snapshot', { state: 'running', done: 0, total: 2, started_at: 1, eta_s: null }],
          ['done', { state: 'done', done: 2, total: 2, elapsed_s: 1 }],
        ]),
    })
    renderReview()

    await waitFor(() => expect(api.calls('GET /api/games/g1/judgements').length).toBeGreaterThan(1))
    expect(screen.queryByRole('progressbar', { name: '분석 진행률' })).toBeNull()
    expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(1)
  })

  it('shows a failed start with a retry that starts the pass', async () => {
    let attempts = 0
    const api = backend(true, {
      'POST /api/games/g1/jobs': () => {
        attempts += 1
        return attempts === 1
          ? json({ code: 'jobs_unavailable', message: '분석 엔진을 쓸 수 없어요.' }, 503)
          : { job_id: 'job_1' }
      },
    })
    const user = userEvent.setup()
    renderReview()

    const graph = await screen.findByRole('region', { name: '평가 그래프' })
    const alert = await within(graph).findByRole('alert')
    expect(alert).toHaveTextContent('분석 엔진을 쓸 수 없어요.')
    await user.click(within(alert).getByRole('button', { name: '다시 시작' }))

    expect(await within(graph).findByRole('progressbar', { name: '분석 진행률' })).toBeInTheDocument()
    expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(2)
    expect(api.calls('POST /api/games/g1/jobs')[1].body).toEqual({ budget: 'base' })
  })

  it('leaves a game another engine judged to the re-judge offer', async () => {
    const api = backend(true, {
      'GET /api/games/g1': {
        ...judgedDetail(),
        analysis: { state: 'running', done: 1, total: 2, job_id: null },
      },
    })
    renderReview()

    expect(await screen.findByRole('region', { name: OFFER })).toBeInTheDocument()
    expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(0)
    expect(screen.queryByRole('button', { name: '이어서 분석하기' })).toBeNull()
  })

  it('offers to finish a partial analysis the user chose to keep', async () => {
    const api = backend(true, {
      'GET /api/games/g1': {
        ...judgedDetail({ declined: true }),
        analysis: { state: 'running', done: 1, total: 2, job_id: null },
      },
    })
    const user = userEvent.setup()
    renderReview()

    const graph = await screen.findByRole('region', { name: '평가 그래프' })
    await user.click(await within(graph).findByRole('button', { name: '이어서 분석하기' }))
    await waitFor(() => expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(1))
    expect(api.calls('POST /api/games/g1/jobs')[0].body).toEqual({ budget: 'base' })
  })
})

function BoardKeys() {
  useBoardKeys()
  return null
}

describe('ReviewPage board settings', () => {
  it('opens the gear popover with flip, faint arrows and the help, and closes on Escape', async () => {
    backend(true)
    const user = userEvent.setup()
    renderReview(<BoardKeys />)
    const gear = await screen.findByRole('button', { name: '보드 설정' })

    await user.click(gear)
    expect(gear).toHaveAttribute('aria-expanded', 'true')
    const dialog = screen.getByRole('dialog', { name: '보드 설정' })
    expect(dialog).toHaveTextContent('평가는 폰 1')
    expect(dialog).toHaveTextContent('흐린 화살표는')

    const ghosts = within(dialog).getByRole('button', { name: '흐린 화살표 보기' })
    const shown = useUiStore.getState().showGhosts
    await user.click(ghosts)
    expect(useUiStore.getState().showGhosts).toBe(!shown)
    expect(ghosts).toHaveAttribute('aria-pressed', String(!shown))

    const side = useUiStore.getState().orientation
    await user.click(within(dialog).getByRole('button', { name: '보드 뒤집기 (f)' }))
    expect(useUiStore.getState().orientation).not.toBe(side)

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: '보드 설정' })).toBeNull()
    expect(gear).toHaveFocus()

    // The shortcut still flips with the popover closed.
    await user.keyboard('f')
    expect(useUiStore.getState().orientation).toBe(side)
  })

  it('closes when the press lands outside it', async () => {
    backend(true)
    const user = userEvent.setup()
    renderReview()
    await user.click(await screen.findByRole('button', { name: '보드 설정' }))
    expect(screen.getByRole('dialog', { name: '보드 설정' })).toBeInTheDocument()
    await user.click(screen.getByRole('heading', { level: 1, name: /vs rival/ }))
    expect(screen.queryByRole('dialog', { name: '보드 설정' })).toBeNull()
  })
})

/**
 * A `matchMedia` stand-in for a window `width` px wide that prefers reduced motion (react-chessboard cannot animate in
 * jsdom); `resize` moves it and notifies the listeners.
 */
function stubWidth(width: number) {
  const listeners = new Set<() => void>()
  const matches = (query: string) => {
    if (query.includes('prefers-reduced-motion')) return true
    const min = /min-width:\s*(\d+)px/.exec(query)
    const max = /max-width:\s*(\d+)px/.exec(query)
    return (!min || width >= Number(min[1])) && (!max || width <= Number(max[1]))
  }
  vi.stubGlobal('matchMedia', (query: string) => ({
    get matches() {
      return matches(query)
    },
    media: query,
    addEventListener: (_type: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_type: string, fn: () => void) => listeners.delete(fn),
  }))
  return {
    resize(next: number) {
      width = next
      act(() => listeners.forEach((fn) => fn()))
    },
  }
}

/** True if `a` comes before `b` in document order. */
const precedes = (a: Element, b: Element) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)

const JUDGED = [
  { ply: 1, drop: 1.5, label: 'mistake', near_threshold: false, played_rank: 3 },
  { ply: 2, drop: 0, label: 'ok', near_threshold: false, played_rank: 1 },
]

describe('ReviewPage columns', () => {
  it('puts facts and coach on the left, the board alone in the centre, and info, graph and moves on the right', async () => {
    stubWidth(1280)
    backend(true, { 'GET /api/games/g1/judgements': JUDGED })
    renderReview()

    const heading = await screen.findByRole('heading', { level: 1, name: /vs rival/ })
    const left = document.querySelector('.review-col-left') as HTMLElement
    const centre = document.querySelector('.review-board') as HTMLElement
    const right = document.querySelector('.review-col-right') as HTMLElement

    const facts = await within(left).findByRole('region', { name: m.review.facts.summaryTitle })
    expect(within(left).getByRole('region', { name: '코치' })).toBeInTheDocument()
    // The fact summary keeps its name for screen readers but draws no title row.
    expect(within(facts).getByRole('heading', { name: m.review.facts.summaryTitle })).toHaveClass('visually-hidden')
    expect(facts.querySelector('.panel-header')).toBeNull()

    // The game header is one title row above all three columns, outside each of them.
    const layout = document.querySelector('.review-layout') as HTMLElement
    expect(layout).not.toContainElement(heading)
    expect(precedes(heading, layout)).toBe(true)
    expect(await within(right).findByRole('heading', { name: /내 수/ })).toBeInTheDocument()
    const graph = within(right).getByRole('region', { name: '평가 그래프' })
    const moves = within(right).getByRole('region', { name: '기보' })
    // The graph sits directly above the move list.
    expect(graph.nextElementSibling).toBe(moves)

    expect(within(centre).queryByRole('region', { name: '평가 그래프' })).toBeNull()
    expect(within(centre).queryByRole('region', { name: m.review.facts.summaryTitle })).toBeNull()
    expect(within(centre).getByRole('group', { name: '이 포지션' })).toBeInTheDocument()
    expect(within(centre).getByRole('group', { name: '게임 수 넘기기' })).toBeInTheDocument()
    // Tab order follows the columns: left, centre, right.
    expect(precedes(left, centre) && precedes(centre, right)).toBe(true)
  })

  it('keeps the board first below three columns and never remounts the moves or the coach', async () => {
    const view = stubWidth(1280)
    backend(true)
    renderReview()
    const heading = await screen.findByRole('heading', { level: 1, name: /vs rival/ })
    const coach = screen.getByRole('region', { name: '코치' })
    const moves = screen.getByRole('region', { name: '기보' })

    view.resize(1100)
    expect(screen.getByRole('region', { name: '코치' })).toBe(coach)
    expect(screen.getByRole('region', { name: '기보' })).toBe(moves)
    expect(screen.getByRole('heading', { level: 1 })).toBe(heading)
    const facts = await screen.findByRole('region', { name: m.review.facts.summaryTitle })
    const board = document.querySelector('.review-board') as HTMLElement
    const graph = screen.getByRole('region', { name: '평가 그래프' })
    // Header, board, then summary/facts, then graph and moves, then the coach.
    expect(precedes(heading, board)).toBe(true)
    expect(precedes(board, facts) && precedes(facts, graph) && precedes(moves, coach)).toBe(true)
    expect(graph.nextElementSibling).toBe(moves)
  })
})

describe('ReviewPage position strip', () => {
  it('follows the move shown, with the clock on game moves only', async () => {
    stubWidth(1280)
    backend(true, { 'GET /api/games/g1/judgements': JUDGED })
    const user = userEvent.setup()
    renderReview()

    const strip = await screen.findByRole('group', { name: '이 포지션' })
    expect(strip).not.toHaveTextContent('남은 시간')
    await user.click(screen.getByRole('button', { name: '다음 수' }))
    expect(strip).toHaveTextContent('직전 수 1. e4')
    expect(within(strip).getByText('실수')).toBeInTheDocument()
    expect(strip).toHaveTextContent('남은 시간 1:00')

    // A variation move has no clock record.
    act(() => {
      useGameStore.getState().playMove('d7d5')
    })
    expect(strip).toHaveTextContent('1... d5')
    expect(strip).not.toHaveTextContent('남은 시간')
  })

  it('rides with the pinned board on a phone and leaves the details tab a plain note', async () => {
    stubWidth(390)
    backend(true)
    renderReview()

    const pinned = (await screen.findByRole('group', { name: '이 포지션' })).closest('.review-sticky-board')
    expect(pinned).not.toBeNull()
    expect(within(pinned as HTMLElement).getByText('시작 포지션')).toBeInTheDocument()
    expect(await screen.findByRole('region', { name: '사실' })).toHaveTextContent('여기서 더 볼 내용은 없어요.')
  })
})

describe('ReviewPage navigation row', () => {
  it('holds the move and mistake buttons in one row, and the mistake jump moves the board', async () => {
    stubWidth(1100)
    backend(true, { 'GET /api/games/g1/judgements': JUDGED })
    const user = userEvent.setup()
    renderReview()

    const first = await screen.findByRole('button', { name: '첫 실수로' })
    const row = first.closest('.game-nav-row') as HTMLElement
    for (const name of ['이전 실수', '처음 포지션으로', '이전 수', '다음 수', '마지막 수로']) {
      expect(within(row).getByRole('button', { name })).toBeInTheDocument()
    }
    // The move buttons keep a tooltip for when a narrow row shows only their icons.
    for (const name of ['처음 포지션으로', '이전 수', '다음 수', '마지막 수로']) {
      expect(within(row).getByRole('button', { name })).toHaveAttribute('title', name)
    }
    // The gear is the next item of the same flex row, inside the size container that narrows the row.
    const gear = screen.getByRole('button', { name: '보드 설정' })
    const toolbar = row.parentElement as HTMLElement
    expect(toolbar).toHaveClass('board-toolbar-row')
    expect(row.nextElementSibling).toBe(gear.closest('.board-settings'))
    expect(toolbar.parentElement).toHaveClass('board-toolbar')
    expect(first).toHaveAttribute('aria-keyshortcuts', 'n')
    expect(within(row).getByRole('button', { name: '이전 실수' })).toBeDisabled()
    expect(document.querySelectorAll('.game-nav-row')).toHaveLength(1)

    await user.click(first)
    expect(useGameStore.getState().currentId).toBe(useGameStore.getState().mainlineIds[0])
    expect(within(row).getByRole('button', { name: '다음 실수' })).toBeDisabled()
  })

  it('leaves the mistake buttons out before the game is judged', async () => {
    backend(true)
    renderReview()
    expect(await screen.findByRole('button', { name: '다음 수' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '첫 실수로' })).toBeNull()
  })
})

const OFFER = '다른 엔진의 판정'
const NEW_ENGINE = { engine_id: 'sf-new/T1', name: 'Stockfish 17', fallback: false }

/** The detail of a game the old engine judged (`rejudged`: the running engine has judged it since). */
function judgedDetail({ declined = false, rejudged = false } = {}) {
  return {
    ...game(true),
    analysis: { state: 'done', done: 2, total: 2, job_id: null },
    judge_engine: {
      judged_by: rejudged ? { engine_id: NEW_ENGINE.engine_id, name: NEW_ENGINE.name } : { engine_id: 'sf-old/T1', name: 'Old Fish 1' },
      running: NEW_ENGINE,
      other_plies: rejudged ? 0 : 2,
      differs: !rejudged,
      can_rejudge: true,
      declined,
    },
  }
}

describe('ReviewPage re-judge offer', () => {
  it('asks under the header, and after a decline the server keeps it away on the next visit', async () => {
    let declined = false
    const api = backend(true, {
      'GET /api/games/g1': () => judgedDetail({ declined }),
      'POST /api/games/g1/judge-engine/decline': () => {
        declined = true
        return { game_id: 'g1', engine_id: NEW_ENGINE.engine_id, declined: true }
      },
    })
    const user = userEvent.setup()
    const first = renderReview()

    const offer = await screen.findByRole('region', { name: OFFER })
    expect(offer).toHaveTextContent('이 게임은 다른 엔진(Old Fish 1)으로 판정했어요. 지금 엔진으로 다시 판정할까요?')
    await user.click(within(offer).getByRole('button', { name: '그대로 보기' }))
    expect(screen.queryByRole('region', { name: OFFER })).toBeNull()
    await waitFor(() => expect(api.calls('POST /api/games/g1/judge-engine/decline')).toHaveLength(1))

    // A new visit with a fresh query cache and no component state: only the server's `declined` can hide it.
    first.unmount()
    useGameStore.getState().reset()
    const fetched = api.calls('GET /api/games/g1').length
    renderReview()
    expect(await screen.findByRole('heading', { level: 1, name: /vs rival/ })).toBeInTheDocument()
    expect(api.calls('GET /api/games/g1').length).toBeGreaterThan(fetched)
    expect(screen.queryByRole('region', { name: OFFER })).toBeNull()
    expect(api.calls('POST /api/games/g1/jobs')).toHaveLength(0)
  })

  it('accept starts the pass; a pass that ends at once removes the offer and refetches the judgements', async () => {
    let rejudged = false
    const api = backend(true, {
      'GET /api/games/g1': () => judgedDetail({ rejudged }),
      // The pass finishes before the detail is fetched again, so no job is left for the analysis line to attach to.
      'POST /api/games/g1/jobs': () => {
        rejudged = true
        return { job_id: 'job_1' }
      },
    })
    const user = userEvent.setup()
    renderReview()

    const offer = await screen.findByRole('region', { name: OFFER })
    await waitFor(() => expect(api.calls('GET /api/games/g1/judgements')).toHaveLength(1))
    await user.click(within(offer).getByRole('button', { name: '다시 판정' }))

    await waitFor(() => expect(screen.queryByRole('region', { name: OFFER })).toBeNull())
    expect(api.calls('POST /api/games/g1/jobs')[0].body).toEqual({ budget: 'base' })
    await waitFor(() => expect(api.calls('GET /api/games/g1/judgements').length).toBeGreaterThan(1))
  })

  it('does not ask when the running engine judged the game', async () => {
    backend(true, { 'GET /api/games/g1': judgedDetail({ rejudged: true }) })
    renderReview()
    expect(await screen.findByRole('heading', { level: 1, name: /vs rival/ })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: OFFER })).toBeNull()
  })
})

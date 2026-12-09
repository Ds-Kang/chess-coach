/** The perf tab reads `/api/dev/perf` through TanStack Query, which only runs with the dev tools switched on. */

import { screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.hoisted(() => {
  vi.stubEnv('VITE_DEV_TOOLS', '1')
})

import { fakeApi } from '../test/fakeApi'
import { renderWithApp } from '../test/render'
import PerfTab from './PerfTab'

describe('PerfTab', () => {
  it('shows the server-wide totals', async () => {
    fakeApi({
      'GET /api/dev/perf': {
        routes: [{ route: 'GET /api/games', n: 2, p50: 10, p95: null, p99: null, max: 15, errors: 1 }],
        recent: [],
        totals: { requests: 42, buffered: 7, buffer_max: 2000, routes: 3, errors: 4, since: 0, uptime_s: 60 },
        percentile_method: 'linear interpolation',
      },
    })
    renderWithApp(<PerfTab />)

    expect(await screen.findByText(/Server since start: 42 requests · 3 routes · 4 errors/)).toBeInTheDocument()
    expect(screen.getByText(/ring buffer 7\/2,000/)).toBeInTheDocument()
  })
})

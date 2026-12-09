import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import {
  DEEP_COPY,
  highlightCopy,
  METRIC_COPY,
  PAGE_COPY,
  PUZZLE_COPY,
  STYLE_SECTIONS,
  TACTIC_COPY,
} from '../lib/styleCopy'
import { fakeApi } from '../test/fakeApi'
import { renderWithApp } from '../test/render'
import type { StyleMetric, StyleMetricKey } from '../types'
import PlaystylePage from './PlaystylePage'

function metric(key: StyleMetricKey, family: StyleMetric['family'], unit: StyleMetric['unit'], value: number, opp: number,
  verdict: StyleMetric['verdict'], hasExamples = false): StyleMetric {
  return {
    key,
    family,
    unit,
    value,
    ci: null,
    n: 200,
    events: 20,
    opp: { value: opp, ci: null, n: 200 },
    gap_z: null,
    rel: null,
    verdict,
    has_examples: hasExamples,
  }
}

const STATUS = { state: 'done', done: 300, total: 300, version: 1 }
const REPORT = {
  time_class: 'blitz',
  available: true,
  min_games: 150,
  partial: false,
  available_classes: [{ time_class: 'blitz', games: 300, available: true }],
  indexing: STATUS,
  overview: null,
  metrics: [
    metric('time_trouble', 'time', 'share', 0.4, 0.2, 'weakness'),
    metric('hang_episodes', 'tactics', 'per100', 3, 2, 'weakness', true),
    metric('conversion', 'conversion', 'share', 0.7, 0.6, 'strength'),
    metric('castled', 'habits', 'share', 0.9, 0.85, 'neutral'),
  ],
  periods: [],
  changes: [],
  openings: { white: [], black: [] },
  highlights: [{ key: 'time_trouble', verdict: 'weakness', value: 0.4, opp_value: 0.2 }],
  loss_causes: null,
}

function rate(k: number, n: number) {
  return { k, n, games: 10, per100: (k / n) * 100, ci: null, se: null }
}

/** A deep report whose tactic blocks carry rare motifs and abstentions, and whose clock comparison is drawn. */
function deepReport() {
  const dist = {
    n: 60,
    motifs: [
      {
        motif: 'fork',
        name: 'Fork',
        k: 12,
        share: 0.2,
        ci: null,
        by_label: { inaccuracy: 4, mistake: 4, blunder: 4 },
        examples: [],
      },
    ],
    rare: { k: 5, kinds: 3, share: 0.08 },
    abstain: { short_line: { k: 77, share: 0.3, ci: null }, no_material: { k: 66, share: 0.25, ci: null } },
  }
  const pair = { errors: rate(10, 100), serious: rate(5, 100) }
  return {
    available: true,
    time_class: 'blitz',
    version: 1,
    budget_key: 'b',
    games: 10,
    from: null,
    to: null,
    moves: 400,
    unjudged: 0,
    failed: 0,
    errors: 60,
    labels: {
      inaccuracy: rate(30, 400),
      mistake: rate(20, 400),
      blunder: rate(10, 400),
      errors: rate(60, 400),
      serious: rate(30, 400),
    },
    phases: { opening: pair, middlegame: pair, endgame: pair },
    clock: {
      low: { errors: rate(10, 40), serious: rate(8, 40) },
      ok: { errors: rate(50, 360), serious: rate(22, 360) },
      comparable: true,
      z: 3,
      unknown_moves: 0,
    },
    suffered: dist,
    missed: dist,
    quiet: { k: 0, n: 0, share: null, ci: null, examples: [] },
    min_named: 10,
  }
}

function backend(deep: Record<string, unknown> = { available: false, games: 0, time_class: 'blitz', version: 1, budget_key: 'b' }) {
  return fakeApi({
    'GET /api/style/status': STATUS,
    'GET /api/style/report': REPORT,
    'GET /api/style/examples': [],
    'GET /api/style/deep/status': {
      engine: false,
      job: null,
      version: 1,
      budget_key: 'b',
      workers: 1,
      seconds_per_position: 1,
      reclassify_seconds_per_game: 1,
      estimate: null,
    },
    'GET /api/style/deep/report': deep,
  })
}

describe('PlaystylePage sections', () => {
  it('draws every section of an available report as a named region', async () => {
    backend()
    const user = userEvent.setup()
    renderWithApp(<PlaystylePage />)
    expect(await screen.findByRole('heading', { level: 1, name: PAGE_COPY.title })).toBeInTheDocument()
    await screen.findByRole('region', { name: STYLE_SECTIONS.highlights.title })
    for (const key of ['highlights', 'time', 'tactics', 'deep', 'puzzles', 'conversion', 'habits', 'openings', 'periods'] as const) {
      expect(screen.getByRole('region', { name: STYLE_SECTIONS[key].title })).toHaveAttribute('id', STYLE_SECTIONS[key].id)
    }

    const glance = screen.getByRole('region', { name: STYLE_SECTIONS.highlights.title })
    expect(within(glance).getByText(highlightCopy('time_trouble', 'weakness').title).closest('li')).toHaveClass(
      'hl-card',
      'hl-weakness',
    )

    const time = screen.getByRole('region', { name: STYLE_SECTIONS.time.title })
    const ttName = within(time).getByRole('heading', { name: METRIC_COPY.time_trouble.name })
    expect(ttName.closest('.metric-head')?.querySelector('.tone-weakness')).not.toBeNull()

    const tactics = screen.getByRole('region', { name: STYLE_SECTIONS.tactics.title })
    const toggle = within(tactics).getByRole('button', { name: new RegExp(TACTIC_COPY.showExamples) })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(document.getElementById(toggle.getAttribute('aria-controls')!)).not.toBeNull()

    const conversion = screen.getByRole('region', { name: STYLE_SECTIONS.conversion.title })
    expect(within(conversion).getByRole('heading', { name: METRIC_COPY.conversion.name })).toBeInTheDocument()
    const habits = screen.getByRole('region', { name: STYLE_SECTIONS.habits.title })
    expect(within(habits).getByRole('heading', { name: METRIC_COPY.castled.name })).toBeInTheDocument()

    const puzzles = screen.getByRole('region', { name: STYLE_SECTIONS.puzzles.title })
    expect(await within(puzzles).findByText(PUZZLE_COPY.empty)).toBeInTheDocument()
  })
})

describe('PlaystylePage deep analysis', () => {
  it('shows the results without grade ranges, abstention reasons or caveats', async () => {
    backend(deepReport())
    renderWithApp(<PlaystylePage />)
    const deep = await screen.findByRole('region', { name: STYLE_SECTIONS.deep.title })
    expect(await within(deep).findByText(DEEP_COPY.leadData)).toBeInTheDocument()
    // Grade rows are named by the grade alone.
    for (const row of DEEP_COPY.rateRows) expect(within(deep).getByText(row.name)).toBeInTheDocument()
    // No material cutoff or move window anywhere in the section.
    expect(within(deep).getByRole('heading', { name: '국면별 실수' })).toBeInTheDocument()
    expect(deep.textContent).not.toMatch(/\d+(점|번|수) 이상|\d+수 안에/)
    // The clock line stands alone, with no note on cause.
    const low = rate(8, 40)
    const ok = rate(22, 360)
    expect(within(deep).getByText(DEEP_COPY.clockLine(low.n, low.per100, ok.per100))).toBeInTheDocument()
    // Rare tactics are counted with no verdict chip, and abstentions draw no rows.
    for (const item of within(deep).getAllByText(DEEP_COPY.rare(5, 3))) {
      expect(item.closest('li')?.textContent).toBe(DEEP_COPY.rare(5, 3))
    }
    expect(within(deep).getAllByText(DEEP_COPY.motifCount(12, 0.2))).toHaveLength(2)
    expect(within(deep).queryByText(DEEP_COPY.motifCount(77, 0.3))).toBeNull()
    expect(within(deep).queryByText(DEEP_COPY.motifCount(66, 0.25))).toBeNull()
  })
})

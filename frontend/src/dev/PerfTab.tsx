/**
 * The performance tab: `GET /api/dev/perf`'s per-route quantiles and recent requests, as inline SVG charts.
 * - Bars: per-route p50/p95/p99/max, each number also written as text.
 * - Scatter: recent requests, with status codes told apart by shape (circle 2xx, triangle 4xx, cross 5xx), never colour
 *   alone.
 *
 * A streaming (SSE) response's total includes the whole time the connection is open, so it looks like a slow route.
 * When the server sends `ttfb_ms`, first byte and total are drawn separately; when it does not, the screen says so.
 */

import { useEffect, useState, type ReactNode } from 'react'

import { useDevPerf } from '../lib/api'
import { UX_BUDGET, formatCount, formatMs } from '../lib/format'
import {
  BarChart,
  ErrorBanner,
  Panel,
  Scatter,
  Skeleton,
  Tag,
  type BarDatum,
  type ScatterPoint,
} from './DevKit'
import { Button } from '../ui/Button'

/**
 * Looser than the contract types: the server may send extra streaming metrics. Tail quantiles are null with few
 * samples (p95 needs n >= 20, p99 n >= 100, see dev/perf.py) and show '-'. `streaming` is the count of requests the
 * server finished by streaming, not a bool.
 */
type LooseRoute = {
  route: string
  n: number
  p50: number | null
  p95: number | null
  p99: number | null
  max: number
  errors: number
  ttfb_p50?: number | null
  ttfb_p95?: number | null
  streaming?: number | boolean
  [k: string]: unknown
}

/** One ring-buffer row; the total-time field is `total_ms`. */
type LooseRecent = {
  route: string
  total_ms: number
  status: number
  at: number
  ttfb_ms?: number
  streaming?: boolean
  [k: string]: unknown
}

/** Sort key; routes without tail quantiles (few samples) go last. */
function tailKey(v: number | null | undefined): number {
  return typeof v === 'number' ? v : -1
}

function isStreamingRoute(route: string, flag?: number | boolean): boolean {
  if (typeof flag === 'boolean') return flag
  if (typeof flag === 'number') return flag > 0
  return /\/stream|\/events|\/messages$/.test(route)
}

function shapeFor(status: number): ScatterPoint['shape'] {
  if (status >= 500) return 'cross'
  if (status >= 400) return 'triangle'
  return 'circle'
}

export default function PerfTab(): ReactNode {
  const perf = useDevPerf()
  const [auto, setAuto] = useState(true)
  const [selected, setSelected] = useState<string>('')

  const refetch = perf.refetch
  useEffect(() => {
    if (!auto) return
    const id = window.setInterval(() => {
      void refetch()
    }, 5000)
    return () => window.clearInterval(id)
  }, [auto, refetch])

  const routes = (perf.data?.routes ?? []) as LooseRoute[]
  const recent = (perf.data?.recent ?? []) as LooseRecent[]
  const totals = perf.data?.totals
  const current = routes.find((r) => r.route === selected) ?? routes[0]

  const sorted = [...routes].sort((a, b) => tailKey(b.p95) - tailKey(a.p95))
  const p95Bars: BarDatum[] = sorted
    .filter((r) => typeof r.p95 === 'number')
    .slice(0, 14)
    .map((r) => ({
      label: r.route.length > 26 ? `…${r.route.slice(-25)}` : r.route,
      value: r.p95 as number,
      note: `${formatMs(r.p95)} (n=${formatCount(r.n)})`,
      color: isStreamingRoute(r.route, r.streaming) ? 'var(--ok-purple)' : 'var(--accent)',
    }))

  // Quantiles the server returned as null for lack of samples get no bar; drawing them as 0 would be a lie.
  const bar = (label: string, value: number | null | undefined, color?: string): BarDatum[] =>
    typeof value === 'number' ? [{ label, value, note: formatMs(value), ...(color ? { color } : {}) }] : []

  const detailBars: BarDatum[] = current
    ? [
        ...bar('p50', current.p50),
        ...bar('p95', current.p95),
        ...bar('p99', current.p99),
        ...bar('max', current.max),
      ]
    : []

  const streamingDetail: BarDatum[] =
    current && isStreamingRoute(current.route, current.streaming)
      ? [
          ...bar('TTFB p50', current.ttfb_p50, 'var(--ok-purple)'),
          ...bar('TTFB p95', current.ttfb_p95, 'var(--ok-purple)'),
        ]
      : []

  const points: ScatterPoint[] = recent.map((r) => ({
    x: r.at,
    y: r.total_ms,
    shape: shapeFor(r.status),
    title: `${r.route} · ${r.status} · ${formatMs(r.total_ms)}${r.ttfb_ms !== undefined ? ` · TTFB ${formatMs(r.ttfb_ms)}` : ''}`,
  }))
  const ttfbPoints: ScatterPoint[] = recent
    .filter((r) => r.ttfb_ms !== undefined)
    .map((r) => ({ x: r.at, y: r.ttfb_ms as number, shape: 'circle', title: `${r.route} TTFB` }))

  return (
    <div style={{ display: 'grid', gap: 'var(--sp-4)' }}>
      <ErrorBanner error={perf.error} />

      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        <Button onClick={() => void perf.refetch()}>
          read again now
        </Button>
        <label style={{ fontSize: 'var(--fs-sm)', display: 'flex', gap: 4, alignItems: 'center' }}>
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
          auto every 5 s
        </label>
        <span style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
          budgets: first analysis number {UX_BUDGET.analysis_first_ms}ms · final analysis {UX_BUDGET.analysis_final_ms}ms ·
          chat first token {UX_BUDGET.llm_ttft_ms}ms
        </span>
      </div>

      {totals ? (
        <p style={{ margin: 0, fontSize: 'var(--fs-sm)', color: 'var(--text-muted)' }}>
          Server since start: {formatCount(totals.requests)} requests · {formatCount(totals.routes)} routes ·{' '}
          {formatCount(totals.errors)} errors · ring buffer {formatCount(totals.buffered)}/
          {formatCount(totals.buffer_max)}
        </p>
      ) : null}

      {perf.isPending && !perf.data ? <Skeleton lines={5} /> : null}

      {routes.length ? (
        <>
          <Panel title="p95 per route (slowest first)">
            <BarChart data={p95Bars} width={640} unit="ms" />
            <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
              Purple bars are streaming routes — the total includes <b>the whole time the connection was open</b>.
              Do not compare them with REST using the same ruler. Quantiles are linearly interpolated, and for routes with few samples (p95 needs n&lt;20,
              p99 n&lt;100) tail quantiles are practically the max, so the server omits them — they stay '—' in the table.
            </p>
          </Panel>

          <Panel title="Route table">
            <table className="table">
              <thead>
                <tr>
                  <th>Route</th>
                  <th>n</th>
                  <th>p50</th>
                  <th>p95</th>
                  <th>p99</th>
                  <th>max</th>
                  <th>Errors</th>
                  <th>Kind</th>
                </tr>
              </thead>
              <tbody>
                {sorted.map((r) => (
                  <tr
                    key={r.route}
                    onClick={() => setSelected(r.route)}
                    style={{
                      cursor: 'pointer',
                      background: current?.route === r.route ? 'var(--accent-weak)' : undefined,
                    }}
                  >
                    <td className="mono">{r.route}</td>
                    <td className="num">{formatCount(r.n)}</td>
                    <td className="num">{formatMs(r.p50)}</td>
                    <td className="num">{formatMs(r.p95)}</td>
                    <td className="num">{formatMs(r.p99)}</td>
                    <td className="num">{formatMs(r.max)}</td>
                    <td className="num">
                      {r.errors ? <Tag tone="bad">{r.errors}</Tag> : <span>0</span>}
                    </td>
                    <td>
                      {isStreamingRoute(r.route, r.streaming) ? (
                        <Tag tone="note">streaming</Tag>
                      ) : (
                        <Tag tone="muted">REST</Tag>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>

          {current ? (
            <Panel title={`Quantiles — ${current.route}`}>
              <BarChart data={detailBars} width={520} unit="ms" />
              {isStreamingRoute(current.route, current.streaming) ? (
                streamingDetail.length ? (
                  <>
                    <h4 style={{ fontSize: 'var(--fs-sm)', margin: 'var(--sp-3) 0 4px' }}>
                      first byte (TTFB) vs total
                    </h4>
                    <BarChart data={[...streamingDetail, ...detailBars]} width={520} unit="ms" />
                  </>
                ) : (
                  <p style={{ color: 'var(--sem-warn)', fontSize: 'var(--fs-sm)' }}>
                    A streaming route, but the server does not send <code className="mono">ttfb_p50/ttfb_p95</code>.
                    The numbers shown are <b>the total until the connection closed</b> — never read them as first-screen responsiveness.
                    (Chat's first token and its total can be seconds apart; merged into one number, nothing can be read.)
                  </p>
                )
              ) : null}
            </Panel>
          ) : null}
        </>
      ) : !perf.isPending ? (
        <p className="empty-state">No records yet. Use the app a little and come back.</p>
      ) : null}

      <Panel title={`Recent requests: ${recent.length}`}>
        <Scatter points={points} width={640} height={180} yLabel="ms (total)" xLabel="time →" />
        <div style={{ display: 'flex', gap: 12, fontSize: 'var(--fs-sm)', color: 'var(--text-muted)' }}>
          <span>○ 2xx</span>
          <span>△ 4xx</span>
          <span>✕ 5xx</span>
        </div>
        {ttfbPoints.length ? (
          <>
            <h4 style={{ fontSize: 'var(--fs-sm)', margin: 'var(--sp-3) 0 4px' }}>TTFB over the same range</h4>
            <Scatter points={ttfbPoints} width={640} height={140} yLabel="ms (first byte)" xLabel="time →" />
          </>
        ) : (
          <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
            Recent requests have no <code className="mono">ttfb_ms</code>. To see the first byte of streaming routes,
            backend-dev must send that field.
          </p>
        )}
      </Panel>
    </div>
  )
}

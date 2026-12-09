/**
 * The health tab: reads `GET /api/dev/health` every 5 s (the interval is set by `useDevHealth()` in `lib/api/dev.ts`).
 * No LLM calls: the provider field is only a string the server wrote down, and mounting or polling never opens the
 * `get_llm()` path (contract section 0).
 */

import { useEffect, useState, type ReactNode } from 'react'

import { useDevHealth } from '../lib/api'
import { formatCount, formatDateTime, isNum } from '../lib/format'
import { ErrorBanner, KeyValue, Panel, Skeleton, Tag, formatBytes } from './DevKit'

/** Read more loosely than the contract types; the backend may send extra fields. */
type LoosePool = {
  name: string
  size: number
  /** The names `EnginePool.stats` sends are `available` and `leases_waited`. */
  available: number
  leases_waited?: number
  searches?: number
  failures?: number
  leased?: number
  [k: string]: unknown
}

type LooseHealth = {
  /** pids do not come per pool; chat and batch all arrive in `engine.pids`. */
  engine?: { pools?: LoosePool[]; pids?: number[]; exe?: string; engine_id?: string; [k: string]: unknown }
  llm?: { provider?: string; model?: string; [k: string]: unknown }
  db?: Record<string, unknown>
  procs?: { stockfish?: number; [k: string]: unknown }
  settings?: Record<string, unknown>
  [k: string]: unknown
}

function num(v: unknown): string {
  return isNum(v) ? formatCount(v) : '—'
}

export default function HealthTab(): ReactNode {
  const health = useDevHealth()
  const data = health.data as LooseHealth | undefined
  // Redraws every second so a stopped poll is noticeable by eye. The clock is state so render does not call Date.now().
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [])

  const ageS = health.dataUpdatedAt ? Math.floor((now - health.dataUpdatedAt) / 1000) : null
  const stale = ageS !== null && ageS > 12

  const pools = data?.engine?.pools ?? []
  const db = data?.db ?? {}
  const tables = (db.tables ?? {}) as Record<string, unknown>

  return (
    <div style={{ display: 'grid', gap: 'var(--sp-4)' }}>
      <ErrorBanner error={health.error} />

      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        <Tag tone={health.isError ? 'bad' : stale ? 'warn' : 'good'}>
          {health.isError ? 'unreadable' : stale ? `${ageS} s ago — polling may have stopped` : 'polling every 5 s'}
        </Tag>
        <span style={{ color: 'var(--text-muted)', fontSize: 'var(--fs-sm)' }}>
          last update {health.dataUpdatedAt ? formatDateTime(Math.floor(health.dataUpdatedAt / 1000)) : '—'}
        </span>
      </div>

      {!data && health.isPending ? <Skeleton lines={6} /> : null}

      {data ? (
        <>
          <Panel
            title="Engine pools"
            right={
              <span className="mono" style={{ fontSize: 'var(--fs-sm)', color: 'var(--text-muted)' }}>
                {data.engine?.engine_id ?? '—'}
              </span>
            }
          >
            {pools.length ? (
              <table className="table">
                <thead>
                  <tr>
                    <th>Pool</th>
                    <th>Size</th>
                    <th>Free</th>
                    <th>Leased</th>
                    <th>Lease waits</th>
                    <th>Searches</th>
                    <th>Failures</th>
                  </tr>
                </thead>
                <tbody>
                  {pools.map((p) => {
                    const free = p.available
                    const busy = p.size - p.available
                    const waited = p.leases_waited ?? 0
                    return (
                      <tr key={p.name}>
                        <td>
                          <b>{p.name}</b>
                        </td>
                        <td className="num">{p.size}</td>
                        <td className="num">
                          {free}
                          {free === 0 ? ' ' : null}
                          {free === 0 ? <Tag tone="warn">all in use</Tag> : null}
                        </td>
                        <td className="num">{busy}</td>
                        <td className="num">
                          {waited}
                          {waited > 0 ? ' ' : null}
                          {waited > 0 ? <Tag tone="warn">waits occurred</Tag> : null}
                        </td>
                        <td className="num">{num(p.searches)}</td>
                        <td className="num">
                          {num(p.failures)}
                          {typeof p.failures === 'number' && p.failures > 0 ? ' ' : null}
                          {typeof p.failures === 'number' && p.failures > 0 ? <Tag tone="bad">check</Tag> : null}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            ) : (
              <p className="empty-state">No pools reported. The engines are not started yet, or the server does not fill the field.</p>
            )}
            <KeyValue
              rows={[
                [
                  'engine pids (chat + batch)',
                  <span key="pids" className="mono">
                    {data.engine?.pids?.join(', ') || '—'}
                  </span>,
                ],
              ]}
            />
            <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
              Searches and failures show numbers only when the backend reports them (outside contract section 2's fields, — if missing). Every engine
              is Threads=1, chat 2 + batch 4 (contract section 0).
            </p>
          </Panel>

          <Panel title="LLM provider">
            <KeyValue
              rows={[
                ['provider', data.llm?.provider ?? '—'],
                ['model', data.llm?.model ?? '—'],
              ]}
            />
            <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
              <b>This screen never calls the LLM.</b> The two lines above are strings the server read from its settings.
              The only real calls are chat (<code className="mono">POST /api/chat/sessions/…/messages</code>) and the prompt lab's
              <code className="mono"> /api/dev/llm/probe</code>, and both open only when the user presses a button.
            </p>
          </Panel>

          <Panel title="DB">
            <KeyValue
              rows={[
                ['Path', String(db.path ?? '—')],
                ['Size', formatBytes(db.size_bytes)],
                ['WAL', formatBytes(db.wal_bytes)],
                ['journal_mode', String(db.journal_mode ?? '—')],
                ['synchronous', String(db.synchronous ?? '—')],
                ['busy_timeout', `${String(db.busy_timeout_ms ?? '—')} ms`],
                ['sqlite', String(db.sqlite_version ?? '—')],
              ]}
            />
            <h4 style={{ margin: 'var(--sp-3) 0 var(--sp-1)', fontSize: 'var(--fs-sm)' }}>Tables</h4>
            {Object.keys(tables).length ? (
              <KeyValue rows={Object.entries(tables).map(([k, v]) => [k, num(v)] as [string, string])} />
            ) : (
              <p className="empty-state">No table stats.</p>
            )}
          </Panel>

          <Panel title="Processes">
            <KeyValue
              rows={[
                [
                  'running stockfish',
                  <span key="sf">
                    {num(data.procs?.stockfish)}{' '}
                    {typeof data.procs?.stockfish === 'number' &&
                    data.procs.stockfish > pools.reduce((n, p) => n + p.size, 0) ? (
                      <Tag tone="bad">more than the pool size — suspected orphans</Tag>
                    ) : null}
                  </span>,
                ],
                ['Engine exe', <span key="exe" className="mono">{data.engine?.exe ?? '—'}</span>],
              ]}
            />
            <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
              The count is what the server counted from <code className="mono">tasklist</code> output read as bytes (because of cp949 it
              does not use<code className="mono"> text=True</code> — contract section 0). More than the pool total suggests orphans left from
              starting with<code className="mono"> --reload</code>.
            </p>
          </Panel>
        </>
      ) : null}
    </div>
  )
}

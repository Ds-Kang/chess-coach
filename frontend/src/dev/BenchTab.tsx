/**
 * The bench tab.
 *
 * 1. Viewer: reads `docs/bench/*.json`, `private/bench/*.json` (gitignored, contain FENs from games) and
 *    `data/dev/bench_runs/*.json` run from /dev. Only `include_rows=false` summaries are fetched by default, because
 *    the full row sets are hundreds of KB. The server does not page rows: picking a folded array (`_rows_omitted`) in
 *    the summary fetches it whole once, and the screen pages it with offset/limit.
 * 2. New run: creates a job and streams its log over SSE, with a cancel button. The full-run button unlocks only after
 *    a 5-position pilot succeeds, since a full run takes hours and wrong settings waste it.
 */

import { useEffect, useRef, useState, type ReactNode } from 'react'

import {
  cancelDevExperiment,
  fetchDevBenchArtifact,
  streamDevExperiment,
  useDevBenchArtifact,
  useDevBenchArtifacts,
  useDevExperiments,
  type StreamHandle,
} from '../lib/api'
import { formatDateTime } from '../lib/format'
import type { DevBenchArtifactInfo, DevExperimentEvent } from '../types'
import {
  ErrorBanner,
  Field,
  JsonTree,
  Panel,
  Progress,
  Skeleton,
  Tag,
  devJson,
  errorText,
  formatBytes,
} from './DevKit'
import { useDevRuns } from './SimBar'
import { Button } from '../ui/Button'
import { ChipButton } from '../ui/Chip'

/** Pilot size; goes into both the on-screen text and the params. */
const PILOT_POSITIONS = 5

export default function BenchTab(): ReactNode {
  const artifacts = useDevBenchArtifacts()
  const [selected, setSelected] = useState<string>('')
  const items = artifacts.data?.artifacts ?? []
  const current = items.find((i) => i.path === selected) ?? items[0]

  return (
    <div style={{ display: 'grid', gap: 'var(--sp-4)' }}>
      <ErrorBanner error={artifacts.error} />

      <Panel title="Raw measurements (docs/bench · private/bench)">
        {artifacts.isPending ? <Skeleton lines={3} /> : null}
        {!artifacts.isPending && !items.length ? (
          <p className="empty-state">
            No artifacts. Check that <code className="mono">docs/bench/*.json</code> or <code className="mono">private/bench/*.json</code> exist and that the backend
            mounted<code className="mono"> /api/dev/bench/artifacts</code>.
          </p>
        ) : null}
        {items.length ? (
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {items.map((it) => (
              <ChipButton key={it.path} pressed={current?.path === it.path} onClick={() => setSelected(it.path)}>
                {it.name}{' '}
                <span style={{ color: 'var(--text-faint)' }}>
                  {it.source === 'run' ? 'run · ' : it.source === 'private' ? 'private · ' : ''}
                  {formatBytes(it.size_bytes)} · {it.modified ? formatDateTime(it.modified) : '—'}
                </span>
              </ChipButton>
            ))}
          </div>
        ) : null}
      </Panel>

      {current ? <ArtifactView key={current.path} artifact={current} /> : null}

      <NewRun />
    </div>
  )
}

type FoldedPath = { path: string[]; n: number }

/** Paths of the `{_rows_omitted}` spots in the folded summary; the row view picks from these. */
function foldedPaths(value: unknown, prefix: string[] = [], out: FoldedPath[] = []): FoldedPath[] {
  if (Array.isArray(value)) {
    value.forEach((v, i) => foldedPaths(v, [...prefix, String(i)], out))
  } else if (value !== null && typeof value === 'object') {
    const obj = value as Record<string, unknown>
    if (typeof obj._rows_omitted === 'number') {
      out.push({ path: prefix, n: obj._rows_omitted })
    } else {
      for (const [k, v] of Object.entries(obj)) foldedPaths(v, [...prefix, k], out)
    }
  }
  return out
}

function dig(value: unknown, path: string[]): unknown {
  let node = value
  for (const part of path) {
    if (node === null || typeof node !== 'object') return undefined
    node = (node as Record<string, unknown>)[part]
  }
  return node
}

function ArtifactView({ artifact }: { artifact: DevBenchArtifactInfo }): ReactNode {
  const summary = useDevBenchArtifact(artifact.name)
  const folded = summary.data ? foldedPaths(summary.data.data) : []
  const [pathKey, setPathKey] = useState('')
  const rowPath = folded.find((f) => f.path.join('.') === pathKey) ?? folded[0]
  const [offset, setOffset] = useState(0)
  const [limit, setLimit] = useState(20)
  /** The raw data, fetched once with include_rows=true; the server does not page rows, so the screen slices them. */
  const [full, setFull] = useState<unknown>(undefined)
  const [rowsError, setRowsError] = useState<unknown>(null)
  const [loading, setLoading] = useState(false)

  const all = full === undefined || !rowPath ? null : dig(full, rowPath.path)
  const rows = Array.isArray(all) ? all.slice(offset, offset + limit) : all === null ? null : []

  async function loadRows(nextOffset: number) {
    setOffset(Math.max(0, nextOffset))
    if (full !== undefined) return
    setLoading(true)
    setRowsError(null)
    try {
      const res = await fetchDevBenchArtifact(artifact.name, true)
      setFull(res.data)
    } catch (e) {
      setRowsError(e)
    } finally {
      setLoading(false)
    }
  }

  return (
    <Panel
      title={
        <>
          {artifact.name}{' '}
          <span className="mono" style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
            {artifact.path}
          </span>
        </>
      }
    >
      <h4 style={{ fontSize: 'var(--fs-sm)', margin: '0 0 4px' }}>Summary (include_rows=false)</h4>
      <ErrorBanner error={summary.error} />
      {summary.isPending ? <Skeleton lines={4} /> : null}
      {summary.data ? (
        <div
          style={{
            maxHeight: 420,
            overflow: 'auto',
            background: 'var(--bg-sunken)',
            padding: 8,
            borderRadius: 'var(--radius-row)',
          }}
        >
          <JsonTree value={summary.data.data} openDepth={2} />
        </div>
      ) : null}

      <h4 style={{ fontSize: 'var(--fs-sm)', margin: 'var(--sp-3) 0 4px' }}>Rows (offset/limit)</h4>
      {folded.length ? (
        <Field label="Array" hint="An array folded in the summary. The whole original (include_rows=true) is fetched once, the first time only.">
          <select
            value={rowPath ? rowPath.path.join('.') : ''}
            onChange={(e) => {
              setPathKey(e.target.value)
              setOffset(0)
            }}
            className="mono"
          >
            {folded.map((f) => (
              <option key={f.path.join('.')} value={f.path.join('.')}>
                {f.path.join('.') || '(top level)'} · {f.n} rows
              </option>
            ))}
          </select>
        </Field>
      ) : summary.data ? (
        <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
          No folded arrays — the summary already shows everything.
        </p>
      ) : null}
      <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap' }}>
        <Field label="offset">
          <input
            type="number"
            min={0}
            value={offset}
            onChange={(e) => setOffset(Math.max(0, Number(e.target.value) || 0))}
            style={{ width: 90 }}
          />
        </Field>
        <Field label="limit">
          <input
            type="number"
            min={1}
            max={200}
            value={limit}
            onChange={(e) => setLimit(Math.max(1, Number(e.target.value) || 1))}
            style={{ width: 90 }}
          />
        </Field>
        <Button disabled={loading || !rowPath} onClick={() => void loadRows(offset)}>
          show this range
        </Button>
        <button
          type="button"
          className="btn-quiet"
          disabled={loading || !rowPath || offset === 0}
          onClick={() => void loadRows(offset - limit)}
        >
          previous
        </button>
        <button
          type="button"
          className="btn-quiet"
          disabled={loading || !rowPath}
          onClick={() => void loadRows(offset + limit)}
        >
          next
        </button>
        {loading ? <Tag tone="note">fetching</Tag> : null}
      </div>
      <ErrorBanner error={rowsError} />

      {rows === null ? (
        <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
          Not fetched yet. Rows do not come by default — h1 is 318 rows × 4 branches, h5 318 + 60 rows.
        </p>
      ) : rows.length === 0 ? (
        <p className="empty-state">No rows in this range.</p>
      ) : (
        <RowTable rows={rows} start={offset} />
      )}
    </Panel>
  )
}

function RowTable({ rows, start }: { rows: unknown[]; start: number }): ReactNode {
  const first = rows[0]
  const flat =
    first !== null &&
    typeof first === 'object' &&
    !Array.isArray(first) &&
    Object.values(first as Record<string, unknown>).every((v) => v === null || typeof v !== 'object')

  if (!flat) {
    return (
      <div style={{ maxHeight: 360, overflow: 'auto' }}>
        <JsonTree value={rows} openDepth={1} />
      </div>
    )
  }

  const columns = Object.keys(first as Record<string, unknown>)
  return (
    <div style={{ maxHeight: 360, overflow: 'auto' }}>
      <table className="table">
        <thead>
          <tr>
            <th>#</th>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const obj = r as Record<string, unknown>
            return (
              <tr key={i}>
                <td className="num">{start + i}</td>
                {columns.map((c) => (
                  <td key={c} className="mono" style={{ whiteSpace: 'nowrap' }}>
                    {obj[c] === null || obj[c] === undefined ? '—' : String(obj[c])}
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

type RunState = {
  jobId: string
  label: string
  done: number
  total: number
  state: string
  log: string[]
}

function NewRun(): ReactNode {
  // The server (`GET /api/dev/experiments`) decides the kinds; hard-coding them here would drift and give a 400.
  const experiments = useDevExperiments()
  const kinds = experiments.data?.kinds ?? []
  const benchScripts = experiments.data?.bench_scripts ?? []

  const [picked, setPicked] = useState('')
  const kind = picked || (kinds.includes('drop_method') ? 'drop_method' : (kinds[0] ?? ''))
  const [paramsText, setParamsText] = useState('{\n  "positions": 30\n}')
  const [budgetS, setBudgetS] = useState('120')
  const [error, setError] = useState<unknown>(null)
  const [run, setRun] = useState<RunState | null>(null)
  /** Only kinds that passed the pilot unlock the full run; a reload locks them again on purpose. */
  const [pilotOk, setPilotOk] = useState<Record<string, boolean>>({})

  const streamRef = useRef<StreamHandle | null>(null)
  const startRun = useDevRuns((s) => s.start)
  const updateRun = useDevRuns((s) => s.update)
  const finishRun = useDevRuns((s) => s.finish)

  useEffect(() => {
    return () => {
      streamRef.current?.abort()
      streamRef.current = null
    }
  }, [])

  function parseParams(): Record<string, unknown> | null {
    try {
      const v = JSON.parse(paramsText) as unknown
      if (v === null || typeof v !== 'object' || Array.isArray(v)) return null
      return v as Record<string, unknown>
    } catch {
      return null
    }
  }

  const params = parseParams()
  const budget = Number(budgetS)
  const budgetOk = Number.isFinite(budget) && budget > 0
  const canStart = Boolean(params) && budgetOk && kind.trim() !== '' && !run

  async function start(pilot: boolean) {
    const base = parseParams()
    if (!base) return
    setError(null)
    const body = {
      kind: kind.trim(),
      params: pilot ? { ...base, positions: PILOT_POSITIONS, pilot: true } : { ...base, pilot: false },
      budget_s: pilot ? Math.min(budget, 60) : budget,
    }

    let jobId: string
    try {
      const created = await devJson<{ job_id: string }>('/dev/experiments', {
        method: 'POST',
        body: JSON.stringify(body),
      })
      jobId = created.job_id
    } catch (e) {
      setError(e)
      return
    }

    const label = `${kind}${pilot ? ` · pilot ${PILOT_POSITIONS} positions` : ' · full'}`
    setRun({ jobId, label, done: 0, total: 0, state: 'running', log: [`job created ${jobId}`] })
    startRun({ jobId, kind: 'bench', label })

    streamRef.current = streamDevExperiment(
      jobId,
      (event: DevExperimentEvent) => {
        setRun((prev) => {
          if (!prev || prev.jobId !== jobId) return prev
          const next = { ...prev, log: [...prev.log.slice(-200)] }
          if (event.type === 'log') {
            // Lines printed by the bench script (or LLM chunks), streamed as is, separate from progress.
            next.log.push(event.data.line)
          } else if (event.type === 'snapshot' || event.type === 'progress') {
            const d = event.data as { done?: number; total?: number; label?: string; ply?: number }
            next.done = d.done ?? next.done
            next.total = d.total ?? next.total
            next.log.push(
              `${next.done}/${next.total || '?'}${d.label ? ` · ${d.label}` : ''}${d.ply !== undefined ? ` · ply ${d.ply}` : ''}`,
            )
            updateRun(jobId, { done: next.done, total: next.total, note: d.label })
          } else if (event.type === 'done') {
            const d = event.data as { state?: string; elapsed_s?: number }
            next.state = d.state ?? 'done'
            next.log.push(`end · ${next.state} · ${d.elapsed_s ?? '?'} s`)
            finishRun(jobId, next.state)
            if (pilot && next.state === 'done') setPilotOk((m) => ({ ...m, [kind.trim()]: true }))
          } else if (event.type === 'error') {
            const d = event.data as { code?: string; message?: string }
            next.log.push(`error · ${d.code ?? ''} ${d.message ?? ''}`)
          }
          return next
        })
      },
      (e) => {
        setRun((prev) => (prev ? { ...prev, log: [...prev.log, `stream error · ${errorText(e)}`] } : prev))
      },
    )
  }

  const fullUnlocked = Boolean(pilotOk[kind.trim()])

  return (
    <Panel title="New run">
      <ErrorBanner error={experiments.error} />
      <ErrorBanner error={error} />
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'flex-start' }}>
        <Field
          label="kind"
          hint={
            benchScripts.length
              ? `bench_script takes {"script": …, "args": […]} in params — scripts: ${benchScripts.join(', ')}`
              : 'Experiment names are set by the server (GET /api/dev/experiments).'
          }
        >
          <select
            value={kind}
            onChange={(e) => setPicked(e.target.value)}
            className="mono"
            style={{ minWidth: 220 }}
            disabled={!kinds.length}
          >
            {kinds.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </Field>

        <Field
          label="budget_s"
          error={budgetOk ? undefined : 'must be positive.'}
          hint="Cap for the whole job. Pilots are cut at 60 s."
        >
          <input value={budgetS} onChange={(e) => setBudgetS(e.target.value)} style={{ width: 90 }} />
        </Field>

        <Field label="params (JSON)" error={params ? undefined : 'not a JSON object.'}>
          <textarea
            value={paramsText}
            onChange={(e) => setParamsText(e.target.value)}
            rows={4}
            className="mono"
            style={{ minWidth: 280 }}
          />
        </Field>
      </div>

      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginTop: 8 }}>
        <Button variant="primary" disabled={!canStart} onClick={() => void start(true)}>
          pilot {PILOT_POSITIONS} positions
        </Button>
        <Button
          disabled={!canStart || !fullUnlocked}
          onClick={() => void start(false)}
          title={fullUnlocked ? '' : 'pass the pilot first'}
        >
          full run
        </Button>
        {fullUnlocked ? (
          <Tag tone="good">pilot passed — full run unlocked</Tag>
        ) : (
          <Tag tone="warn">
            locked — the <b>{kind || 'kind'}</b> pilot has not succeeded yet
          </Tag>
        )}
        {run ? (
          <>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => {
                // Experiments run in the /api/dev/experiments runner, not /api/jobs.
                void cancelDevExperiment(run.jobId).catch((e: unknown) => setError(e))
              }}
            >
              cancel
            </button>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => {
                streamRef.current?.abort()
                streamRef.current = null
                setRun(null)
              }}
            >
              remove from screen
            </button>
          </>
        ) : null}
      </div>

      <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
        Why the full run waits for a pilot: a full run can be hundreds of positions × several branches at minutes per
        branch. Running that with wrong settings throws it all away.
      </p>

      {run ? (
        <div style={{ marginTop: 'var(--sp-3)' }}>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <b>{run.label}</b>
            <span className="mono" style={{ fontSize: 'var(--fs-sm)' }}>
              {run.jobId}
            </span>
            <Tag tone={run.state === 'done' ? 'good' : run.state === 'running' ? 'note' : 'warn'}>
              {run.state}
            </Tag>
          </div>
          {run.total > 0 ? (
            <Progress done={run.done} total={run.total} />
          ) : (
            <p style={{ fontSize: 'var(--fs-sm)', color: 'var(--text-muted)' }}>
              No total yet. Without a total no progress bar is drawn.
            </p>
          )}
          <pre
            className="mono"
            style={{
              maxHeight: 240,
              overflow: 'auto',
              background: 'var(--bg-sunken)',
              padding: 8,
              fontSize: 'var(--fs-sm)',
            }}
          >
            {run.log.join('\n')}
          </pre>
        </div>
      ) : null}
    </Panel>
  )
}

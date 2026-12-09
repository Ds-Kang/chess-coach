/**
 * The red DEV bar, pinned to the top of every `/dev` tab. It shows at a glance:
 * 1. Simulator state (latency, error rate, fake LLM); the bar gets darker when on, so a forgotten simulator does not
 *    cost half a day of "why is it slow".
 * 2. Engine pool state.
 * 3. Running experiments (job id, progress, cancel).
 *
 * The fake LLM makes zero LLM calls: the server replays a recording (contract section 2 `POST /api/dev/sim`). Nothing
 * on this bar opens the `get_llm()` path.
 */

import { useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import { create } from 'zustand'

import { cancelDevExperiment, devSimActive, isLiveState, postDevSim, useDevHealth } from '../lib/api'
import { useUiStore } from '../store/uiStore'
import type { DevSimPatch } from '../types'
import { Progress, Tag, errorText } from './DevKit'

type DevRun = {
  jobId: string
  /** A category such as 'bench', 'engine', 'experiment', for on-screen text. */
  kind: string
  label: string
  state: string
  done: number
  total: number
  /** The last log line. */
  note?: string
}

type DevRunStore = {
  runs: Record<string, DevRun>
  start: (run: Omit<DevRun, 'state' | 'done' | 'total'> & Partial<DevRun>) => void
  update: (jobId: string, patch: Partial<DevRun>) => void
  finish: (jobId: string, state?: string) => void
  clearFinished: () => void
}

/** A module-level store so it survives tab switches. BenchTab registers runs here, SimBar reads them. */
export const useDevRuns = create<DevRunStore>()((set) => ({
  runs: {},
  start: (run) =>
    set((s) => ({
      runs: {
        ...s.runs,
        [run.jobId]: {
          state: 'running',
          done: 0,
          total: 0,
          ...run,
        } as DevRun,
      },
    })),
  update: (jobId, patch) =>
    set((s) => (s.runs[jobId] ? { runs: { ...s.runs, [jobId]: { ...s.runs[jobId], ...patch } } } : s)),
  finish: (jobId, state = 'done') =>
    set((s) => (s.runs[jobId] ? { runs: { ...s.runs, [jobId]: { ...s.runs[jobId], state } } } : s)),
  clearFinished: () =>
    set((s) => ({
      runs: Object.fromEntries(
        Object.entries(s.runs).filter(([, r]) => isLiveState(r.state)),
      ),
    })),
}))

function isRunActive(run: DevRun): boolean {
  return isLiveState(run.state)
}

const LATENCY_PRESETS: { label: string; ms: number; note: string }[] = [
  { label: 'none', ms: 0, note: 'local as is' },
  { label: 'slow Wi-Fi 200ms', ms: 200, note: 'exceeds the 100 ms first-analysis budget' },
  { label: 'mobile 800ms', ms: 800, note: 'the skeleton must show' },
  { label: 'broken 2.5s', ms: 2500, note: 'exceeds the 1.5 s final-analysis budget' },
]

const ERROR_PRESETS: { label: string; rate: number }[] = [
  { label: '0%', rate: 0 },
  { label: '10%', rate: 0.1 },
  { label: '50%', rate: 0.5 },
  { label: '100%', rate: 1 },
]

export function SimBar(): ReactNode {
  const sim = useUiStore((s) => s.sim)
  const setSim = useUiStore((s) => s.setSim)
  const health = useDevHealth()
  const runs = useDevRuns((s) => s.runs)
  const clearFinished = useDevRuns((s) => s.clearFinished)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [open, setOpen] = useState(false)

  const active = devSimActive(sim)
  const fakeOn = Boolean(sim.fake_llm?.enabled)
  const activeRuns = Object.values(runs).filter(isRunActive)
  const finishedRuns = Object.values(runs).filter((r) => !isRunActive(r))

  // After a reload the store is empty but the server may still be injecting delays and errors, so sync from the health
  // poll's `sim`. Only accept it when updated_at is not older, so a poll sent before the POST does not revert it.
  const serverSim = health.data?.sim
  useEffect(() => {
    if (!serverSim) return
    if ((serverSim.updated_at ?? 0) >= (useUiStore.getState().sim.updated_at ?? 0)) setSim(serverSim)
  }, [serverSim, setSim])

  /** Sends only the knobs being changed; the server applies a partial update. */
  async function apply(patch: DevSimPatch) {
    setPending(true)
    setError(null)
    try {
      const res = await postDevSim(patch)
      // Trust the state the server normalised; the response is an envelope with the state in `sim`.
      setSim(res.sim)
    } catch (e) {
      setError(e)
    } finally {
      setPending(false)
    }
  }

  const pools = health.data?.engine?.pools ?? []
  // pids arrive for the whole engine (chat and batch), not per pool.
  const pids = health.data?.engine?.pids ?? []

  return (
    <div
      style={{
        background: active ? '#8B0000' : '#B22222',
        color: '#FFFFFF',
        borderBottom: `3px solid ${active ? '#FFD700' : '#5C0000'}`,
        padding: '6px var(--gutter)',
        fontSize: 'var(--fs-sm)',
        display: 'grid',
        gap: 6,
        position: 'sticky',
        top: 0,
        zIndex: 40,
      }}
    >
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
        <strong style={{ letterSpacing: '0.08em' }}>DEV</strong>

        <span>
          simulator{' '}
          {active ? (
            <b style={{ color: '#FFD700' }}>
              on — latency {sim.latency_ms ?? 0}ms · errors {Math.round((sim.error_rate ?? 0) * 100)}% ·
              {fakeOn ? ' fake LLM' : ' real LLM'}
            </b>
          ) : (
            <span>off</span>
          )}
        </span>

        <span title={`pid ${pids.join(', ') || '—'}`}>
          engine pools{' '}
          {health.isError ? (
            <b style={{ color: '#FFD700' }}>unreadable</b>
          ) : pools.length ? (
            pools.map((p) => (
              <span key={p.name} style={{ marginRight: 8 }}>
                {p.name} {p.available}/{p.size} free
                {p.leases_waited ? ` · waits ${p.leases_waited}` : ''}
              </span>
            ))
          ) : (
            <span>—</span>
          )}
        </span>

        <span>
          experiments{' '}
          {activeRuns.length ? (
            <b style={{ color: '#FFD700' }}>{activeRuns.length} running</b>
          ) : (
            <span>none</span>
          )}
        </span>

        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          style={{
            marginLeft: 'auto',
            background: 'transparent',
            color: '#FFFFFF',
            border: '1px solid #FFFFFF88',
            borderRadius: 4,
            padding: '1px 8px',
            cursor: 'pointer',
          }}
        >
          {open ? 'collapse' : 'simulator controls'}
        </button>
      </div>

      {activeRuns.length ? (
        <div style={{ display: 'grid', gap: 4 }}>
          {activeRuns.map((r) => (
            <div key={r.jobId} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <span className="mono">
                [{r.kind}] {r.label}
              </span>
              <span style={{ flex: '1 1 220px', maxWidth: 320 }}>
                {r.total > 0 ? (
                  <Progress done={r.done} total={r.total} label={`${r.done}/${r.total}`} />
                ) : (
                  <span>{r.note ?? 'starting'}</span>
                )}
              </span>
              <button
                type="button"
                onClick={() => {
                  // Experiments run in the /api/dev/experiments runner, not /api/jobs.
                  void cancelDevExperiment(r.jobId).catch((e: unknown) => setError(e))
                }}
                style={{
                  background: '#FFFFFF',
                  color: '#8B0000',
                  border: 'none',
                  borderRadius: 4,
                  padding: '1px 8px',
                  cursor: 'pointer',
                }}
              >
                cancel
              </button>
            </div>
          ))}
          {error && !open ? <span style={{ color: '#FFD700' }}>{errorText(error)}</span> : null}
        </div>
      ) : null}

      {open ? (
        <div
          style={{
            background: '#00000033',
            borderRadius: 6,
            padding: 8,
            display: 'grid',
            gap: 8,
          }}
        >
          <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
            <span style={{ minWidth: 92 }}>network latency</span>
            {LATENCY_PRESETS.map((p) => (
              <button
                key={p.ms}
                type="button"
                title={p.note}
                disabled={pending}
                onClick={() => void apply({ latency_ms: p.ms })}
                style={simButtonStyle((sim.latency_ms ?? 0) === p.ms)}
              >
                {p.label}
              </button>
            ))}
          </div>

          <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
            <span style={{ minWidth: 92 }}>error rate</span>
            {ERROR_PRESETS.map((p) => (
              <button
                key={p.rate}
                type="button"
                disabled={pending}
                onClick={() => void apply({ error_rate: p.rate })}
                style={simButtonStyle((sim.error_rate ?? 0) === p.rate)}
              >
                {p.label}
              </button>
            ))}
          </div>

          <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
            <span style={{ minWidth: 92 }}>fake LLM</span>
            <button
              type="button"
              disabled={pending}
              onClick={() => void apply({ fake_llm: !fakeOn })}
              style={simButtonStyle(fakeOn)}
            >
              {fakeOn ? 'on (replaying a recording)' : 'off'}
            </button>
            <span style={{ opacity: 0.85 }}>
              When on, the server replays a recording for the chat SSE — <b>0 LLM calls</b>. The slow first token and
              LLM failure screens can be checked without using any limits.
            </span>
          </div>

          <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
            <button
              type="button"
              disabled={pending}
              onClick={() => void apply({ latency_ms: 0, error_rate: 0, fake_llm: false })}
              style={simButtonStyle(false)}
            >
              turn everything off
            </button>
            {finishedRuns.length ? (
              <button type="button" onClick={clearFinished} style={simButtonStyle(false)}>
                clear {finishedRuns.length} finished experiments
              </button>
            ) : null}
            {pending ? <Tag tone="warn">sending</Tag> : null}
            {error ? <span style={{ color: '#FFD700' }}>{errorText(error)}</span> : null}
          </div>
        </div>
      ) : null}
    </div>
  )
}

function simButtonStyle(on: boolean): CSSProperties {
  return {
    background: on ? '#FFD700' : 'transparent',
    color: on ? '#3A2A00' : '#FFFFFF',
    border: '1px solid #FFFFFF88',
    borderRadius: 4,
    padding: '1px 8px',
    cursor: 'pointer',
    fontWeight: on ? 700 : 400,
  }
}

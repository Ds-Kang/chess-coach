/**
 * Engine lab: runs two settings (A/B) on the same position and compares them side by side.
 *
 * - Results are overlaid on one board, A solid and B dashed. A and B share a colour (the palette's best and
 *   counterfactual are both #0072B2); line shape and the A/B letters next to the arrows tell them apart.
 * - `time_s` cannot be empty: python-chess's `_timeout_for()` sets no wait timeout at all when `limit.time is None`,
 *   so a search can hang for hours. The run button is locked while it is empty.
 * - The estimated time and its measured basis are shown next to the button before running.
 * - The live UCI info stream opens only while the watch toggle is on.
 */

import { useEffect, useRef, useState, type ReactNode } from 'react'

import { postDevEngineSearch, streamAnalysis, type StreamHandle } from '../lib/api'
import { START_FEN, fensAlongUci, isGameOver, legalMoves, sideToMove } from '../lib/chess'
import { formatCp, formatMs, formatNodes, formatScore } from '../lib/format'
import { NEAR_BAND } from '../lib/judgement'
import { arrowStyle } from '../lib/palette'
import type { Analysis, AnalysisEvent, DevEngineSearchRequest, Line } from '../types'
import {
  DevBoard,
  DevLineStrip,
  ErrorBanner,
  Field,
  Panel,
  Tag,
  uciSquares,
  type DevArrowSpec,
} from './DevKit'
import { Button } from '../ui/Button'

const SAVED_POSITIONS: { label: string; fen: string }[] = [
  { label: 'Start position', fen: START_FEN },
  {
    label: 'Italian (4 moves)',
    fen: 'r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 5 4',
  },
  {
    label: 'Giuoco Piano (5 moves)',
    fen: 'r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 6 5',
  },
  {
    label: 'Sicilian Najdorf',
    fen: 'rnbqkb1r/1p3ppp/p2ppn2/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq - 0 7',
  },
  { label: 'Rook endgame', fen: '6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1' },
  { label: 'Pawn endgame', fen: '8/5pk1/6p1/8/5PK1/8/6P1/8 w - - 0 1' },
]

type EngineCfg = {
  threads: number
  hash_mb: number
  mode: 'nodes' | 'depth'
  nodes: number
  depth: number
  /** A string, because an empty state cannot be expressed as a number. */
  time_s: string
  multipv: number
  isolated: boolean
}

const CFG_A: EngineCfg = {
  threads: 1,
  hash_mb: 256,
  mode: 'nodes',
  nodes: 800_000,
  depth: 16,
  time_s: '15',
  multipv: 3,
  isolated: true,
}

const CFG_B: EngineCfg = {
  threads: 8,
  hash_mb: 256,
  mode: 'depth',
  nodes: 800_000,
  depth: 16,
  time_s: '15',
  multipv: 3,
  isolated: true,
}

/** Bench numbers on a reference machine: Hash 256, depth 13, median of 5 runs. */
const NPS_T1 = 1_452_102
const NPS_T8 = 9_954_552

function npsFor(threads: number): number {
  const t = Math.max(1, Math.min(32, threads))
  // T1 1.45 Mnps to T8 9.95 Mnps (6.85x), linear in between; anything above 8 counts as 8.
  const ratio = 1 + ((Math.min(t, 8) - 1) * (NPS_T8 / NPS_T1 - 1)) / 7
  return NPS_T1 * ratio
}

type Estimate = { text: string; basis: string }

function estimate(cfg: EngineCfg): Estimate {
  const timeS = Number(cfg.time_s)
  const cap = Number.isFinite(timeS) && timeS > 0 ? timeS : Number.POSITIVE_INFINITY
  // MultiPV weakens pruning. Measured fit: 800k nodes T1 mpv3 = 0.78 s (0.55 s x 1.42).
  const mpvFactor = 1 + 0.2 * Math.max(0, cfg.multipv - 1)

  if (cfg.mode === 'nodes') {
    const raw = (cfg.nodes / npsFor(cfg.threads)) * mpvFactor
    return {
      text: `estimate ${raw.toFixed(2)} s${raw > cap ? ` (cut at the time cap of ${timeS} s)` : ''}`,
      basis:
        `measured basis (reference machine): bench T1 1.45 Mnps / T8 9.95 Mnps, ` +
        `800k nodes · T1 · MultiPV3 = 0.78 s per search (1278 searches).`,
    }
  }

  // Depth has a heavy tail, so only the median is estimated and the maximum is noted.
  const base = cfg.threads >= 8 ? 0.26 : cfg.threads > 1 ? 0.22 : 0.18
  const raw = base * Math.pow(1.5, cfg.depth - 16) * mpvFactor
  return {
    text:
      `estimated median ${raw.toFixed(2)} s — ` +
      `heavy tail. The measured maximum for the same settings goes up to dozens of times the median`,
    basis:
      `measured basis (reference machine): depth16, 318 candidates, median T1 0.18 s / T8 0.26 s, ` +
      `max T1 1.01 s / T8 9.01 s. ×1.5 per extra depth is a rough extrapolation.`,
  }
}

function CfgEditor({
  name,
  cfg,
  onChange,
}: {
  name: 'A' | 'B'
  cfg: EngineCfg
  onChange: (next: EngineCfg) => void
}): ReactNode {
  const timeError =
    cfg.time_s.trim() === ''
      ? 'time_s cannot be empty. Without it the wait timeout disappears.'
      : !Number.isFinite(Number(cfg.time_s)) || Number(cfg.time_s) <= 0
        ? 'must be positive.'
        : undefined

  return (
    <div style={{ display: 'grid', gap: 6, minWidth: 210 }}>
      <b>Setting {name}</b>
      <Field label="Threads">
        <input
          type="number"
          min={1}
          max={16}
          value={cfg.threads}
          onChange={(e) => onChange({ ...cfg, threads: Number(e.target.value) || 1 })}
        />
      </Field>
      <Field label="Hash (MB)">
        <input
          type="number"
          min={1}
          max={4096}
          step={16}
          value={cfg.hash_mb}
          onChange={(e) => onChange({ ...cfg, hash_mb: Number(e.target.value) || 1 })}
        />
      </Field>
      <Field label="Budget type">
        <select
          value={cfg.mode}
          onChange={(e) => onChange({ ...cfg, mode: e.target.value === 'depth' ? 'depth' : 'nodes' })}
        >
          <option value="nodes">nodes</option>
          <option value="depth">depth</option>
        </select>
      </Field>
      {cfg.mode === 'nodes' ? (
        <Field label="nodes">
          <input
            type="number"
            min={1000}
            step={50_000}
            value={cfg.nodes}
            onChange={(e) => onChange({ ...cfg, nodes: Number(e.target.value) || 1000 })}
          />
        </Field>
      ) : (
        <Field label="depth">
          <input
            type="number"
            min={1}
            max={40}
            value={cfg.depth}
            onChange={(e) => onChange({ ...cfg, depth: Number(e.target.value) || 1 })}
          />
        </Field>
      )}
      <Field
        label="time_s (required)"
        error={timeError}
        hint="build_limit() builds no Limit without time_s."
      >
        <input
          type="text"
          inputMode="decimal"
          value={cfg.time_s}
          aria-invalid={Boolean(timeError)}
          onChange={(e) => onChange({ ...cfg, time_s: e.target.value })}
        />
      </Field>
      <Field label="MultiPV">
        <input
          type="number"
          min={1}
          max={10}
          value={cfg.multipv}
          onChange={(e) => onChange({ ...cfg, multipv: Number(e.target.value) || 1 })}
        />
      </Field>
      <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 'var(--fs-sm)' }}>
        <input
          type="checkbox"
          checked={cfg.isolated}
          onChange={(e) => onChange({ ...cfg, isolated: e.target.checked })}
        />
        Hash isolation (<code className="mono">game=object()</code> on every call)
      </label>
    </div>
  )
}

function cfgValid(cfg: EngineCfg): boolean {
  const t = Number(cfg.time_s)
  return cfg.time_s.trim() !== '' && Number.isFinite(t) && t > 0
}

function toRequest(fen: string, cfg: EngineCfg): DevEngineSearchRequest {
  return {
    fen,
    threads: cfg.threads,
    hash_mb: cfg.hash_mb,
    // The unused side is sent as null, not left out: otherwise the server default nodes=800k applies together with
    // depth and depth mode silently runs like the base budget.
    nodes: cfg.mode === 'nodes' ? cfg.nodes : null,
    depth: cfg.mode === 'depth' ? cfg.depth : null,
    time_s: Number(cfg.time_s),
    multipv: cfg.multipv,
    isolated: cfg.isolated,
  }
}

type LooseAnalysis = Analysis & { seldepth?: number; budget_key?: string }
type Ran = { fen: string; analysis: LooseAnalysis }

export default function EngineLabTab(): ReactNode {
  const [fen, setFen] = useState(SAVED_POSITIONS[2].fen)
  const [a, setA] = useState<EngineCfg>(CFG_A)
  const [b, setB] = useState<EngineCfg>(CFG_B)
  const [ranA, setRanA] = useState<Ran | null>(null)
  const [ranB, setRanB] = useState<Ran | null>(null)
  // A result belongs to the position it searched; after a FEN change its arrows and PV would land on the wrong board.
  const resA = ranA?.fen === fen ? ranA.analysis : null
  const resB = ranB?.fen === fen ? ranB.analysis : null
  const [error, setError] = useState<unknown>(null)
  const [running, setRunning] = useState<'' | 'A' | 'B' | 'both'>('')
  const [elapsed, setElapsed] = useState<{ a?: number; b?: number }>({})
  const [showAllPv, setShowAllPv] = useState(false)
  const [pvOf, setPvOf] = useState<{ side: 'A' | 'B'; rank: number } | null>(null)

  // Watch: live depth events.
  const [watch, setWatch] = useState(false)
  const [watchLog, setWatchLog] = useState<string[]>([])
  const watchRef = useRef<StreamHandle | null>(null)

  useEffect(() => {
    if (!watch) {
      watchRef.current?.abort()
      watchRef.current = null
      return
    }
    // The toggle handler clears the log; a synchronous setState here would render once more.
    const handle = streamAnalysis(
      fen,
      'chat',
      (event: AnalysisEvent) => {
        setWatchLog((log) => {
          const line =
            event.type === 'depth'
              ? `d${(event.data as { depth: number }).depth} · ` +
                `${formatNodes((event.data as { nodes: number }).nodes)} nodes · ` +
                `${formatMs((event.data as { time_ms: number }).time_ms)} · ` +
                ((event.data as { multipv?: Line[] }).multipv ?? [])
                  .map((l) => `${l.rank}. ${l.san} ${formatCp(l.cp, l.mate)}`)
                  .join('  ')
              : event.type === 'done'
                ? `done · d${(event.data as Analysis).depth} · ${formatNodes((event.data as Analysis).nodes)} nodes`
                : `error · ${JSON.stringify(event.data)}`
          return [...log.slice(-60), line]
        })
      },
      (e) => setWatchLog((log) => [...log, `stream error · ${String(e)}`]),
    )
    watchRef.current = handle
    return () => {
      handle.abort()
      watchRef.current = null
    }
  }, [watch, fen])

  async function runOne(side: 'A' | 'B'): Promise<void> {
    const cfg = side === 'A' ? a : b
    const t0 = performance.now()
    const result = (await postDevEngineSearch(toRequest(fen, cfg))) as LooseAnalysis
    const dt = (performance.now() - t0) / 1000
    if (side === 'A') {
      setRanA({ fen, analysis: result })
      setElapsed((e) => ({ ...e, a: dt }))
    } else {
      setRanB({ fen, analysis: result })
      setElapsed((e) => ({ ...e, b: dt }))
    }
  }

  async function run(which: 'A' | 'B' | 'both'): Promise<void> {
    setError(null)
    setRunning(which)
    try {
      // Serial on purpose: fired together they steal engines from each other in the pool and the timing comparison is
      // meaningless.
      if (which === 'A' || which === 'both') await runOne('A')
      if (which === 'B' || which === 'both') await runOne('B')
    } catch (e) {
      setError(e)
    } finally {
      setRunning('')
    }
  }

  const estA = estimate(a)
  const estB = estimate(b)
  const okA = cfgValid(a)
  const okB = cfgValid(b)

  const moves = legalMoves(fen)
  const fenUsable = moves.length > 0
  const fenNote = !fenUsable
    ? isGameOver(fen)
      ? 'This position is already over (0 legal moves). The engine has nothing to give.'
      : 'Could not read the FEN. Paste all 6 fields.'
    : `${sideToMove(fen) === 'white' ? 'White' : 'Black'} to move · ${moves.length} legal moves`

  const arrows: DevArrowSpec[] = []
  const styleA = { ...arrowStyle('best'), dash: null, glyph: 'A', name: 'Setting A' }
  const styleB = {
    ...arrowStyle('counterfactual'),
    glyph: 'B',
    name: 'Setting B',
  }
  if (resA?.multipv?.length) {
    const ranks = showAllPv ? resA.multipv : resA.multipv.slice(0, 1)
    for (const line of ranks) {
      const sq = uciSquares(line.uci)
      if (!sq) continue
      arrows.push({
        ...sq,
        style: line.rank === 1 ? styleA : { ...styleA, width: styleA.width * 0.6 },
        faded: line.rank !== 1,
        label: `A${line.rank}`,
        id: `A${line.rank}`,
      })
    }
  }
  if (resB?.multipv?.length) {
    const ranks = showAllPv ? resB.multipv : resB.multipv.slice(0, 1)
    for (const line of ranks) {
      const sq = uciSquares(line.uci)
      if (!sq) continue
      arrows.push({
        ...sq,
        style: line.rank === 1 ? styleB : { ...styleB, width: styleB.width * 0.6 },
        faded: line.rank !== 1,
        label: `B${line.rank}`,
        id: `B${line.rank}`,
      })
    }
  }

  const bestA = resA?.multipv?.[0]
  const bestB = resB?.multipv?.[0]
  const sameBest = bestA && bestB ? bestA.uci === bestB.uci : null

  const pvLine =
    pvOf && (pvOf.side === 'A' ? resA : resB)?.multipv?.find((l) => l.rank === pvOf.rank)
  const pvFens = pvLine ? fensAlongUci(fen, pvLine.pv_uci.slice(0, 6)) : []

  return (
    <div style={{ display: 'grid', gap: 'var(--sp-4)' }}>
      <ErrorBanner error={error} />

      <Panel title="Position">
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <Field label="Saved positions">
            <select
              value={SAVED_POSITIONS.find((p) => p.fen === fen)?.label ?? ''}
              onChange={(e) => {
                const hit = SAVED_POSITIONS.find((p) => p.label === e.target.value)
                if (hit) setFen(hit.fen)
              }}
            >
              <option value="">(enter manually)</option>
              {SAVED_POSITIONS.map((p) => (
                <option key={p.label} value={p.label}>
                  {p.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="FEN (shown only on the developer screen)" hint={fenNote}>
            <input
              type="text"
              value={fen}
              spellCheck={false}
              onChange={(e) => setFen(e.target.value)}
              className="mono"
              style={{ minWidth: 460, width: '100%' }}
            />
          </Field>
        </div>
      </Panel>

      <div style={{ display: 'flex', gap: 'var(--sp-4)', flexWrap: 'wrap', alignItems: 'flex-start' }}>
        <Panel title="Settings A / B" style={{ flex: '1 1 460px' }}>
          <div style={{ display: 'flex', gap: 'var(--sp-4)', flexWrap: 'wrap' }}>
            <CfgEditor name="A" cfg={a} onChange={setA} />
            <CfgEditor name="B" cfg={b} onChange={setB} />
          </div>

          <div style={{ marginTop: 'var(--sp-3)', display: 'grid', gap: 6 }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <Button
                variant="primary"
                disabled={!okA || !okB || !fenUsable || running !== ''}
                onClick={() => void run('both')}
              >
                Run both A and B
              </Button>
              <Button disabled={!okA || !fenUsable || running !== ''} onClick={() => void run('A')}>
                A only
              </Button>
              <Button disabled={!okB || !fenUsable || running !== ''} onClick={() => void run('B')}>
                B only
              </Button>
              <span style={{ fontSize: 'var(--fs-sm)' }}>
                <b>A</b> {estA.text} · <b>B</b> {estB.text}
              </span>
            </div>
            <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)', margin: 0 }}>
              A — {estA.basis}
              <br />B — {estB.basis}
            </p>
            {running ? (
              <p style={{ fontSize: 'var(--fs-sm)', margin: 0 }}>
                Running ({running}). The two settings run <b>in series</b> — fired at once they would steal engines from
                each other in the pool and the time comparison would be meaningless.
              </p>
            ) : null}
            {!okA || !okB ? (
              <p style={{ color: 'var(--sem-bad)', fontSize: 'var(--fs-sm)', margin: 0 }}>
                Run blocked because <code className="mono">time_s</code> is empty or invalid.
              </p>
            ) : null}
          </div>
        </Panel>

        <Panel
          title="A = solid · B = dashed"
          style={{ flex: '0 0 auto' }}
          right={
            <label style={{ fontSize: 'var(--fs-sm)', display: 'flex', gap: 4, alignItems: 'center' }}>
              <input
                type="checkbox"
                checked={showAllPv}
                onChange={(e) => setShowAllPv(e.target.checked)}
              />
              all MultiPV
            </label>
          }
        >
          <DevBoard fen={fen} arrows={arrows} size={360} />
          <div className="legend" style={{ display: 'flex', gap: 12, fontSize: 'var(--fs-sm)', marginTop: 6 }}>
            <span className="legend-item">
              <b>A</b> solid — {a.mode === 'nodes' ? `${formatNodes(a.nodes)} nodes` : `depth ${a.depth}`}, T
              {a.threads}
            </span>
            <span className="legend-item">
              <b>B</b> dashed — {b.mode === 'nodes' ? `${formatNodes(b.nodes)} nodes` : `depth ${b.depth}`}, T
              {b.threads}
            </span>
          </div>
          <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
            A and B have <b>the same colour</b> (the palette's best and counterfactual are both #0072B2). They differ by line shape and letter —
            the real thing behind "never tell meaning by colour alone".
          </p>
        </Panel>
      </div>

      <Panel title="Results">
        {!resA && !resB ? (
          <p className="empty-state">Not run yet. Press a button above.</p>
        ) : (
          <>
            <table className="table">
              <thead>
                <tr>
                  <th></th>
                  <th>Depth</th>
                  <th>seldepth</th>
                  <th>Nodes</th>
                  <th>Engine time</th>
                  <th>Round trip</th>
                  <th>exact</th>
                  <th>cached</th>
                  <th>budget_key</th>
                  <th>engine_id</th>
                </tr>
              </thead>
              <tbody>
                {(['A', 'B'] as const).map((side) => {
                  const r = side === 'A' ? resA : resB
                  const wall = side === 'A' ? elapsed.a : elapsed.b
                  if (!r) return null
                  return (
                    <tr key={side}>
                      <td>
                        <b>{side}</b>
                      </td>
                      <td className="num">{r.depth}</td>
                      <td className="num">{r.seldepth ?? '—'}</td>
                      <td className="num">{formatNodes(r.nodes)}</td>
                      <td className="num">{formatMs(r.time_ms)}</td>
                      <td className="num">{wall ? `${wall.toFixed(2)}s` : '—'}</td>
                      <td>{r.exact ? <Tag tone="good">exact</Tag> : <Tag tone="warn">bound/cap</Tag>}</td>
                      <td>{r.cached ? <Tag tone="note">cache</Tag> : <Tag tone="muted">new search</Tag>}</td>
                      <td className="mono">{r.budget_key ?? '—'}</td>
                      <td className="mono">{r.engine_id}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>

            {sameBest !== null ? (
              <p style={{ fontSize: 'var(--fs-sm)' }}>
                best move {sameBest ? <Tag tone="good">same</Tag> : <Tag tone="warn">different</Tag>}
                {bestA && bestB ? (
                  <>
                    {' '}
                    — A {bestA.san} ({formatScore(bestA.score, bestA.mate)}) / B {bestB.san} (
                    {formatScore(bestB.score, bestB.mate)}), score difference{' '}
                    <b>{Math.abs(bestA.score - bestB.score).toFixed(2)}</b>
                    {Math.abs(bestA.score - bestB.score) <= NEAR_BAND ? (
                      <> — within the noise floor 2σ={NEAR_BAND} pawns. Do not read it as a setting difference.</>
                    ) : null}
                  </>
                ) : null}
              </p>
            ) : null}

            <div style={{ display: 'flex', gap: 'var(--sp-4)', flexWrap: 'wrap' }}>
              {(['A', 'B'] as const).map((side) => {
                const r = side === 'A' ? resA : resB
                if (!r) return null
                return (
                  <div key={side} style={{ flex: '1 1 320px' }}>
                    <h4 style={{ fontSize: 'var(--fs-sm)', margin: '0 0 4px' }}>{side} MultiPV</h4>
                    <table className="table">
                      <thead>
                        <tr>
                          <th>#</th>
                          <th>Move</th>
                          <th>cp</th>
                          <th>Score</th>
                          <th>PV</th>
                        </tr>
                      </thead>
                      <tbody>
                        {r.multipv.map((l) => (
                          <tr key={l.rank}>
                            <td className="num">{l.rank}</td>
                            <td className="san">{l.san}</td>
                            <td className="num">{formatCp(l.cp, l.mate)}</td>
                            <td className="num">{formatScore(l.score, l.mate)}</td>
                            <td>
                              <button
                                type="button"
                                className="btn-quiet"
                                onClick={() => setPvOf({ side, rank: l.rank })}
                              >
                                show on board
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )
              })}
            </div>

            {pvLine ? (
              <div style={{ marginTop: 'var(--sp-3)' }}>
                <h4 style={{ fontSize: 'var(--fs-sm)' }}>
                  {pvOf?.side} #{pvOf?.rank} — line after {pvLine.san}
                </h4>
                <DevLineStrip
                  fens={pvFens}
                  captions={pvLine.pv_san.slice(0, pvFens.length)}
                  size={104}
                />
              </div>
            ) : null}
          </>
        )}
      </Panel>

      <Panel
        title="watch — live depth events"
        right={
          <label style={{ fontSize: 'var(--fs-sm)', display: 'flex', gap: 4, alignItems: 'center' }}>
            <input
              type="checkbox"
              checked={watch}
              onChange={(e) => {
                if (e.target.checked) setWatchLog([])
                setWatch(e.target.checked)
              }}
            />
            on
          </label>
        }
      >
        {watch ? (
          <pre
            className="mono"
            style={{
              maxHeight: 220,
              overflow: 'auto',
              background: 'var(--bg-sunken)',
              padding: 8,
              fontSize: 'var(--fs-sm)',
              margin: 0,
            }}
          >
            {watchLog.length ? watchLog.join('\n') : 'Connected. Waiting for the first event.'}
          </pre>
        ) : (
          <p className="empty-state">Off — no connection is made at all.</p>
        )}
        <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
          This stream is the app path <code className="mono">GET /api/positions/stream</code>. The budget is the app default
          (<code className="mono">chat</code>) and <b>does not follow the A/B settings above</b> — the server sends only d6, d10, d14 and
          the last (contract section 3). For raw UCI info per setting, ask backend-dev for a dedicated stream.
        </p>
      </Panel>
    </div>
  )
}

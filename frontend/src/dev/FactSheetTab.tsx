/**
 * The fact-sheet tab: board on the left, JSON tree on the right.
 *
 * - Clicking a JSON node shows the square or move it points to on the board, so a wrong square in a sheet field does
 *   not go unnoticed behind correct-looking numbers.
 * - Hovering any SAN shows a mini board after that move (the user cannot read SAN, so /dev keeps that rule too). PVs
 *   are mini-board strips, not SAN lists.
 * - Seven lint badges: legality, label-threshold match, near_threshold, honesty contradictions, label_band, ok_moves
 *   inclusion, rank match. The server's (`lint` of `GET /api/dev/factsheet`) and values recomputed here are shown
 *   side by side; a disagreement is a signal in itself.
 *
 * No LLM calls: the fact sheet is complete with the engine and `locales/ko/render.py` alone (contract section 0).
 */

import { useMemo, useState, type ReactNode } from 'react'

import { fetchDevFactSheet } from '../lib/api'
import { fenAfter, fensAlongUci, legalMoves, sideToMove } from '../lib/chess'
import { formatDrop, formatScore } from '../lib/format'
import { NEAR_BAND, isNearThreshold, labelForDrop, thresholdDistance } from '../lib/judgement'
import { judgementStyle } from '../lib/palette'
import { isUciShape } from '../lib/squares'
import type { BudgetName, DevFactSheet, FactSheet, Line, Sq } from '../types'
import {
  DevBoard,
  DevLineStrip,
  ErrorBanner,
  Field,
  JsonTree,
  Panel,
  Tag,
  errorText,
  uciSquares,
  type DevArrowSpec,
  type DevMarkSpec,
} from './DevKit'
import { Button } from '../ui/Button'

const BUDGETS: BudgetName[] = ['chat', 'base', 'screen', 'threat']

const SQUARE_RE = /^[a-h][1-8]$/

/** Collects every square and move in the selected JSON subtree, including fields of unknown shape. */
function collectRefs(value: unknown): { squares: Sq[]; ucis: string[] } {
  const squares: Sq[] = []
  const ucis: string[] = []

  const walk = (v: unknown, d: number) => {
    if (d > 6) return
    if (typeof v === 'string') {
      if (isUciShape(v)) ucis.push(v)
      else if (SQUARE_RE.test(v)) squares.push(v)
      return
    }
    if (Array.isArray(v)) {
      for (const item of v) walk(item, d + 1)
      return
    }
    if (v && typeof v === 'object') {
      for (const item of Object.values(v as Record<string, unknown>)) walk(item, d + 1)
    }
  }
  walk(value, 0)
  return { squares: [...new Set(squares)], ucis: [...new Set(ucis)] }
}

/** Picks the arrow/square kind from the path prefix; kinds differ by line shape, not colour. */
function kindForPath(path: string): { arrow: string; mark: string } {
  if (path.startsWith('threats')) return { arrow: 'threat', mark: 'hanging' }
  if (path.startsWith('counterfactual')) return { arrow: 'counterfactual', mark: 'selected' }
  if (path.startsWith('engine.played')) return { arrow: 'played', mark: 'last_move' }
  if (path.startsWith('engine.multipv[0]')) return { arrow: 'best', mark: 'selected' }
  if (path.startsWith('engine.multipv')) return { arrow: 'alt', mark: 'selected' }
  if (path.startsWith('engine_plan.pawn_breaks')) return { arrow: 'break', mark: 'selected' }
  if (path.startsWith('engine_plan')) return { arrow: 'plan', mark: 'selected' }
  if (path.startsWith('tactics.pins')) return { arrow: 'pin', mark: 'worst_piece' }
  if (path.startsWith('tactics.hanging')) return { arrow: 'threat', mark: 'hanging' }
  if (path.includes('worst_piece')) return { arrow: 'alt', mark: 'worst_piece' }
  if (path.includes('open_files')) return { arrow: 'alt', mark: 'open_file' }
  return { arrow: 'alt', mark: 'selected' }
}

// Client-side linter. Judgement thresholds and 2-sigma come from `lib/judgement` (shared/judgement_rules.json).
type LintRow = { key: string; label: string; ok: boolean | null; detail: string }

/** For reading fields that are not in the contract types (engine.played.rank). */
type LooseFactSheet = FactSheet
type PlayedLine = Line & { rank?: number | null }

function clientLint(fs: LooseFactSheet): LintRow[] {
  const rows: LintRow[] = []
  const fen = fs.context?.fen ?? ''
  const legal = new Set(legalMoves(fen).map((m) => m.uci))
  const mp = fs.engine?.multipv ?? []
  const played = (fs.engine?.played ?? null) as PlayedLine | null
  const j = fs.engine?.judgement ?? null

  if (!legal.size) {
    rows.push({ key: 'legal', label: 'Legality', ok: null, detail: 'Could not list legal moves from the FEN.' })
  } else {
    const bad = [...mp.map((l) => l.uci), ...(played ? [played.uci] : [])].filter(
      (u) => u && !legal.has(u),
    )
    rows.push({
      key: 'legal',
      label: 'Legality',
      ok: bad.length === 0,
      detail: bad.length ? `uci that are not legal moves: ${bad.join(', ')}` : `${mp.length} multipv + played all legal`,
    })
  }

  if (!j) {
    rows.push({ key: 'label', label: 'Label·threshold', ok: null, detail: 'No judgement (no played move).' })
  } else if (j.label === 'unjudged') {
    rows.push({ key: 'label', label: 'Label·threshold', ok: null, detail: 'Already decided, so the judgement is withheld.' })
  } else {
    // A move where the winning side kept +5 or more is ok regardless of the drop (decided-game relief).
    const expect = j.decided === 'winning' ? 'ok' : labelForDrop(j.drop)
    rows.push({
      key: 'label',
      label: 'Label·threshold',
      ok: expect === j.label,
      detail: `drop ${j.drop.toFixed(2)} (${formatDrop(j.drop)}) -> expected ${expect} / actual ${j.label}`,
    })

    // near_threshold follows the 2-sigma = 0.2 pawn rule; a move made ok by decided-game relief is not near.
    const dist = thresholdDistance(j.drop)
    rows.push({
      key: 'near',
      label: 'near_threshold',
      ok: j.near_threshold === (j.decided === 'winning' ? false : isNearThreshold(j.drop)),
      detail: `distance to threshold ${dist.toFixed(2)} -> expected ${dist <= NEAR_BAND} / actual ${j.near_threshold}`,
    })
  }

  if (j) {
    const honesty = j.honesty_text ?? ''
    const saysSmall = /차이가? 작|단정|확실하지/.test(honesty)
    const ok = j.near_threshold ? honesty.trim().length > 0 && saysSmall : true
    rows.push({
      key: 'honesty',
      label: 'Honesty contradiction',
      ok,
      detail: j.near_threshold
        ? ok
          ? 'Near a threshold, and the text avoids asserting.'
          : `Near a threshold, but honesty_text does not say so: "${honesty}"`
        : `Far from a threshold. Text: "${honesty || '(none)'}"`,
    })

    // label_band has length 2, weaker to stronger.
    const band = j.label_band ?? []
    rows.push({
      key: 'band',
      label: 'label_band',
      ok: Array.isArray(band) && band.length === 2 && band.includes(j.label),
      detail: `band ${JSON.stringify(band)} · label ${j.label}`,
    })
  }

  // A move that ended in a claimed draw and the move that allowed it drop the played move from the acceptable
  // alternatives, and the engine's top move too if it is that move. A move that saved a losing game
  // (`draw_outcome: 'saved'`) has no alternatives at all, since other moves lose.
  if (j && mp.length) {
    const okMoves = j.ok_moves ?? []
    const bestSan = mp[0].san
    const bestIn = okMoves.includes(bestSan)
    const playedIn = played ? okMoves.includes(played.san) : null
    const saved = j.draw_outcome === 'saved'
    const dropsPlayed = Boolean(j.draw || j.allowed_draw)
    const bestExpected = !(dropsPlayed && played && played.san === bestSan)
    const consistent = saved
      ? okMoves.length === 0
      : (bestIn || !bestExpected) &&
        (playedIn === null || (playedIn ? !dropsPlayed && (j.label === 'ok' || j.label === 'best') : true))
    rows.push({
      key: 'okmoves',
      label: 'ok_moves inclusion',
      ok: consistent,
      detail: saved
        ? `saved draw: ${okMoves.length} decent alternatives (there should be none)`
        : `best move ${bestSan} ${bestIn ? 'included' : 'missing'}` +
          (played ? ` · played ${played.san} ${playedIn ? 'included' : 'not included'} · label ${j.label}` : ''),
    })
  }

  if (played) {
    const idx = mp.findIndex((l) => l.uci === played.uci)
    const expected = idx >= 0 ? idx + 1 : null
    const actual = played.rank ?? null
    rows.push({
      key: 'rank',
      label: 'Rank match',
      ok: expected === null ? actual === null || actual === undefined : actual === expected,
      detail:
        expected === null
          ? `played move is not in MultiPV -> rank must be null (actual ${String(actual)})`
          : `multipv #${expected} · rank ${String(actual)}`,
    })
  }

  return rows
}

/** A SAN that shows a mini board of the position after that move on hover or focus. */
function SanChip({ san, uci, fen }: { san: string; uci?: string; fen: string }): ReactNode {
  const [hover, setHover] = useState(false)
  const after = uci ? fenAfter(fen, uci) : null
  const sq = uci ? uciSquares(uci) : null

  return (
    <span
      style={{ position: 'relative', display: 'inline-block' }}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      onFocus={() => setHover(true)}
      onBlur={() => setHover(false)}
      tabIndex={0}
    >
      <span className="san" style={{ textDecoration: 'underline dotted', cursor: 'help' }}>
        {san}
      </span>
      {hover && after ? (
        <span
          style={{
            position: 'absolute',
            zIndex: 20,
            top: '100%',
            left: 0,
            background: 'var(--bg-raised)',
            border: '1px solid var(--border)',
            borderRadius: 'var(--radius-control)',
            boxShadow: 'var(--shadow-2)',
            padding: 4,
          }}
        >
          <DevBoard
            fen={after}
            size={150}
            coords={false}
            arrows={sq ? [{ ...sq, kind: 'played' }] : []}
            caption={san}
          />
        </span>
      ) : null}
    </span>
  )
}

export default function FactSheetTab(): ReactNode {
  const [fen, setFen] = useState('r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 6 5')
  const [budget, setBudget] = useState<BudgetName>('chat')
  const [data, setData] = useState<DevFactSheet | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState<{ path: string; value: unknown } | null>(null)

  const fs = (data?.factsheet ?? null) as LooseFactSheet | null

  async function run() {
    setLoading(true)
    setError(null)
    try {
      setData(await fetchDevFactSheet(fen, budget))
      setSelected(null)
    } catch (e) {
      // The previous sheet belongs to another request; leaving it under the error would read as this one's result.
      setData(null)
      setSelected(null)
      setError(e)
    } finally {
      setLoading(false)
    }
  }

  const lint = useMemo(() => (fs ? clientLint(fs) : []), [fs])

  // The board shows the selected node if there is one, otherwise the default set.
  const { arrows, marks } = useMemo(() => {
    const arrowsOut: DevArrowSpec[] = []
    const marksOut: DevMarkSpec[] = []
    if (!fs) return { arrows: arrowsOut, marks: marksOut }

    if (selected) {
      const kinds = kindForPath(selected.path)
      const refs = collectRefs(selected.value)
      for (const uci of refs.ucis) {
        const sq = uciSquares(uci)
        if (sq) arrowsOut.push({ ...sq, kind: kinds.arrow, id: `sel-${uci}` })
      }
      for (const square of refs.squares) {
        marksOut.push({ square, kind: kinds.mark, id: `sel-${square}` })
      }
      return { arrows: arrowsOut, marks: marksOut }
    }

    // Default: best move, played move, threat, hanging piece, worst piece.
    const best = fs.engine?.multipv?.[0]
    if (best) {
      const sq = uciSquares(best.uci)
      if (sq) arrowsOut.push({ ...sq, kind: 'best', id: 'best' })
    }
    const played = fs.engine?.played
    if (played) {
      const sq = uciSquares(played.uci)
      if (sq) arrowsOut.push({ ...sq, kind: 'played', id: 'played' })
    }
    const threat = fs.threats?.before_my_move
    if (threat) {
      for (const square of threat.targets ?? []) marksOut.push({ square, kind: 'hanging', id: `t-${square}` })
    }
    for (const h of fs.tactics?.hanging ?? []) {
      marksOut.push({ square: h.square, kind: 'hanging', id: `h-${h.square}` })
    }
    const myColor = fs.context?.my_color
    const worst = (myColor ? fs.features?.now?.worst_piece?.[myColor] : undefined) as
      | Record<string, unknown>
      | undefined
    const worstSquare = worst?.square
    if (typeof worstSquare === 'string') {
      marksOut.push({ square: worstSquare, kind: 'worst_piece', id: 'worst' })
    }

    return { arrows: arrowsOut, marks: marksOut }
  }, [fs, selected])

  const j = fs?.engine?.judgement ?? null
  const badgeStyle = j ? judgementStyle(j.label) : null
  const playedUci = fs?.engine?.played?.uci
  const badgeSquare = playedUci ? uciSquares(playedUci)?.to : undefined

  const pv = fs?.engine?.multipv?.[0]
  const pvFens = pv && fs ? fensAlongUci(fs.context.fen, pv.pv_uci.slice(0, 6)) : []

  const serverLint = data?.lint

  return (
    <div style={{ display: 'grid', gap: 'var(--sp-4)' }}>
      <ErrorBanner error={error} />

      <Panel title="Request">
        <div style={{ display: 'flex', gap: 8, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <Field label="FEN" hint={`${sideToMove(fen) === 'white' ? 'White' : 'Black'} to move`}>
            <input
              value={fen}
              onChange={(e) => setFen(e.target.value)}
              className="mono"
              spellCheck={false}
              style={{ minWidth: 440 }}
            />
          </Field>
          <Field label="budget">
            <select value={budget} onChange={(e) => setBudget(e.target.value as BudgetName)}>
              {BUDGETS.map((b) => (
                <option key={b} value={b}>
                  {b}
                </option>
              ))}
            </select>
          </Field>
          <Button variant="primary" disabled={loading} onClick={() => void run()}>
            Get fact sheet
          </Button>
          {loading ? <Tag tone="note">running the engine</Tag> : null}
        </div>
        <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
          It requests only when the button is pressed. Mounting never runs the engine — one request can run the base once + after
          the played move once + the threat probe, so just opening the screen would lock the pool.
        </p>
      </Panel>

      {fs ? (
        <>
          <Panel title="Linter">
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>
              {lint.map((row) => (
                <Tag
                  key={row.key}
                  tone={row.ok === null ? 'muted' : row.ok ? 'good' : 'bad'}
                  title={row.detail}
                >
                  {row.ok === null ? '—' : row.ok ? '✓' : '✕'} {row.label}
                </Tag>
              ))}
              {serverLint ? (
                <Tag tone={serverLint.ok ? 'good' : 'bad'}>
                  server lint {serverLint.ok ? 'passed' : `${serverLint.issues.length} issues`}
                </Tag>
              ) : (
                <Tag tone="muted">no server lint</Tag>
              )}
            </div>
            <table className="table">
              <tbody>
                {lint.map((row) => (
                  <tr key={row.key}>
                    <td style={{ whiteSpace: 'nowrap' }}>{row.label}</td>
                    <td>{row.ok === null ? 'withheld' : row.ok ? 'passed' : 'mismatch'}</td>
                    <td className="mono" style={{ fontSize: 'var(--fs-sm)' }}>
                      {row.detail}
                    </td>
                  </tr>
                ))}
                {(serverLint?.issues ?? []).map((issue, i) => (
                  <tr key={`srv-${i}`}>
                    <td style={{ whiteSpace: 'nowrap' }}>server · {issue.kind}</td>
                    <td>mismatch</td>
                    <td className="mono" style={{ fontSize: 'var(--fs-sm)' }}>
                      {issue.detail}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>

          <div style={{ display: 'flex', gap: 'var(--sp-4)', alignItems: 'flex-start', flexWrap: 'wrap' }}>
            <Panel
              title={selected ? `Board — ${selected.path}` : 'Board — default view'}
              style={{ flex: '0 0 auto' }}
              right={
                selected ? (
                  <button type="button" className="btn-quiet" onClick={() => setSelected(null)}>
                    clear selection
                  </button>
                ) : null
              }
            >
              <DevBoard
                fen={fs.context.fen}
                orientation={fs.context.my_color}
                arrows={arrows}
                marks={marks}
                badges={
                  badgeStyle && badgeSquare && badgeStyle.glyph
                    ? [
                        {
                          square: badgeSquare,
                          glyph: badgeStyle.glyph,
                          color: badgeStyle.color,
                          text: badgeStyle.text,
                        },
                      ]
                    : []
                }
                size={380}
              />
              {j ? (
                <p style={{ fontSize: 'var(--fs-sm)' }}>
                  judgement <b>{badgeStyle?.name}</b> · {formatDrop(j.drop)} ·{' '}
                  {j.near_threshold ? <Tag tone="warn">near threshold ≈</Tag> : null} confidence {j.confidence}
                  <br />
                  <span style={{ color: 'var(--text-muted)' }}>{j.honesty_text}</span>
                </p>
              ) : null}
              <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
                Click any line in the JSON on the right. Every square (e4) and move (e2e4) in that subtree is collected
                and put on the board.
              </p>
            </Panel>

            <Panel title="Fact sheet JSON" style={{ flex: '1 1 380px', minWidth: 320 }}>
              <div
                style={{
                  maxHeight: 520,
                  overflow: 'auto',
                  background: 'var(--bg-sunken)',
                  padding: 8,
                  borderRadius: 'var(--radius-row)',
                }}
              >
                <JsonTree
                  value={fs}
                  openDepth={2}
                  selectedPath={selected?.path}
                  onSelect={(path, value) => setSelected({ path, value })}
                />
              </div>
            </Panel>
          </div>

          <Panel title="MultiPV — hover any SAN to see the board">
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Move</th>
                  <th>Score</th>
                  <th>PV</th>
                </tr>
              </thead>
              <tbody>
                {(fs.engine?.multipv ?? []).map((l) => (
                  <tr key={l.rank}>
                    <td className="num">{l.rank}</td>
                    <td>
                      <SanChip san={l.san} uci={l.uci} fen={fs.context.fen} />
                    </td>
                    <td className="num">
                      {formatScore(l.score, l.mate)}
                      {/* Stale line: a value from a shallower depth than the top line, so it cannot be compared with it. */}
                      {l.stale ? <span className="chip">value from a shallower search</span> : null}
                    </td>
                    <td>
                      {l.pv_san.slice(0, 8).map((san, i) => (
                        <span key={i} style={{ marginRight: 6 }}>
                          <SanChip
                            san={san}
                            uci={l.pv_uci[i]}
                            fen={fensAlongUci(fs.context.fen, l.pv_uci.slice(0, i))[i - 1] ?? fs.context.fen}
                          />
                        </span>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {pv ? (
              <>
                <h4 style={{ fontSize: 'var(--fs-sm)', margin: 'var(--sp-3) 0 4px' }}>
                  best-line mini-board strip
                </h4>
                <DevLineStrip fens={pvFens} captions={pv.pv_san.slice(0, pvFens.length)} size={104} />
              </>
            ) : null}
          </Panel>

          <Panel title="coverage — what was not computed">
            <p style={{ fontSize: 'var(--fs-sm)' }}>
              {(fs.coverage?.not_computed ?? []).length
                ? (fs.coverage?.not_computed ?? []).map((id) => (
                    <Tag key={id} tone="muted">
                      {id}
                    </Tag>
                  ))
                : 'Everything was computed.'}
            </p>
          </Panel>
        </>
      ) : loading ? null : (
        <p className="empty-state">{error ? errorText(error) : 'Not fetched yet.'}</p>
      )}
    </div>
  )
}

/**
 * The overlay gallery: every visual element on one screen.
 *
 * - All arrow kinds, square marks and judgement badges.
 * - A red-green colour-vision simulator (SVG `feColorMatrix`); meanings must still differ with it on. `best` and
 *   `counterfactual` have exactly the same colour (both #0072B2), so only dash and glyph tell them apart.
 * - Palette values can be changed on the fly, producing JSON to paste into `shared/viz_palette.json`. The screen writes
 *   no files.
 *
 * The colour-vision matrices are the Vienot/Brettel approximation: for review only, never the basis for "distinguishable
 * by colour". That basis is the palette's `contrast_note_ko` numbers.
 */

import { useMemo, useState, type ReactNode } from 'react'

import { ArrowKind, SquareKind, arrowStyleFrom, judgementStyle, palette, squareStyleFrom } from '../lib/palette'
import {
  CVD_LABEL_KO,
  CvdFilters,
  CvdMode,
  DevBoard,
  ErrorBanner,
  Field,
  Panel,
  Tag,
  cvdFilterStyle,
} from './DevKit'
import { Button } from '../ui/Button'
import { ChipButton } from '../ui/Chip'

// Raw palette shapes, the thing being edited.
type RawSem = {
  color: string
  dash: string | null
  width: number
  glyph: string
  okabe_ito_ko?: string
  contrast_note_ko?: string
  outline?: { color: string; alpha: number }
}

type RawSq = {
  fill: string
  alpha: number
  pattern: string | null
  outline: string | null
  role_color?: boolean
  border?: string
  contrast_note_ko?: string
}

type RawJudge = { glyph: string; color: string; text: string; contrast_note_ko?: string }

const EMPTY_FEN = '8/8/8/8/8/8/8/8 w - - 0 1'
const PIECES_FEN = '8/8/5n2/8/8/2B5/8/8 w - - 0 1'

const SEM_KEYS = Object.keys(ArrowKind)
const SQ_KEYS = Object.keys(SquareKind)
/** "Everything on one board": a square per square kind, clear of the pieces, arrows and badges. */
const ALL_MARK_SQUARES = ['a1', 'b2', 'c1', 'd2', 'e1', 'f2', 'g1', 'h2', 'a3', 'e3', 'g3', 'b1', 'd1', 'f1', 'h1']

/**
 * `palette.judgement` mixes string-valued keys (note_ko) with the badge entries; keep the badges,
 * with the glyph the board draws (the book badge is a word from the pack).
 */
function judgementEntries(): [string, RawJudge][] {
  return Object.entries(palette.judgement)
    .filter(
      (entry): entry is [string, Omit<RawJudge, 'glyph'>] =>
        typeof entry[1] === 'object' && entry[1] !== null && 'color' in (entry[1] as object),
    )
    .map(([key, v]) => [key, { ...v, glyph: judgementStyle(key).glyph }])
}

function semOf(kind: string, edits: Record<string, Partial<RawSem>>): RawSem {
  const base = palette.semantic[kind] as unknown as RawSem
  return { ...base, ...(edits[kind] ?? {}) }
}

function sqOf(kind: string, edits: Record<string, Partial<RawSq>>): RawSq {
  const base = palette.squares[kind] as unknown as RawSq
  return { ...base, ...(edits[kind] ?? {}) }
}

export default function OverlayGalleryTab(): ReactNode {
  const [cvd, setCvd] = useState<CvdMode>('none')
  const [withPieces, setWithPieces] = useState(false)
  const [semEdits, setSemEdits] = useState<Record<string, Partial<RawSem>>>({})
  const [sqEdits, setSqEdits] = useState<Record<string, Partial<RawSq>>>({})
  const [copyNote, setCopyNote] = useState('')
  const [copyError, setCopyError] = useState<unknown>(null)

  const fen = withPieces ? PIECES_FEN : EMPTY_FEN
  const edited = Object.keys(semEdits).length + Object.keys(sqEdits).length > 0

  const exportJson = useMemo(() => {
    const semantic: Record<string, RawSem> = {}
    for (const k of SEM_KEYS) semantic[k] = semOf(k, semEdits)
    const squares: Record<string, RawSq> = {}
    for (const k of SQ_KEYS) squares[k] = sqOf(k, sqEdits)
    return JSON.stringify({ semantic, squares }, null, 2)
  }, [semEdits, sqEdits])

  async function copyJson() {
    setCopyError(null)
    try {
      await navigator.clipboard.writeText(exportJson)
      setCopyNote('Copied. Paste over the semantic · squares keys of shared/viz_palette.json.')
    } catch (e) {
      setCopyError(e)
      setCopyNote('')
    }
  }

  return (
    <div style={{ display: 'grid', gap: 'var(--sp-4)' }}>
      <CvdFilters />

      <Panel title="View settings">
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 'var(--fs-sm)', color: 'var(--text-muted)' }}>colour-vision simulator</span>
          {(Object.keys(CVD_LABEL_KO) as CvdMode[]).map((mode) => (
            <ChipButton key={mode} pressed={cvd === mode} onClick={() => setCvd(mode)}>
              {CVD_LABEL_KO[mode]}
            </ChipButton>
          ))}
          <label style={{ fontSize: 'var(--fs-sm)', display: 'flex', gap: 4, alignItems: 'center' }}>
            <input
              type="checkbox"
              checked={withPieces}
              onChange={(e) => setWithPieces(e.target.checked)}
            />
            overlay on pieces
          </label>
        </div>
        <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
          With pieces on you can see what happens to <b>pin</b> (#111111) on black pieces. That is why only pin has its own
          per-item outline (a white halo).
        </p>
      </Panel>

      {/* The simulator filter applies to this whole wrapper. */}
      <div style={cvdFilterStyle(cvd)}>
        <Panel title={`${SEM_KEYS.length} meaning arrows`}>
          <div style={{ display: 'flex', gap: 'var(--sp-3)', flexWrap: 'wrap' }}>
            {SEM_KEYS.map((kind) => {
              const raw = semOf(kind, semEdits)
              const style = arrowStyleFrom(kind, raw)
              return (
                <figure
                  key={kind}
                  style={{
                    margin: 0,
                    width: 200,
                    border: '1px solid var(--border)',
                    borderRadius: 'var(--radius-control)',
                    padding: 6,
                  }}
                >
                  <DevBoard
                    fen={fen}
                    size={186}
                    coords={false}
                    arrows={[{ from: 'c3', to: 'f6', style }]}
                  />
                  <figcaption style={{ fontSize: 'var(--fs-sm)' }}>
                    <b>
                      {style.glyph} {style.name}
                    </b>{' '}
                    <code className="mono">{kind}</code>
                    <br />
                    <span className="mono">
                      {raw.color} · dash {raw.dash ?? 'null'} · w {raw.width}
                    </span>
                    {raw.outline ? (
                      <>
                        <br />
                        <Tag tone="note">own outline {raw.outline.color}</Tag>
                      </>
                    ) : null}
                    {raw.contrast_note_ko ? (
                      <p style={{ color: 'var(--text-faint)', margin: '2px 0 0' }}>{raw.contrast_note_ko}</p>
                    ) : null}
                  </figcaption>
                </figure>
              )
            })}
          </div>
        </Panel>

        <Panel title={`${SQ_KEYS.length} square marks`}>
          <div style={{ display: 'flex', gap: 'var(--sp-3)', flexWrap: 'wrap' }}>
            {SQ_KEYS.map((kind) => {
              const raw = sqOf(kind, sqEdits)
              const style = squareStyleFrom(kind, raw)
              return (
                <figure
                  key={kind}
                  style={{
                    margin: 0,
                    width: 200,
                    border: '1px solid var(--border)',
                    borderRadius: 'var(--radius-control)',
                    padding: 6,
                  }}
                >
                  <DevBoard
                    fen={fen}
                    size={186}
                    coords={false}
                    marks={[
                      { square: 'd4', style },
                      { square: 'e4', style },
                      { square: 'd5', style },
                    ]}
                  />
                  <figcaption style={{ fontSize: 'var(--fs-sm)' }}>
                    <b>{style.name}</b> <code className="mono">{kind}</code>
                    <br />
                    <span className="mono">
                      {raw.fill} · a{raw.alpha} · {raw.pattern ?? 'no pattern'}
                    </span>
                    {raw.contrast_note_ko ? (
                      <p style={{ color: 'var(--text-faint)', margin: '2px 0 0' }}>{raw.contrast_note_ko}</p>
                    ) : null}
                  </figcaption>
                </figure>
              )
            })}
          </div>
          <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
            d4 is a dark square, e4 and d5 light squares. Items whose fill vanishes on dark squares (worst_piece 1.00:1) keep
            only the pattern — which is why colour must never be painted without a pattern.
          </p>
        </Panel>

        <Panel title="Judgement badges">
          <div style={{ display: 'flex', gap: 'var(--sp-3)', flexWrap: 'wrap', alignItems: 'flex-start' }}>
            <DevBoard
              fen={fen}
              size={260}
              badges={judgementEntries()
                .filter(([, v]) => v.glyph)
                .map(([, v], i) => ({
                  square: ['c3', 'd4', 'e5'][i] ?? 'f6',
                  glyph: v.glyph,
                  color: v.color,
                  text: v.text,
                }))}
              caption="badges only (ok has an empty glyph, so it is not drawn at all)"
            />
            <div style={{ flex: '1 1 260px' }}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Label</th>
                    <th>Glyph</th>
                    <th>Badge</th>
                    <th>Basis</th>
                  </tr>
                </thead>
                <tbody>
                  {judgementEntries().map(([key, v]) => (
                    <tr key={key}>
                      <td>
                        {judgementStyle(key).name} <code className="mono">{key}</code>
                      </td>
                      <td>
                        <b style={{ fontSize: 'var(--fs-lg)' }}>{v.glyph || '(none)'}</b>
                      </td>
                      <td>
                        <span
                          style={{
                            background: v.color,
                            color: v.text,
                            borderRadius: 10,
                            padding: '0 8px',
                            fontWeight: 700,
                          }}
                        >
                          {v.glyph || '·'}
                        </span>
                      </td>
                      <td style={{ fontSize: 'var(--fs-sm)', color: 'var(--text-faint)' }}>
                        {v.contrast_note_ko ?? ''}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p style={{ fontSize: 'var(--fs-sm)' }}>
                <b>mistake (#D55E00) and blunder (#CC0000) are 1.52:1</b>, so colour barely separates them. Severity is
                carried by the number of glyphs (? vs ??).
              </p>
            </div>
          </div>
        </Panel>

        <Panel title="Everything on one board">
          <DevBoard
            fen={PIECES_FEN}
            size={420}
            marks={SQ_KEYS.map((kind, i) => ({
              square: ALL_MARK_SQUARES[i % ALL_MARK_SQUARES.length],
              style: squareStyleFrom(kind, sqOf(kind, sqEdits)),
            }))}
            arrows={SEM_KEYS.map((kind, i) => ({
              from: ['a8', 'b8', 'c8', 'd8', 'e8', 'f8', 'g8', 'h8'][i] ?? 'a8',
              to: ['a5', 'c5', 'd6', 'e6', 'f5', 'g6', 'h6', 'h4'][i] ?? 'a5',
              style: arrowStyleFrom(kind, semOf(kind, semEdits)),
              id: kind,
            }))}
            badges={judgementEntries()
              .filter(([, v]) => v.glyph)
              .map(([, v], i) => ({
                square: ['a4', 'c4', 'e4'][i] ?? 'g4',
                glyph: v.glyph,
                color: v.color,
                text: v.text,
              }))}
            caption={`${SEM_KEYS.length} arrows + ${SQ_KEYS.length} squares + badges at once. Check they still read when overlapping.`}
          />
        </Panel>
      </div>

      <Panel
        title="Palette editor → JSON to paste"
        right={edited ? <Tag tone="warn">edited (not written to the file)</Tag> : <Tag tone="muted">original</Tag>}
      >
        <div style={{ display: 'flex', gap: 'var(--sp-4)', flexWrap: 'wrap' }}>
          <div style={{ flex: '1 1 320px' }}>
            <h4 style={{ fontSize: 'var(--fs-sm)' }}>Meaning arrows</h4>
            {SEM_KEYS.map((kind) => {
              const raw = semOf(kind, semEdits)
              return (
                <div
                  key={kind}
                  style={{ display: 'flex', gap: 6, alignItems: 'flex-end', marginBottom: 4, flexWrap: 'wrap' }}
                >
                  <code className="mono" style={{ minWidth: 106 }}>
                    {kind}
                  </code>
                  <Field label="Colour">
                    <input
                      type="color"
                      value={raw.color}
                      onChange={(e) =>
                        setSemEdits((m) => ({ ...m, [kind]: { ...m[kind], color: e.target.value } }))
                      }
                    />
                  </Field>
                  <Field label="dash">
                    <input
                      value={raw.dash ?? ''}
                      placeholder="(solid)"
                      style={{ width: 84 }}
                      onChange={(e) =>
                        setSemEdits((m) => ({
                          ...m,
                          [kind]: { ...m[kind], dash: e.target.value.trim() === '' ? null : e.target.value },
                        }))
                      }
                    />
                  </Field>
                  <Field label="width">
                    <input
                      type="number"
                      step={0.01}
                      min={0.01}
                      max={0.5}
                      value={raw.width}
                      style={{ width: 74 }}
                      onChange={(e) =>
                        setSemEdits((m) => ({
                          ...m,
                          [kind]: { ...m[kind], width: Number(e.target.value) || raw.width },
                        }))
                      }
                    />
                  </Field>
                  <Field label="glyph">
                    <input
                      value={raw.glyph}
                      style={{ width: 48 }}
                      onChange={(e) =>
                        setSemEdits((m) => ({ ...m, [kind]: { ...m[kind], glyph: e.target.value } }))
                      }
                    />
                  </Field>
                </div>
              )
            })}
          </div>

          <div style={{ flex: '1 1 320px' }}>
            <h4 style={{ fontSize: 'var(--fs-sm)' }}>Square marks</h4>
            {SQ_KEYS.map((kind) => {
              const raw = sqOf(kind, sqEdits)
              return (
                <div
                  key={kind}
                  style={{ display: 'flex', gap: 6, alignItems: 'flex-end', marginBottom: 4, flexWrap: 'wrap' }}
                >
                  <code className="mono" style={{ minWidth: 106 }}>
                    {kind}
                  </code>
                  <Field label="fill">
                    <input
                      type="color"
                      value={raw.fill}
                      onChange={(e) =>
                        setSqEdits((m) => ({ ...m, [kind]: { ...m[kind], fill: e.target.value } }))
                      }
                    />
                  </Field>
                  <Field label="alpha">
                    <input
                      type="number"
                      step={0.05}
                      min={0}
                      max={1}
                      value={raw.alpha}
                      style={{ width: 74 }}
                      onChange={(e) =>
                        setSqEdits((m) => ({
                          ...m,
                          [kind]: { ...m[kind], alpha: Number(e.target.value) },
                        }))
                      }
                    />
                  </Field>
                  <Field label="pattern">
                    <select
                      value={raw.pattern ?? ''}
                      onChange={(e) =>
                        setSqEdits((m) => ({
                          ...m,
                          [kind]: { ...m[kind], pattern: e.target.value === '' ? null : e.target.value },
                        }))
                      }
                    >
                      <option value="">(none)</option>
                      {Object.entries(palette.patterns)
                        .filter(([, v]) => typeof v === 'object')
                        .map(([name]) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                    </select>
                  </Field>
                </div>
              )
            })}
          </div>
        </div>

        <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 'var(--sp-3)' }}>
          <Button onClick={() => void copyJson()}>
            Copy JSON
          </Button>
          <button
            type="button"
            className="btn-quiet"
            disabled={!edited}
            onClick={() => {
              setSemEdits({})
              setSqEdits({})
              setCopyNote('')
            }}
          >
            Restore the original
          </button>
          {copyNote ? <Tag tone="good">{copyNote}</Tag> : null}
        </div>
        <ErrorBanner error={copyError} />

        <textarea
          readOnly
          value={exportJson}
          rows={14}
          className="mono"
          style={{ width: '100%', marginTop: 8, fontSize: 'var(--fs-sm)' }}
        />
        <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)' }}>
          This screen <b>does not write</b> <code className="mono">shared/viz_palette.json</code>. It belongs to another group,
          so a person must copy and paste. After pasting, every{' '}
          <code className="mono">contrast_note_ko</code> number in that file must be recomputed — the ratios were measured
          against the board colours (#F0D9B5 / #B58863).
        </p>
      </Panel>
    </div>
  )
}

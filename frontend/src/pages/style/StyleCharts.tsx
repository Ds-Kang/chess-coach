/**
 * Hand-drawn charts for the playstyle screen, with no chart dependency. They follow the ideas of `dev/kit/charts.tsx`
 * (values always written as text, groups never split by colour alone) but `dev/` is not imported.
 *
 * - Me vs opponents: me as filled bars + filled dots, opponents as hatched bars + hollow rings. The names ("me",
 *   "opponents") are always written too.
 * - Bar graphics are `aria-hidden`; the text beside them speaks the values (screen readers read e.g. "me 40%").
 * - Period charts hide the SVG and provide an off-screen table.
 */

import type { ReactNode } from 'react'

import { isNum } from '../../lib/format'
import { CHART_COPY, fmtRange, fmtShort } from '../../lib/styleCopy'
import type { StyleUnit } from '../../types'
import { cx } from '../../ui/cx'

// Me vs opponent bars

type CompareRow = {
  /** `plain` is a bar with only one series (like how games ended) — no me/opponent markers. */
  who: 'me' | 'opp' | 'plain'
  label: string
  value: number | null
  text: string
}

/** Two (or a few) horizontal bars. `max` is the value at the bar end (100%). */
export function CompareBars({
  rows,
  max,
  className,
}: {
  rows: CompareRow[]
  max: number
  className?: string
}): ReactNode {
  const top = max > 0 ? max : 1
  return (
    <div className={cx('cmp', className)}>
      {rows.map((row, i) => {
        const ratio = isNum(row.value) ? Math.max(0, Math.min(1, row.value / top)) : 0
        return (
          <div className="cmp-row" key={`${row.who}-${i}`}>
            <span className="cmp-who">
              {row.who === 'plain' ? null : <span className={`cmp-key cmp-key-${row.who}`} aria-hidden="true" />}
              {row.label}
            </span>
            <span className="cmp-track" aria-hidden="true">
              <span className={`cmp-bar cmp-bar-${row.who}`} style={{ width: `${(ratio * 100).toFixed(1)}%` }} />
            </span>
            <span className="cmp-val num">{row.text}</span>
          </div>
        )
      })}
    </div>
  )
}

// Small trend line (next to a row)

/** Decorative small line. The value is told by the text next to it ("first … → latest …"). */
export function Sparkline({ values }: { values: (number | null)[] }): ReactNode {
  const pts = values.map((v, i) => ({ v, i })).filter((p): p is { v: number; i: number } => isNum(p.v))
  if (pts.length < 2) return null
  const w = 88
  const h = 28
  const pad = 4
  const lo = Math.min(...pts.map((p) => p.v))
  const hi = Math.max(...pts.map((p) => p.v))
  const span = hi - lo || 1
  const x = (i: number) => pad + (values.length === 1 ? 0 : (i / (values.length - 1)) * (w - pad * 2))
  const y = (v: number) => pad + (1 - (v - lo) / span) * (h - pad * 2)
  const d = pts.map((p, k) => `${k === 0 ? 'M' : 'L'}${x(p.i).toFixed(1)},${y(p.v).toFixed(1)}`).join(' ')
  const last = pts[pts.length - 1]
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} width={w} height={h} aria-hidden="true" focusable="false">
      <path d={d} fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(last.i)} cy={y(last.v)} r={3} fill="var(--accent)" />
    </svg>
  )
}

// Period chart

type TrendPoint = {
  value: number | null
  ci: [number, number] | null
  /** Short x-axis text (the period's number: ①②…). */
  tick: string
  /** Row name in the off-screen table (period · games · rating). */
  row: string
}

const TW = 300
const TH = 136
const PAD = { l: 40, r: 14, t: 18, b: 26 }

function niceTop(unit: StyleUnit, hi: number): number {
  if (unit === 'share' || unit === 'score') {
    // Round up in 0.2 steps (0.1 for small values) so the middle tick (half) is a round number too.
    const step = hi > 0.5 ? 0.2 : 0.1
    return Math.min(1, Math.ceil((hi * 1.08) / step) * step) || step
  }
  const step = hi > 5 ? 2 : hi > 2 ? 1 : 0.5
  return Math.ceil((hi * 1.08) / step) * step || step
}

/**
 * One dot per window, the confidence interval as a faint band. The last dot (latest) is drawn large with its value.
 * The axis starts at 0 so small changes are not blown up.
 */
export function TrendChart({
  title,
  unit,
  points,
  note,
}: {
  title: string
  unit: StyleUnit
  points: TrendPoint[]
  note?: string
}): ReactNode {
  const valid = points.filter((p) => isNum(p.value))
  const his = points.flatMap((p) => [p.value, p.ci?.[1]]).filter(isNum)
  const top = niceTop(unit, his.length ? Math.max(...his) : 1)
  const plotW = TW - PAD.l - PAD.r
  const plotH = TH - PAD.t - PAD.b
  const n = points.length
  const x = (i: number) => PAD.l + (n <= 1 ? plotW / 2 : (i / (n - 1)) * plotW)
  const y = (v: number) => PAD.t + plotH - Math.max(0, Math.min(1, v / top)) * plotH

  const band = points.map((p, i) => ({ p, i })).filter(({ p }) => p.ci && isNum(p.ci[0]) && isNum(p.ci[1]))
  const bandPath =
    band.length >= 2
      ? `M${band.map(({ p, i }) => `${x(i).toFixed(1)},${y((p.ci as [number, number])[1]).toFixed(1)}`).join(' L')} L${band
          .slice()
          .reverse()
          .map(({ p, i }) => `${x(i).toFixed(1)},${y((p.ci as [number, number])[0]).toFixed(1)}`)
          .join(' L')} Z`
      : null
  const line = points
    .map((p, i) => ({ p, i }))
    .filter(({ p }) => isNum(p.value))
    .map(({ p, i }, k) => `${k === 0 ? 'M' : 'L'}${x(i).toFixed(1)},${y(p.value as number).toFixed(1)}`)
    .join(' ')
  const lastIndex = points.reduce((acc, p, i) => (isNum(p.value) ? i : acc), -1)

  return (
    <figure className="trend">
      <figcaption className="trend-title">
        <span>{title}</span>
        {note ? <span className="trend-note">{note}</span> : null}
      </figcaption>
      {valid.length ? (
        <svg
          className="trend-svg"
          viewBox={`0 0 ${TW} ${TH}`}
          aria-hidden="true"
          focusable="false"
          preserveAspectRatio="xMidYMid meet"
        >
          {[0, 0.5, 1].map((f) => {
            const yy = PAD.t + plotH - f * plotH
            return (
              <g key={f}>
                <line
                  x1={PAD.l}
                  x2={TW - PAD.r}
                  y1={yy}
                  y2={yy}
                  stroke="var(--border-strong)"
                  strokeWidth={1}
                  strokeDasharray={f === 0 ? undefined : '3 4'}
                />
                <text x={PAD.l - 6} y={yy} textAnchor="end" dominantBaseline="central" className="trend-axis">
                  {fmtShort(unit, top * f)}
                </text>
              </g>
            )
          })}
          {bandPath ? <path d={bandPath} className="trend-band" /> : null}
          <path d={line} className="trend-line" />
          {points.map((p, i) =>
            isNum(p.value) ? (
              <circle
                key={i}
                cx={x(i)}
                cy={y(p.value)}
                r={i === lastIndex ? 5 : 3.5}
                className={i === lastIndex ? 'trend-dot trend-dot-last' : 'trend-dot'}
              />
            ) : null,
          )}
          {lastIndex >= 0 && isNum(points[lastIndex].value) ? (
            <text
              x={Math.min(x(lastIndex), TW - PAD.r)}
              y={y(points[lastIndex].value as number) - 10}
              textAnchor={lastIndex === n - 1 && n > 1 ? 'end' : 'middle'}
              className="trend-last"
            >
              {fmtShort(unit, points[lastIndex].value)}
            </text>
          ) : null}
          {/* A number per dot (①②…). The periods the numbers refer to are in the list above the chart group. */}
          {points.map((p, i) => (
            <text key={`t-${i}`} x={x(i)} y={TH - 6} textAnchor="middle" className="trend-tick">
              {p.tick}
            </text>
          ))}
        </svg>
      ) : (
        <p className="trend-empty">{CHART_COPY.empty}</p>
      )}
      {/* visually-hidden on the table itself stretches it to its content width and pushes the phone screen sideways;
          wrap it in a box. */}
      <div className="visually-hidden">
        <table>
          <caption>{CHART_COPY.caption(title)}</caption>
          <thead>
            <tr>
              <th scope="col">{CHART_COPY.period}</th>
              <th scope="col">{CHART_COPY.value}</th>
              <th scope="col">{CHART_COPY.range}</th>
            </tr>
          </thead>
          <tbody>
            {points.map((p, i) => (
              <tr key={i}>
                <th scope="row">{p.row}</th>
                <td>{fmtShort(unit, p.value)}</td>
                <td>{p.ci ? fmtRange(fmtShort(unit, p.ci[0]), fmtShort(unit, p.ci[1])) : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  )
}

// Range drawing for one opening row

/**
 * On a 0–100% axis: spread range (line), my score rate (filled dot), expectation (vertical tick). The drawing is
 * decoration; the value is the text beside it.
 */
export function RangeBar({
  score,
  ci,
  expected,
}: {
  score: number
  ci: [number, number]
  expected: number | null
}): ReactNode {
  const pct = (v: number) => `${(Math.max(0, Math.min(1, v)) * 100).toFixed(1)}%`
  return (
    <span className="range" aria-hidden="true">
      <span className="range-mid" />
      <span className="range-ci" style={{ left: pct(ci[0]), width: pct(ci[1] - ci[0]) }} />
      {isNum(expected) ? <span className="range-exp" style={{ left: pct(expected) }} /> : null}
      <span className="range-dot" style={{ left: pct(score) }} />
    </span>
  )
}

/** Tick labels for the opening axis (0% · 50% · 100%). Same width as the bar drawing. */
export function RangeScale(): ReactNode {
  return (
    <span className="range-scale" aria-hidden="true">
      <span>0%</span>
      <span>50%</span>
      <span>100%</span>
    </span>
  )
}

/** Legend swatch (openings): the same shape at a small size. */
export function RangeLegend({ score, expected, range }: { score: string; expected: string; range: string }): ReactNode {
  return (
    <ul className="legend">
      <li>
        <span className="legend-swatch" aria-hidden="true">
          <span className="range-swatch-dot" />
        </span>
        {score}
      </li>
      <li>
        <span className="legend-swatch" aria-hidden="true">
          <span className="range-swatch-exp" />
        </span>
        {expected}
      </li>
      <li>
        <span className="legend-swatch" aria-hidden="true">
          <span className="range-swatch-ci" />
        </span>
        {range}
      </li>
    </ul>
  )
}

/** Me vs opponent legend. */
export function CompareLegend(): ReactNode {
  return (
    <ul className="legend">
      <li>
        <span className="cmp-key cmp-key-me" aria-hidden="true" />
        {CHART_COPY.me}
      </li>
      <li>
        <span className="cmp-key cmp-key-opp" aria-hidden="true" />
        {CHART_COPY.opp}
      </li>
    </ul>
  )
}

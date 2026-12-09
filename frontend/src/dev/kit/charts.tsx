/** Inline SVG charts. Meaning is never told by colour alone: bars carry their numbers as text, scatter plots split groups by shape. */

import type { ReactNode } from 'react'

export type BarDatum = { label: string; value: number; note?: string; color?: string }

/** Horizontal bars; each bar writes its number as text. */
export function BarChart({
  data,
  width = 520,
  rowHeight = 22,
  unit = '',
  max,
}: {
  data: BarDatum[]
  width?: number
  rowHeight?: number
  unit?: string
  max?: number
}): ReactNode {
  const top = max ?? Math.max(1, ...data.map((d) => d.value))
  const labelW = 132
  const valueW = 76
  const barW = Math.max(40, width - labelW - valueW)
  const height = Math.max(rowHeight, data.length * rowHeight)

  return (
    <svg width={width} height={height} role="img" aria-label="bar chart">
      {data.map((d, i) => {
        const y = i * rowHeight
        const w = Math.max(1, (Math.max(0, d.value) / top) * barW)
        return (
          <g key={`${d.label}-${i}`}>
            <text
              x={0}
              y={y + rowHeight / 2}
              dominantBaseline="central"
              fontSize={11}
              fill="currentColor"
            >
              {d.label}
            </text>
            <rect
              x={labelW}
              y={y + 4}
              width={barW}
              height={rowHeight - 9}
              fill="var(--bg-sunken)"
              rx={2}
            />
            <rect
              x={labelW}
              y={y + 4}
              width={w}
              height={rowHeight - 9}
              fill={d.color ?? 'var(--accent)'}
              rx={2}
            />
            <text
              x={labelW + barW + 6}
              y={y + rowHeight / 2}
              dominantBaseline="central"
              fontSize={11}
              fill="currentColor"
              fontFamily="var(--font-mono)"
            >
              {d.note ?? `${Math.round(d.value)}${unit}`}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

export type ScatterPoint = { x: number; y: number; shape?: 'circle' | 'triangle' | 'cross'; title?: string }

/** Scatter plot; categories are told apart by shape: circle = 2xx, triangle = 4xx, cross = 5xx. */
export function Scatter({
  points,
  width = 520,
  height = 160,
  xLabel = '',
  yLabel = '',
  yMax,
}: {
  points: ScatterPoint[]
  width?: number
  height?: number
  xLabel?: string
  yLabel?: string
  yMax?: number
}): ReactNode {
  const padL = 44
  const padB = 20
  const padT = 8
  const padR = 8
  if (!points.length) {
    return <p className="mini-caption">No points to draw.</p>
  }
  const xs = points.map((p) => p.x)
  const x0 = Math.min(...xs)
  const x1 = Math.max(...xs)
  const top = yMax ?? Math.max(1, ...points.map((p) => p.y))
  const plotW = width - padL - padR
  const plotH = height - padT - padB
  const px = (x: number) => padL + (x1 === x0 ? plotW / 2 : ((x - x0) / (x1 - x0)) * plotW)
  const py = (y: number) => padT + plotH - Math.min(1, y / top) * plotH

  return (
    <svg width={width} height={height} role="img" aria-label="scatter plot">
      <line x1={padL} y1={padT} x2={padL} y2={padT + plotH} stroke="var(--border-strong)" />
      <line
        x1={padL}
        y1={padT + plotH}
        x2={padL + plotW}
        y2={padT + plotH}
        stroke="var(--border-strong)"
      />
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line
            x1={padL}
            y1={padT + plotH - f * plotH}
            x2={padL + plotW}
            y2={padT + plotH - f * plotH}
            stroke="var(--border)"
            strokeDasharray="2 3"
          />
          <text
            x={padL - 4}
            y={padT + plotH - f * plotH}
            textAnchor="end"
            dominantBaseline="central"
            fontSize={10}
            fill="currentColor"
            fontFamily="var(--font-mono)"
          >
            {Math.round(top * f)}
          </text>
        </g>
      ))}
      {points.map((p, i) => {
        const cx = px(p.x)
        const cy = py(p.y)
        const shape = p.shape ?? 'circle'
        const node =
          shape === 'circle' ? (
            <circle cx={cx} cy={cy} r={3} fill="var(--accent)" fillOpacity={0.75} />
          ) : shape === 'triangle' ? (
            <polygon
              points={`${cx},${cy - 4} ${cx - 4},${cy + 3} ${cx + 4},${cy + 3}`}
              fill="var(--sem-warn)"
            />
          ) : (
            <g stroke="var(--sem-bad)" strokeWidth={1.6}>
              <line x1={cx - 4} y1={cy - 4} x2={cx + 4} y2={cy + 4} />
              <line x1={cx - 4} y1={cy + 4} x2={cx + 4} y2={cy - 4} />
            </g>
          )
        return (
          <g key={i}>
            {node}
            {p.title ? <title>{p.title}</title> : null}
          </g>
        )
      })}
      {yLabel ? (
        <text x={2} y={padT + 4} fontSize={10} fill="var(--text-muted)">
          {yLabel}
        </text>
      ) : null}
      {xLabel ? (
        <text x={width - padR} y={height - 4} textAnchor="end" fontSize={10} fill="var(--text-muted)">
          {xLabel}
        </text>
      ) : null}
    </svg>
  )
}

/**
 * Small UI parts for /dev. No spinners — only three indicators: none (≤ 250 ms) / skeleton / deterministic progress.
 */

import type { CSSProperties, ReactNode } from 'react'

import { SkeletonList } from '../../ui/Feedback'
import { errorText } from './http'

export function Panel({
  title,
  right,
  children,
  style,
}: {
  title: ReactNode
  right?: ReactNode
  children: ReactNode
  style?: CSSProperties
}): ReactNode {
  return (
    <section className="panel" style={style}>
      <header className="panel-header">
        <span>{title}</span>
        {right ? <span style={{ marginLeft: 'auto' }}>{right}</span> : null}
      </header>
      <div className="panel-body">{children}</div>
    </section>
  )
}

export function KeyValue({ rows }: { rows: [ReactNode, ReactNode][] }): ReactNode {
  return (
    <table className="table">
      <tbody>
        {rows.map(([k, v], i) => (
          <tr key={i}>
            <th scope="row" style={{ textAlign: 'left', color: 'var(--text-muted)', fontWeight: 400 }}>
              {k}
            </th>
            <td className="mono">{v}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function Field({
  label,
  hint,
  children,
  error,
}: {
  label: ReactNode
  hint?: ReactNode
  children: ReactNode
  error?: ReactNode
}): ReactNode {
  return (
    <label style={{ display: 'grid', gap: 2, fontSize: 'var(--fs-sm)' }}>
      <span style={{ color: 'var(--text-muted)' }}>{label}</span>
      {children}
      {error ? <span style={{ color: 'var(--sem-bad)' }}>{error}</span> : null}
      {hint && !error ? <span style={{ color: 'var(--text-faint)' }}>{hint}</span> : null}
    </label>
  )
}

/** Status badge. Uses colour and **text** together. */
export function Tag({
  tone = 'note',
  children,
  title,
}: {
  tone?: 'good' | 'warn' | 'bad' | 'note' | 'muted'
  children: ReactNode
  title?: string
}): ReactNode {
  const color =
    tone === 'good'
      ? 'var(--sem-good)'
      : tone === 'warn'
        ? 'var(--sem-warn)'
        : tone === 'bad'
          ? 'var(--sem-bad)'
          : tone === 'muted'
            ? 'var(--text-faint)'
            : 'var(--accent)'
  return (
    <span
      className="badge"
      title={title}
      style={{
        border: `1px solid ${color}`,
        color,
        background: 'transparent',
        fontSize: 'var(--fs-sm)',
        padding: '0 6px',
        borderRadius: 10,
        whiteSpace: 'nowrap',
      }}
    >
      {children}
    </span>
  )
}

/** Determinate progress. **Do not use** when the total is unknown — that case gets a skeleton. */
export function Progress({
  done,
  total,
  label,
}: {
  done: number
  total: number
  label?: ReactNode
}): ReactNode {
  const ratio = total > 0 ? Math.max(0, Math.min(1, done / total)) : 0
  return (
    <div className="progress" role="progressbar" aria-valuenow={done} aria-valuemin={0} aria-valuemax={total}>
      <div className="progress-bar" style={{ width: `${ratio * 100}%` }} />
      <span className="progress-label">{label ?? `${done} / ${total}`}</span>
    </div>
  )
}

export function Skeleton({ lines = 3 }: { lines?: number }): ReactNode {
  return <SkeletonList count={lines} label="loading" aria-live="polite" />
}

export function ErrorBanner({ error }: { error: unknown }): ReactNode {
  if (!error) return null
  return (
    <p className="error-banner" role="alert">
      {errorText(error)}
    </p>
  )
}

/**
 * Status pieces over `ui/banner.css` and `ui/indicators.css`: the error banner (with an optional retry button), the
 * empty state, skeleton rows and the deterministic progress bar. No spinners anywhere.
 */

import type { CSSProperties, HTMLAttributes, ReactNode } from 'react'

import { Button } from './Button'
import { cx } from './cx'

type ErrorBannerProps = {
  children: ReactNode
  /** Shows a retry button after the message. */
  onRetry?: () => void
  retryLabel?: ReactNode
  retryDisabled?: boolean
  className?: string
  style?: CSSProperties
}

/** `div.error-banner[role=alert]`. A message beside a button goes in its own `<span>` (the caller's children). */
export function ErrorBanner({ children, onRetry, retryLabel, retryDisabled, className, style }: ErrorBannerProps) {
  return (
    <div className={cx('error-banner', className)} role="alert" style={style}>
      {children}
      {onRetry ? (
        <Button disabled={retryDisabled} onClick={onRetry}>
          {retryLabel}
        </Button>
      ) : null}
    </div>
  )
}

/** `div.empty-state`: an optional decorative icon, then the caller's sentence (and next action). */
export function EmptyState({ icon, children }: { icon?: string; children: ReactNode }) {
  return (
    <div className="empty-state">
      {icon ? (
        <span className="empty-icon" aria-hidden="true">
          {icon}
        </span>
      ) : null}
      {children}
    </div>
  )
}

type SkeletonListProps = HTMLAttributes<HTMLDivElement> & {
  count: number
  kind?: 'line' | 'board'
  /** Read by screen readers instead of the grey shapes. */
  label?: string
}

/** `count` skeleton rows (or boards) in an `aria-busy` wrapper. Delayed appearance is the caller's `defer-indicator`. */
export function SkeletonList({ count, kind = 'line', label, ...rest }: SkeletonListProps) {
  return (
    <div aria-busy="true" {...rest}>
      {label ? <span className="visually-hidden">{label}</span> : null}
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className={`skeleton skeleton-${kind}`} />
      ))}
    </div>
  )
}

type ProgressBarProps = {
  /** Filled share 0..1. Left out = unknown total (a sideways flow, no value). */
  ratio?: number
  /** Accessible name. Left out = decorative (no progressbar role, e.g. when the text beside it is the source). */
  label?: string
  value?: number
  max?: number
  valueText?: string
}

/** `.progress > .progress-bar`, filled with `transform: scaleX(ratio)`. */
export function ProgressBar({ ratio, label, value, max, valueText }: ProgressBarProps) {
  const known = ratio !== undefined
  const named = label !== undefined
  return (
    <div className="progress">
      <div
        className={cx('progress-bar', !known && 'progress-indeterminate')}
        style={known ? { transform: `scaleX(${ratio})` } : undefined}
        role={named ? 'progressbar' : undefined}
        aria-valuenow={value}
        aria-valuemin={named && known ? 0 : undefined}
        aria-valuemax={max}
        aria-valuetext={valueText}
        aria-label={label}
      />
    </div>
  )
}

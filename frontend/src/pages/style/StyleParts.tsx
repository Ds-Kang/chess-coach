/** Pieces shared by the playstyle sections: the section panel, tone labels, metric heads and bars, example toggles. */

import type { ReactNode } from 'react'

import {
  barMax,
  fmtValue,
  METRIC_COPY,
  STYLE_SECTIONS,
  TACTIC_COPY,
  TIME_COPY,
  toneBadge,
  toneOf,
  verdictSentence,
  type StyleSectionKey,
  type Tone,
} from '../../lib/styleCopy'
import type { StyleMetric } from '../../types'
import { Button } from '../../ui/Button'
import { cx } from '../../ui/cx'
import { Panel } from '../../ui/Panel'
import { CompareBars } from './StyleCharts'
import { num } from './styleMetrics'

export function Section({
  which,
  hint,
  children,
  className,
}: {
  which: StyleSectionKey
  hint?: ReactNode
  children: ReactNode
  className?: string
}): ReactNode {
  const { id, title } = STYLE_SECTIONS[which]
  return (
    <Panel
      className={cx('style-section', className)}
      id={id}
      title={title}
      titleId={`${id}-title`}
      actions={hint ? <span className="panel-hint">{hint}</span> : null}
    >
      <div className="panel-body">{children}</div>
    </Panel>
  )
}

/** A word with its glyph, if any, told apart by both (`tone-*` colours are secondary). */
export function ToneLabel({ tone, glyph, children }: { tone: string; glyph: ReactNode; children: ReactNode }): ReactNode {
  return (
    <span className={`tone tone-${tone}`}>
      {glyph ? (
        <span className="tone-glyph" aria-hidden="true">
          {glyph}
        </span>
      ) : null}
      {children}
    </span>
  )
}

export function ToneBadge({ tone }: { tone: Tone }): ReactNode {
  const badge = toneBadge(tone)
  if (!badge) return null
  return (
    <ToneLabel tone={tone} glyph={badge.glyph}>
      {badge.text}
    </ToneLabel>
  )
}

/**
 * Metric name + judgement tag, then the verdict sentence when the caller passes one (each section has its own rule for
 * when a verdict is worth saying).
 */
export function MetricHead({
  name,
  tone,
  verdict = null,
}: {
  name: ReactNode
  tone?: Tone
  verdict?: ReactNode
}): ReactNode {
  return (
    <>
      <div className="metric-head">
        <h3 className="metric-name">{name}</h3>
        {tone ? <ToneBadge tone={tone} /> : null}
      </div>
      {verdict !== null ? <p className="metric-verdict">{verdict}</p> : null}
    </>
  )
}

/** Me vs opponent, two rows. Value text in the metric's unit. */
export function MetricBars({ metric }: { metric: StyleMetric }): ReactNode {
  const mine = num(metric.value)
  const opp = num(metric.opp.value)
  return (
    <CompareBars
      max={barMax(metric.unit, [mine, opp])}
      rows={[
        { who: 'me', label: TIME_COPY.me, value: mine, text: fmtValue(metric.unit, mine) },
        { who: 'opp', label: TIME_COPY.opp, value: opp, text: fmtValue(metric.unit, opp) },
      ]}
    />
  )
}

/** One metric block: name + judgement tag + one sentence + bars + explanation. */
export function MetricBlock({ metric, children }: { metric: StyleMetric; children?: ReactNode }): ReactNode {
  const copy = METRIC_COPY[metric.key]
  const tone = toneOf(metric)
  return (
    <div className="metric-block">
      <MetricHead
        name={copy.name}
        tone={tone}
        verdict={tone === 'same' || tone === 'describe' ? null : verdictSentence(metric)}
      />
      <MetricBars metric={metric} />
      <p className="metric-what">{copy.what}</p>
      {children}
    </div>
  )
}

/** [Show examples] / [Hide examples]. `name` tells several such buttons apart for screen readers. */
export function ExamplesToggle({
  open,
  controls,
  onToggle,
  name,
}: {
  open: boolean
  controls: string
  onToggle: () => void
  name?: string
}): ReactNode {
  return (
    <Button aria-expanded={open} aria-controls={controls} onClick={onToggle}>
      <span aria-hidden="true">{open ? '▾' : '▸'}</span>
      {open ? TACTIC_COPY.hideExamples : TACTIC_COPY.showExamples}
      {name ? <span className="visually-hidden"> ({name})</span> : null}
    </Button>
  )
}

/** One "at a glance" card: glyph + title + the caller's lines. */
export function HighlightCard({
  kind,
  glyph,
  title,
  children,
}: {
  kind: string
  glyph: string
  title: ReactNode
  children: ReactNode
}): ReactNode {
  return (
    <li className={`hl-card hl-${kind}`}>
      <span className="hl-glyph" aria-hidden="true">
        {glyph}
      </span>
      <div className="hl-text">
        <p className="hl-title">{title}</p>
        {children}
      </div>
    </li>
  )
}

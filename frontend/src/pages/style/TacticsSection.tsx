/** Tactical mistakes (with lost-piece subtypes and practice tips) and the mate-in-one puzzles. */

import { Fragment, type ReactNode } from 'react'

import { isNum } from '../../lib/format'
import { useToggleSet } from '../../lib/hooks'
import {
  fmtShort,
  recentWord,
  METRIC_COPY,
  PUZZLE_COPY,
  STYLE_SECTIONS,
  SUBTYPE_COPY,
  SUBTYPE_KEYS,
  SUBTYPE_METRICS,
  SUBTYPE_ORDER,
  subtypeLine,
  subtypePercents,
  subtypeSpoken,
  TACTIC_COPY,
  TACTIC_KEYS,
  tacticsLead,
  toneOf,
  verdictSentence,
} from '../../lib/styleCopy'
import type { StyleExampleKind, StyleMetric, StyleMetricKey, StyleReport, StyleTimeClass } from '../../types'
import { buttonClass } from '../../ui/cx'
import { ExampleStrip, MatePuzzles } from './StyleBoards'
import { CompareLegend, Sparkline } from './StyleCharts'
import { ExamplesToggle, MetricBars, MetricHead, Section } from './StyleParts'
import { metricOf, num } from './styleMetrics'

const EXAMPLE_KIND: Partial<Record<StyleMetricKey, StyleExampleKind>> = {
  hang_episodes: 'hang',
  material_loss: 'material_loss',
  missed_capture: 'missed_capture',
  missed_mate1: 'missed_mate1',
  allowed_mate1: 'allowed_mate1',
}

/** Bar of lost-piece subtypes: a one-row bar + name and share per type, told apart by pattern (fill, hatch, empty) as well as colour. */
function SubtypeSplit({ metric }: { metric: StyleMetric }): ReactNode {
  const subtypes = metric.detail?.subtypes
  if (!subtypes || subtypes.n <= 0) return null
  const pct = subtypePercents(subtypes)
  return (
    <div className="subtype">
      <p className="subtype-head">{SUBTYPE_COPY.splitLabel(METRIC_COPY[metric.key].name, subtypes.n)}</p>
      <div className="subtype-bar" aria-hidden="true">
        {SUBTYPE_ORDER.map((key) => {
          const share = subtypes[key].share ?? 0
          // Widths are split with flex-grow: the gaps (2px) are subtracted before sharing, so the right end is not cut off.
          return share > 0 ? (
            <span key={key} className={`subtype-seg subtype-seg-${key}`} style={{ flexGrow: share }} />
          ) : null
        })}
      </div>
      <p className="subtype-legend" aria-hidden="true">
        {SUBTYPE_ORDER.map((key) => (
          <span key={key} className="subtype-item">
            <span className={`subtype-key subtype-seg-${key}`} />
            {SUBTYPE_COPY.label[key]} <strong className="num">{pct[key]}</strong>
          </span>
        ))}
      </p>
      <p className="visually-hidden">
        {subtypeLine(subtypes)}. {subtypeSpoken(subtypes)}.
      </p>
    </div>
  )
}

/** Practice tips right below hanging pieces · actual losses: a tip line and [Show examples] per type. Examples merge the events of both metrics. */
function SubtypeTips({
  report,
  timeClass,
  open,
  onToggle,
}: {
  report: StyleReport
  timeClass: StyleTimeClass
  open: ReadonlySet<string>
  onToggle: (key: string) => void
}): ReactNode {
  const hang = metricOf(report, 'hang_episodes')?.detail?.subtypes
  const loss = metricOf(report, 'material_loss')?.detail?.subtypes
  if (!hang?.n && !loss?.n) return null
  const two = hang && hang.n > 0 ? (hang.moved_into_attack.k + hang.ignored_threat.k) / hang.n : null
  return (
    <li className="tactic subtype-tips">
      <h3 className="metric-name">{SUBTYPE_COPY.tipsTitle}</h3>
      <p className="metric-what">{SUBTYPE_COPY.tipsLead(two)}</p>
      <ul className="tip-list">
        {SUBTYPE_KEYS.map((key) => {
          const count = (hang?.[key].k ?? 0) + (loss?.[key].k ?? 0)
          const stripId = `style-examples-${key}`
          const isOpen = open.has(key)
          return (
            <li key={key} className="tip">
              <div className="tip-row">
                <div className="tip-text">
                  <p className="tip-label">
                    <span className={`subtype-key subtype-seg-${key}`} aria-hidden="true" />
                    {SUBTYPE_COPY.label[key]}
                  </p>
                  <p className="tip-body">
                    <span className="tip-tag">{SUBTYPE_COPY.tipLabel}</span>
                    {SUBTYPE_COPY.tip[key]}
                  </p>
                  <p className="metric-what">{SUBTYPE_COPY.what[key]}</p>
                </div>
                {count > 0 ? (
                  <ExamplesToggle
                    open={isOpen}
                    controls={stripId}
                    onToggle={() => onToggle(key)}
                    name={SUBTYPE_COPY.label[key]}
                  />
                ) : null}
              </div>
              {isOpen ? (
                <ExampleStrip id={stripId} timeClass={timeClass} kind={key} name={SUBTYPE_COPY.examplesName(key)} />
              ) : null}
            </li>
          )
        })}
      </ul>
      <p className="metric-what">{SUBTYPE_COPY.otherWhat}</p>
    </li>
  )
}

function periodValues(report: StyleReport, key: StyleMetricKey): (number | null)[] {
  return report.periods.map((p) => num(p.metrics[key]?.value))
}

function TacticRow({
  report,
  metric,
  timeClass,
  open,
  onToggle,
}: {
  report: StyleReport
  metric: StyleMetric
  timeClass: StyleTimeClass
  open: boolean
  onToggle: () => void
}): ReactNode {
  const copy = METRIC_COPY[metric.key]
  const tone = toneOf(metric)
  const trend = periodValues(report, metric.key)
  const firstLast = trend.filter(isNum)
  const kind = EXAMPLE_KIND[metric.key]
  const stripId = `style-examples-${metric.key}`

  return (
    <li className="tactic">
      <div className="tactic-grid">
        <div className="tactic-main">
          <MetricHead name={copy.name} tone={tone} verdict={tone === 'same' ? null : verdictSentence(metric)} />
          <p className="metric-what">{copy.what}</p>
          {metric.key === 'missed_mate1' && isNum(metric.events) ? (
            <p className="metric-what">{TACTIC_COPY.mateDenominator(metric.events, metric.n)}</p>
          ) : null}
          {SUBTYPE_METRICS.includes(metric.key) ? <SubtypeSplit metric={metric} /> : null}
        </div>
        <div className="tactic-nums">
          <MetricBars metric={metric} />
        </div>
        <div className="tactic-trend">
          {firstLast.length >= 2 ? (
            <>
              <span className="tactic-trend-label">{TACTIC_COPY.trendLabel}</span>
              <span className="tactic-trend-body">
                <Sparkline values={trend} />
                <span className="num">
                  {TACTIC_COPY.trendText(
                    fmtShort(metric.unit, firstLast[0]),
                    fmtShort(metric.unit, firstLast[firstLast.length - 1]),
                    recentWord(report),
                  )}
                </span>
              </span>
            </>
          ) : null}
        </div>
        <div className="tactic-actions">
          {metric.key === 'missed_mate1' ? (
            metric.has_examples ? (
              <a className={buttonClass()} href={`#${STYLE_SECTIONS.puzzles.id}`}>
                {TACTIC_COPY.toPuzzles}
              </a>
            ) : null
          ) : kind && metric.has_examples ? (
            <ExamplesToggle open={open} controls={stripId} onToggle={onToggle} />
          ) : null}
        </div>
      </div>
      {open && kind ? <ExampleStrip id={stripId} timeClass={timeClass} kind={kind} name={copy.name} /> : null}
    </li>
  )
}

export function TacticsSection({ report, timeClass }: { report: StyleReport; timeClass: StyleTimeClass }): ReactNode {
  // Open example row: a metric key (tactic row) or a subtype key (practice tip).
  const [open, toggle] = useToggleSet()
  const rows = TACTIC_KEYS.map((k) => metricOf(report, k)).filter((m): m is StyleMetric => Boolean(m))
  return (
    <Section which="tactics" hint={<CompareLegend />}>
      <p className="style-lead">{tacticsLead(report.metrics)}</p>
      <ul className="tactic-list">
        {rows.map((m) => (
          <Fragment key={m.key}>
            <TacticRow
              report={report}
              metric={m}
              timeClass={timeClass}
              open={open.has(m.key)}
              onToggle={() => toggle(m.key)}
            />
            {/* One group of practice tips right after the two hanging-pieces · actual-losses rows, which split into the
                same types. */}
            {m.key === 'material_loss' ? (
              <SubtypeTips report={report} timeClass={timeClass} open={open} onToggle={toggle} />
            ) : null}
          </Fragment>
        ))}
      </ul>
    </Section>
  )
}

export function PuzzlesSection({ timeClass }: { timeClass: StyleTimeClass }): ReactNode {
  return (
    <Section which="puzzles">
      <p className="style-lead">{PUZZLE_COPY.lead}</p>
      <MatePuzzles timeClass={timeClass} />
    </Section>
  )
}

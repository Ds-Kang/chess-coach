/** Finishing (conversion, comebacks) and habits (castling and the two habit rows). */

import { useState, type ReactNode } from 'react'

import { isNum } from '../../lib/format'
import {
  CONVERSION_COPY,
  conversionLead,
  fmtShare,
  groupLeaks,
  HABIT_COPY,
  HABIT_EXAMPLE_KIND,
  habitLead,
  habitOppLine,
  habitOwnLine,
  habitTendency,
  METRIC_COPY,
  toneOf,
  verdictSentence,
  type HabitKey,
} from '../../lib/styleCopy'
import type { StyleMetric, StyleReport, StyleTimeClass } from '../../types'
import { ExampleStrip } from './StyleBoards'
import { CompareBars, CompareLegend } from './StyleCharts'
import { ExamplesToggle, MetricBars, MetricHead, Section } from './StyleParts'
import { metricOf, num } from './styleMetrics'

export function ConversionSection({ report }: { report: StyleReport }): ReactNode {
  const conv = metricOf(report, 'conversion')
  const comeback = metricOf(report, 'comeback')
  const leaks = metricOf(report, 'conversion_leaks')
  const groups = groupLeaks(leaks?.value)
  const leakTotal = groups.reduce((a, g) => a + g.count, 0)
  const leakMax = groups.length ? Math.max(...groups.map((g) => g.count)) * 1.15 : 1

  return (
    <Section which="conversion" hint={<CompareLegend />}>
      <p className="style-lead">{conversionLead(report.metrics)}</p>
      {conv ? (
        <div className="metric-block metric-block-flat">
          <MetricHead
            name={METRIC_COPY.conversion.name}
            tone={toneOf(conv)}
            verdict={toneOf(conv) === 'same' ? null : verdictSentence(conv)}
          />
          <MetricBars metric={conv} />
          <p className="metric-what">{METRIC_COPY.conversion.what}</p>
        </div>
      ) : null}
      {leakTotal > 0 ? (
        <div className="metric-block metric-block-flat">
          <h3 className="metric-name">{CONVERSION_COPY.leaksTitle(leakTotal)}</h3>
          <CompareBars
            className="cmp-stacked"
            max={leakMax}
            rows={groups.map((g) => ({
              who: 'plain' as const,
              label: g.label,
              value: g.count,
              text: CONVERSION_COPY.leakRow(g.count, leakTotal),
            }))}
          />
          {groups[0] ? (
            <p className="metric-verdict">
              {CONVERSION_COPY.leaksTop(groups[0].kind, fmtShare(groups[0].count / leakTotal))}
            </p>
          ) : null}
        </div>
      ) : null}
      {comeback ? (
        <div className="metric-block metric-block-flat">
          <MetricHead
            name={METRIC_COPY.comeback.name}
            tone={toneOf(comeback)}
            verdict={CONVERSION_COPY.comebackLine(num(comeback.value), num(comeback.opp.value))}
          />
          <MetricBars metric={comeback} />
          <p className="metric-what">{METRIC_COPY.comeback.what}</p>
        </div>
      ) : null}
    </Section>
  )
}

/** One habit row: me vs opponent bars and a judgement like the castling row, plus "appears together with" (an aside, not a judgement). */
function HabitRow({
  habit,
  metric,
  timeClass,
}: {
  habit: HabitKey
  metric: StyleMetric
  timeClass: StyleTimeClass
}): ReactNode {
  const [open, setOpen] = useState(false)
  const copy = METRIC_COPY[metric.key]
  const tone = toneOf(metric)
  const kind = HABIT_EXAMPLE_KIND[habit]
  const stripId = `style-examples-${kind}`
  const own = habitOwnLine(habit, metric)
  const opp = habitOppLine(habit, metric)
  return (
    <div className="metric-block metric-block-flat habit">
      <MetricHead
        name={copy.name}
        tone={tone}
        verdict={tone === 'same' || tone === 'describe' ? null : verdictSentence(metric)}
      />
      <MetricBars metric={metric} />
      {isNum(metric.events) && metric.n > 0 ? (
        <p className="metric-facts">{HABIT_COPY.measured[habit](metric.n, metric.events)}</p>
      ) : null}
      <p className="metric-what">{copy.what}</p>
      <div className="habit-context">
        <p className="habit-context-title">{HABIT_COPY.contextTitle}</p>
        <p className="habit-context-line">{habitTendency(habit, metric)}</p>
        {own ? <p className="habit-context-line">{own}</p> : null}
        {opp ? <p className="metric-what">{opp}</p> : null}
      </div>
      {metric.has_examples ? (
        <div className="habit-actions">
          <ExamplesToggle open={open} controls={stripId} onToggle={() => setOpen((v) => !v)} name={copy.name} />
        </div>
      ) : null}
      {open ? <ExampleStrip id={stripId} timeClass={timeClass} kind={kind} name={copy.name} /> : null}
    </div>
  )
}

const HABIT_KEYS: readonly HabitKey[] = ['kingside_pawn_push_after_castle', 'uncastled_open_center']

export function HabitsSection({ report, timeClass }: { report: StyleReport; timeClass: StyleTimeClass }): ReactNode {
  const castled = metricOf(report, 'castled')
  if (!castled) return null
  const facts = [
    HABIT_COPY.medianMove(castled.detail?.median_move),
    HABIT_COPY.kingside(castled.detail?.kingside),
  ].filter(Boolean)
  return (
    <Section which="habits" hint={<CompareLegend />}>
      <p className="style-lead">{habitLead(castled)}</p>
      <div className="metric-block metric-block-flat">
        <MetricHead name={METRIC_COPY.castled.name} tone={toneOf(castled)} />
        <MetricBars metric={castled} />
        {facts.length ? <p className="metric-facts">{facts.join(' · ')}</p> : null}
        <p className="metric-what">{METRIC_COPY.castled.what}</p>
      </div>
      {HABIT_KEYS.map((habit) => {
        const metric = metricOf(report, habit)
        return metric ? <HabitRow key={habit} habit={habit} metric={metric} timeClass={timeClass} /> : null
      })}
    </Section>
  )
}

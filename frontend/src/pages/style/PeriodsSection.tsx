/** Change over periods: fixed and new mistakes, the watch list and trend charts per window. */

import type { ReactNode } from 'react'

import { isNum } from '../../lib/format'
import {
  changeContext,
  changeTitle,
  fmtMonth,
  fmtMonthShort,
  gapText,
  latestScope,
  recentWord,
  METRIC_COPY,
  PERIOD_COPY,
  PERIOD_MAIN_KEYS,
  PERIOD_MORE_KEYS,
  unitOf,
} from '../../lib/styleCopy'
import type { StyleChange, StyleMetricKey, StyleReport, StyleTimeClass } from '../../types'
import { TrendChart } from './StyleCharts'
import { Section } from './StyleParts'
import { beforeAfter, num } from './styleMetrics'

function ChangeItem({ change, scope, recent }: { change: StyleChange; scope: string; recent: string }): ReactNode {
  const unit = unitOf(change.key)
  const good = change.kind === 'improved'
  return (
    <li className={`change change-${change.kind} change-${change.level}`}>
      <span className="change-glyph" aria-hidden="true">
        {change.level === 'watch' ? '?' : good ? '✓' : '!'}
      </span>
      <div className="change-text">
        <p className="change-title">{changeTitle(change, scope)}</p>
        <p className="change-nums num">{beforeAfter(change, recent)}</p>
        <p className="change-gap">
          {PERIOD_COPY.gapLabel}
          {gapText(unit, change.key, change.gap_before)} →{' '}
          {gapText(unit, change.key, change.gap_after)}
        </p>
        {changeContext(change) ? <p className="change-gap">{changeContext(change)}</p> : null}
      </div>
    </li>
  )
}

/** 0 → '①'. Past twenty, just the number. */
function circled(i: number): string {
  return i < 20 ? String.fromCharCode(0x2460 + i) : String(i + 1)
}

function trendPoints(report: StyleReport, key: StyleMetricKey) {
  return report.periods.map((p, i) => {
    const m = p.metrics[key]
    return {
      value: num(m?.value),
      ci: m?.ci ?? null,
      // A number per dot (①②…). The list above the chart group says each number's period, rating and games only once.
      tick: circled(i),
      row: PERIOD_COPY.trendRow(fmtMonth(p.from), fmtMonth(p.to), p.n, isNum(p.median_rating) ? p.median_rating : null),
    }
  })
}

function TrendFor({ report, metricKey }: { report: StyleReport; metricKey: StyleMetricKey }): ReactNode {
  const copy = METRIC_COPY[metricKey]
  const unit = unitOf(metricKey)
  const note =
    copy.better === 'low' ? PERIOD_COPY.lowerBetter : copy.better === 'high' ? PERIOD_COPY.higherBetter : undefined
  const title = unit === 'per100' ? PERIOD_COPY.per100Title(copy.name) : copy.name
  return <TrendChart title={title} unit={unit} points={trendPoints(report, metricKey)} note={note} />
}

export function PeriodsSection({ report, timeClass }: { report: StyleReport; timeClass: StyleTimeClass }): ReactNode {
  const window = report.overview?.window ?? 0
  const games = report.overview?.games ?? 0
  const findings = report.changes.filter((c) => c.level === 'finding')
  const fixed = findings.filter((c) => c.kind === 'improved')
  const newBad = findings.filter((c) => c.kind === 'worsened')
  const watch = report.changes.filter((c) => c.level === 'watch')
  const enough = games >= window * 2
  const first = report.periods[0]
  const last = report.periods[report.periods.length - 1]
  const ratingNote =
    first && last && isNum(first.median_rating) && isNum(last.median_rating) && report.periods.length > 1
      ? PERIOD_COPY.ratingMoved(first.median_rating, last.median_rating)
      : ''
  const scope = latestScope(report)
  const recent = recentWord(report)

  return (
    <Section which="periods">
      <p className="style-lead">{PERIOD_COPY.how(scope, timeClass)}</p>
      {report.partial ? (
        <p className="style-callout" role="note">
          {PERIOD_COPY.partial}
        </p>
      ) : !enough ? (
        <p className="style-callout" role="note">
          {PERIOD_COPY.tooFew(games, window * 2)}
        </p>
      ) : (
        <div className="change-columns">
          <div>
            <h3 className="change-heading">{PERIOD_COPY.fixedTitle}</h3>
            {fixed.length ? (
              <ul className="change-list">
                {fixed.map((c) => (
                  <ChangeItem key={c.key} change={c} scope={scope} recent={recent} />
                ))}
              </ul>
            ) : (
              <p className="metric-what">{PERIOD_COPY.noFixed}</p>
            )}
          </div>
          <div>
            <h3 className="change-heading">{PERIOD_COPY.newBadTitle}</h3>
            {newBad.length ? (
              <ul className="change-list">
                {newBad.map((c) => (
                  <ChangeItem key={c.key} change={c} scope={scope} recent={recent} />
                ))}
              </ul>
            ) : (
              <p className="change-none">
                <span aria-hidden="true">✓ </span>
                {PERIOD_COPY.noNewBad}
              </p>
            )}
          </div>
          {watch.length ? (
            <div className="change-watchlist">
              <h3 className="change-heading">{PERIOD_COPY.watchTitle}</h3>
              <ul className="change-list">
                {watch.map((c) => (
                  <ChangeItem key={c.key} change={c} scope={scope} recent={recent} />
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      )}

      {report.periods.length >= 2 ? (
        <>
          <h3 className="trend-heading">{PERIOD_COPY.chartsTitle}</h3>
          <p className="metric-what">{PERIOD_COPY.chartsNote}</p>
          <ol className="window-list" aria-label={PERIOD_COPY.windowsTitle}>
            {report.periods.map((p, i) => (
              <li key={i}>
                <span className="window-num" aria-hidden="true">
                  {circled(i)}
                </span>
                <span className="num">
                  {PERIOD_COPY.windowRow(fmtMonthShort(p.from), fmtMonthShort(p.to), p.median_rating, p.n)}
                </span>
              </li>
            ))}
          </ol>
          {ratingNote ? <p className="metric-what">{ratingNote}</p> : null}
          <div className="trend-grid">
            {PERIOD_MAIN_KEYS.map((k) => (
              <TrendFor key={k} report={report} metricKey={k} />
            ))}
          </div>
          <details className="trend-more">
            <summary>{PERIOD_COPY.moreCharts}</summary>
            <div className="trend-grid">
              {PERIOD_MORE_KEYS.map((k) => (
                <TrendFor key={k} report={report} metricKey={k} />
              ))}
            </div>
          </details>
        </>
      ) : null}
    </Section>
  )
}

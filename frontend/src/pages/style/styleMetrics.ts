/** Reading the playstyle report's metrics for the sections. */

import { isNum } from '../../lib/format'
import { fmtPer100, fmtShare, PERIOD_COPY, unitOf } from '../../lib/styleCopy'
import type { StyleChange, StyleMetric, StyleMetricKey, StyleReport } from '../../types'

export function metricOf(report: StyleReport, key: StyleMetricKey): StyleMetric | undefined {
  return report.metrics.find((m) => m.key === key)
}

export function num(value: unknown): number | null {
  return isNum(value) ? value : null
}

export function beforeAfter(change: StyleChange, recent: string): string {
  const unit = unitOf(change.key)
  if (unit === 'per100') {
    return PERIOD_COPY.beforeAfter(fmtPer100(change.before), PERIOD_COPY.per100After(change.after), recent)
  }
  return PERIOD_COPY.beforeAfter(fmtShare(change.before), fmtShare(change.after), recent)
}

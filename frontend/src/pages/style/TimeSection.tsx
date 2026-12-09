/** Time management: time trouble, timeouts, scoring under time pressure, clock use by phase. */

import type { ReactNode } from 'react'

import {
  barMax,
  fmtShare,
  fmtValue,
  METRIC_COPY,
  scoreWithoutTimeTrouble,
  TIME_COPY,
  timeLead,
  toneOf,
  verdictSentence,
} from '../../lib/styleCopy'
import type { PhaseSeconds, StyleReport } from '../../types'
import { CompareBars, CompareLegend } from './StyleCharts'
import { MetricBars, MetricBlock, MetricHead, Section, ToneBadge } from './StyleParts'
import { metricOf, num } from './styleMetrics'

export function TimeSection({ report }: { report: StyleReport }): ReactNode {
  const tt = metricOf(report, 'time_trouble')
  const timeout = metricOf(report, 'timeout_loss')
  const inTt = metricOf(report, 'score_in_tt')
  const notBehind = metricOf(report, 'score_in_tt_not_behind')
  const phases = metricOf(report, 'seconds_by_phase')
  const opening = metricOf(report, 'opening_clock_share')
  const other = scoreWithoutTimeTrouble(report)

  const mineSec = (phases?.value ?? null) as PhaseSeconds | null
  const oppSec = (phases?.opp.value ?? null) as PhaseSeconds | null
  const phaseKeys = ['opening', 'middlegame', 'endgame'] as const
  const secMax = barMax(
    'seconds',
    phaseKeys.flatMap((k) => [mineSec?.[k], oppSec?.[k]]),
  )

  return (
    <Section which="time" hint={<CompareLegend />}>
      <p className="style-lead">{timeLead(report)}</p>
      <div className="metric-grid">
        {tt ? <MetricBlock metric={tt} /> : null}
        {timeout ? <MetricBlock metric={timeout} /> : null}

        {inTt ? (
          <div className="metric-block">
            <MetricHead
              name={TIME_COPY.ttScoreTitle}
              tone={toneOf(inTt)}
              verdict={toneOf(inTt) === 'strength' || toneOf(inTt) === 'weakness' ? verdictSentence(inTt) : null}
            />
            <CompareBars
              className="cmp-stacked"
              max={1}
              rows={[
                { who: 'me', label: TIME_COPY.ttScoreRows.other, value: other, text: fmtShare(other) },
                {
                  who: 'me',
                  label: TIME_COPY.ttScoreRows.inTt,
                  value: num(inTt.value),
                  text: TIME_COPY.withOpp(fmtShare(num(inTt.value)), fmtShare(num(inTt.opp.value))),
                },
                ...(notBehind
                  ? [
                      {
                        who: 'me' as const,
                        label: TIME_COPY.ttScoreRows.notBehind,
                        value: num(notBehind.value),
                        text: TIME_COPY.withOpp(fmtShare(num(notBehind.value)), fmtShare(num(notBehind.opp.value))),
                      },
                    ]
                  : []),
              ]}
            />
            {/* The second judgement speaks separately with its own tag, so it is not read mixed with the table above
                (all pressed games). */}
            {notBehind && (notBehind.verdict === 'strength' || notBehind.verdict === 'weakness') ? (
              <p className="metric-verdict metric-verdict-sub">
                <ToneBadge tone={toneOf(notBehind)} />
                <span>{verdictSentence(notBehind)}</span>
              </p>
            ) : null}
            <p className="metric-what">{TIME_COPY.ttScoreNote}</p>
          </div>
        ) : null}

        {(phases && mineSec) || opening ? (
          <div className="metric-block">
            <MetricHead name={TIME_COPY.clockTitle} />
            {phases && mineSec ? (
              <>
                <p className="metric-verdict">{TIME_COPY.phaseLead}</p>
                <div className="phase-groups">
                  {phaseKeys.map((k) => (
                    <div className="phase-group" key={k}>
                      <p className="phase-name">{TIME_COPY.phases[k]}</p>
                      <CompareBars
                        max={secMax}
                        rows={[
                          { who: 'me', label: TIME_COPY.me, value: num(mineSec[k]), text: fmtValue('seconds', mineSec[k]) },
                          {
                            who: 'opp',
                            label: TIME_COPY.opp,
                            value: num(oppSec?.[k]),
                            text: fmtValue('seconds', oppSec?.[k]),
                          },
                        ]}
                      />
                    </div>
                  ))}
                </div>
                <p className="metric-what">{TIME_COPY.phaseNote}</p>
              </>
            ) : null}
            {opening ? (
              <div className="metric-sub">
                <p className="phase-name">{METRIC_COPY.opening_clock_share.name}</p>
                <p className="metric-verdict">{TIME_COPY.openingShare(num(opening.value), num(opening.opp.value))}</p>
                <MetricBars metric={opening} />
                <p className="metric-what">{METRIC_COPY.opening_clock_share.what}</p>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </Section>
  )
}

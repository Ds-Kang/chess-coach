/**
 * "Look deeper with the engine". Only when the user presses it, my moves in the last N games are re-examined with the
 * engine (backend `style/deep.py`).
 *
 * - Before starting: number of games (50, 100, 200) and the time it will take (an estimate counting only positions not
 *   in the cache; "reclassify without engine searches" if none) → [start deep analysis].
 * - While running: a progress bar + "M of N games" + time left + [stop]. No spinner. Screen readers hear it once every
 *   quarter.
 * - Results: the number of games and the period are always shown together. Mistake frequency, by phase, clock, tactics
 *   suffered and missed (named only at 10 or more), mistakes where no material changed hands.
 * - All text is `DEEP_COPY` in `lib/styleCopy.ts`.
 */

import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'

import {
  isLiveState,
  qk,
  useCancelStyleDeep,
  useStartStyleDeep,
  useStyleDeepReport,
  useStyleDeepStatus,
} from '../../lib/api'
import { formatDate, formatJudgementLabel, moveNumberLabel, progressRatio, quarterPercent } from '../../lib/format'
import { reviewPath } from '../../lib/routes'
import {
  barMax,
  DEEP_COPY,
  DEEP_SUBTYPE_COPY,
  fmtPer100,
  TIME_COPY,
} from '../../lib/styleCopy'
import type {
  StyleDeepDistribution,
  StyleDeepExample,
  StyleDeepJob,
  StyleDeepReport,
  StyleDeepStatus,
  StyleTimeClass,
} from '../../types'
import { CompareBars } from './StyleCharts'
import { Section } from './StyleParts'
import { Button } from '../../ui/Button'
import { ProgressBar } from '../../ui/Feedback'
import { Segmented } from '../../ui/Segmented'

type Report = Extract<StyleDeepReport, { available: true }>

/** How often the report is re-read (in finished games). Numbers that change every game are hard to read. */
const REPORT_REFRESH_GAMES = 5

function ExampleLinks({ examples, name }: { examples: StyleDeepExample[]; name: string }): ReactNode {
  if (!examples.length) return null
  return (
    <ul className="deep-examples" aria-label={DEEP_COPY.examplesLabel(name)}>
      {examples.map((ex) => (
        <li key={`${ex.game_id}-${ex.ply}`}>
          <Link className="chip deep-example" to={reviewPath(ex.game_id, ex.ply)} title={formatDate(ex.end_time)}>
            {DEEP_COPY.example(moveNumberLabel(ex.ply), ex.san, DEEP_COPY.labelName(ex.label) ?? formatJudgementLabel(ex.label))}
          </Link>
        </li>
      ))}
    </ul>
  )
}

// Start · progress

function DeepProgress({
  job,
  timeClass,
  onCancel,
  cancelling,
  stale,
}: {
  job: StyleDeepJob
  timeClass: StyleTimeClass
  onCancel: () => void
  cancelling: boolean
  stale: boolean
}): ReactNode {
  const preparing = job.state === 'queued'
  const ratio =
    job.positions_total > 0
      ? progressRatio(job.positions_done, job.positions_total)
      : progressRatio(job.games_done, job.games_total)
  const other = job.time_class !== timeClass
  const progressText = DEEP_COPY.progress(
    job.games_done - job.games_skipped,
    job.games_total - job.games_skipped,
    job.games_skipped,
  )
  return (
    <div className="deep-run">
      <p className="deep-run-title">
        {other ? DEEP_COPY.otherRunning(job.time_class) : DEEP_COPY.running(job.time_class, job.games_total || job.requested)}
      </p>
      <ProgressBar
        ratio={ratio}
        value={Math.round(ratio * 100)}
        max={100}
        valueText={preparing ? DEEP_COPY.preparing : progressText}
        label={DEEP_COPY.progressAria}
      />
      <div className="progress-label">
        <span>{preparing ? DEEP_COPY.preparing : progressText}</span>
        <span className="num">{preparing || stale ? '' : DEEP_COPY.eta(job.eta_s)}</span>
      </div>
      <div className="deep-actions">
        <Button onClick={onCancel} disabled={cancelling}>
          {DEEP_COPY.cancel}
        </Button>
      </div>
    </div>
  )
}

function DeepStart({
  status,
  timeClass,
}: {
  status: StyleDeepStatus
  timeClass: StyleTimeClass
}): ReactNode {
  const start = useStartStyleDeep()
  const choices = status.estimate?.choices ?? []
  const firstTodo = choices.find((c) => c.todo > 0)?.requested ?? choices[0]?.requested ?? 50
  const [picked, setPicked] = useState<number | null>(null)
  const chosen = choices.find((c) => c.requested === (picked ?? firstTodo))
  const nothingLeft = chosen !== undefined && chosen.todo === 0
  const note = !status.engine
    ? DEEP_COPY.noEngine
    : chosen?.kind === 'pending'
      ? DEEP_COPY.pendingNote
      : chosen?.kind === 'reclassify'
        ? DEEP_COPY.reclassifyNote
        : chosen?.kind === 'few_searches'
          ? DEEP_COPY.fewSearchesNote
          : DEEP_COPY.startNote
  const disabled = !status.engine || !chosen || nothingLeft || start.isPending
  const label = chosen ? DEEP_COPY.startButton(chosen.requested, chosen.games, chosen.todo) : ''
  return (
    <div className="deep-start">
      {choices.length ? (
        <Segmented
          className="chip-row deep-choices"
          label={DEEP_COPY.chooseLabel}
          value={chosen ? String(chosen.requested) : null}
          onChange={(next) => setPicked(Number(next))}
          options={choices.map((c) => ({
            value: String(c.requested),
            disabled: c.games === 0,
            label: (
              <>
                {DEEP_COPY.choice(c.requested)}
                <span className="deep-choice-cost num">
                  {c.games < c.requested ? `${DEEP_COPY.choiceFewer(c.games)} · ` : ''}
                  {DEEP_COPY.choiceCost(c.kind, c.seconds, c.searches)}
                </span>
              </>
            ),
          }))}
        />
      ) : null}
      <div className="deep-actions">
        <Button
          variant="primary"
          disabled={disabled}
          onClick={() => chosen && start.mutate({ timeClass, games: chosen.requested })}
        >
          {label}
        </Button>
      </div>
      <p className="style-note deep-start-note">
        {note}
      </p>
      {start.isError ? (
        <p className="deep-error" role="alert">
          {start.error.messageKo ?? DEEP_COPY.startFailed}
        </p>
      ) : null}
    </div>
  )
}

/** One line for this class's finished (stopped, failed) job; the same text even long after it ended, since the server only remembers the last job. */
function finishedLine(job: StyleDeepJob | null, timeClass: StyleTimeClass): string {
  if (!job || job.time_class !== timeClass || isLiveState(job.state)) return ''
  const parts: string[] = []
  if (job.state === 'cancelled') parts.push(DEEP_COPY.cancelled(job.games_done))
  else if (job.state === 'failed') parts.push(DEEP_COPY.failed)
  if (job.games_failed > 0) parts.push(DEEP_COPY.gamesFailed(job.games_failed))
  return parts.join(' ')
}

// Results

function RatesBlock({ report }: { report: Report }): ReactNode {
  const rows = DEEP_COPY.rateRows.map((r) => {
    const rate = report.labels[r.key]
    return {
      who: 'plain' as const,
      label: r.name,
      value: rate.per100,
      text: `${fmtPer100(rate.per100)} · ${DEEP_COPY.rateCount(rate.k)}`,
    }
  })
  const phases = (['opening', 'middlegame', 'endgame'] as const).map((p) => {
    const rate = report.phases[p].serious
    return {
      who: 'plain' as const,
      label: TIME_COPY.phases[p],
      value: rate.n > 0 ? rate.per100 : null,
      text: DEEP_COPY.phaseValue(rate.per100, rate.n),
    }
  })
  const max = barMax('per100', [...rows, ...phases].map((r) => r.value))
  return (
    <div className="metric-block">
      <h3 className="metric-name">{DEEP_COPY.ratesTitle}</h3>
      <CompareBars className="cmp-stacked" rows={rows} max={max} />
      <h4 className="deep-sub">{DEEP_COPY.phaseTitle}</h4>
      <CompareBars className="cmp-stacked" rows={phases} max={max} />
    </div>
  )
}

function ClockBlock({ report }: { report: Report }): ReactNode {
  const { clock } = report
  const low = clock.low.serious
  const ok = clock.ok.serious
  let body: ReactNode
  if (low.n === 0 && ok.n === 0) {
    body = <p className="metric-what">{DEEP_COPY.clockNone}</p>
  } else if (!clock.comparable) {
    body = <p className="metric-what">{DEEP_COPY.clockFew(low.n)}</p>
  } else {
    body = (
      <>
        <CompareBars
          className="cmp-stacked"
          rows={[
            { who: 'plain', label: DEEP_COPY.clockLow, value: low.per100, text: fmtPer100(low.per100) },
            { who: 'plain', label: DEEP_COPY.clockOk, value: ok.per100, text: fmtPer100(ok.per100) },
          ]}
          max={barMax('per100', [low.per100, ok.per100])}
        />
        <p className="metric-verdict">{DEEP_COPY.clockVerdict(clock.z, low.per100, ok.per100)}</p>
        <p className="metric-what">{DEEP_COPY.clockLine(low.n, low.per100, ok.per100)}</p>
      </>
    )
  }
  return (
    <div className="metric-block">
      <h3 className="metric-name">{DEEP_COPY.clockTitle}</h3>
      {body}
    </div>
  )
}

function DistributionBlock({
  side,
  dist,
}: {
  side: 'suffered' | 'missed'
  dist: StyleDeepDistribution
}): ReactNode {
  const title = side === 'suffered' ? DEEP_COPY.sufferedTitle : DEEP_COPY.missedTitle
  const lead = side === 'suffered' ? DEEP_COPY.sufferedLead(dist.n) : DEEP_COPY.missedLead(dist.n)
  const max = barMax('share', [...dist.motifs.map((m) => m.share), dist.rare.share])
  return (
    <div className="metric-block">
      <h3 className="metric-name">{title}</h3>
      <p className="metric-what">{lead}</p>
      {dist.motifs.length === 0 ? <p className="metric-verdict">{DEEP_COPY.noNamed}</p> : null}
      <ul className="deep-motifs">
        {dist.motifs.map((m) => (
          <li key={m.motif}>
            <CompareBars
              className="cmp-stacked"
              rows={[{ who: 'plain', label: m.name, value: m.share, text: DEEP_COPY.motifCount(m.k, m.share) }]}
              max={max}
            />
            {m.subtypes && Object.keys(m.subtypes.named).length ? (
              <p className="metric-what">
                {DEEP_COPY.subtypesLabel}:{' '}
                {[
                  ...Object.entries(m.subtypes.named).map(
                    ([sub, k]) => DEEP_COPY.subtypeCount(DEEP_SUBTYPE_COPY[sub] ?? sub, k),
                  ),
                  ...(m.subtypes.other > 0 ? [DEEP_COPY.subtypeOther(m.subtypes.other)] : []),
                ].join(' · ')}
              </p>
            ) : null}
            <ExampleLinks examples={m.examples} name={m.name} />
          </li>
        ))}
        {dist.rare.k > 0 ? (
          <li className="deep-rare">{DEEP_COPY.rare(dist.rare.k, dist.rare.kinds)}</li>
        ) : null}
      </ul>
    </div>
  )
}

function QuietBlock({ report }: { report: Report }): ReactNode {
  const { quiet } = report
  if (quiet.n === 0) return null
  return (
    <div className="metric-block">
      <h3 className="metric-name">{DEEP_COPY.quietTitle}</h3>
      <p className="metric-verdict">{DEEP_COPY.quietLine(quiet.k, quiet.n, quiet.share)}</p>
      <p className="metric-what">{DEEP_COPY.quietNote}</p>
      <ExampleLinks examples={quiet.examples} name={DEEP_COPY.quietTitle} />
    </div>
  )
}

function DeepResult({ report }: { report: Report }): ReactNode {
  return (
    <div className="deep-result">
      <p className="deep-scope num">
        {DEEP_COPY.scope(report.games, formatDate(report.from), formatDate(report.to))} ·{' '}
        {DEEP_COPY.movesJudged(report.moves)}
      </p>
      <div className="deep-grid">
        <RatesBlock report={report} />
        <ClockBlock report={report} />
        <DistributionBlock side="suffered" dist={report.suffered} />
        <DistributionBlock side="missed" dist={report.missed} />
        <QuietBlock report={report} />
      </div>
    </div>
  )
}

// Section

/** Progress announcement for screen readers: once per quarter and once at the end. */
function spokenOf(job: StyleDeepJob | null, sawRunning: boolean): string {
  if (!job) return ''
  if (isLiveState(job.state)) {
    const ratio = job.positions_total > 0 ? progressRatio(job.positions_done, job.positions_total) : 0
    return DEEP_COPY.spoken(quarterPercent(ratio))
  }
  return sawRunning && job.state === 'done' ? DEEP_COPY.spokenDone : ''
}

export function DeepSection({ timeClass }: { timeClass: StyleTimeClass }): ReactNode {
  const qc = useQueryClient()
  const status = useStyleDeepStatus(timeClass)
  const report = useStyleDeepReport(timeClass)
  const cancel = useCancelStyleDeep()
  const job = status.data?.job ?? null
  const live = isLiveState(job?.state)
  const mine = job !== null && job.time_class === timeClass
  const [sawRunning, setSawRunning] = useState(false)
  if (live && mine && !sawRunning) setSawRunning(true)

  // Re-read the report each time this class's job finishes `REPORT_REFRESH_GAMES` games, and again when it ends.
  const step = mine && job ? Math.floor(job.games_done / REPORT_REFRESH_GAMES) : -1
  const finished = mine && job !== null && !live
  useEffect(() => {
    if (step > 0) void qc.invalidateQueries({ queryKey: qk.styleDeepReport(timeClass) })
  }, [step, timeClass, qc])
  useEffect(() => {
    if (finished) void qc.invalidateQueries({ queryKey: qk.styleDeepReport(timeClass) })
  }, [finished, timeClass, qc])

  const data = report.data?.available ? report.data : null
  const ended = finishedLine(job, timeClass)
  return (
    <Section which="deep" className="deep-section">
      <p className="style-lead">{data ? DEEP_COPY.leadData : DEEP_COPY.leadEmpty}</p>
      {status.isError || report.isError ? (
        <p className="deep-error" role="alert">
          {(status.error ?? report.error)?.messageKo ?? DEEP_COPY.loadFailed}{' '}
          <Button
            variant="quiet"
            onClick={() => {
              void status.refetch()
              void report.refetch()
            }}
          >
            {DEEP_COPY.retry}
          </Button>
        </p>
      ) : null}
      <p className="visually-hidden" aria-live="polite" role="status">
        {mine ? spokenOf(job, sawRunning) : ''}
      </p>
      {live && job ? (
        <DeepProgress
          job={job}
          timeClass={timeClass}
          onCancel={() => cancel.mutate()}
          cancelling={cancel.isPending}
          stale={status.isError}
        />
      ) : status.data ? (
        <DeepStart status={status.data} timeClass={timeClass} />
      ) : null}
      {ended ? <p className="style-callout">{ended}</p> : null}
      {data ? <DeepResult report={data} /> : null}
    </Section>
  )
}

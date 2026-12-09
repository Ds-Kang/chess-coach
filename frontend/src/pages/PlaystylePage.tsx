/**
 * The playstyle screen (`/style`), backed by `/api/style/*`. No LLM; only the deep-analysis section runs the engine,
 * and only when asked.
 *
 * - On entry it calls `status` and `report`; if either sees missing rows, the server starts indexing (2–3 minutes on
 *   the first visit).
 * - While indexing: a progress bar + "looked at M of N games" (polled every 1.5 s); the report is shown as it forms
 *   with a quiet `partial` notice, and is read again when done.
 * - The time class lives in the URL's `?tc=`; without it, the class with the most rated games.
 * - All text comes from `lib/styleCopy.ts`.
 */

import { useEffect, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'

import { qk, useStyleReport, useStyleStatus } from '../lib/api'
import { formatTimeClass, progressPercent, progressRatio, quarterPercent } from '../lib/format'
import { useDocumentTitle } from '../lib/hooks'
import { EMPTY_COPY, fmtValue, INDEXING_COPY, overviewLine, PAGE_COPY } from '../lib/styleCopy'
import { STYLE_TIME_CLASSES, type StyleClassInfo, type StyleStatus, type StyleTimeClass } from '../types'
import { ConversionSection, HabitsSection } from './style/HabitsSection'
import { Highlights } from './style/Highlights'
import { OpeningsSection } from './style/OpeningsSection'
import { PeriodsSection } from './style/PeriodsSection'
import { PuzzlesSection, TacticsSection } from './style/TacticsSection'
import { TimeSection } from './style/TimeSection'
import { DeepSection } from './style/StyleDeep'
import { buttonClass } from '../ui/cx'
import { EmptyState, ErrorBanner, ProgressBar } from '../ui/Feedback'
import { Panel } from '../ui/Panel'
import { Segmented } from '../ui/Segmented'

const TC_PARAM = 'tc'

function parseTc(value: string | null): StyleTimeClass | null {
  return value && (STYLE_TIME_CLASSES as readonly string[]).includes(value) ? (value as StyleTimeClass) : null
}

/** Default class: among classes with a report, the one with the most rated games (ties go by server order). */
function pickDefault(classes: StyleClassInfo[] | undefined): StyleTimeClass | null {
  const ok = (classes ?? []).filter((c) => c.available)
  if (!ok.length) return null
  return ok.reduce((best, c) => (c.games > best.games ? c : best)).time_class
}

/** `partial`: the report is already showing, so the same spot says the numbers may change. */
function IndexingPanel({ status, partial }: { status: StyleStatus; partial: boolean }): ReactNode {
  const { done, total } = status
  const firstRun = done < total * 0.9
  return (
    <Panel className="style-indexing" title={INDEXING_COPY.title} titleId="style-indexing-title">
      <div className="panel-body">
        <ProgressBar
          ratio={progressRatio(done, total)}
          value={done}
          max={total || 1}
          valueText={INDEXING_COPY.progress(done, total)}
          label={PAGE_COPY.indexingAria}
        />
        <div className="progress-label">
          <span>{INDEXING_COPY.progress(done, total)}</span>
          <span className="num">{progressPercent(done, total)}%</span>
        </div>
        <p className="style-indexing-note">
          {firstRun ? INDEXING_COPY.first : INDEXING_COPY.newGames(total - done)}
          {partial ? ` ${INDEXING_COPY.partialNote}` : ''}
        </p>
      </div>
    </Panel>
  )
}

function ClassSwitch({
  classes,
  value,
  onChange,
}: {
  classes: StyleClassInfo[]
  value: StyleTimeClass
  onChange: (tc: StyleTimeClass) => void
}): ReactNode {
  const shown = classes.filter((c) => c.available)
  if (!shown.length) return null
  return (
    <div className="style-switch">
      <span id="style-class-label" className="visually-hidden">
        {PAGE_COPY.classLabel}
      </span>
      <Segmented
        className="chip-row"
        labelledBy="style-class-label"
        value={value}
        onChange={onChange}
        options={shown.map((c) => ({
          value: c.time_class,
          label: (
            <>
              {formatTimeClass(c.time_class)}
              <span className="num style-switch-count">{fmtValue('count', c.games)}</span>
            </>
          ),
        }))}
      />
    </div>
  )
}

function ReportSkeleton(): ReactNode {
  return (
    <div className="defer-indicator style-skeleton" aria-busy="true">
      <span className="visually-hidden">{PAGE_COPY.loading}</span>
      <div className="skeleton skeleton-line" />
      <div className="skeleton skeleton-block" />
      <div className="skeleton skeleton-block" />
    </div>
  )
}

/** Progress announcement for screen readers: once per quarter and once at the end (every 1.5 s would be noisy). */
function liveText(status: StyleStatus | undefined, sawRunning: boolean): string {
  if (!status) return ''
  if (status.state === 'running' && status.total > 0) {
    const quarter = quarterPercent(progressRatio(status.done, status.total))
    return quarter > 0 ? PAGE_COPY.liveQuarter(quarter) : PAGE_COPY.liveStart
  }
  return sawRunning && status.state === 'done' ? INDEXING_COPY.done : ''
}

export default function PlaystylePage(): ReactNode {
  useDocumentTitle(PAGE_COPY.title)
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const tcFromUrl = parseTc(params.get(TC_PARAM))

  const status = useStyleStatus()
  // The class list (`available_classes`) comes with every report. Without a class in the address, ask for the first
  // class to get the list.
  const probe = useStyleReport(tcFromUrl ?? STYLE_TIME_CLASSES[0])
  const tc = tcFromUrl ?? pickDefault(probe.data?.available_classes) ?? STYLE_TIME_CLASSES[0]
  const report = useStyleReport(tc)

  const statusData = status.data ?? report.data?.indexing
  const running = statusData?.state === 'running' && statusData.done < statusData.total
  const [sawRunning, setSawRunning] = useState(false)
  if (running && !sawRunning) setSawRunning(true)

  // Re-read the report the moment indexing finishes (`partial` clears and the period comparison appears).
  const indexDone = status.data?.state === 'done'
  const reportPartial = report.data?.partial === true
  useEffect(() => {
    if (indexDone && reportPartial) void qc.invalidateQueries({ queryKey: qk.style() })
  }, [indexDone, reportPartial, qc])

  const choose = (next: StyleTimeClass) => {
    const sp = new URLSearchParams(params)
    sp.set(TC_PARAM, next)
    setParams(sp, { replace: true })
  }

  const data = report.data
  const classes = data?.available_classes ?? probe.data?.available_classes ?? []
  // If the chosen class is a missing one, the empty state below says the same thing; don't say it twice.
  const hidden = classes.filter((c) => !c.available && c.games > 0 && c.time_class !== tc)
  const noGames = statusData !== undefined && statusData.total === 0 && !running
  const error = report.error ?? status.error

  let body: ReactNode
  if (noGames) {
    body = (
      <Panel>
        <EmptyState icon="♙">
          <p>{EMPTY_COPY.noGames}</p>
          <Link className={buttonClass()} to="/">
            {EMPTY_COPY.noGamesAction}
          </Link>
        </EmptyState>
      </Panel>
    )
  } else if (report.isError && !data) {
    body = null
  } else if (!data) {
    body = <ReportSkeleton />
  } else if (!data.available) {
    const info = classes.find((c) => c.time_class === tc)
    const anyAvailable = classes.some((c) => c.available)
    const reading = data.partial || running
    body = (
      <Panel>
        <EmptyState icon="♙">
          <p>
            {reading
              ? anyAvailable || (info?.games ?? 0) > 0
                ? INDEXING_COPY.rereading(tc)
                : INDEXING_COPY.waiting
              : anyAvailable
                ? EMPTY_COPY.unavailable(tc, info?.games ?? 0, data.min_games)
                : EMPTY_COPY.noneAvailable(data.min_games)}
          </p>
          {!reading && !anyAvailable ? (
            <Link className={buttonClass()} to="/">
              {EMPTY_COPY.noGamesAction}
            </Link>
          ) : null}
        </EmptyState>
      </Panel>
    )
  } else {
    body = (
      <>
        {data.partial && !running ? (
          <p className="style-callout" role="note">
            {INDEXING_COPY.partialNote}
          </p>
        ) : null}
        <Highlights report={data} />
        <TimeSection report={data} />
        <TacticsSection key={`tactics-${tc}`} report={data} timeClass={tc} />
        <DeepSection key={`deep-${tc}`} timeClass={tc} />
        <PuzzlesSection key={`puzzles-${tc}`} timeClass={tc} />
        <div className="style-pair">
          <ConversionSection report={data} />
          <HabitsSection key={`habits-${tc}`} report={data} timeClass={tc} />
        </div>
        <OpeningsSection report={data} />
        <PeriodsSection report={data} timeClass={tc} />
      </>
    )
  }

  return (
    <div className="style-page">
      <div className="style-head">
        <div className="style-head-row">
          <h1 className="list-title">{PAGE_COPY.title}</h1>
          <ClassSwitch classes={classes} value={tc} onChange={choose} />
        </div>
        {data?.available && data.overview ? <p className="style-overview num">{overviewLine(data)}</p> : null}
        <p className="style-intro">
          {PAGE_COPY.intro} {PAGE_COPY.comparedWith}
        </p>
        {hidden.length && !data?.partial && !running ? (
          <p className="style-intro">
            {EMPTY_COPY.hiddenClasses(
              hidden.map((c) => formatTimeClass(c.time_class)),
              data?.min_games ?? 150,
            )}
          </p>
        ) : null}
      </div>

      <p className="visually-hidden" aria-live="polite" role="status">
        {liveText(statusData, sawRunning)}
      </p>

      {error ? (
        <ErrorBanner
          onRetry={() => {
            void status.refetch()
            void report.refetch()
          }}
          retryLabel={PAGE_COPY.retry}
        >
          <span>{error.messageKo ?? PAGE_COPY.errorFallback}</span>
        </ErrorBanner>
      ) : null}

      {running && statusData ? (
        <IndexingPanel status={statusData} partial={data?.available === true && data.partial} />
      ) : null}

      {body}
    </div>
  )
}

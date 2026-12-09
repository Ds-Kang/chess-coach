/**
 * The game's full analysis (base pass job) as one slim line under the eval-graph title. Opening a game whose analysis
 * is missing starts the pass once (`autoStart`; the server hands back a live job instead of starting a second one);
 * a live job, whoever started it, is followed here. Progress is a count (done/total), not time: positions cost very
 * differently. Time left is only the server's interval (`eta_s`, `jobs/eta.py`). Errors show with a retry; a pass that
 * is missing but not started by itself (another engine judged the game) gets a start button.
 */

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { m } from '../i18n'
import { createJob, errorMessage, errorStatus, isLiveState, qk, streamJob, type StreamHandle } from '../lib/api'
import { formatProgress, formatSpent, progressRatio, UX_BUDGET } from '../lib/format'
import { etaLabel, slowWaitOf, typicalGapS } from '../lib/jobEta'
import type { GameAnalysisProgress, JobEvent } from '../types'
import { Button } from '../ui/Button'
import { ErrorBanner, ProgressBar } from '../ui/Feedback'

const copy = m.review.analysis

type AnalysisProgressProps = {
  gameId: string
  /** Shown as is until the stream speaks; a live `job_id` attaches to that job. Read every render. */
  analysis?: GameAnalysisProgress
  /** Start the pass on mount (once per open): the analysis is missing and nothing else decides about it. */
  autoStart: boolean
  /** Offer a start button while no pass runs and the analysis is incomplete (false while the re-judge offer asks). */
  offerStart: boolean
  /** The graph already covers the whole span, so only the judgement marks are mentioned. */
  graphFilled?: boolean
}

/** Screen clock (s); completion gaps never mix with the server clock. */
function nowS(): number {
  return performance.now() / 1000
}

const MAX_RECONNECT = 3

type Live = { state: string; done: number; total: number }

/** A 4xx gives the same answer on reattaching, so no reconnect. */
function isClientError(error: unknown): boolean {
  const status = errorStatus(error)
  return status >= 400 && status < 500
}

export function AnalysisProgress({
  gameId,
  analysis,
  autoStart,
  offerStart,
  graphFilled = false,
}: AnalysisProgressProps): ReactNode {
  const queryClient = useQueryClient()
  /** The job launched from this screen; others come in through `analysis.job_id`. */
  const [jobId, setJobId] = useState<string | null>(null)
  const [live, setLive] = useState<Live | null>(null)
  /** Screen-clock times of progress events, for the slow-position warning. */
  const [completions, setCompletions] = useState<number[]>([])
  const [slowText, setSlowText] = useState<string | null>(null)
  const [errorText, setErrorText] = useState<string | null>(null)
  /** Server time left [lower, upper] in s; null until 8 searches were freshly measured. */
  const [eta, setEta] = useState<[number, number] | null>(null)
  /** When `eta` arrived and a 1 s clock, to tell whether the interval's upper bound has passed. */
  const [etaAt, setEtaAt] = useState(0)
  const [clock, setClock] = useState(0)
  const [starting, setStarting] = useState(false)

  const handleRef = useRef<StreamHandle | null>(null)
  const lastEventIdRef = useRef<string | null>(null)
  const retriesRef = useRef(0)
  /** Mirrors `completions` for the 1 s timer, which cannot wait for setState. */
  const completionsRef = useRef<number[]>([])
  /** The job currently (or last) attached to: avoids a double attach. */
  const attachedRef = useRef<string | null>(null)
  /** Always cleared on unmount or stop, or a screen already left opens a new SSE. */
  const retryTimerRef = useRef<number | null>(null)
  /** The automatic start already ran for this open (the component is keyed per game; StrictMode keeps refs). */
  const autoFiredRef = useRef(false)

  const stop = useCallback(() => {
    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current)
      retryTimerRef.current = null
    }
    handleRef.current?.abort()
    handleRef.current = null
  }, [])

  useEffect(() => stop, [stop])

  /** Judgements have infinite staleTime, so the badges stay empty unless invalidated when the job ends. */
  const refreshGame = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: qk.game(gameId) })
    void queryClient.invalidateQueries({ queryKey: qk.judgements(gameId) })
    void queryClient.invalidateQueries({ queryKey: qk.allGames() })
  }, [queryClient, gameId])

  // A function declaration so it can call itself when the stream drops.
  function attach(id: string): void {
    stop()
    if (attachedRef.current !== id) {
      attachedRef.current = id
      lastEventIdRef.current = null
      retriesRef.current = 0
    }
    let fatal = false
    const handle = streamJob(
      id,
      (event: JobEvent) => {
        // Alive, so retries count consecutive drops only.
        retriesRef.current = 0
        switch (event.type) {
          case 'snapshot':
            setLive({ state: event.data.state, done: event.data.done, total: event.data.total })
            setEta(event.data.eta_s ?? null)
            setEtaAt(nowS())
            setClock(nowS())
            setErrorText(null)
            break
          case 'progress': {
            const { done: nextDone, total: nextTotal } = event.data
            setLive((prev) => ({
              state: !prev || prev.state === 'queued' ? 'running' : prev.state,
              done: nextDone,
              total: nextTotal,
            }))
            if (event.data.eta_s !== undefined) {
              setEta(event.data.eta_s)
              setEtaAt(nowS())
              setClock(nowS())
            }
            // A heartbeat only re-measures time left; it is not a completion.
            if (!event.data.heartbeat) {
              completionsRef.current = [...completionsRef.current, nowS()]
              setCompletions(completionsRef.current)
              setSlowText(null)
            }
            break
          }
          case 'done':
            setLive({ state: event.data.state, done: event.data.done, total: event.data.total })
            stop()
            refreshGame()
            break
          case 'error':
            // For stream_gap the server re-sends a snapshot itself.
            if (event.data.code !== 'stream_gap') setErrorText(event.data.message)
            break
          default:
            break
        }
      },
      {
        lastEventId: lastEventIdRef.current,
        onId: (eventId) => {
          lastEventIdRef.current = eventId
        },
        onError: (error) => {
          fatal = isClientError(error)
          const lost = copy.streamLost
          setErrorText(fatal ? errorMessage(error, lost) : lost)
        },
      },
    )
    handleRef.current = handle

    void handle.done.then(() => {
      // We cut it (stop, done) or switched jobs.
      if (handleRef.current !== handle) return
      handleRef.current = null
      // The job still runs and only the stream closed: resume with Last-Event-ID (the server replays 512).
      if (fatal) return
      if (retriesRef.current >= MAX_RECONNECT) {
        setErrorText(copy.streamLostRepeatedly)
        return
      }
      retriesRef.current += 1
      retryTimerRef.current = window.setTimeout(() => {
        retryTimerRef.current = null
        attach(id)
      }, 1000 * retriesRef.current)
    })
  }

  const start = async (auto: boolean) => {
    setStarting(true)
    setErrorText(null)
    setSlowText(null)
    setEta(null)
    completionsRef.current = []
    setCompletions([])
    try {
      // The server returns a running job's id, so it never runs twice.
      const created = await createJob(gameId, 'base', { auto })
      setJobId(created.job_id)
      setLive((prev) => ({
        state: 'queued',
        done: prev?.done ?? analysis?.done ?? 0,
        total: prev?.total ?? analysis?.total ?? 0,
      }))
      attach(created.job_id)
      refreshGame()
    } catch (error) {
      setErrorText(errorMessage(error, copy.startFailed))
    } finally {
      setStarting(false)
    }
  }

  // `attach` and `start` are new every render; refs let the effects run only when their inputs change.
  const attachRef = useRef(attach)
  const startRef = useRef(start)
  useEffect(() => {
    attachRef.current = attach
    startRef.current = start
  })

  // Reopened, or launched elsewhere (the re-judge offer): reattach to the running job's stream.
  const propJobId = analysis?.job_id ?? null
  const propActive = isLiveState(analysis?.state)
  useEffect(() => {
    if (!propJobId || !propActive) return
    // Skip if its stream or reconnect timer is alive; a disconnected one (StrictMode's fake unmount too) reattaches.
    const alive = handleRef.current !== null || retryTimerRef.current !== null
    if (attachedRef.current === propJobId && alive) return
    attachRef.current(propJobId)
  }, [propJobId, propActive])

  useEffect(() => {
    if (!autoStart || autoFiredRef.current) return
    autoFiredRef.current = true
    void startRef.current(true)
  }, [autoStart])

  const state = live?.state ?? analysis?.state ?? 'none'
  const done = live?.done ?? analysis?.done ?? 0
  const total = live?.total ?? analysis?.total ?? 0
  const knownJobId = jobId ?? propJobId
  /** Progress but no job to attach to: the job died, so offer "continue". */
  const stalled = isLiveState(state) && knownJobId === null
  // Until the start effect has run, an automatic start reads as starting (no flash of the start button).
  const waiting = starting || (autoStart && !autoFiredRef.current)
  const running = waiting || (isLiveState(state) && !stalled)
  const remaining = Math.max(0, total - done)
  const typicalGap = typicalGapS(completions)

  // No events arrive while waiting, so re-check the slow-position warning (and the `etaLabel` clock) every second.
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => {
      setClock(nowS())
      const slow = slowWaitOf(completionsRef.current, nowS())
      setSlowText(slow ? copy.slowPosition(formatSpent(slow.waitedS), formatSpent(slow.typicalS)) : null)
    }, 1000)
    return () => window.clearInterval(timer)
  }, [running])

  if (errorText) {
    return (
      <ErrorBanner onRetry={() => void start(false)} retryLabel={copy.retry} retryDisabled={starting}>
        <span>{errorText}</span>
      </ErrorBanner>
    )
  }

  if (running) {
    const stateText = state === 'running' ? copy.states.running : copy.states.queued
    return (
      <div className="analysis-line">
        <ProgressBar ratio={progressRatio(done, total)} value={done} max={total || 1} label={copy.progressLabel} />
        <div className="progress-label">
          <span>
            {stateText} <span className="num">{formatProgress(done, total, copy.unit)}</span>
          </span>
          <span className="num">{etaLabel(remaining, eta, Math.max(0, clock - etaAt))}</span>
        </div>
        {slowText ? <p className="analysis-line-note">{slowText}</p> : null}
        {import.meta.env.DEV && typicalGap !== null ? (
          <p className="analysis-line-note">{copy.devTypicalGap(formatSpent(typicalGap), completions.length)}</p>
        ) : null}
      </div>
    )
  }

  if (state === 'failed') {
    return (
      <ErrorBanner onRetry={() => void start(false)} retryLabel={copy.retry}>
        <span>{copy.failed}</span>
      </ErrorBanner>
    )
  }

  if (state === 'done' || !offerStart) return null

  const lead = copy.lead[stalled ? 'stalled' : state === 'cancelled' ? 'cancelled' : 'none']
  return (
    <div className="analysis-line analysis-line-idle">
      <p>
        {lead} {copy.fills(graphFilled)}
      </p>
      {import.meta.env.DEV ? <p className="analysis-line-note">{copy.devBudget(UX_BUDGET.job_game_s)}</p> : null}
      <Button variant="primary" onClick={() => void start(false)}>
        {stalled ? copy.resume : copy.start}
      </Button>
    </div>
  )
}

export default AnalysisProgress

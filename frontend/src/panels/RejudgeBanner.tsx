/**
 * The offer under the review header when the shown judgements came from another engine than the running one
 * (`judge_engine.differs`). It never starts by itself: [Judge again] starts the normal base pass, whose progress the
 * analysis line by the eval graph shows; [Keep as is] stores the decline on the server for this game and the running engine, so
 * the offer does not come back in any browser or after a port change. No offer while the bundled engine stands in for
 * a custom one that did not start (`running.fallback`): the chosen engine is not the one that would judge.
 */

import { useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { m } from '../i18n'
import { createJob, declineRejudge, errorMessage, isLiveState, qk } from '../lib/api'
import { rejudgeOffered } from '../lib/rejudge'
import type { GameAnalysisProgress, JudgeEngine } from '../types'
import { Button } from '../ui/Button'
import { ErrorBanner } from '../ui/Feedback'

type RejudgeBannerProps = {
  gameId: string
  engine: JudgeEngine | undefined
  analysis: GameAnalysisProgress | undefined
  /** Plies with a shown judgement, to tell a partly re-judged game. */
  judgedPlies: number
}

export function RejudgeBanner({ gameId, engine, analysis, judgedPlies }: RejudgeBannerProps): ReactNode {
  const queryClient = useQueryClient()
  const [declined, setDeclined] = useState(false)
  const [starting, setStarting] = useState(false)
  const [errorText, setErrorText] = useState<string | null>(null)
  const copy = m.review.rejudge

  // Judgements too: a short pass can end before the detail refetch brings its `job_id`, and then no analysis-line
  // stream would ever refresh them.
  const refreshGame = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: qk.game(gameId) }),
      queryClient.invalidateQueries({ queryKey: qk.judgements(gameId) }),
      queryClient.invalidateQueries({ queryKey: qk.allGames() }),
    ])

  const offered = !declined && rejudgeOffered(engine)

  // A job with no `job_id` died; the offer stays so it can be started again.
  const running = isLiveState(analysis?.state) && (analysis?.job_id ?? null) !== null

  const accept = async () => {
    setStarting(true)
    setErrorText(null)
    try {
      // The server returns a running job's id, so it never runs twice; the analysis line attaches once the detail has it.
      await createJob(gameId, 'base')
      await refreshGame()
    } catch (error) {
      setErrorText(errorMessage(error, copy.startFailed))
    } finally {
      setStarting(false)
    }
  }

  const decline = async () => {
    setDeclined(true)
    try {
      await declineRejudge(gameId)
      await refreshGame()
    } catch {
      setErrorText(copy.declineFailed)
    }
  }

  let body: ReactNode = null
  if (offered && engine) {
    const judgedBy = engine.judged_by
    const runningName = engine.running?.name ?? null
    // The same name for another id (another build or Hash size) would read as the same engine, so it is left out.
    const shownName = judgedBy?.name && judgedBy.name !== runningName ? judgedBy.name : null
    const ids = judgedBy && engine.running ? copy.engineIds(judgedBy.engine_id, engine.running.engine_id) : undefined
    body = (
      <section className="rejudge-banner" aria-label={copy.label}>
        {running ? (
          <p>{copy.running}</p>
        ) : (
          <>
            <p title={ids}>{copy.question(shownName, engine.other_plies < judgedPlies)}</p>
            <div className="rejudge-actions">
              <Button variant="primary" disabled={starting} onClick={() => void accept()}>
                {starting ? copy.starting : copy.accept}
              </Button>
              <Button disabled={starting} onClick={() => void decline()}>
                {copy.decline}
              </Button>
            </div>
          </>
        )}
        {errorText ? <ErrorBanner className="rejudge-error">{errorText}</ErrorBanner> : null}
      </section>
    )
  } else if (errorText) {
    body = <ErrorBanner className="rejudge-error">{errorText}</ErrorBanner>
  }

  // Always mounted, so the running note and errors are announced when they appear.
  return (
    <div className="rejudge-live" aria-live="polite">
      {body}
    </div>
  )
}

export default RejudgeBanner

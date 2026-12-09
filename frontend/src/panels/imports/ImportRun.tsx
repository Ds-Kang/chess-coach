/** One running or finished import with its progress bar, and the quiet watcher for imports the automatic check started. */

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'

import { cancelImport, errorMessage } from '../../lib/api'
import { formatCount, platformName, progressRatio } from '../../lib/format'
import {
  isImportLive,
  isTerminalImportState,
  liveImportState,
  useImportStore,
  type AutoCheck,
  type LiveImport,
} from '../../store/importStore'
import type { ApiErrorBody, ImportPlatform, ImportSnapshot } from '../../types'
import { Button } from '../../ui/Button'
import { ErrorBanner, ProgressBar } from '../../ui/Feedback'
import { countsText, stateText, summaryText, T } from './importCopy'
import { useImportStream } from './useImportStream'

type ImportRunProps = {
  platform: ImportPlatform
  entry: LiveImport
  /** After the summary is dismissed with "Close". The parent decides where focus goes back. */
  onDismissed: () => void
}

export function ImportRun({ platform, entry, onDismissed }: ImportRunProps): ReactNode {
  const { importId, snapshot } = entry
  const state = liveImportState(entry) ?? 'queued'
  const live = !isTerminalImportState(state)
  const apply = useImportStore((s) => s.apply)
  const fail = useImportStore((s) => s.fail)
  const onSnapshot = useCallback(
    (next: ImportSnapshot) => apply(platform, importId, next),
    [apply, platform, importId],
  )
  const onLost = useCallback(
    (error: ApiErrorBody) => fail(platform, importId, error),
    [fail, platform, importId],
  )
  const stream = useImportStream(importId, live, onSnapshot, onLost)
  const setStoreState = useImportStore((s) => s.setState)
  const dismiss = useImportStore((s) => s.dismiss)

  const [cancelling, setCancelling] = useState(false)
  const [cancelKo, setCancelKo] = useState<string | null>(null)
  const closeRef = useRef<HTMLButtonElement | null>(null)
  const wasLiveRef = useRef(live)

  // The pressed Cancel button disappears when the import ends. If focus fell to the body, move it to "Close", only at
  // the moment it ends: coming back to a finished summary must not steal focus.
  useEffect(() => {
    const endedNow = wasLiveRef.current && !live
    wasLiveRef.current = live
    if (!endedNow) return
    const active = document.activeElement
    if (!active || active === document.body) closeRef.current?.focus({ preventScroll: true })
  }, [live])

  const cancel = async () => {
    if (cancelling) return
    setCancelling(true)
    setCancelKo(null)
    try {
      const result = await cancelImport(importId)
      // With a live stream, `done` arrives with the final numbers. If it is disconnected, close the state here.
      if (!stream.attached()) setStoreState(platform, importId, result.state)
    } catch (error) {
      setCancelKo(errorMessage(error, T.cancelFailed))
      setCancelling(false)
    }
  }

  const label = platformName(platform)
  const titleId = `import-run-${platform}`
  const done = snapshot?.done ?? 0
  const total = snapshot?.total ?? null
  const phaseText =
    snapshot?.phase_text || (state === 'queued' ? T.waitingTurn : T.importing)
  const failureKo =
    snapshot?.error?.message ?? entry.error?.message ?? stream.notice ?? T.failed
  const liveProblem = live ? (cancelKo ?? stream.notice ?? stream.connKo) : null

  return (
    <div className="import-run" role="group" aria-labelledby={titleId}>
      <div className="import-run-head">
        <span id={titleId}>
          <strong>{label}</strong> <span className="import-username">{entry.username}</span>
        </span>
        <span className="depth-chip">{stateText(state)}</span>
      </div>

      {live ? (
        <>
          <p className="import-run-text">{phaseText}</p>
          {total !== null && total > 0 ? (
            <ProgressBar
              ratio={progressRatio(done, total)}
              value={done}
              max={total}
              valueText={phaseText}
              label={T.progressLabel(label)}
            />
          ) : (
            // Total unknown. A progressbar without aria-valuenow = indeterminate progress.
            <ProgressBar label={T.progressLabel(label)} />
          )}
          <div className="progress-label">
            <span>{countsText(snapshot)}</span>
            {total !== null && total > 0 ? (
              <span className="num">
                {formatCount(done)}/{formatCount(total)}
              </span>
            ) : null}
          </div>
          <div className="import-actions">
            <Button
              aria-disabled={cancelling || undefined}
              onClick={() => void cancel()}
            >
              {cancelling ? T.cancelling : T.cancel}
            </Button>
            {stream.gaveUp ? (
              <Button onClick={stream.reconnect}>
                {T.reconnect}
              </Button>
            ) : null}
          </div>
          {liveProblem ? <ErrorBanner>{liveProblem}</ErrorBanner> : null}
        </>
      ) : (
        <>
          <p className="import-run-text">{summaryText(state, snapshot)}</p>
          {state === 'failed' ? <ErrorBanner>{failureKo}</ErrorBanner> : null}
          <div className="import-actions">
            <Button
              variant="quiet"
              ref={closeRef}
              onClick={() => {
                dismiss(platform, importId)
                onDismissed()
              }}
            >
              {T.close}
            </Button>
          </div>
        </>
      )}
    </div>
  )
}

/**
 * Follows one import started by the automatic check. Renders nothing — the summary row text comes from `useSyncStatus`.
 * When done, it invalidates the list, facets and saved usernames the same way a manual import does (`useImportStream`).
 * When the server reports `auto: false` ([Import] was pressed in another tab), it is handed over to a progress bar.
 */
export function AutoImportWatch({ check }: { check: AutoCheck }): ReactNode {
  const { importId, platform, username } = check
  const live = !isTerminalImportState(check.state)
  const autoApply = useImportStore((s) => s.autoApply)
  const autoFail = useImportStore((s) => s.autoFail)
  const onSnapshot = useCallback(
    (snapshot: ImportSnapshot) => {
      const store = useImportStore.getState()
      const slot = store.byPlatform[platform]
      if (snapshot.auto === false && !isTerminalImportState(snapshot.state) && !isImportLive(slot)) {
        store.takeOver(importId)
        store.begin(platform, importId, username, snapshot.state)
        store.apply(platform, importId, snapshot)
        return
      }
      autoApply(importId, snapshot)
    },
    [autoApply, importId, platform, username],
  )
  const onLost = useCallback(() => autoFail(importId), [autoFail, importId])
  const stream = useImportStream(importId, live, onSnapshot, onLost)
  // The connection dropped repeatedly and automatic reconnecting stopped. Quietly close as failed so it doesn't stay
  // "checking".
  useEffect(() => {
    if (stream.gaveUp && live) autoFail(importId)
  }, [stream.gaveUp, live, autoFail, importId])
  return null
}

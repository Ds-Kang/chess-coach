import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { errorMessage, errorStatus, qk, streamImport, type StreamHandle } from '../../lib/api'
import { isTerminalImportState } from '../../store/importStore'
import type { ApiErrorBody, ImportSnapshot } from '../../types'
import { T } from './importCopy'

/** After this many consecutive drops, automatic reconnecting stops and a "Reconnect" button is offered. */
const MAX_RECONNECT = 8
/** Upper bound of the reconnect interval. 1·2·4·8·15·15… seconds. */
const BACKOFF_CAP_MS = 15_000

const LOST_KO = T.lost

function backoffMs(attempt: number): number {
  return Math.min(BACKOFF_CAP_MS, 1000 * 2 ** Math.max(0, attempt - 1))
}

/** Was there progress? If so, an earlier warning (e.g. waiting on a rate limit) is cleared. */
function advanced(prev: ImportSnapshot, next: ImportSnapshot): boolean {
  return (
    prev.phase !== next.phase ||
    prev.done !== next.done ||
    prev.inserted !== next.inserted ||
    prev.skipped !== next.skipped ||
    prev.failed !== next.failed
  )
}

/**
 * The progress stream of one import. Attached only while `live`.
 * Components using this hook render with `key={importId}` — when the import changes, state and refs start fresh.
 * `onSnapshot` and `onLost` must be stable functions (useCallback) — if they change, the stream is reattached.
 */
export function useImportStream(
  importId: string,
  live: boolean,
  onSnapshot: (snapshot: ImportSnapshot) => void,
  onLost: (error: ApiErrorBody) => void,
) {
  const queryClient = useQueryClient()

  /** Connection problems (dropped, reconnecting). Not a failure of the import itself. */
  const [connKo, setConnKo] = useState<string | null>(null)
  /** What the server reported with an `error` event (rate limits etc.). Cleared when progress moves again. */
  const [notice, setNotice] = useState<string | null>(null)
  const [gaveUp, setGaveUp] = useState(false)

  const handleRef = useRef<StreamHandle | null>(null)
  /** Reconnect timer. Always cleared on unmount or stop — otherwise a screen already left opens a new SSE. */
  const retryTimerRef = useRef<number | null>(null)
  const lastEventIdRef = useRef<string | null>(null)
  /** "Consecutive" drop count. Reset to 0 as soon as any event arrives. */
  const retriesRef = useRef(0)
  const lastSnapshotRef = useRef<ImportSnapshot | null>(null)

  const stop = useCallback(() => {
    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current)
      retryTimerRef.current = null
    }
    handleRef.current?.abort()
    handleRef.current = null
  }, [])

  /**
   * List and facets (`['games', …]`), details (my colour may have been reassigned), saved usernames (game counts,
   * times).
   */
  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: qk.allGames() })
    void queryClient.invalidateQueries({ queryKey: qk.allGame() })
    void queryClient.invalidateQueries({ queryKey: qk.accounts() })
  }, [queryClient])

  // A named function expression, so the reconnect timer can call itself again.
  const attach = useCallback(
    function attachStream(): void {
      stop()
      let fatal: unknown = null
      const handle: StreamHandle = streamImport(
        importId,
        (event) => {
          // Drop late events that a stopped (or replaced) stream leaks from the same chunk.
          if (handleRef.current !== handle) return
          retriesRef.current = 0
          switch (event.type) {
            case 'snapshot':
            case 'progress':
            case 'done': {
              const snapshot = event.data
              setConnKo(null)
              setGaveUp(false)
              const prev = lastSnapshotRef.current
              if (event.type !== 'progress' || !prev || advanced(prev, snapshot)) setNotice(null)
              lastSnapshotRef.current = snapshot
              onSnapshot(snapshot)
              // Reattached to an import that had already ended: the snapshot is the end. Don't wait for done.
              if (event.type === 'done' || isTerminalImportState(snapshot.state)) {
                stop()
                refresh()
              }
              break
            }
            case 'error':
              // For stream_gap the server resends a snapshot right away. Nothing to do here.
              if (event.data.code !== 'stream_gap' && typeof event.data.message === 'string') {
                setNotice(event.data.message)
              }
              break
            default:
              break
          }
        },
        {
          lastEventId: lastEventIdRef.current,
          onId: (id) => {
            lastEventIdRef.current = id
          },
          onError: (error) => {
            const status = errorStatus(error)
            // 4xx (no such import etc.) gives the same answer on reattach.
            if (status >= 400 && status < 500) fatal = error
            else setConnKo(T.connLost)
          },
        },
      )
      handleRef.current = handle

      void handle.done.then(() => {
        // If we stopped it (stop, done) or switched to another stream, this is the end.
        if (handleRef.current !== handle) return
        handleRef.current = null
        if (fatal !== null) {
          const status = errorStatus(fatal)
          onLost({
            code: status === 404 ? 'not_found' : `http_${status}`,
            message: status === 404 ? LOST_KO : errorMessage(fatal, LOST_KO),
          })
          refresh()
          return
        }
        // The import is still running but the stream closed. Clean close or network error, resume with Last-Event-ID.
        if (retriesRef.current >= MAX_RECONNECT) {
          setConnKo(T.connGaveUp)
          setGaveUp(true)
          return
        }
        retriesRef.current += 1
        retryTimerRef.current = window.setTimeout(() => {
          retryTimerRef.current = null
          attachStream()
        }, backoffMs(retriesRef.current))
      })
    },
    [importId, onSnapshot, onLost, refresh, stop],
  )

  useEffect(() => {
    if (!live) return
    attach()
    return stop
  }, [live, attach, stop])

  useEffect(() => stop, [stop])

  const reconnect = useCallback(() => {
    retriesRef.current = 0
    setGaveUp(false)
    setConnKo(null)
    attach()
  }, [attach])

  /** Is the stream (or a pending reconnect) alive? If so, `done` brings the cancel result. */
  const attached = useCallback(
    () => handleRef.current !== null || retryTimerRef.current !== null,
    [],
  )

  return { connKo, notice, gaveUp, reconnect, attached }
}

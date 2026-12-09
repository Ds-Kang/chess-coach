/**
 * The coach conversations of one chat panel, kept per (game, ply, line), and the one way to ask: `send()`.
 *
 * Outside /dev, `sendChat()` inside `send()` below is the only frontend call that reaches the LLM. On-mount, focus,
 * prefetch and warm-up calls are forbidden; even the session is created on the first send.
 */

import { useEffect, useRef, useState } from 'react'

import { m } from '../../i18n'
import { createChatSession, errorMessage, sendChat, type StreamHandle } from '../../lib/api'
import { UX_BUDGET } from '../../lib/format'
import type { ChatEvent, FactSheet, Verification } from '../../types'

export type Turn = {
  id: string
  role: 'user' | 'assistant'
  /** The body the LLM gave ("coach"). Attached below the summary (template), never overwrites it. */
  text: string
  /** Deterministic answer ("summary"). Shows first even without an LLM, and stays once the coach answers. */
  template: string
  verification: Verification | null
  /**
   * The fact sheet's `context.mover_is_viewer` (true if missing). Used to map "my/opponent" in the answer onto the side
   * to move, so the client rule that keeps opponent-move tokens out of chips while streaming (`opponentRoleTokens`)
   * picks the same side as the verifier.
   */
  moverIsViewer: boolean
  /** The stream broke off without done. The partial text is kept. */
  interrupted: boolean
  error: string | null
  ttftMs: number | null
  totalMs: number | null
}

const EMPTY_TURNS: Turn[] = []

function newTurn(id: string, role: Turn['role'], text: string): Turn {
  return {
    id,
    role,
    text,
    template: '',
    verification: null,
    moverIsViewer: true,
    interrupted: false,
    error: null,
    ttftMs: null,
    totalMs: null,
  }
}

let lastTtftMs: number | null = null

/** The last measured TTFT, for the dev build's progress line. */
export function lastMeasuredTtftMs(): number | null {
  return lastTtftMs
}

export function useChatThread({
  gameId,
  ply,
  line,
  sessionKey,
  onFactSheet,
}: {
  gameId: string
  ply: number
  line: string
  sessionKey: string
  onFactSheet?: (sheet: FactSheet, ply: number, line: string) => void
}) {
  /** One session per (game, ply, line). Reused on coming back. */
  const sessions = useRef<Map<string, string>>(new Map())
  const handleRef = useRef<StreamHandle | null>(null)
  /**
   * Request number. Keeps the cleanup of a finished (or dropped) request from clearing the next request's handle and
   * state. Also bumped on unmount, so the LLM is not opened if the panel went away while the session was being
   * created.
   */
  const requestRef = useRef(0)
  /** Pressing Enter twice quickly sends twice before the state updates. A ref blocks it. */
  const busyRef = useRef(false)
  const turnSeqRef = useRef(0)

  /** Conversation per spot. Still there after looking at another move and coming back. */
  const [threads, setThreads] = useState<Record<string, Turn[]>>({})
  const turns = threads[sessionKey] ?? EMPTY_TURNS
  /** The request currently receiving an answer. One question at a time. Not cut when the move changes. */
  const [inflight, setInflight] = useState<{ key: string } | null>(null)
  const busy = inflight !== null
  const inflightHere = inflight?.key === sessionKey

  const [elapsed, setElapsed] = useState(0)
  const [expectMs, setExpectMs] = useState(UX_BUDGET.llm_ttft_ms)
  const [status, setStatus] = useState('')
  /**
   * Progress while the model is thinking: not an answer but a sign of life. A model can think for minutes before its
   * first answer token, and if nothing changes on screen meanwhile the user thinks the app has died.
   */
  const [thinking, setThinking] = useState<{
    chars: number
    deltas: number
  } | null>(null)
  const [firstDelta, setFirstDelta] = useState(false)
  const [sendError, setSendError] = useState<{ key: string; message: string } | null>(null)

  useEffect(
    () => () => {
      requestRef.current += 1
      handleRef.current?.abort()
    },
    [],
  )

  // Elapsed timer: a number, not a spinner. Restarts from 0 only when the request object changes (= a new request).
  useEffect(() => {
    if (!inflight) return
    const startedAt = Date.now()
    const id = window.setInterval(() => setElapsed(Date.now() - startedAt), 100)
    return () => window.clearInterval(id)
  }, [inflight])

  /** Updates one spot's conversation only. Writes to the original spot even if the move changed while waiting. */
  const updateThread = (key: string, fn: (prev: Turn[]) => Turn[]) => {
    setThreads((prev) => {
      const cur = prev[key] ?? EMPTY_TURNS
      const next = fn(cur)
      return next === cur ? prev : { ...prev, [key]: next }
    })
  }

  /** Rewrites the spot's last turn if it is the answer being received. */
  const updateLastAnswer = (key: string, fn: (last: Turn) => Turn) => {
    updateThread(key, (prev) => {
      if (prev.length === 0) return prev
      const last = prev[prev.length - 1]
      if (last.role !== 'assistant') return prev
      const next = [...prev]
      next[next.length - 1] = fn(last)
      return next
    })
  }

  const patchLast = (key: string, patch: Partial<Turn>) => updateLastAnswer(key, (last) => ({ ...last, ...patch }))

  const appendDelta = (key: string, chunk: string) => {
    setFirstDelta(true)
    updateLastAnswer(key, (last) => ({ ...last, text: last.text + chunk }))
  }

  /** `onStart` runs once the question is accepted (not while another answer is coming). */
  async function send(text: string, onStart?: () => void): Promise<void> {
    const trimmed = text.trim()
    if (!trimmed || busyRef.current) return

    // The spot this request belongs to. Used even if the move changes later.
    const key = sessionKey
    const token = ++requestRef.current
    busyRef.current = true
    onStart?.()

    setSendError(null)
    setFirstDelta(false)
    setStatus('')
    setThinking(null)
    setExpectMs(UX_BUDGET.llm_ttft_ms)
    setElapsed(0)

    const seq = ++turnSeqRef.current
    updateThread(key, (prev) => [...prev, newTurn(`u-${seq}`, 'user', trimmed), newTurn(`a-${seq}`, 'assistant', '')])
    setInflight({ key })

    /** Clean up only while this request is still current. So a late request does not clear the next one. */
    const finish = () => {
      if (requestRef.current !== token) return
      busyRef.current = false
      handleRef.current = null
      setInflight(null)
    }

    // A session is not the LLM (one DB row), but it is still created on the first send; mount does nothing.
    let sessionId = sessions.current.get(key)
    if (!sessionId) {
      try {
        const created = await createChatSession({ game_id: gameId, ply, line })
        sessionId = created.session_id
        sessions.current.set(key, sessionId)
      } catch (error) {
        const message = errorMessage(error, m.review.chat.openFailed)
        setSendError({ key, message })
        patchLast(key, { error: message, interrupted: true })
        finish()
        return
      }
    }
    // The panel went away while the session was being created. Do not open the LLM.
    if (requestRef.current !== token) return

    let sawDone = false
    const handle = sendChat(
      sessionId,
      trimmed,
      (event: ChatEvent) => {
        if (requestRef.current !== token) return
        switch (event.type) {
          case 'open':
            break
          case 'factsheet':
            // Update the board and fact panel at once. Arrives before the body.
            onFactSheet?.(event.data, ply, line)
            patchLast(key, { moverIsViewer: event.data.context?.mover_is_viewer !== false })
            break
          case 'template':
            patchLast(key, { template: event.data.text })
            break
          case 'status':
            setStatus(event.data.note)
            if (Number.isFinite(event.data.expect_ms) && event.data.expect_ms > 0) {
              setExpectMs(event.data.expect_ms)
            }
            break
          case 'thinking':
            // Thinking is not the body. Written to the progress line only — the point is to show "it has not stalled".
            setThinking({
              chars: event.data.chars ?? 0,
              deltas: event.data.deltas ?? 0,
            })
            break
          case 'delta':
            setThinking(null)
            appendDelta(key, event.data.text)
            break
          case 'verification':
            patchLast(key, { verification: event.data })
            break
          case 'done':
            sawDone = true
            setThinking(null)
            lastTtftMs = event.data.latency?.ttft_ms ?? lastTtftMs
            patchLast(key, {
              ttftMs: event.data.latency?.ttft_ms ?? null,
              totalMs: event.data.latency?.total_ms ?? null,
            })
            break
          case 'error':
            patchLast(key, { error: event.data.message, interrupted: true })
            break
          default:
            break
        }
      },
      (error) => {
        if (requestRef.current !== token) return
        const message = errorMessage(error, m.review.chat.lost)
        patchLast(key, { error: message, interrupted: true })
      },
    )
    handleRef.current = handle

    try {
      await handle.done
    } finally {
      // Closed without a done event means it broke off. No reconnect.
      if (!sawDone && requestRef.current === token) patchLast(key, { interrupted: true })
      finish()
    }
  }

  const errorHere = sendError?.key === sessionKey ? sendError.message : null

  return { turns, busy, inflightHere, elapsed, expectMs, status, thinking, firstDelta, errorHere, send }
}

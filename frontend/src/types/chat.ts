/** Chat session and message types and chat stream event types. */

import type { ApiErrorBody } from './core'
import type { FactSheet } from './factsheet'

export type ChatSessionCreated = {
  session_id: string
}

type ChatLatency = {
  ttft_ms: number
  total_ms: number
}

type VerificationIssue = {
  kind: string
  detail: string
  /** The words in the answer this item points at (move `Kh8`, square `d5`, …). */
  token?: string | null
}

export type Verification = {
  ok: boolean
  issues: VerificationIssue[]
  /** `true` only when the language has no verification vocabulary and just the move check ran; the UI then does not say "verified". */
  partial?: boolean
  /** Normalised SAN (no `+`/`#`) of tokens the answer called the opponent's moves; never chips, as clicking would play them as mine. */
  opponent_moves?: string[]
}

/** Chat SSE, in this order: open, factsheet, template, status, delta×N, verification, done. No reconnect on a drop. */
export type ChatEvent =
  | { type: 'open'; data: { message_id: string } }
  | { type: 'factsheet'; data: FactSheet }
  | { type: 'template'; data: { text: string } }
  | { type: 'status'; data: { phase: string; note: string; expect_ms: number } }
  /** The model is thinking (not answer text); up to 108 s before the first token (measured). `chars` is usually 0, so `deltas` is the progress. */
  | { type: 'thinking'; data: { chars: number; deltas: number; elapsed_s: number } }
  | { type: 'delta'; data: { text: string } }
  | { type: 'verification'; data: Verification }
  | { type: 'done'; data: { latency: ChatLatency; chunks: number } }
  | { type: 'error'; data: ApiErrorBody }

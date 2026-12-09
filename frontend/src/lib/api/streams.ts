/** SSE streams (not LLM): live analysis, job and import progress, and the typed stream opener. */

import type { AnalysisEvent, BudgetName, Color, ImportEvent, JobEvent } from '../../types'
import { openSSE, parseSSEData, type StreamHandle, type StreamSSEOptions } from '../sse'
import { API_BASE, qs } from './http'

type ResumableStreamOptions = { lastEventId?: string | null; onId?: (id: string) => void; onError?: (e: unknown) => void }

/** Narrows a raw SSE event to the type union; an unknown name or non-JSON data gives null (the stream stays open). */
function toTypedEvent<T extends { type: string; data: unknown }>(
  allowed: readonly string[],
  name: string,
  raw: string,
): T | null {
  if (!allowed.includes(name)) return null
  const data = parseSSEData<unknown>(raw)
  if (data === null) return null
  return { type: name, data } as unknown as T
}

export function openTypedStream<T extends { type: string; data: unknown }>(
  path: string,
  names: readonly string[],
  onEvent: (event: T) => void,
  options: Omit<StreamSSEOptions, 'onEvent' | 'signal'> = {},
): StreamHandle {
  return openSSE(`${API_BASE}${path}`, {
    ...options,
    onEvent: (name, raw) => {
      const event = toTypedEvent<T>(names, name, raw)
      if (event) onEvent(event)
    },
  })
}

const ANALYSIS_EVENT_NAMES = ['depth', 'done', 'error'] as const
const PROGRESS_EVENT_NAMES = ['snapshot', 'progress', 'done', 'error'] as const

/** Depth events at d6, d10, d14 and the last. `color` is the score's point of view (White's when omitted). */
export function streamAnalysis(
  fen: string,
  budget: BudgetName | string,
  onEvent: (event: AnalysisEvent) => void,
  onError?: (error: unknown) => void,
  color?: Color,
): StreamHandle {
  return openTypedStream(`/positions/stream${qs({ fen, budget, color })}`, ANALYSIS_EVENT_NAMES, onEvent, { onError })
}

/** Resumes with `lastEventId` (the server replays the last 512; beyond that `stream_gap`, then a fresh `snapshot`). */
export function streamJob(
  jobId: string,
  onEvent: (event: JobEvent) => void,
  options?: ResumableStreamOptions,
): StreamHandle {
  return openTypedStream(`/jobs/${encodeURIComponent(jobId)}/events`, PROGRESS_EVENT_NAMES, onEvent, options)
}

export function streamImport(
  importId: string,
  onEvent: (event: ImportEvent) => void,
  options?: ResumableStreamOptions,
): StreamHandle {
  return openTypedStream(`/imports/${encodeURIComponent(importId)}/events`, PROGRESS_EVENT_NAMES, onEvent, options)
}

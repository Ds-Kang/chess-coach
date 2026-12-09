/** Playstyle report and its deep analysis. */

import { useMutation, useQuery, useQueryClient, type UseMutationResult, type UseQueryResult } from '@tanstack/react-query'

import type {
  StyleDeepJob,
  StyleDeepReport,
  StyleDeepStatus,
  StyleExample,
  StyleExampleKind,
  StyleReport,
  StyleStatus,
  StyleTimeClass,
} from '../../types'
import { get, isLiveState, post, qs, type ApiError } from './http'
import { pollWhile, qk, STALE_LIST } from './keys'

/** How often progress is re-read while indexing runs. A first visit indexes a few thousand games in 2–3 minutes. */
const STYLE_STATUS_POLL_MS = 1_500
/** How often a `partial` report is re-read; slower than progress because numbers that change too often are hard to read. */
const STYLE_PARTIAL_REPORT_POLL_MS = 8_000

function fetchStyleStatus(signal?: AbortSignal): Promise<StyleStatus> {
  return get<StyleStatus>('/style/status', signal)
}

function fetchStyleReport(timeClass: StyleTimeClass, signal?: AbortSignal): Promise<StyleReport> {
  return get<StyleReport>(`/style/report${qs({ time_class: timeClass })}`, signal)
}

function fetchStyleExamples(
  timeClass: StyleTimeClass,
  kind: StyleExampleKind,
  limit = 12,
  signal?: AbortSignal,
): Promise<StyleExample[]> {
  return get<StyleExample[]>(`/style/examples${qs({ time_class: timeClass, kind, scope: 'all', limit })}`, signal)
}

/**
 * Index status. **This request and the report request start the indexing** (only when rows are missing). Re-read
 * only while it runs.
 * Uses neither engine nor LLM.
 */
export function useStyleStatus(): UseQueryResult<StyleStatus, ApiError> {
  return useQuery({
    queryKey: qk.styleStatus(),
    queryFn: ({ signal }) => fetchStyleStatus(signal),
    staleTime: 0,
    refetchInterval: pollWhile<StyleStatus>(STYLE_STATUS_POLL_MS, (data) => data?.state === 'running'),
  })
}

/**
 * Report for one time class. While indexing is unfinished (`partial`) it is re-read slowly; the screen invalidates it
 * the moment indexing ends. A finished report changes only when a new game is indexed, so it uses the list's 60 s.
 */
export function useStyleReport(timeClass: StyleTimeClass | null): UseQueryResult<StyleReport, ApiError> {
  return useQuery({
    queryKey: qk.styleReport(timeClass ?? ''),
    queryFn: ({ signal }) => fetchStyleReport(timeClass as StyleTimeClass, signal),
    enabled: timeClass !== null,
    staleTime: STALE_LIST,
    refetchInterval: pollWhile<StyleReport>(STYLE_PARTIAL_REPORT_POLL_MS, (data) => Boolean(data?.partial)),
  })
}

/** Examples of my own events (most recent games first). Only when `enabled` is true — only expanded rows fetch. */
export function useStyleExamples(
  timeClass: StyleTimeClass,
  kind: StyleExampleKind,
  limit: number,
  enabled: boolean,
): UseQueryResult<StyleExample[], ApiError> {
  return useQuery({
    queryKey: qk.styleExamples(timeClass, kind, limit),
    queryFn: ({ signal }) => fetchStyleExamples(timeClass, kind, limit, signal),
    enabled,
    staleTime: STALE_LIST,
  })
}

// Deep analysis: the engine runs only when the user asks.

/** How often progress is re-read while the deep analysis runs. */
const STYLE_DEEP_POLL_MS = 1_500

function fetchStyleDeepStatus(timeClass: StyleTimeClass, signal?: AbortSignal): Promise<StyleDeepStatus> {
  return get<StyleDeepStatus>(`/style/deep/status${qs({ time_class: timeClass })}`, signal)
}

function fetchStyleDeepReport(timeClass: StyleTimeClass, signal?: AbortSignal): Promise<StyleDeepReport> {
  return get<StyleDeepReport>(`/style/deep/report${qs({ time_class: timeClass })}`, signal)
}

function startStyleDeep(timeClass: StyleTimeClass, games: number): Promise<StyleDeepJob> {
  return post<StyleDeepJob>('/style/deep', { time_class: timeClass, games })
}

function cancelStyleDeep(): Promise<{ job: StyleDeepJob | null }> {
  return post<{ job: StyleDeepJob | null }>('/style/deep/cancel')
}

/** Deep analysis status (progress bar, time left), re-read every `STYLE_DEEP_POLL_MS` while there is work going on. */
export function useStyleDeepStatus(timeClass: StyleTimeClass): UseQueryResult<StyleDeepStatus, ApiError> {
  return useQuery({
    queryKey: qk.styleDeepStatus(timeClass),
    queryFn: ({ signal }) => fetchStyleDeepStatus(timeClass, signal),
    staleTime: 0,
    // Re-read while the job runs, or while keys of older games are filled in the background (estimate `pending`).
    refetchInterval: pollWhile<StyleDeepStatus>(
      STYLE_DEEP_POLL_MS,
      (data) => isLiveState(data?.job?.state) || (data?.estimate?.pending ?? 0) > 0,
    ),
  })
}

/** Deep analysis report (no engine, DB rows only). The screen invalidates it when the finished game count changes. */
export function useStyleDeepReport(timeClass: StyleTimeClass): UseQueryResult<StyleDeepReport, ApiError> {
  return useQuery({
    queryKey: qk.styleDeepReport(timeClass),
    queryFn: ({ signal }) => fetchStyleDeepReport(timeClass, signal),
    staleTime: STALE_LIST,
  })
}

export function useStartStyleDeep(): UseMutationResult<
  StyleDeepJob,
  ApiError,
  { timeClass: StyleTimeClass; games: number }
> {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ timeClass, games }) => startStyleDeep(timeClass, games),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.styleDeepStatusAll() })
    },
  })
}

export function useCancelStyleDeep(): UseMutationResult<{ job: StyleDeepJob | null }, ApiError, void> {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => cancelStyleDeep(),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.styleDeep() })
    },
  })
}

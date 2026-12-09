/**
 * Developer endpoints (mounted only with CHESS_TUTOR_DEV=1).
 *
 * `/api/dev/llm/probe` is a second LLM path the contract allows; it needs an explicit user click carrying
 * `confirm:true`, so it has no wrapper here (`src/dev/PromptLabTab.tsx` calls it directly).
 */

import { useQuery, type UseQueryResult } from '@tanstack/react-query'

import type {
  Analysis,
  BudgetName,
  DevBenchArtifact,
  DevBenchArtifacts,
  DevEngineSearchRequest,
  DevExperimentEvent,
  DevExperimentList,
  DevFactSheet,
  DevHealth,
  DevPerf,
  DevSim,
  DevSimPatch,
  DevSimResponse,
} from '../../types'
import type { StreamHandle } from '../sse'
import { get, post, qs, type ApiError } from './http'
import { qk, STALE_LIST } from './keys'
import { openTypedStream } from './streams'

export const DEV_ENABLED = import.meta.env.VITE_DEV_TOOLS === '1'

/** Experiment SSE event names: the job-stream events plus `log` (a line from the bench script). */
const DEV_EXPERIMENT_EVENT_NAMES = ['snapshot', 'progress', 'log', 'done', 'error'] as const

function fetchDevHealth(signal?: AbortSignal): Promise<DevHealth> {
  return get<DevHealth>('/dev/health', signal)
}

function fetchDevPerf(signal?: AbortSignal): Promise<DevPerf> {
  return get<DevPerf>('/dev/perf', signal)
}

/** Artifact list without bodies; open one with `fetchDevBenchArtifact()`. */
function fetchDevBenchArtifacts(signal?: AbortSignal): Promise<DevBenchArtifacts> {
  return get<DevBenchArtifacts>('/dev/bench/artifacts', signal)
}

/** A single artifact. Long arrays are collapsed by default (`include_rows=false`). */
export function fetchDevBenchArtifact(
  name: string,
  includeRows = false,
  signal?: AbortSignal,
): Promise<DevBenchArtifact> {
  return get<DevBenchArtifact>(`/dev/bench/artifacts${qs({ name, include_rows: includeRows })}`, signal)
}

function fetchDevExperiments(signal?: AbortSignal): Promise<DevExperimentList> {
  return get<DevExperimentList>('/dev/experiments', signal)
}

/**
 * Cancel an experiment. Experiments run in `/api/dev/experiments`, not `/api/jobs`: `cancelJob()` gives 404 and the run
 * continues until budget_s.
 */
export function cancelDevExperiment(jobId: string): Promise<{ job_id: string; state: string }> {
  return post<{ job_id: string; state: string }>(`/dev/experiments/${encodeURIComponent(jobId)}/cancel`)
}

export function fetchDevFactSheet(
  fen: string,
  budget: BudgetName | string = 'chat',
  signal?: AbortSignal,
): Promise<DevFactSheet> {
  return get<DevFactSheet>(`/dev/factsheet${qs({ fen, budget })}`, signal)
}

export function postDevEngineSearch(body: DevEngineSearchRequest): Promise<Analysis> {
  return post<Analysis>('/dev/engine/search', body)
}

/** Whether any simulator is on; trusts the server's `active` when present. */
export function devSimActive(sim: DevSim): boolean {
  return sim.active ?? Boolean(sim.latency_ms || sim.error_rate || sim.fake_llm?.enabled)
}

/** Changes only the given knobs. The response is an envelope `{sim, fake_llm_estimate, applied}`, not the state. */
export function postDevSim(body: DevSimPatch): Promise<DevSimResponse> {
  return post<DevSimResponse>('/dev/sim', body)
}

export function streamDevExperiment(
  jobId: string,
  onEvent: (event: DevExperimentEvent) => void,
  onError?: (error: unknown) => void,
): StreamHandle {
  return openTypedStream(`/dev/experiments/${encodeURIComponent(jobId)}/events`, DEV_EXPERIMENT_EVENT_NAMES, onEvent, {
    onError,
  })
}

export function useDevHealth(enabled = DEV_ENABLED): UseQueryResult<DevHealth, ApiError> {
  return useQuery({
    queryKey: qk.dev('health'),
    queryFn: ({ signal }) => fetchDevHealth(signal),
    enabled,
    staleTime: 5_000,
    refetchInterval: enabled ? 5_000 : false,
  })
}

export function useDevPerf(enabled = DEV_ENABLED): UseQueryResult<DevPerf, ApiError> {
  return useQuery({
    queryKey: qk.dev('perf'),
    queryFn: ({ signal }) => fetchDevPerf(signal),
    enabled,
    staleTime: 5_000,
  })
}

export function useDevBenchArtifacts(): UseQueryResult<DevBenchArtifacts, ApiError> {
  return useQuery({
    queryKey: qk.dev('bench'),
    queryFn: ({ signal }) => fetchDevBenchArtifacts(signal),
    enabled: DEV_ENABLED,
    staleTime: STALE_LIST,
  })
}

/** One artifact (collapsed summary); disabled without a name. */
export function useDevBenchArtifact(name: string | undefined): UseQueryResult<DevBenchArtifact, ApiError> {
  return useQuery({
    queryKey: qk.dev('bench', name ?? ''),
    queryFn: ({ signal }) => fetchDevBenchArtifact(name as string, false, signal),
    enabled: DEV_ENABLED && Boolean(name),
    staleTime: STALE_LIST,
  })
}

/** The experiment kind list comes from the server; the screen hard-codes no kinds. */
export function useDevExperiments(): UseQueryResult<DevExperimentList, ApiError> {
  return useQuery({
    queryKey: qk.dev('experiments'),
    queryFn: ({ signal }) => fetchDevExperiments(signal),
    enabled: DEV_ENABLED,
    staleTime: STALE_LIST,
  })
}

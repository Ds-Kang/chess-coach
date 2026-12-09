/** Review screen data besides the game itself: fact sheets, the engine prewarm and the mainline evaluations. */

import { useQuery, type UseQueryResult } from '@tanstack/react-query'

import type { FactSheet, MainlineEvals, PrewarmStatus } from '../../types'
import { gamePath, get, isLiveState, post, qs, type ApiError } from './http'
import { pollWhile, qk, STALE_ENGINE } from './keys'

function fetchFactSheet(
  gameId: string,
  ply: number,
  line = '',
  signal?: AbortSignal,
): Promise<FactSheet> {
  return get<FactSheet>(gamePath(gameId, `/factsheet${qs({ ply, line })}`), signal)
}

/** `lineKey` is the variation line string from `gameStore.lineKey()`. '' for the mainline. */
export function useFactSheet(
  gameId: string | undefined,
  ply: number | undefined,
  lineKey = '',
): UseQueryResult<FactSheet, ApiError> {
  return useQuery({
    queryKey: qk.factsheet(gameId ?? '', ply ?? -1, lineKey),
    queryFn: ({ signal }) => fetchFactSheet(gameId as string, ply as number, lineKey, signal),
    enabled: Boolean(gameId) && ply !== undefined && ply >= 0,
    staleTime: STALE_ENGINE,
    gcTime: 30 * 60_000,
  })
}

/**
 * The server pre-evaluates the game's mainline in the batch pool, so stepping through moves then hits the cache for
 * the fact sheet and live analysis. Engine only, never the LLM. A second call for the same game returns the running one.
 */
export function prewarmGame(gameId: string): Promise<PrewarmStatus> {
  return post<PrewarmStatus>(gamePath(gameId, '/prewarm'))
}

/** How often the eval graph is re-read while the prewarm runs. Warming one ply takes about a second. */
const MAINLINE_EVALS_POLL_MS = 1_500

function fetchMainlineEvals(gameId: string, signal?: AbortSignal): Promise<MainlineEvals> {
  return get<MainlineEvals>(gamePath(gameId, '/mainline-evals'), signal)
}

/**
 * Cached `chat` evaluations of the mainline, read in one go from the cache the prewarm filled (no engine). While the
 * response's `prewarm` runs for this game it re-reads every `MAINLINE_EVALS_POLL_MS`; it stops when that finishes, is
 * null (another game) or the last read failed. Whoever starts the prewarm invalidates this query, which starts the
 * polling. Without an engine it is 503 and is not retried (the graph then uses judgements and live values only).
 */
export function useMainlineEvals(
  gameId: string | undefined,
  enabled: boolean,
): UseQueryResult<MainlineEvals, ApiError> {
  return useQuery({
    queryKey: qk.mainlineEvals(gameId ?? ''),
    queryFn: ({ signal }) => fetchMainlineEvals(gameId as string, signal),
    enabled: Boolean(gameId) && enabled,
    retry: false,
    refetchInterval: pollWhile<MainlineEvals>(MAINLINE_EVALS_POLL_MS, (data) => isLiveState(data?.prewarm?.state)),
  })
}

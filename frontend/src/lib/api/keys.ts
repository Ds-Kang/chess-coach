/** TanStack Query keys, cache lifetimes and the polling rule shared by the domain modules. */

import type { GamesQuery } from '../../types'

export const qk = {
  /** Prefix of every game-list key (pages and facets). */
  allGames: () => ['games'] as const,
  games: (filters: GamesQuery) => ['games', filters] as const,
  facets: () => ['games', 'facets'] as const,
  /** Prefix of every game-detail key. */
  allGame: () => ['game'] as const,
  game: (gameId: string) => ['game', gameId] as const,
  judgements: (gameId: string) => ['judgements', gameId] as const,
  factsheet: (gameId: string, ply: number, lineKey: string) =>
    ['factsheet', gameId, ply, lineKey] as const,
  /** Cached `chat` evaluations of the mainline (eval graph). They grow while the prewarm runs, so staleness is finite. */
  mainlineEvals: (gameId: string) => ['mainline-evals', gameId] as const,
  /** My saved usernames, one list for every platform. Game count and last time change once an import finishes. */
  accounts: () => ['accounts'] as const,
  settings: () => ['settings'] as const,
  /** Playstyle: `style()` is the prefix. Reports per time class; examples per class, kind and count. */
  style: () => ['style'] as const,
  styleStatus: () => ['style', 'status'] as const,
  styleReport: (timeClass: string) => ['style', 'report', timeClass] as const,
  styleExamples: (timeClass: string, kind: string, limit: number) =>
    ['style', 'examples', timeClass, kind, limit] as const,
  /**
   * Deep analysis: status is re-read while the job runs or older games are still being filled in, the report when the
   * finished game count changes.
   */
  styleDeep: () => ['style-deep'] as const,
  styleDeepStatusAll: () => ['style-deep', 'status'] as const,
  styleDeepStatus: (timeClass: string) => ['style-deep', 'status', timeClass] as const,
  styleDeepReport: (timeClass: string) => ['style-deep', 'report', timeClass] as const,
  dev: (...parts: (string | number)[]) => ['dev', ...parts] as const,
}

export const STALE_LIST = 60_000
export const STALE_ENGINE = Number.POSITIVE_INFINITY

/**
 * `refetchInterval`: re-read every `ms` while `cond(data)` holds. Stops after a failed read, so a stale `running` is
 * not hammered.
 */
export function pollWhile<T>(ms: number, cond: (data: T | undefined) => boolean) {
  return (query: { state: { status: string; data: T | undefined } }): number | false =>
    query.state.status !== 'error' && cond(query.state.data) ? ms : false
}

/**
 * Backend API wrappers and TanStack Query hooks, one module per domain; this file only re-exports them.
 *
 * Cache policy
 * - Analysis and fact sheets: `staleTime: Infinity`. Engine results never change (the cache key includes the budget).
 * - Lists and facets: 60 s.
 * - Jobs are not cached (`staleTime: 0`, `gcTime: 0`); progress travels over SSE.
 * - Imports by username likewise (`streamImport`); only the saved-username list is cached.
 *
 * LLM
 * - Outside /dev only `sendChat()` calls the LLM (see `chat.ts`). LLM prefetch, warm-up and on-mount calls are
 *   forbidden; the fact panel, judgements and analysis work fully without it. `prewarmGame()` uses only the engine.
 */

export { ApiError, errorMessage, errorStatus, isLiveState, requestJson } from './http'
export { qk } from './keys'
export type { StreamHandle } from '../sse'
export { streamAnalysis, streamImport, streamJob } from './streams'
export * from './games'
export * from './review'
export * from './style'
export * from './jobs'
export * from './accounts'
export * from './chat'
export * from './dev'
export * from './settings'

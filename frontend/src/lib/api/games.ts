/** Game list, facets, one game, its judgements, PGN paste import. */

import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from '@tanstack/react-query'

import type { Facets, GameDetail, GamesPage, GamesQuery, ImportPgnResult, Judgement } from '../../types'
import { gamePath, get, post, qs, type ApiError } from './http'
import { qk, STALE_ENGINE, STALE_LIST } from './keys'

function fetchGames(filters: GamesQuery, signal?: AbortSignal): Promise<GamesPage> {
  return get<GamesPage>(
    `/games${qs({
      cursor: filters.cursor,
      limit: filters.limit ?? 50,
      time_class: filters.time_class,
      opening: filters.opening,
      color: filters.color,
      result: filters.result,
      analysis: filters.analysis,
      since: filters.since,
      until: filters.until,
      q: filters.q,
    })}`,
    signal,
  )
}

function fetchFacets(signal?: AbortSignal): Promise<Facets> {
  return get<Facets>('/games/facets', signal)
}

function fetchGame(gameId: string, signal?: AbortSignal): Promise<GameDetail> {
  return get<GameDetail>(gamePath(gameId), signal)
}

function fetchJudgements(gameId: string, signal?: AbortSignal): Promise<Judgement[]> {
  return get<Judgement[]>(gamePath(gameId, '/judgements'), signal)
}

/** Keep the other engines' judgements of this game while the running engine runs (no more re-judge offer). */
export function declineRejudge(gameId: string): Promise<{ game_id: string; engine_id: string; declined: boolean }> {
  return post(gamePath(gameId, '/judge-engine/decline'))
}

function importPgn(pgn: string): Promise<ImportPgnResult> {
  return post<ImportPgnResult>('/games/import/pgn', { pgn })
}

/** Cursor pagination. The hook supplies `cursor`, so it is left out of `filters`. */
export function useGames(filters: Omit<GamesQuery, 'cursor'> = {}) {
  return useInfiniteQuery({
    queryKey: qk.games(filters),
    queryFn: ({ pageParam, signal }) =>
      fetchGames({ ...filters, cursor: pageParam as string | null }, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last: GamesPage) => last.next_cursor,
    staleTime: STALE_LIST,
  })
}

export function useFacets(): UseQueryResult<Facets, ApiError> {
  return useQuery({
    queryKey: qk.facets(),
    queryFn: ({ signal }) => fetchFacets(signal),
    staleTime: STALE_LIST,
  })
}

/**
 * Game detail. Every ply's `{san, uci, fen_after, clock_s}` arrives at once, so stepping through moves needs no server
 * round trip.
 */
export function useGame(gameId: string | undefined): UseQueryResult<GameDetail, ApiError> {
  return useQuery({
    queryKey: qk.game(gameId ?? ''),
    queryFn: ({ signal }) => fetchGame(gameId as string, signal),
    enabled: Boolean(gameId),
    staleTime: STALE_LIST,
  })
}

/** Empty until the baseline pass finishes. */
export function useJudgements(gameId: string | undefined): UseQueryResult<Judgement[], ApiError> {
  return useQuery({
    queryKey: qk.judgements(gameId ?? ''),
    queryFn: ({ signal }) => fetchJudgements(gameId as string, signal),
    enabled: Boolean(gameId),
    staleTime: STALE_ENGINE,
  })
}

export function useImportPgn(): UseMutationResult<ImportPgnResult, ApiError, string> {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (pgn: string) => importPgn(pgn),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.allGames() })
    },
  })
}

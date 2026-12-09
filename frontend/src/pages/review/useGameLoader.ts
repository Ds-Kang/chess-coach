/** Resets the store on leaving, prewarms the game's mainline and keeps the current spot in the URL. */

import { useEffect } from 'react'
import { useQueryClient, type UseQueryResult } from '@tanstack/react-query'

import { prewarmGame, qk, useMainlineEvals, type ApiError } from '../../lib/api'
import { useGameStore } from '../../store/gameStore'
import type { GameDetail, MainlineEvals } from '../../types'
import { usePlyInUrl } from './usePlyInUrl'

export function useGameLoader({
  gameId,
  gameQuery,
  analyzable,
  detail,
}: {
  gameId: string | undefined
  gameQuery: UseQueryResult<GameDetail, ApiError>
  analyzable: boolean
  /** The game the store holds now. */
  detail: GameDetail | null
}): UseQueryResult<MainlineEvals, ApiError> {
  useEffect(() => () => useGameStore.getState().reset(), [])

  // --- Mainline prewarm ---
  // Opening a game makes the server pre-measure the mainline fact sheets in the batch pool, so stepping through moves
  // afterwards hits the cache. Failures are not reported (503 without an engine). When the response arrives the
  // evaluation graph query is invalidated: it carries the prewarm state and `useMainlineEvals` polls while it runs.
  // For the same game the server returns the running prewarm, so StrictMode's double run is harmless. Opening another
  // game makes the server cancel the previous one.
  const queryClient = useQueryClient()
  const loadedGameId = gameQuery.data?.id
  const gameReady = Boolean(gameId) && loadedGameId === gameId && analyzable
  useEffect(() => {
    if (!gameId || !gameReady) return
    prewarmGame(gameId)
      .then(() => queryClient.invalidateQueries({ queryKey: qk.mainlineEvals(gameId) }))
      .catch(() => {})
  }, [gameId, gameReady, queryClient])
  /** Prewarmed mainline evaluations (cache only). Re-read while the prewarm runs, so the graph fills up. */
  const mainlineEvalsQuery = useMainlineEvals(gameId, gameReady)

  // Current spot -> URL (`?ply=`). Written only after this game has loaded and been restored from the URL.
  usePlyInUrl(gameId, detail !== null && detail.id === gameId)

  return mainlineEvalsQuery
}

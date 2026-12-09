/**
 * Puts the viewed spot in the URL (`?ply=N`, plus `&line=<uci> <uci>…` on a variation), matching `gameStore.factTarget`.
 * Only `history.replaceState` is used, passing `history.state` on: router navigation jumps ScrollRestoration to the top
 * and re-renders the route tree per move. Writes are debounced because holding a key changes it dozens of times a second.
 */

import { useEffect } from 'react'

import { isUciShape } from '../../lib/squares'
import { useGameStore, type GameStoreState } from '../../store/gameStore'

const WRITE_DELAY_MS = 200

/** Applies `?ply=&line=` to the loaded game, once after load; missing or broken values leave the start. The line stops at the first illegal move. */
export function restorePlyFromUrl(): void {
  if (typeof window === 'undefined') return
  const params = new URLSearchParams(window.location.search)
  const rawPly = params.get('ply')
  if (rawPly === null) return
  const ply = Number.parseInt(rawPly, 10)
  if (!Number.isFinite(ply) || ply < 0) return
  const state = useGameStore.getState()
  // Beyond the game length, clamp to the last move rather than a blank screen.
  const lastPly = state.nodes[state.mainlineIds[state.mainlineIds.length - 1] ?? state.rootId]?.ply ?? 0
  state.goToPly(Math.min(ply, lastPly))
  // A clamped ply is no longer the line's branch point.
  if (ply > lastPly) return
  for (const uci of (params.get('line') ?? '').split(/\s+/).filter(Boolean)) {
    if (!isUciShape(uci)) break
    if (useGameStore.getState().playMove(uci) === null) break
  }
}

/** Current spot -> search string ('' if empty); other params are kept. */
function searchFor(state: GameStoreState, current: string): string {
  const params = new URLSearchParams(current)
  const target = state.factTarget()
  if (target.ply > 0 || target.line) params.set('ply', String(target.ply))
  else params.delete('ply')
  if (target.line) params.set('line', target.line)
  else params.delete('line')
  const text = params.toString()
  return text ? `?${text}` : ''
}

/** Syncs the address to the current node. `ready` means restore has finished: writing earlier would clear `?ply=` before it is read. */
export function usePlyInUrl(gameId: string | undefined, ready: boolean): void {
  useEffect(() => {
    if (!gameId || !ready || typeof window === 'undefined') return
    const path = window.location.pathname
    let timer: number | null = null

    const write = () => {
      timer = null
      const state = useGameStore.getState()
      // Not after the user left or another game loaded.
      if (state.gameId !== gameId || window.location.pathname !== path) return
      const search = searchFor(state, window.location.search)
      if (search === window.location.search) return
      window.history.replaceState(window.history.state, '', `${path}${search}${window.location.hash}`)
    }

    const unsubscribe = useGameStore.subscribe((state, prev) => {
      if (state.currentId === prev.currentId && state.nodes === prev.nodes) return
      if (timer !== null) window.clearTimeout(timer)
      timer = window.setTimeout(write, WRITE_DELAY_MS)
    })
    // A clamped ply can already differ from the address.
    write()

    return () => {
      unsubscribe()
      if (timer !== null) window.clearTimeout(timer)
    }
  }, [gameId, ready])
}

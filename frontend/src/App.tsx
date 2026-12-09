/** App shell: QueryClientProvider, router and global keyboard. Nothing prefetches and the LLM is never called here. */

import { useEffect } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from 'react-router'

import { useBoardKeys } from './lib/boardKeys'
import { router } from './router'
import { useGameStore } from './store/gameStore'
import { useUiStore } from './store/uiStore'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Engine results do not need a refetch every time the window regains focus.
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
      retry: 1,
      staleTime: 0,
    },
    mutations: {
      // A retried mutation could duplicate a job or an import.
      retry: 0,
    },
  },
})

/**
 * The selected square and a pending promotion belong to one node: changing node or game clears them, so a lingering
 * dialog cannot block the arrow keys.
 */
function useClearSelectionOnMove(): void {
  useEffect(
    () =>
      useGameStore.subscribe((state, prev) => {
        if (state.currentId === prev.currentId && state.gameId === prev.gameId) return
        const ui = useUiStore.getState()
        if (ui.selectedSquare !== null || ui.pendingPromotion !== null) ui.clearSelection()
      }),
    [],
  )
}

export default function App() {
  useBoardKeys()
  useClearSelectionOnMove()

  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  )
}

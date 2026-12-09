/**
 * Screen state: orientation, pending promotion, selected square, dev simulator. Persisted: orientation, auto-orient
 * and the faint-arrow toggle (`showGhosts`).
 */

import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'

import { otherColor } from '../lib/chess'
import type { Color, DevSim, Sq } from '../types'

type PendingPromotion = {
  from: Sq
  to: Sq
} | null

type UiStoreState = {
  // Persisted
  orientation: Color
  autoOrient: boolean
  /** Faint arrows (upcoming threats, decent alternatives). */
  showGhosts: boolean

  // Transient
  selectedSquare: Sq | null
  pendingPromotion: PendingPromotion
  /** Latency and error injection; only touched from `/dev`. */
  sim: DevSim

  flipBoard: () => void
  /** Called once when a game opens; an unknown colour (null) puts White at the bottom, and null is never stored. */
  applyAutoOrient: (myColor: Color | null) => void

  toggleGhosts: () => void

  selectSquare: (square: Sq | null) => void
  clearSelection: () => void

  beginPromotion: (from: Sq, to: Sq) => void
  cancelPromotion: () => void

  setSim: (sim: DevSim) => void
}

/** Used when localStorage is blocked; lost on refresh. */
const memoryBacking = new Map<string, string>()
const memoryStorage: Storage = {
  get length() {
    return memoryBacking.size
  },
  clear: () => memoryBacking.clear(),
  getItem: (key) => memoryBacking.get(key) ?? null,
  key: (index) => [...memoryBacking.keys()][index] ?? null,
  removeItem: (key) => {
    memoryBacking.delete(key)
  },
  setItem: (key, value) => {
    memoryBacking.set(key, value)
  },
}

/**
 * localStorage throws in private mode or when blocked; fall back to memory.
 * `createJSONStorage` calls this immediately, so `memoryStorage` must be declared above.
 */
function safeStorage(): Storage {
  try {
    const probe = '__tutor_probe__'
    window.localStorage.setItem(probe, '1')
    window.localStorage.removeItem(probe)
    return window.localStorage
  } catch {
    return memoryStorage
  }
}

export const useUiStore = create<UiStoreState>()(
  persist(
    (set, get) => ({
      orientation: 'white',
      autoOrient: true,
      showGhosts: true,

      selectedSquare: null,
      pendingPromotion: null,
      sim: {},

      flipBoard: () => set({ orientation: otherColor(get().orientation) }),
      applyAutoOrient: (myColor) => {
        if (get().autoOrient) set({ orientation: myColor ?? 'white' })
      },

      toggleGhosts: () => set({ showGhosts: !get().showGhosts }),

      selectSquare: (square) => set({ selectedSquare: square }),
      clearSelection: () => set({ selectedSquare: null, pendingPromotion: null }),

      beginPromotion: (from, to) => set({ pendingPromotion: { from, to } }),
      cancelPromotion: () => set({ pendingPromotion: null }),

      setSim: (sim) => set({ sim: { ...get().sim, ...sim } }),
    }),
    {
      name: 'tutor-ui',
      version: 1,
      storage: createJSONStorage(safeStorage),
      partialize: (state) => ({
        orientation: state.orientation,
        autoOrient: state.autoOrient,
        showGhosts: state.showGhosts,
      }),
      // Drops a stored `orientation: null` and the obsolete `layers` key.
      merge: (persisted, current) => {
        const { layers: _layers, ...saved } = (persisted ?? {}) as Partial<UiStoreState> & { layers?: unknown }
        const orientation =
          saved.orientation === 'white' || saved.orientation === 'black'
            ? saved.orientation
            : current.orientation
        return { ...current, ...saved, orientation }
      },
    },
  ),
)

export const selectOrientation = (s: UiStoreState): Color => s.orientation
export const selectShowGhosts = (s: UiStoreState): boolean => s.showGhosts
export const selectSelectedSquare = (s: UiStoreState): Sq | null => s.selectedSquare
export const selectPendingPromotion = (s: UiStoreState): PendingPromotion => s.pendingPromotion

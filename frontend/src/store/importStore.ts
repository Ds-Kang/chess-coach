/**
 * The running "import by username", one per platform, so leaving and returning to the game list reattaches (the server
 * has no running-imports API). The SSE stream is not stored here; sessionStorage keeps id and last snapshot.
 * Automatic checks (`autoChecks`, `syncRound`, not stored) draw no progress bar; `takeOver` drops one that a manual
 * import now shows, and the caller `begin`s it in `byPlatform`.
 * The summary row follows the latest finished check per username (`outcomes`).
 */

import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'

import type { AccountSyncEntry, ApiErrorBody, ImportPlatform, ImportSnapshot } from '../types'

export type LiveImport = {
  importId: string
  username: string
  /** From the POST or cancel; used before the stream has said anything. */
  state: string
  snapshot: ImportSnapshot | null
  /** A failure outside the snapshot (stream ended with a 4xx); the snapshot's `error` wins. */
  error?: ApiErrorBody | null
}

/** An import started for the automatic check; no progress bar, only feeds the summary row text. */
export type AutoCheck = {
  importId: string
  platform: ImportPlatform
  username: string
  state: string
  /** Games newly inserted. */
  inserted: number
  /** Epoch seconds. */
  finishedAt: number | null
  /** Bumped on each reattach so the watching component re-renders. */
  gen: number
}

/** The last finished check of one username; `source` is where it was seen. */
export type CheckOutcome = {
  state: 'done' | 'failed'
  /** Games newly inserted; null if unknown after a server restart. */
  inserted: number | null
  /** Epoch seconds: finish time when seen here, check start time when reported by the server. */
  at: number
  source: 'auto' | 'manual' | 'server'
}

/** The last `POST /api/accounts/sync`. */
type SyncRound = {
  /** Latest last-check time the server returned (epoch seconds). */
  checkedAt: number | null
  requestFailed: boolean
}

export function accountKeyOf(platform: string, username: string): string {
  return `${platform}:${username.toLowerCase()}`
}

export type ImportStoreState = {
  byPlatform: Partial<Record<ImportPlatform, LiveImport>>
  autoChecks: Record<string, AutoCheck>
  /** Last finished check per username (`accountKeyOf`); not persisted. */
  outcomes: Record<string, CheckOutcome>
  syncRound: SyncRound | null
  /** Epoch seconds of the last check-state change; keeps the summary row's "now" from being earlier. */
  clockS: number
  /** The answer to a check request; imports already shown in `byPlatform` aren't watched. */
  syncResult: (entries: AccountSyncEntry[]) => void
  syncFailed: () => void
  autoApply: (importId: string, snapshot: ImportSnapshot) => void
  /** The import can no longer be followed (unknown to the server, or the connection keeps dropping). */
  autoFail: (importId: string) => void
  /** A manual import got the same id: stop watching it as a quiet check (the caller `begin`s its progress bar). */
  takeOver: (importId: string) => void
  /** A new import, or the server's same id (the snapshot is kept). */
  begin: (platform: ImportPlatform, importId: string, username: string, state: string) => void
  /** Dropped if it is not the platform's current import (an old stream). */
  apply: (platform: ImportPlatform, importId: string, snapshot: ImportSnapshot) => void
  /** For when only the state is known, as with a cancel response. */
  setState: (platform: ImportPlatform, importId: string, state: string) => void
  /** The stream ended with a 4xx (unknown id): close as failed without reattaching. */
  fail: (platform: ImportPlatform, importId: string, error: ApiErrorBody) => void
  dismiss: (platform: ImportPlatform, importId: string) => void
}

const TERMINAL = new Set(['done', 'cancelled', 'failed'])

export function isTerminalImportState(state: string | null | undefined): boolean {
  return state !== null && state !== undefined && TERMINAL.has(state)
}

export function liveImportState(entry: LiveImport | undefined): string | null {
  if (!entry) return null
  return entry.snapshot?.state ?? entry.state
}

/** An unfinished import blocks "Import" for its platform. */
export function isImportLive(entry: LiveImport | undefined): boolean {
  return entry !== undefined && !isTerminalImportState(liveImportState(entry))
}

/** Fallback where sessionStorage is blocked. */
const memoryBacking = new Map<string, string>()
const memoryStorage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> = {
  getItem: (key) => memoryBacking.get(key) ?? null,
  setItem: (key, value) => {
    memoryBacking.set(key, value)
  },
  removeItem: (key) => {
    memoryBacking.delete(key)
  },
}

function safeSessionStorage(): Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> {
  try {
    const probe = '__tutor_probe__'
    window.sessionStorage.setItem(probe, '1')
    window.sessionStorage.removeItem(probe)
    return window.sessionStorage
  } catch {
    return memoryStorage
  }
}

function isLiveImport(value: unknown): value is LiveImport {
  if (!value || typeof value !== 'object') return false
  const v = value as Partial<LiveImport>
  return typeof v.importId === 'string' && typeof v.username === 'string' && typeof v.state === 'string'
}

type SavedError = ApiErrorBody & { message_ko?: string }

function errorWithWireNames(error: ApiErrorBody | null | undefined): ApiErrorBody | null | undefined {
  if (!error || typeof error !== 'object') return error
  const { message_ko: old, ...rest } = error as SavedError
  return typeof rest.message === 'string' || typeof old !== 'string' ? rest : { ...rest, message: old }
}

/** A snapshot saved by an older build carries `phase_ko` and `message_ko`; read them under the current names. */
function withWireNames(entry: LiveImport): LiveImport {
  const out: LiveImport = { ...entry }
  if ('error' in entry) out.error = errorWithWireNames(entry.error)
  if (entry.snapshot && typeof entry.snapshot === 'object') {
    const { phase_ko: oldPhase, ...snapshot } = entry.snapshot as ImportSnapshot & { phase_ko?: string }
    out.snapshot = {
      ...snapshot,
      phase_text: typeof snapshot.phase_text === 'string' ? snapshot.phase_text : (oldPhase ?? ''),
      error: errorWithWireNames(snapshot.error) ?? null,
    }
  }
  return out
}

function without(
  byPlatform: ImportStoreState['byPlatform'],
  platform: ImportPlatform,
): ImportStoreState['byPlatform'] {
  const next = { ...byPlatform }
  delete next[platform]
  return next
}

export const useImportStore = create<ImportStoreState>()(
  persist(
    (set, get) => {
      // Drops old streams and responses: patches only the platform's current import.
      const patch = (platform: ImportPlatform, importId: string, change: Partial<LiveImport>) => {
        const current = get().byPlatform[platform]
        if (!current || current.importId !== importId) return
        set({ byPlatform: { ...get().byPlatform, [platform]: { ...current, ...change } } })
      }

      const nowS = () => Date.now() / 1000

      // A cancel is not a check; an older record never replaces a later one.
      const record = (
        platform: string,
        username: string,
        state: string,
        inserted: number | null,
        at: number,
        source: CheckOutcome['source'],
      ) => {
        if (state !== 'done' && state !== 'failed') return
        const key = accountKeyOf(platform, username)
        const prev = get().outcomes[key]
        if (prev && prev.at > at) return
        set({ outcomes: { ...get().outcomes, [key]: { state, inserted, at, source } }, clockS: nowS() })
      }

      const patchAuto = (importId: string, change: Partial<AutoCheck>) => {
        const current = get().autoChecks[importId]
        if (!current) return
        set({ autoChecks: { ...get().autoChecks, [importId]: { ...current, ...change } }, clockS: nowS() })
      }

      const recordManual = (platform: ImportPlatform, importId: string, state: string, inserted: number | null) => {
        const current = get().byPlatform[platform]
        if (!current || current.importId !== importId || !isTerminalImportState(state)) return
        record(platform, current.username, state, inserted, current.snapshot?.finished_at ?? nowS(), 'manual')
      }

      return {
        byPlatform: {},
        autoChecks: {},
        outcomes: {},
        syncRound: null,
        clockS: 0,

        syncResult: (entries) => {
          const visible = new Set(Object.values(get().byPlatform).map((entry) => entry?.importId))
          const autoChecks = { ...get().autoChecks }
          let checkedAt: number | null = null
          for (const entry of entries) {
            const at = entry.last_checked_at
            if (typeof at === 'number') {
              checkedAt = Math.max(checkedAt ?? 0, at)
              if (typeof entry.last_state === 'string') {
                record(entry.platform, entry.username, entry.last_state, entry.last_new ?? null, at, 'server')
              }
            }
            const platform = entry.platform === 'lichess' || entry.platform === 'chesscom' ? entry.platform : null
            const id = entry.import_id
            if (!platform || !id || visible.has(id)) continue
            const known = autoChecks[id]
            if (!known) {
              autoChecks[id] = {
                importId: id,
                platform,
                username: entry.username,
                state: entry.state,
                inserted: 0,
                finishedAt: null,
                gen: 0,
              }
            } else if (isTerminalImportState(known.state) && !isTerminalImportState(entry.state)) {
              // We gave up on it but the server says it is still running: reattach.
              autoChecks[id] = { ...known, state: entry.state, inserted: 0, finishedAt: null, gen: known.gen + 1 }
            }
          }
          set({ autoChecks, syncRound: { checkedAt, requestFailed: false }, clockS: nowS() })
        },

        syncFailed: () => {
          set({ syncRound: { checkedAt: get().syncRound?.checkedAt ?? null, requestFailed: true }, clockS: nowS() })
        },

        autoApply: (importId, snapshot) => {
          const finishedAt = isTerminalImportState(snapshot.state) ? (snapshot.finished_at ?? nowS()) : null
          patchAuto(importId, { state: snapshot.state, inserted: snapshot.inserted, finishedAt })
          const check = get().autoChecks[importId]
          if (check && finishedAt !== null) {
            record(check.platform, check.username, snapshot.state, snapshot.inserted, finishedAt, 'auto')
          }
        },

        autoFail: (importId) => {
          const at = nowS()
          patchAuto(importId, { state: 'failed', finishedAt: at })
          const check = get().autoChecks[importId]
          if (check) record(check.platform, check.username, 'failed', check.inserted, at, 'auto')
        },

        takeOver: (importId) => {
          if (!get().autoChecks[importId]) return
          const autoChecks = { ...get().autoChecks }
          delete autoChecks[importId]
          set({ autoChecks, clockS: nowS() })
        },

        begin: (platform, importId, username, state) => {
          const current = get().byPlatform[platform]
          if (current && current.importId === importId && isImportLive(current)) {
            // The server returned the running import's id: keep the numbers already seen.
            patch(platform, importId, { username })
            return
          }
          // Trust the server even for an id we thought had ended; "running" again makes the screen reattach.
          set({
            byPlatform: {
              ...get().byPlatform,
              [platform]: { importId, username, state, snapshot: null },
            },
          })
        },

        apply: (platform, importId, snapshot) => {
          patch(platform, importId, { snapshot, state: snapshot.state })
          recordManual(platform, importId, snapshot.state, snapshot.inserted)
        },

        setState: (platform, importId, state) => {
          const current = get().byPlatform[platform]
          if (!current || current.importId !== importId) return
          patch(platform, importId, {
            state,
            snapshot: current.snapshot ? { ...current.snapshot, state } : null,
          })
          recordManual(platform, importId, state, current.snapshot?.inserted ?? null)
        },

        fail: (platform, importId, error) => {
          const current = get().byPlatform[platform]
          if (!current || current.importId !== importId) return
          patch(platform, importId, {
            state: 'failed',
            error,
            snapshot: current.snapshot ? { ...current.snapshot, state: 'failed', error } : null,
          })
          recordManual(platform, importId, 'failed', current.snapshot?.inserted ?? null)
        },

        dismiss: (platform, importId) => {
          const current = get().byPlatform[platform]
          if (!current || current.importId !== importId) return
          set({ byPlatform: without(get().byPlatform, platform) })
        },
      }
    },
    {
      name: 'tutor-imports',
      version: 1,
      storage: createJSONStorage(safeSessionStorage),
      partialize: (state) => ({ byPlatform: state.byPlatform }),
      // A corrupt saved entry is dropped alone.
      merge: (persisted, current) => {
        const saved = (persisted ?? {}) as { byPlatform?: Record<string, unknown> }
        const byPlatform: ImportStoreState['byPlatform'] = {}
        for (const platform of ['lichess', 'chesscom'] as const) {
          const entry = saved.byPlatform?.[platform]
          if (isLiveImport(entry)) byPlatform[platform] = withWireNames(entry)
        }
        return { ...current, byPlatform }
      },
    },
  ),
)

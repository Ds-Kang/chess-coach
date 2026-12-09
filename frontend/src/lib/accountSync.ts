/**
 * Automatic check of saved usernames.
 *
 * - Calls `POST /api/accounts/sync` on entering the game list and when the tab becomes visible again while the list
 *   is shown. Only `GameListPage` uses this hook.
 * - The real limit is the server's cooldown (5 minutes per username). At most one request per 30 s is sent from here
 *   so flicking between tabs does not flood it (a module variable, so it survives leaving and returning to the list).
 * - Started imports go into `importStore`'s `autoChecks`; `ImportAccounts` attaches to their streams, so when they end
 *   the list, facets and saved usernames are invalidated like after a hand-pressed import.
 * - Only the summary line's text changes. It has two parts: `live` changes only when the state of an automatic check
 *   this screen watched changes, and is read through aria-live (checking, then result or failure); `quiet` changes
 *   with time ("N minutes ago") or reports results learned after a refresh, and is not read out. While a hand-started
 *   import runs both are empty: its progress bar speaks.
 */

import { useEffect, useState } from 'react'

import { m } from '../i18n'
import { fetchSettings, syncAccounts } from './api'
import {
  isImportLive,
  isTerminalImportState,
  useImportStore,
  type ImportStoreState,
} from '../store/importStore'

/** Minimum gap between check requests when switching tabs; a safeguard separate from the server cooldown. */
export const CLIENT_SYNC_GUARD_MS = 30_000

let lastSyncAt = Number.NEGATIVE_INFINITY
let inFlight = false

/** One check request. Does nothing if called again within 30 s or while the previous request is still pending. */
export async function requestAccountSync(): Promise<void> {
  const now = Date.now()
  if (inFlight || now - lastSyncAt < CLIENT_SYNC_GUARD_MS) return
  lastSyncAt = now
  inFlight = true
  try {
    const result = await syncAccounts()
    useImportStore.getState().syncResult(result.accounts)
  } catch {
    useImportStore.getState().syncFailed()
  } finally {
    inFlight = false
  }
}

/** Interval at which an open game list checks again. Longer than the server cooldown (5 min). */
const PERIODIC_SYNC_MS = 15 * 60_000

/**
 * Used by the game list: once on entry, each time the tab becomes visible again (within the 30 s safeguard), and every
 * 15 minutes while open. Does nothing when auto sync is off in the settings; unreadable settings count as on.
 */
export function useAccountSync(): void {
  useEffect(() => {
    let enabled = false
    let cancelled = false
    const check = () => {
      if (enabled && document.visibilityState === 'visible') void requestAccountSync()
    }
    void fetchSettings()
      .then((s) => s.auto_sync)
      .catch(() => true)
      .then((on) => {
        if (cancelled) return
        enabled = on
        check()
      })
    document.addEventListener('visibilitychange', check)
    const timer = window.setInterval(check, PERIODIC_SYNC_MS)
    return () => {
      cancelled = true
      document.removeEventListener('visibilitychange', check)
      window.clearInterval(timer)
    }
  }, [])
}

/** End of "just now" (seconds). After this the text changes to "checked 1 minute ago". */
const JUST_NOW_S = 60

type SyncStatus = {
  /** Text that is not read out (elapsed time, results learned after a refresh). */
  quiet: string
  /** Text that changes only when the state changes (aria-live). */
  live: string
  /** A manually started import is running (the summary line stays empty and leaves it to the progress bar). */
  manual: boolean
  /** When the text next changes (epoch seconds). null if it stays the same as time passes. */
  nextChangeS: number | null
}

const EMPTY: SyncStatus = { quiet: '', live: '', manual: false, nextChangeS: null }

function agoText(seconds: number): string {
  if (seconds < JUST_NOW_S) return m.sync.justNow
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return m.sync.minutesAgo(minutes)
  return m.sync.hoursAgo(Math.floor(minutes / 60))
}

/** The age (seconds) at which `agoText` next changes. */
function nextAgeStep(seconds: number): number {
  if (seconds < JUST_NOW_S) return JUST_NOW_S
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return (minutes + 1) * 60
  return (Math.floor(minutes / 60) + 1) * 3600
}

type StatusInput = Pick<ImportStoreState, 'byPlatform' | 'autoChecks' | 'outcomes' | 'syncRound'>

/** Check status for the summary line. A pure function — `nowS` (epoch seconds) comes from outside. */
export function syncStatus(input: StatusInput, nowS: number): SyncStatus {
  const { byPlatform, autoChecks, outcomes, syncRound } = input
  if (Object.values(byPlatform).some((entry) => isImportLive(entry))) return { ...EMPTY, manual: true }
  if (Object.values(autoChecks).some((check) => !isTerminalImportState(check.state))) {
    return { ...EMPTY, live: m.sync.checking }
  }
  const all = Object.values(outcomes)
  const failed = all.filter((o) => o.state === 'failed')
  if (failed.length > 0) {
    // Only failures of automatic checks this screen watched are read out (manual ones have their own alert).
    return failed.some((o) => o.source === 'auto')
      ? { ...EMPTY, live: m.sync.failed }
      : { ...EMPTY, quiet: m.sync.failed }
  }
  if (syncRound?.requestFailed) return { ...EMPTY, quiet: m.sync.failed }

  const times = [syncRound?.checkedAt, ...all.map((o) => o.at)].filter((t): t is number => typeof t === 'number')
  if (times.length === 0) return EMPTY
  const latest = Math.max(...times)
  const age = Math.max(0, nowS - latest)
  const nextChangeS = latest + nextAgeStep(age)
  if (age >= JUST_NOW_S) return { ...EMPTY, quiet: agoText(age), nextChangeS }

  const recent = all.filter((o) => nowS - o.at < JUST_NOW_S)
  const counted = recent.filter((o) => o.inserted !== null)
  const inserted = counted.reduce((sum, o) => sum + (o.inserted ?? 0), 0)
  const result =
    counted.length === 0 ? '' : inserted > 0 ? m.sync.newGames(inserted) : m.sync.noNewGames
  if (result && recent.some((o) => o.source === 'auto')) {
    return { ...EMPTY, quiet: m.sync.justNow, live: result, nextChangeS }
  }
  return { ...EMPTY, quiet: result ? m.sync.justNowWith(result) : m.sync.justNow, nextChangeS }
}

/** Summary line status. Re-renders exactly when the text has to change (no fixed-interval polling). */
export function useSyncStatus(): SyncStatus {
  const byPlatform = useImportStore((s) => s.byPlatform)
  const autoChecks = useImportStore((s) => s.autoChecks)
  const outcomes = useImportStore((s) => s.outcomes)
  const syncRound = useImportStore((s) => s.syncRound)
  const clockS = useImportStore((s) => s.clockS)
  const [tickS, setTickS] = useState(() => Date.now() / 1000)
  // "Now" is the later of the store's change time (clockS) and the last timer tick, so render never reads the clock.
  const nowS = Math.max(tickS, clockS)
  const status = syncStatus({ byPlatform, autoChecks, outcomes, syncRound }, nowS)
  const { nextChangeS } = status
  useEffect(() => {
    if (nextChangeS === null) return
    const delay = Math.max(0, (nextChangeS - nowS) * 1000) + 50
    const timer = window.setTimeout(() => setTickS(Date.now() / 1000), delay)
    return () => window.clearTimeout(timer)
  }, [nextChangeS, nowS])
  return status
}

/** The text joined into one line (hint for the collapsed row on narrow screens). */
export function syncStatusText(status: SyncStatus): string {
  return [status.quiet, status.live].filter(Boolean).join(' · ')
}

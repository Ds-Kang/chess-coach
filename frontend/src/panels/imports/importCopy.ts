/** The import card's constants and the words it builds from accounts and snapshots. */

import { m } from '../../i18n'
import { formatDate, platformName } from '../../lib/format'
import { isTerminalImportState, liveImportState, type LiveImport } from '../../store/importStore'
import type { Account, ImportPlatform, ImportSnapshot } from '../../types'

export const PLATFORMS = ['lichess', 'chesscom'] as const satisfies readonly ImportPlatform[]

/**
 * The same rules as the server (`importers/accounts.py` `USERNAME_PATTERNS`). Filtering here keeps a wrong username
 * from calling the external API.
 */
export const USERNAME_RE: Record<ImportPlatform, RegExp> = {
  lichess: /^[A-Za-z0-9_-]{2,30}$/,
  chesscom: /^[A-Za-z0-9_-]{3,25}$/,
}

export const T = m.importAccounts

export const USERNAME_HINT: Record<ImportPlatform, string> = T.usernameHint

export type ByPlatform<T> = Partial<Record<ImportPlatform, T>>

export function asPlatform(value: string): ImportPlatform | null {
  return value === 'lichess' || value === 'chesscom' ? value : null
}

/** Times arrive as epoch seconds. Milliseconds or ISO strings are tolerated too. */
export function toEpochSeconds(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
    return value > 1e12 ? value / 1000 : value
  }
  if (typeof value === 'string' && value !== '') {
    const ms = Date.parse(value)
    return Number.isFinite(ms) ? ms / 1000 : null
  }
  return null
}

export function recency(account: Account): number {
  return toEpochSeconds(account.last_import_at) ?? toEpochSeconds(account.added_at) ?? 0
}

/**
 * One line with the period already imported. Values arrive as UTC epoch seconds. The end (a time) is shown as a date in
 * this computer's time zone, the start as a UTC month — Chess.com's start is 00:00 on the 1st of a UTC month, so read in
 * local time it moves a month earlier in western time zones.
 * Importing again only fetches games played after this period.
 */
export function coveredText(account: Account): string {
  const until = toEpochSeconds(account.fetched_until)
  if (until === null) return T.neverFetched
  const untilDay = formatDate(until)
  const untilLabel = untilDay === formatDate(Date.now() / 1000) ? T.today : untilDay
  const from = toEpochSeconds(account.fetched_from)
  const fromMonth = from !== null ? new Date(from * 1000).toISOString().slice(0, 7) : null
  return T.covered(fromMonth, untilLabel)
}

/** Actions confirmed inline in the row. Only one action of one row is confirmed at a time. */
export type ConfirmKind = 'remove' | 'refetch'

export function countsText(snapshot: ImportSnapshot | null): string {
  return T.counts(snapshot?.inserted ?? 0, snapshot?.skipped ?? 0, snapshot?.failed ?? 0)
}

export function stateText(state: string): string {
  switch (state) {
    case 'queued':
    case 'running':
    case 'done':
    case 'cancelled':
    case 'failed':
      return T.state[state]
    default:
      return state
  }
}

/** One-line summary of a finished import. The failure reason is shown separately (`message`). */
export function summaryText(state: string, snapshot: ImportSnapshot | null): string {
  const inserted = snapshot?.inserted ?? 0
  if (state === 'done') {
    const doneWord = snapshot?.full ? T.doneFull : T.done
    if (inserted === 0) return T.doneNothing(doneWord, snapshot?.skipped ?? 0)
    return T.doneCounts(doneWord, countsText(snapshot))
  }
  if (state === 'cancelled') return inserted > 0 ? T.cancelledWith(inserted) : T.cancelled
  return inserted > 0 ? T.stoppedWith(inserted) : T.notImported
}

/** One line for screen readers. Changes only when the state changes, so it isn't read on every game count change. */
export function announceText(platform: ImportPlatform, entry: LiveImport): string {
  const state = liveImportState(entry) ?? 'queued'
  const label = platformName(platform)
  if (!isTerminalImportState(state)) return T.announceRunning(label)
  if (state === 'failed') return T.announceFailed(label)
  return T.announceSummary(label, summaryText(state, entry.snapshot))
}

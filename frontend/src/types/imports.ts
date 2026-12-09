/** Import-by-username (Lichess, Chess.com) response and stream event types. `/api/accounts`, `/api/imports`. */

import type { ApiErrorBody } from './core'

export const ImportPlatform = {
  lichess: 'lichess',
  chesscom: 'chesscom',
} as const
export type ImportPlatform = (typeof ImportPlatform)[keyof typeof ImportPlatform]

const ImportState = {
  queued: 'queued',
  running: 'running',
  done: 'done',
  cancelled: 'cancelled',
  failed: 'failed',
} as const
type ImportState = (typeof ImportState)[keyof typeof ImportState]

/** `months`: done/total count months; `stream`: done = games read, total = null; `finish`: re-assigns my colour. */
const ImportPhase = {
  archives: 'archives',
  months: 'months',
  stream: 'stream',
  finish: 'finish',
} as const
type ImportPhase = (typeof ImportPhase)[keyof typeof ImportPhase]

/** One saved username of mine. Times are epoch seconds. */
export type Account = {
  platform: ImportPlatform | string
  username: string
  added_at: number | null
  /** null if never imported. */
  last_import_at: number | null
  /** The fetched period (UTC); only imports that ran to the end record it. `fetched_until` is that import's start. */
  fetched_from: number | null
  fetched_until: number | null
  /** Games of that username in the DB. */
  games: number
}

export type AccountList = {
  accounts: Account[]
}

/** `POST /api/imports`; a running import of the same (platform, username) returns its own id. */
export type ImportCreated = {
  import_id: string
  state: ImportState | string
}

export type ImportSnapshot = {
  import_id: string
  platform: ImportPlatform | string
  username: string
  state: ImportState | string
  phase: ImportPhase | string | null
  /** Short text in the server's locale, shown as is, e.g. "2024-05 (12/70)". */
  phase_text: string
  done: number
  /** null when unknown (Lichess stream), so no determinate progress bar. */
  total: number | null
  /** Games newly inserted. */
  inserted: number
  /** Games already there. */
  skipped: number
  failed: number
  started_at: number | null
  finished_at: number | null
  error: ApiErrorBody | null
  /** An import started with "fetch everything again". */
  full?: boolean
  /** Started by the automatic check (`POST /api/accounts/sync`), so the UI only shows summary text; false once a manual request joins. */
  auto?: boolean
}

/**
 * One account of `POST /api/accounts/sync`. Started: `reason` null. Already running: `reason: 'running'`.
 * Cooldown (checked within 5 minutes): `state: 'skipped'`, `import_id` null, `reason: 'cooldown'`.
 */
export type AccountSyncEntry = {
  platform: ImportPlatform | string
  username: string
  state: ImportState | 'skipped' | string
  import_id: string | null
  reason: 'running' | 'cooldown' | null | string
  /** Epoch seconds when the last check started; null if never. */
  last_checked_at: number | null
  /** Result of the last finished import (automatic or manual); after a server restart `done` only if one ever completed (`last_new` null), else null. */
  last_state?: 'done' | 'failed' | 'cancelled' | null | string
  /** Games that import inserted; null if unknown. */
  last_new?: number | null
}

export type AccountSyncResult = {
  accounts: AccountSyncEntry[]
}

/** Events of `GET /api/imports/{id}/events`. Replayed via Last-Event-ID. */
export type ImportEvent =
  | { type: 'snapshot'; data: ImportSnapshot }
  | { type: 'progress'; data: ImportSnapshot }
  | { type: 'done'; data: ImportSnapshot }
  | { type: 'error'; data: ApiErrorBody }

/** Job response and job stream event types (contract sections 2 and 3). */

import type { ApiErrorBody } from './core'

// Jobs (contract §2, §3)

const JobState = {
  queued: 'queued',
  running: 'running',
  done: 'done',
  cancelled: 'cancelled',
  failed: 'failed',
} as const
type JobState = (typeof JobState)[keyof typeof JobState]

export type JobCreated = {
  job_id: string
}

type JobSnapshot = {
  state: JobState | string
  done: number
  total: number
  started_at: number | null
  /** [low, high] seconds. Shown as a range next to the determinate progress. */
  eta_s: [number, number] | null
}

type JobProgress = {
  done: number
  total: number
  ply: number | null
  /** **Cumulative** time since the job started (seconds). Not the time spent on one position. */
  seconds: number | null
  /**
   * Time left as [low, high] seconds. The server recomputes it every time as the throughput of fresh searches ×
   * searches left (`jobs/eta.py`). null when there are too few samples. Absent on old servers (undefined).
   */
  eta_s?: [number, number] | null
  /**
   * A heartbeat, not a completion: 2 seconds passed without a progress event, so the server re-sent the
   * last progress numbers with a re-measured `eta_s`. Not counted in completion intervals or the slow-position notice.
   * Absent on old servers.
   */
  heartbeat?: boolean
  label?: string
}

type JobDone = {
  state: 'done' | 'cancelled' | 'failed'
  done: number
  total: number
  elapsed_s: number
}

/** Events of `GET /api/jobs/{id}/events`. Replayed via Last-Event-ID. */
export type JobEvent =
  | { type: 'snapshot'; data: JobSnapshot }
  | { type: 'progress'; data: JobProgress }
  | { type: 'done'; data: JobDone }
  | { type: 'error'; data: ApiErrorBody }

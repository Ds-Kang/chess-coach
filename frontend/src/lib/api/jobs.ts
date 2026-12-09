/** Analysis jobs. Progress travels over SSE (`streamJob`). */

import type { BudgetName, JobCreated } from '../../types'
import { gamePath, post } from './http'

/** `auto`: started by opening the game, so the server cancels other games' automatic passes. */
export function createJob(
  gameId: string,
  budget: BudgetName | string = 'base',
  { auto = false }: { auto?: boolean } = {},
): Promise<JobCreated> {
  return post<JobCreated>(gamePath(gameId, '/jobs'), auto ? { budget, auto } : { budget })
}

export function cancelJob(jobId: string): Promise<{ state: string }> {
  return post<{ state: string }>(`/jobs/${encodeURIComponent(jobId)}/cancel`)
}

/**
 * Pure helpers for the "slow position" notice and the time-left label of a game's base pass.
 * Server heartbeats (`heartbeat: true`) are not completions and are not counted.
 */

import { m } from '../i18n'
import { formatEta } from './format'

/** At least this many completions before the usual gap is trusted. */
const SLOW_MIN_EVENTS = 5
/** Number of recent gaps used to measure the usual gap. */
const SLOW_WINDOW = 12
const SLOW_FACTOR = 3
/** A wait shorter than this never triggers the notice, even when the usual gap is tiny (cache hits). */
const SLOW_FLOOR_S = 8

/** Mean (not median) gap: 4 engines run at once, so completions arrive in bunches with 0 gaps. `times` ascend (s). */
export function typicalGapS(times: readonly number[], window = SLOW_WINDOW): number | null {
  if (times.length < SLOW_MIN_EVENTS) return null
  const recent = times.slice(-(window + 1))
  return (recent[recent.length - 1] - recent[0]) / (recent.length - 1)
}

type SlowWait = { waitedS: number; typicalS: number }

/** {seconds waited, usual gap} if the wait since the last completion exceeds SLOW_FACTOR times the usual gap, else null. */
export function slowWaitOf(times: readonly number[], now: number): SlowWait | null {
  const typical = typicalGapS(times)
  if (typical === null) return null
  const waited = now - times[times.length - 1]
  return waited > Math.max(typical * SLOW_FACTOR, SLOW_FLOOR_S) ? { waitedS: waited, typicalS: typical } : null
}

/**
 * Time-left text next to the progress bar. `eta` is the last server range [low, high] (s), `etaAgeS` its age.
 * An expired range shows "calculating" instead of a number; the server re-measures after 2 s without progress.
 */
export function etaLabel(remaining: number, eta: readonly [number, number] | null, etaAgeS: number): string {
  const say = m.review.eta
  if (remaining <= 0) return say.finishing
  if (eta === null) return say.measuring
  if (eta[1] <= 0) return say.finishing
  if (etaAgeS > eta[1]) return say.calculating(remaining)
  if (eta[1] < 1) return say.underOneSecond
  return say.left(formatEta(eta))
}

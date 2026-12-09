/**
 * Move-judgement rules, the TS twin of the backend's `severity` module. The numbers come from
 * `shared/judgement_rules.json`; `backend/tests/test_shared_parity.py` checks both sides match.
 */

import raw from '@shared/judgement_rules.json'

import type { RecommendedMove } from '../types'

type DropLabel = 'blunder' | 'mistake' | 'inaccuracy' | 'ok'

type RawRules = {
  /** [threshold, label]. Largest first. */
  thresholds: [number, Exclude<DropLabel, 'ok'>][]
  sigma: number
  near_sigmas: number
  decided_pawns: number
  best_set_pawns: number
}

const rules = raw as unknown as RawRules

/** (threshold, label) in pawns, largest first; the first with `drop >= threshold` is the judgement. */
export const THRESHOLDS: readonly (readonly [number, Exclude<DropLabel, 'ok'>])[] = rules.thresholds

const SIGMA: number = rules.sigma

/** Within 2 sigma of a threshold the label can flip on re-measuring, so it is not asserted. */
export const NEAR_BAND: number = Math.round(rules.near_sigmas * SIGMA * 1e6) / 1e6

/** The decided-position line (pawns). The backend applies the relief; the eval bar and graph max out here. */
export const DECIDED_PAWNS: number = rules.decided_pawns

/** Same as `severity.label_for`. */
export function labelForDrop(d: number): DropLabel {
  for (const [threshold, label] of THRESHOLDS) {
    if (d >= threshold) return label
  }
  return 'ok'
}

/** Same as `severity.threshold_distance`. */
export function thresholdDistance(d: number): number {
  return Math.min(...THRESHOLDS.map(([t]) => Math.abs(d - t)))
}

/** Same as `severity.near_threshold` (inclusive, rounded to 6 decimals). */
export function isNearThreshold(d: number): boolean {
  return Math.round(thresholdDistance(d) * 1e6) / 1e6 <= NEAR_BAND
}

/** A move that drops less than this (pawns) from the best evaluation counts as a best move. */
const BEST_SET_PAWNS: number = rules.best_set_pawns

/** Same as `severity.within_best_set` (compared at 2 decimals). */
export function withinBestSet(gap: number | null | undefined): boolean {
  if (gap === null || gap === undefined || !Number.isFinite(gap)) return false
  return Math.round(gap * 100) / 100 < BEST_SET_PAWNS
}

type BestSetSheet =
  | {
      engine?: {
        multipv?: readonly { san: string; uci: string; score?: number | null }[] | null
        played?: { san: string; uci: string } | null
        judgement?: {
          drop: number
          label: string
          decided?: string | null
          best_set?: readonly string[]
          in_best_set?: boolean
        } | null
      } | null
    }
  | null
  | undefined

/** SANs of the best-move set (top first): the sheet's `best_set`, else re-measured from MultiPV scores. */
export function bestSetSans(sheet: BestSetSheet): string[] {
  const engine = sheet?.engine
  const carried = engine?.judgement?.best_set
  if (Array.isArray(carried)) return [...carried]
  const lines = engine?.multipv ?? []
  const top = lines[0]?.score
  if (typeof top !== 'number') return []
  return lines.filter((l) => typeof l.score === 'number' && withinBestSet(top - l.score)).map((l) => l.san)
}

/**
 * An opening-theory move judged ok ("theory" in the UI). It shows no drop number, since "0.5 drop" would read as a loss.
 * The badge, board and card header all decide through this (`palette.displayLabelOf`).
 */
export function isBookOk(judgement: { label?: string | null; book?: unknown } | null | undefined): boolean {
  return Boolean(judgement?.book) && judgement?.label === 'ok'
}

/** The last move made a repetition or move-rule draw (`judgement.draw`); it is never called "best" (the engine ignores history). */
export function isClaimedDraw(judgement: { draw?: string | null } | null | undefined): boolean {
  return Boolean(judgement?.draw)
}

/** The opponent claimed a draw after this move and the after-move score was capped at 0.0 (`judgement.allowed_draw`). */
export function isAllowedDraw(judgement: { allowed_draw?: string | null } | null | undefined): boolean {
  return Boolean(judgement?.allowed_draw)
}

type RecommendationEngine = {
  recommended?: RecommendedMove | null
  no_recommendation?: string | null
}

/**
 * The move the UI recommends as "best" (`engine.recommended`, null when none). Every best-move display reads this, never
 * `multipv[0]`, because the server applies the exceptions (stale lines, saved draws, draw-allowing moves).
 */
export function recommendedOf(engine: RecommendationEngine | null | undefined): RecommendedMove | null {
  const rec = engine?.recommended
  return rec && rec.uci && rec.san ? rec : null
}

/** Why there is no recommended move (`engine.no_recommendation`). null when there is one. */
export function noRecommendation(engine: RecommendationEngine | null | undefined): string | null {
  return recommendedOf(engine) ? null : (engine?.no_recommendation ?? null)
}

/** Backend `card.select.played_is_best`. */
export function playedIsBest(engine: RecommendationEngine | null | undefined): boolean {
  return noRecommendation(engine) === 'played_best'
}

/** Backend `card.select.played_is_top`. */
export function playedIsTop(engine: RecommendationEngine | null | undefined): boolean {
  const reason = noRecommendation(engine)
  return reason === 'played_best' || reason === 'played_equal'
}

/** Whether the move played is in the best-move set: the sheet's `in_best_set`, else the backend's `card.select` rule. */
export function playedInBestSet(sheet: BestSetSheet): boolean {
  const engine = sheet?.engine
  const j = engine?.judgement
  if (!j) return false
  if (typeof j.in_best_set === 'boolean') return j.in_best_set
  const played = engine?.played
  if (!played || j.label === 'unjudged' || j.decided === 'losing') return false
  // MultiPV first is in regardless of label: the judgement search's drop is noise.
  if (played.uci && played.uci === engine?.multipv?.[0]?.uci) return true
  if (j.label !== 'ok') return false
  return withinBestSet(j.drop) || bestSetSans(sheet).includes(played.san)
}

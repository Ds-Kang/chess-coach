/**
 * Screen text formatters; the words come from the active pack (`i18n/`). Scores are pawns with at most one decimal (finer is below the noise floor), mate
 * `M3` / `−M3`; moves are labels tied to the board, never emitted on their own.
 */

// Named imports only: the default export would pull the JSON's description texts into the bundle.
import {
  analysis_final_ms,
  analysis_first_ms,
  board_anim_ms,
  debounce_analysis_ms,
  job_game_s,
  llm_ttft_ms,
  loading_hide_under_ms,
  loading_min_show_ms,
  move_nav_ms,
} from '@shared/ux_budget.json'

import { m } from '../i18n'
import type { Judgement, JudgementLabel, San } from '../types'
import { DECIDED_PAWNS } from './judgement'
import { judgementStyle, judgementStyleOf } from './palette'

type UxBudget = {
  move_nav_ms: number
  analysis_first_ms: number
  /** Judgement badges are drawn only after this point. */
  analysis_final_ms: number
  job_game_s: number
  llm_ttft_ms: number
  /** Show no loading indicator if it should finish within this. */
  loading_hide_under_ms: number
  /** Once shown, keep it at least this long. */
  loading_min_show_ms: number
  debounce_analysis_ms: number
  board_anim_ms: number
}

/** Performance budget (docs/WEBAPP_CONTRACT.md §1): targets, not guarantees. */
export const UX_BUDGET: UxBudget = {
  move_nav_ms,
  analysis_first_ms,
  analysis_final_ms,
  job_game_s,
  llm_ttft_ms,
  loading_hide_under_ms,
  loading_min_show_ms,
  debounce_analysis_ms,
  board_anim_ms,
}

export function isNum(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

export function formatClock(seconds: number | null | undefined): string {
  if (!isNum(seconds)) return '—'
  const total = Math.max(0, Math.floor(seconds))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m)
  const ss = String(s).padStart(2, '0')
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`
}

export function formatSpent(seconds: number | null | undefined): string {
  if (!isNum(seconds)) return '—'
  const say = m.review.format
  if (seconds < 1) return say.seconds(seconds.toFixed(1))
  const total = Math.round(seconds)
  if (total < 60) return say.seconds(String(total))
  return say.minutes(Math.floor(total / 60), total % 60)
}

export function formatMs(ms: number | null | undefined): string {
  if (!isNum(ms)) return '—'
  if (ms < 1000) return `${Math.round(ms)}ms`
  return m.review.format.seconds((ms / 1000).toFixed(2))
}

const ETA_SECONDS_MAX = 90

/**
 * Time-left range: seconds up to `ETA_SECONDS_MAX` ([8, 14] -> "8–14 s"), else minutes with the upper end rounded
 * up and the lower down ([180, 420] -> "about 3–7 min"); a lower end under a minute reads "under N min".
 */
export function formatEta(eta: readonly [number, number] | readonly number[] | null | undefined): string {
  if (!eta || eta.length < 2) return '—'
  const [lo, hi] = eta
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return '—'
  const l = Math.max(0, Math.round(lo))
  const h = Math.max(l, Math.round(hi))
  const say = m.review.format
  if (h <= ETA_SECONDS_MAX) return l === h ? say.etaAboutSeconds(l) : say.etaSecondsRange(l, h)
  const hm = Math.ceil(h / 60)
  if (l < 60) return say.etaWithinMinutes(hm)
  const lm = Math.floor(l / 60)
  return lm === hm ? say.etaAboutMinutes(hm) : say.etaMinutesRange(lm, hm)
}

export function dateOf(epochSeconds: number | null | undefined): Date | null {
  if (!epochSeconds) return null
  const d = new Date(epochSeconds * 1000)
  return Number.isNaN(d.getTime()) ? null : d
}

export function formatDate(epochSeconds: number | null | undefined): string {
  const d = dateOf(epochSeconds)
  if (!d) return '—'
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

export function formatDateTime(epochSeconds: number | null | undefined): string {
  const d = dateOf(epochSeconds)
  if (!d) return '—'
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  return `${formatDate(epochSeconds)} ${hh}:${mm}`
}

/** |value| in 0.1 units, halves away from zero via integer centipawns (`Math.round(x * 10)` sees 0.25 as 2.4999…). */
export function tenthsOf(value: number): number {
  const cp = Math.floor(Math.abs(value) * 100 + 0.5)
  return Math.floor((cp + 5) / 10)
}

function tenthsText(t: number): string {
  return `${Math.floor(t / 10)}.${t % 10}`
}

/** Score (pawns) -> '+1.5'; mate 'M3' / '−M3', mate on the board (`mate === 0`) '#' / '−#'. As `severity.format_score`. */
export function formatScore(score: number | null | undefined, mate?: number | null): string {
  if (mate !== null && mate !== undefined && Number.isFinite(mate)) {
    if (mate === 0) return (score ?? 0) > 0 ? '#' : '−#'
    const n = Math.abs(Math.trunc(mate))
    return mate > 0 ? `M${n}` : `−M${n}`
  }
  if (!isNum(score)) return '—'
  const t = tenthsOf(score)
  if (t === 0) return '0.0'
  return `${score > 0 ? '+' : '−'}${tenthsText(t)}`
}

/** Unsigned size of a score difference; the sentence states the direction. */
export function formatPawns(delta: number | null | undefined): string {
  if (!isNum(delta)) return '—'
  return tenthsText(tenthsOf(delta))
}

/** Score (pawns) at which bars and graphs are full: the "decided" threshold. Mate comes as ±10, so it is always full. */
export const SCORE_FULL_SCALE = DECIDED_PAWNS

export function scoreToRatio(score: number | null | undefined): number {
  if (!isNum(score)) return 0.5
  const clamped = Math.max(-SCORE_FULL_SCALE, Math.min(SCORE_FULL_SCALE, score))
  return 0.5 + clamped / (2 * SCORE_FULL_SCALE)
}

/** Raw notation for dev screens; user screens use `formatScore`. */
export function formatCp(cp: number | null | undefined, mate?: number | null): string {
  if (mate !== null && mate !== undefined && Number.isFinite(mate)) {
    const n = Math.abs(mate)
    return mate >= 0 ? `M${n}` : `−M${n}`
  }
  if (!isNum(cp)) return '—'
  const pawns = cp / 100
  const sign = pawns > 0 ? '+' : pawns < 0 ? '−' : ''
  return `${sign}${Math.abs(pawns).toFixed(2)}`
}

/** Score drop as a change ('1.5' -> the pack's "1.5-point drop"); zero or negative is "no drop". */
export function formatDrop(drop: number | null | undefined): string {
  if (!isNum(drop)) return '—'
  if (drop < 0 || tenthsOf(drop) === 0) return m.review.format.noDrop
  return m.review.format.drop(formatPawns(drop))
}

export function formatMaterial(diff: number | null | undefined): string {
  if (!isNum(diff) || diff === 0) return m.review.format.materialEven
  return diff > 0 ? `+${diff}` : `−${Math.abs(diff)}`
}

/** Highest value first; the king is always one each, so it is left out. */
export const MATERIAL_ORDER = ['q', 'r', 'b', 'n', 'p'] as const

function materialList(counts: Readonly<Record<string, number>>): string {
  const items = MATERIAL_ORDER.filter((k) => (counts[k] ?? 0) > 0).map((k) => m.review.material.pieces(k, counts[k]))
  return items.length > 0 ? m.review.material.list(items) : ''
}

/**
 * Material difference in one sentence, the text of the `aria-hidden` material row; `mine`/`theirs` are `materialDiff`'s
 * `byPiece`/`theirs`. When it is not my game (`mineKnown` false) the subject is the `viewer` colour.
 */
export function materialTrade(
  mine: Readonly<Record<string, number>>,
  theirs: Readonly<Record<string, number>>,
  mineKnown: boolean,
  viewer: 'white' | 'black' = 'white',
): string {
  return m.review.material.trade(mineKnown ? 'me' : viewer, materialList(mine), materialList(theirs))
}

export function formatJudgementLabel(label: JudgementLabel | string | null | undefined): string {
  if (!label) return '—'
  return judgementStyle(label).name
}

/** Text of a judgement badge (the glyph is `aria-hidden`); empty for judgements without a badge (ok). */
export function judgementSpoken(judgement: Judgement | undefined, theirs?: string): string {
  if (!judgement) return ''
  const style = judgementStyleOf(judgement)
  if (!style.glyph) return ''
  return `${style.name}${theirs ? ` · ${theirs}` : ''}`
}

export function moveNumberLabel(ply: number): string {
  const n = Math.floor((ply + 1) / 2)
  return ply % 2 === 1 ? `${n}.` : `${n}...`
}

/** Ply count -> on-screen "moves" (97 -> 49); `offset` is the plies before a `[FEN]` start (`selectPlyOffset`). */
export function fullMoves(plies: number | null | undefined, offset = 0): number | null {
  if (!isNum(plies)) return null
  return Math.max(0, Math.ceil((plies + offset) / 2))
}

export function moveLabel(ply: number, san: San): string {
  return `${moveNumberLabel(ply)} ${san}`
}

const TIME_CLASS: Record<string, string> = m.format.timeClass

export function formatTimeClass(timeClass: string | null | undefined): string {
  if (!timeClass) return '—'
  return TIME_CLASS[timeClass] ?? timeClass
}

const RESULT: Record<string, string> = m.format.result

export function formatResult(result: string | null | undefined): string {
  if (!result) return '—'
  return RESULT[result] ?? result
}

/** Accepts the backend's stored values and long names; unknown values pass through. */
export function formatTermination(termination: string | null | undefined): string {
  if (!termination) return '—'
  return m.format.termination[termination] ?? termination
}

/** Includes who did it: the stored reason is the loser's, so a win reads "opponent resigned". */
export function terminationFor(
  result: string | null | undefined,
  termination: string | null | undefined,
  mine: boolean,
): string {
  if (!termination) return ''
  const label = formatTermination(termination)
  if (!mine || result !== 'win') return label
  const by = m.format.opponentTermination
  if (termination === 'resign' || termination === 'resignation') return by.resign
  if (termination === 'timeout') return by.timeout
  if (termination === 'abandon' || termination === 'abandoned') return by.abandon
  return label
}

export function formatWhiteResult(result: string | null | undefined): string {
  if (result === 'win' || result === 'loss' || result === 'draw') return m.format.whiteResult[result]
  return formatResult(result)
}

export function formatColor(color: string | null | undefined): string {
  if (color === 'white' || color === 'black') return m.format.color[color]
  return '—'
}

export function formatRating(rating: number | null | undefined): string {
  return !isNum(rating) ? '—' : String(rating)
}

export function progressRatio(done: number, total: number): number {
  if (!Number.isFinite(total) || total <= 0) return 0
  return Math.max(0, Math.min(1, done / total))
}

export function platformName(platform: string): string {
  return platform === 'lichess' || platform === 'chesscom' ? m.settings.platform[platform] : platform
}

/** Progress rounded down to a quarter, so announcements do not repeat often. */
export function quarterPercent(ratio: number): number {
  return Math.floor(ratio * 4) * 25
}

/** Integer 0–100, rounded down so 100 means done; multiplies first (`done / total * 100` gives 28.999… for 29/100). */
export function progressPercent(done: number, total: number): number {
  if (!Number.isFinite(total) || total <= 0) return 0
  return Math.floor((Math.max(0, Math.min(done, total)) * 100) / total)
}

export function formatProgress(done: number, total: number, unit = m.review.format.moves): string {
  if (!Number.isFinite(total) || total <= 0) return `${done} ${unit}`
  return `${done} / ${total} ${unit} (${progressPercent(done, total)}%)`
}

export function formatCount(n: number | null | undefined): string {
  if (!isNum(n)) return '—'
  return m.num.count(n)
}

/** The pack picks the unit: ko 800000 -> '80만', en 1200000 -> '1.2M'. */
export function formatNodes(nodes: number | null | undefined): string {
  if (!isNum(nodes)) return '—'
  if (nodes < 10_000) return formatCount(nodes)
  return m.num.compact(nodes)
}

/** Fallback when the server gives no `message`; each status states the next action. */
export function httpFallback(status: number): string {
  return m.format.httpFallback(status)
}

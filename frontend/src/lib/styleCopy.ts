/**
 * Which playstyle-screen sentence to use when (metric x verdict, thresholds, order, grouping); the words are in
 * `i18n/<locale>/style.ts`. "Strength"/"weakness" appear only with a server `verdict`. No win chance: the score is the
 * mean of real results (win 1, draw 0.5).
 */

import { m } from '../i18n'
import type { HabitKey, LeakKind, MetricText, StyleSectionKey } from '../i18n/schema'
import { dateOf, formatTimeClass, isNum } from './format'
import type {
  StyleChange,
  StyleDeepChoiceKind,
  StyleExampleKind,
  StyleMetric,
  StyleMetricDetail,
  StyleMetricKey,
  StyleOpening,
  StyleReport,
  StyleSubtype,
  StyleTimeClass,
  StyleUnit,
} from '../types'

export type { HabitKey, LeakKind, StyleSectionKey } from '../i18n/schema'

const S = m.style

/** 0.4027 → '40%'. Nonzero but rounding to 0 gives 'under 1%'. */
export function fmtShare(value: number | null | undefined): string {
  if (!isNum(value)) return '—'
  return S.num.share(value)
}

/** 3.307 → '3.3 per 100 moves'. */
export function fmtPer100(value: number | null | undefined): string {
  if (!isNum(value)) return '—'
  return S.num.per100(value)
}

/** 1.5 → '1.5 s'. */
function fmtSeconds(value: number | null | undefined): string {
  if (!isNum(value)) return '—'
  return S.num.seconds(value)
}

/** A single-valued metric in its unit; multi-valued ones (per phase, per reason) are drawn by the screen. */
export function fmtValue(unit: StyleUnit, value: unknown): string {
  if (!isNum(value)) return '—'
  if (unit === 'per100') return fmtPer100(value)
  if (unit === 'seconds') return fmtSeconds(value)
  if (unit === 'count') return S.num.games(value)
  return fmtShare(value)
}

/** End value of the me-vs-opponent bar: 1.25x the larger value, capped at 100% for ratios and scores. */
export function barMax(unit: StyleUnit, values: (number | null | undefined)[]): number {
  const nums = values.filter(isNum)
  const big = nums.length ? Math.max(...nums) : 1
  if (unit === 'share' || unit === 'score') return Math.min(1, Math.max(big * 1.25, 0.1))
  return big > 0 ? big * 1.25 : 1
}

/** Short form for chart axes: '40%' · '3.3' · '1.5 s'. */
export function fmtShort(unit: StyleUnit, value: number | null | undefined): string {
  if (!isNum(value)) return '—'
  if (unit === 'per100') return value.toFixed(1)
  if (unit === 'seconds') return S.num.seconds(value)
  return fmtShare(value)
}

/** Epoch seconds → month (the pack chooses the form). */
export function fmtMonth(epochSeconds: number | null | undefined): string {
  const d = dateOf(epochSeconds)
  return d ? S.num.month(d) : '—'
}

/** Epoch seconds → short month for narrow spots under a chart. */
export function fmtMonthShort(epochSeconds: number | null | undefined): string {
  const d = dateOf(epochSeconds)
  return d ? S.num.monthShort(d) : '—'
}

export function fmtRange(lo: string, hi: string): string {
  return S.num.range(lo, hi)
}

function fmtRatingApprox(rating: number | null | undefined): string {
  if (!isNum(rating)) return '—'
  return S.num.ratingApprox(rating)
}

const SECTION_IDS: Record<StyleSectionKey, string> = {
  highlights: 'style-highlights',
  time: 'style-time',
  tactics: 'style-tactics',
  deep: 'style-deep',
  puzzles: 'style-puzzles',
  conversion: 'style-conversion',
  habits: 'style-habits',
  openings: 'style-openings',
  periods: 'style-periods',
}

export const STYLE_SECTIONS = Object.fromEntries(
  (Object.keys(SECTION_IDS) as StyleSectionKey[]).map((key) => [key, { id: SECTION_IDS[key], title: S.sections[key] }]),
) as Record<StyleSectionKey, { id: string; title: string }>

type Headline = { title: string; sentence: string }

type MetricCopy = MetricText & {
  /** null for descriptive metrics. */
  better: 'low' | 'high' | null
  /** Counts events ("more/fewer") rather than a ratio ("higher/lower"). */
  countLike: boolean
  section: StyleSectionKey
}

/** Language-independent properties; the words are in the pack's `style.metrics`. */
const METRIC_META: Record<StyleMetricKey, Pick<MetricCopy, 'better' | 'countLike' | 'section'>> = {
  timeout_loss: { better: 'low', countLike: true, section: 'time' },
  time_trouble: { better: 'low', countLike: false, section: 'time' },
  score_in_tt: { better: 'high', countLike: false, section: 'time' },
  score_in_tt_not_behind: { better: 'high', countLike: false, section: 'time' },
  opening_clock_share: { better: null, countLike: false, section: 'time' },
  seconds_by_phase: { better: null, countLike: false, section: 'time' },
  hang_episodes: { better: 'low', countLike: true, section: 'tactics' },
  material_loss: { better: 'low', countLike: true, section: 'tactics' },
  missed_capture: { better: 'low', countLike: true, section: 'tactics' },
  missed_mate1: { better: 'low', countLike: false, section: 'tactics' },
  allowed_mate1: { better: 'low', countLike: true, section: 'tactics' },
  conversion: { better: 'high', countLike: false, section: 'conversion' },
  comeback: { better: 'high', countLike: false, section: 'conversion' },
  conversion_leaks: { better: null, countLike: true, section: 'conversion' },
  castled: { better: 'high', countLike: false, section: 'habits' },
  // Judged against peer opponents' rate; never say "because" about the link to results.
  kingside_pawn_push_after_castle: { better: 'low', countLike: false, section: 'habits' },
  uncastled_open_center: { better: 'low', countLike: false, section: 'habits' },
}

export const METRIC_COPY = Object.fromEntries(
  (Object.keys(METRIC_META) as StyleMetricKey[]).map((key) => [key, { ...S.metrics[key], ...METRIC_META[key] }]),
) as Record<StyleMetricKey, MetricCopy>

/**
 * Tone per row. `strength`/`weakness` are the server verdict (vs opponents in the same games, |z| >= 2.58 and gap >= 25%);
 * `slight` is no verdict but |z| >= 1.96; `same` is chance; `describe` is a metric with no direction.
 */
export type Tone = 'strength' | 'weakness' | 'slight' | 'same' | 'describe'

export function toneOf(metric: StyleMetric): Tone {
  if (METRIC_COPY[metric.key].better === null) return 'describe'
  if (metric.verdict === 'strength' || metric.verdict === 'weakness') return metric.verdict
  if (isNum(metric.gap_z) && Math.abs(metric.gap_z) >= 1.96) return 'slight'
  return 'same'
}

const TONE_GLYPH = { strength: '✓', weakness: '!', slight: null, same: '=' } as const

/** Small mark next to a row; the word (and glyph, where there is one) carries the meaning, colour is secondary. */
export function toneBadge(tone: Tone): { glyph: string | null; text: string } | null {
  if (tone === 'describe') return null
  return { glyph: TONE_GLYPH[tone], text: S.tone[tone] }
}

/** The row's one sentence. */
export function verdictSentence(metric: StyleMetric): string {
  const copy = METRIC_COPY[metric.key]
  const tone = toneOf(metric)
  if (tone === 'strength' && copy.strength) return copy.strength.sentence
  if (tone === 'weakness' && copy.weakness) return copy.weakness.sentence
  if (tone === 'slight') {
    const mine = metric.value
    const opp = metric.opp.value
    if (isNum(mine) && isNum(opp)) return S.slight(mine > opp ? copy.more : copy.less)
  }
  if (tone === 'same') return S.same
  return copy.what
}

/** Highlight card title and sentence; only judged metrics reach the highlights. */
export function highlightCopy(key: StyleMetricKey, verdict: 'strength' | 'weakness'): Headline {
  const copy = METRIC_COPY[key]
  return copy[verdict] ?? { title: copy.name, sentence: copy.what }
}

export const HIGHLIGHT_COPY = {
  ...S.highlight,
  linkTo: (section: StyleSectionKey) => S.highlight.linkTo(STYLE_SECTIONS[section].title),
}

export const PAGE_COPY = S.page

/** A last game older than this is not "recent". */
const STALE_DAYS = 183

export function isStale(report: StyleReport, nowMs: number = Date.now()): boolean {
  const to = report.overview?.to
  return isNum(to) && nowMs / 1000 - to > STALE_DAYS * 86_400
}

/** Words for the last window: "Last N games" if recent, "N games from <month> to <month>" if long ago. */
export function latestScope(report: StyleReport, nowMs: number = Date.now()): string {
  const window = report.overview?.latest_games ?? report.overview?.window ?? 0
  const last = report.periods[report.periods.length - 1]
  if (!isStale(report, nowMs) || !last) return S.page.latestScope(window)
  return S.page.latestScopeOld(fmtMonth(last.from), fmtMonth(last.to), window)
}

export function recentWord(report: StyleReport, nowMs: number = Date.now()): string {
  return isStale(report, nowMs) ? S.page.last : S.page.recent
}

export function overviewLine(report: StyleReport, nowMs: number = Date.now()): string {
  const o = report.overview
  if (!o) return ''
  const parts = [S.page.overviewGames(o.games), fmtRange(fmtMonth(o.from), fmtMonth(o.to))]
  if (isNum(o.median_rating_latest)) {
    parts.push(S.page.overviewRating(recentWord(report, nowMs), fmtRatingApprox(o.median_rating_latest)))
  }
  return parts.join(' · ')
}

export const INDEXING_COPY = {
  ...S.indexing,
  rereading: (tc: StyleTimeClass) => S.indexing.rereading(formatTimeClass(tc)),
}

export const EMPTY_COPY = {
  ...S.empty,
  unavailable: (tc: StyleTimeClass, games: number, min: number) => S.empty.unavailable(formatTimeClass(tc), games, min),
}

/** Score rate without time trouble, derived: the report carries only the total and the time-trouble score. */
export function scoreWithoutTimeTrouble(report: StyleReport): number | null {
  const o = report.overview
  const tt = report.metrics.find((m) => m.key === 'score_in_tt')
  if (!o || !tt || !isNum(tt.value) || !isNum(o.score)) return null
  const rest = o.games - tt.n
  if (rest <= 0) return null
  return (o.score * o.games - tt.value * tt.n) / rest
}

export function timeLead(report: StyleReport): string {
  const tt = report.metrics.find((m) => m.key === 'time_trouble')
  const inTt = report.metrics.find((m) => m.key === 'score_in_tt')
  const other = scoreWithoutTimeTrouble(report)
  const parts: string[] = []
  if (tt && isNum(tt.value)) {
    parts.push(S.time.ttShare(fmtShare(tt.value), fmtShare(tt.opp.value as number)))
  }
  if (inTt && isNum(inTt.value) && isNum(other)) {
    if (fmtShare(inTt.value) === fmtShare(other)) parts.push(S.time.ttSame(other))
    else parts.push(S.time.ttChange(other, inTt.value))
  }
  return parts.join(' ')
}

export const TIME_COPY = {
  ...S.time,
  openingShare: (mine: number | null, opp: number | null) => S.time.openingShare(fmtShare(mine), fmtShare(opp)),
}

export const TACTIC_KEYS: readonly StyleMetricKey[] = [
  'hang_episodes',
  'material_loss',
  'missed_capture',
  'missed_mate1',
  'allowed_mate1',
]

export function tacticsLead(metrics: StyleMetric[]): string {
  const rows = metrics.filter((m) => TACTIC_KEYS.includes(m.key))
  const weak = rows.filter((m) => m.verdict === 'weakness')
  const strong = rows.filter((m) => m.verdict === 'strength')
  if (!weak.length && !strong.length) return S.tactics.noDiff
  const parts: string[] = []
  const names = (rows_: StyleMetric[]) => rows_.map((m) => METRIC_COPY[m.key].name)
  if (weak.length) parts.push(S.tactics.weakLead(names(weak)))
  if (strong.length) parts.push(S.tactics.strongLead(names(strong)))
  return parts.join(' ')
}

export const TACTIC_COPY = S.tactics

/** Ply number (from 1, odd = White) → 'Move 23 · Black'. */
export function moveWhere(ply: number): string {
  return S.tactics.moveWhere(Math.ceil(ply / 2), ply % 2 === 1 ? 'white' : 'black')
}

/** Subtypes with examples and tips, in display order; `other` appears only in the bar. */
export const SUBTYPE_KEYS: readonly ('moved_into_attack' | 'ignored_threat')[] = ['moved_into_attack', 'ignored_threat']

/** Metrics that get a subtype bar. */
export const SUBTYPE_METRICS: readonly StyleMetricKey[] = ['hang_episodes', 'material_loss']

export const SUBTYPE_COPY = {
  ...S.subtype,
  examplesName: (subtype: 'moved_into_attack' | 'ignored_threat') => S.subtype.label[subtype],
}

export const SUBTYPE_ORDER = ['moved_into_attack', 'ignored_threat', 'other'] as const

/** Subtype share text, rounded by largest remainder so the three add up to 100%; '—' without events. */
export function subtypePercents(subtypes: NonNullable<StyleMetricDetail['subtypes']>): Record<StyleSubtype, string> {
  const total = subtypes.n
  if (!total) return { moved_into_attack: '—', ignored_threat: '—', other: '—' }
  const exact = SUBTYPE_ORDER.map((key) => (subtypes[key].k * 100) / total)
  const floors = exact.map(Math.floor)
  let left = 100 - floors.reduce((a, b) => a + b, 0)
  const order = exact
    .map((v, i) => ({ i, rem: v - floors[i] }))
    .sort((a, b) => b.rem - a.rem || a.i - b.i)
  for (const { i } of order) {
    if (left <= 0) break
    floors[i] += 1
    left -= 1
  }
  const out = {} as Record<StyleSubtype, string>
  SUBTYPE_ORDER.forEach((key, i) => {
    out[key] = floors[i] === 0 && subtypes[key].k > 0 ? S.num.underOne : S.num.percent(floors[i])
  })
  return out
}

export function subtypeLine(subtypes: NonNullable<StyleMetricDetail['subtypes']>): string {
  const pct = subtypePercents(subtypes)
  return SUBTYPE_ORDER.map((key) => S.subtype.row(S.subtype.label[key], pct[key])).join(' · ')
}

/** Screen-reader text for the bar: share and uncertainty range. */
export function subtypeSpoken(subtypes: NonNullable<StyleMetricDetail['subtypes']>): string {
  const pct = subtypePercents(subtypes)
  return SUBTYPE_ORDER.map((key) => {
    const row = subtypes[key]
    return S.subtype.spoken(S.subtype.label[key], row.k, pct[key], row.ci)
  }).join('. ')
}

export const PUZZLE_COPY = S.puzzle

/** Ending reason → group; all draw reasons are one group. */
function leakKind(termination: string): LeakKind {
  if (termination === 'timeout') return 'timeout'
  if (termination === 'checkmate') return 'mated'
  if (termination === 'resign' || termination === 'resignation') return 'resign'
  if (termination === 'abandon' || termination === 'abandoned') return 'abandon'
  if (
    termination.startsWith('draw') ||
    ['timevsinsufficient', 'agreed', 'stalemate', 'repetition', 'insufficient', 'fifty_move'].includes(termination)
  ) {
    return 'draw'
  }
  return 'other'
}

type LossCauseCard = {
  title: string
  sentence: string
  context: string[]
  qualifier: string
  sections: StyleSectionKey[]
}

function groupByKind(by: { termination: string; count: number }[]): Map<LeakKind, number> {
  const out = new Map<LeakKind, number>()
  for (const row of by) {
    const kind = leakKind(row.termination)
    out.set(kind, (out.get(kind) ?? 0) + row.count)
  }
  return out
}

/** Timeouts get the card even when not the top reason if they reach this share of lost games. */
const LOSS_TIMEOUT_MIN_SHARE = 0.25

const LOSS_SECTIONS: StyleSectionKey[] = ['time', 'conversion']

/**
 * The "biggest cause of losses" card: not a peer comparison. Only a practisable cause gets a card (timeouts; resignation
 * and mate are how a game ends, not why it was lost): when top, or at least 25% of lost games.
 */
export function lossCauseCard(report: StyleReport): LossCauseCard | null {
  const causes = report.loss_causes
  if (!causes || causes.me.losses <= 0) return null
  // A timeout weakness vs peers already says this in the same slot.
  if (report.metrics.find((m) => m.key === 'timeout_loss')?.verdict === 'weakness') return null
  const myKinds = groupByKind(causes.me.by)
  const mine = [...myKinds.entries()].filter(([k]) => k !== 'draw').sort((a, b) => b[1] - a[1])
  if (!mine.length) return null
  const kind: LeakKind = 'timeout'
  const count = myKinds.get(kind) ?? 0
  const share = count / causes.me.losses
  const top = mine[0][0] === kind
  if (!top && share < LOSS_TIMEOUT_MIN_SHARE) return null
  if (count <= 0) return null
  const L = S.loss
  const context: string[] = []
  if (causes.opp.losses > 0) {
    const oppCount = groupByKind(causes.opp.by).get(kind) ?? 0
    context.push(L.oppContext(fmtShare(oppCount / causes.opp.losses)))
  }
  const leaks = report.metrics.find((m) => m.key === 'conversion_leaks')
  const leakGroups = groupByKind(
    Object.entries((leaks?.value ?? {}) as Record<string, number>).map(([termination, n]) => ({
      termination,
      count: n,
    })),
  )
  const leakTotal = [...leakGroups.values()].reduce((a, b) => a + b, 0)
  const leakSame = leakGroups.get(kind) ?? 0
  if (leakTotal > 0 && leakSame > 0) context.push(L.leakContext(leakTotal, fmtShare(leakSame / leakTotal)))
  return {
    title: top ? L.timeoutTop : L.timeoutShare(fmtShare(share)),
    sentence: L.sentence(causes.me.losses, count, fmtShare(share)),
    context,
    qualifier: top ? L.qualifierTop : L.qualifierOther,
    sections: LOSS_SECTIONS,
  }
}

/** Game counts per reason → rows grouped into plain words, most first. */
export function groupLeaks(value: unknown): { kind: LeakKind; label: string; noun: string; count: number }[] {
  if (!value || typeof value !== 'object') return []
  const groups = new Map<LeakKind, number>()
  for (const [termination, count] of Object.entries(value as Record<string, number>)) {
    if (!isNum(count)) continue
    const kind = leakKind(termination)
    groups.set(kind, (groups.get(kind) ?? 0) + count)
  }
  return [...groups.entries()]
    .map(([kind, count]) => ({ kind, ...S.conversion.leak[kind], count }))
    .sort((a, b) => b.count - a.count)
}

export function conversionLead(metrics: StyleMetric[]): string {
  const conv = metrics.find((m) => m.key === 'conversion')
  if (!conv || !isNum(conv.value)) return ''
  const won = isNum(conv.events) ? conv.events : Math.round(conv.value * conv.n)
  return S.conversion.lead(conv.n, won, fmtShare(conv.value), fmtShare(conv.opp.value as number))
}

export const CONVERSION_COPY = {
  leaksTitle: S.conversion.leaksTitle,
  leakRow: (count: number, total: number) => S.conversion.leakRow(count, fmtShare(count / total)),
  leaksTop: (kind: LeakKind, share: string) => S.conversion.leaksTop(kind, S.conversion.leak[kind].noun, share),
  comebackLine: (mine: number | null, opp: number | null) => S.conversion.comebackLine(fmtShare(mine), fmtShare(opp)),
}

export function habitLead(metric: StyleMetric | undefined): string {
  if (!metric || !isNum(metric.value)) return ''
  const H = S.habits
  const tenths = Math.round(metric.value * 10)
  const base = tenths >= 10 ? H.castleAll : H.castleTenths(tenths)
  if (metric.verdict === 'strength') return H.castleStrength(base)
  if (metric.verdict === 'weakness') return H.castleWeakness(base)
  return H.castleOther(base, verdictSentence(metric))
}

export const HABIT_COPY = {
  medianMove: (move: number | null | undefined) => (isNum(move) ? S.habits.medianMove(move) : ''),
  kingside: (share: number | null | undefined) => (isNum(share) ? S.habits.kingside(share) : ''),
  measured: S.habits.measured,
  tendency: S.habits.tendency,
  /** Appended when my games in this time class don't clearly show the tendency. */
  notHere: S.habits.notHere,
  contextTitle: S.habits.contextTitle,
}

export const HABIT_EXAMPLE_KIND = {
  kingside_pawn_push_after_castle: 'kingside_pawn_push',
  uncastled_open_center: 'uncastled_open_center',
} as const satisfies Record<HabitKey, StyleExampleKind>

function habitDiff(key: HabitKey, metric: StyleMetric) {
  return key === 'kingside_pawn_push_after_castle' ? metric.detail?.outcome : metric.detail?.loss
}

/** Tendency sentence; says so when my games don't clearly lean the same way (interval crosses 0, opposite, unmeasured). */
export function habitTendency(key: HabitKey, metric: StyleMetric): string {
  const d = habitDiff(key, metric)
  const shown = !!d?.ci && (key === 'kingside_pawn_push_after_castle' ? d.ci[1] < 0 : d.ci[0] > 0)
  return shown ? HABIT_COPY.tendency[key] : `${HABIT_COPY.tendency[key]} ${HABIT_COPY.notHere}`
}

/** The "my games" sentence of a habit row: score-rate gap (king-side pawns) or share losing 2+ points within 10 moves (open centre). */
export function habitOwnLine(key: HabitKey, metric: StyleMetric): string {
  const d = habitDiff(key, metric)
  if (!d) return ''
  const H = S.habits
  const ready = isNum(d.diff) && d.ci && isNum(d.flagged.mean) && isNum(d.unflagged.mean)
  if (key === 'kingside_pawn_push_after_castle') {
    if (!ready) return H.pushFew(d.flagged.n)
    const tail = H.diffTail(d.diff as number, d.ci as [number, number])
    return H.pushOwn(d.flagged.mean as number, d.unflagged.mean as number, tail)
  }
  if (!ready) return H.centerFew(d.flagged.n)
  const tail = H.diffTail(d.diff as number, d.ci as [number, number])
  return H.centerOwn(d.flagged.mean as number, d.unflagged.mean as number, tail)
}

/** The same gap for the opponents in the same games, as a reproducibility check; '' if unmeasured. */
export function habitOppLine(key: HabitKey, metric: StyleMetric): string {
  const d = key === 'kingside_pawn_push_after_castle' ? metric.opp.detail?.outcome : metric.opp.detail?.loss
  if (!d || !isNum(d.diff) || !d.ci) return ''
  return S.habits.oppLine(key, d.diff, d.ci)
}

/** Below this, "Few games"; above, "No clear difference". */
const OPENING_FEW_N = 50

type OpeningWord = { text: string; tone: 'up' | 'down' | 'even' | 'unsure' }

/** Without `claim` no verdict is given; with it, the word depends on whether the rating-expected score is inside the score-rate interval. */
export function openingWord(row: StyleOpening): OpeningWord {
  const W = S.openings.word
  if (!row.claim) {
    return row.n < OPENING_FEW_N ? { text: W.few, tone: 'unsure' } : { text: W.noDiff, tone: 'unsure' }
  }
  if (!isNum(row.expected)) return { text: W.noExpected, tone: 'unsure' }
  if (row.expected < row.ci[0]) return { text: W.up, tone: 'up' }
  if (row.expected > row.ci[1]) return { text: W.down, tone: 'down' }
  return { text: W.even, tone: 'even' }
}

export const OPENING_COPY = {
  ...S.openings,
  row: (n: number, score: number, expected: number | null) => S.openings.row(n, score, isNum(expected) ? expected : null),
}

export const PERIOD_COPY = {
  ...S.periods,
  how: (scope: string, tc: StyleTimeClass) => S.periods.how(scope, formatTimeClass(tc)),
  windowRow: (from: string, to: string, rating: number | null, n: number) =>
    S.periods.windowRow(from, to, isNum(rating) ? rating : null, n),
}

/** The gap to opponents in the same games (me - opponent) in words. */
export function gapText(unit: StyleUnit, key: StyleMetricKey, gap: number | null): string {
  if (!isNum(gap)) return '—'
  const P = S.periods
  if (unit === 'per100') {
    if (Math.abs(gap) < 0.05) return P.gapSame
    return P.gapPer100(Math.abs(gap), gap > 0)
  }
  const pts = Math.round(Math.abs(gap) * 100)
  if (pts === 0) return P.gapSame
  return P.gapPts(pts, gap > 0, METRIC_COPY[key].countLike)
}

/** How much of my change is relative to opponents; the thresholds (0.5, 0.15) only pick the tone, the server judged significance. */
export function changeContext(change: StyleChange): string {
  const delta = change.after - change.before
  if (!isNum(change.gap_before) || !isNum(change.gap_after) || delta === 0) return ''
  const gapDelta = change.gap_after - change.gap_before
  const share = gapDelta / delta
  const better = change.kind === 'improved'
  const C = S.periods.context
  if (share >= 0.5) return better ? C.biggerBetter : C.biggerWorse
  if (share >= 0.15) return better ? C.slightBetter : C.slightWorse
  // Negative: the gap moved against my change, so opponents changed more in the same direction.
  if (share <= -0.15) return better ? C.oppBetter : C.oppWorse
  return C.similar
}

/** Always "In the last N games ...": the recent window's numbers, not a claim that a habit changed for good. */
export function changeTitle(change: StyleChange, scope: string): string {
  const copy = METRIC_COPY[change.key]
  const improved = change.kind === 'improved'
  let title = (improved ? copy.improved : copy.worsened) ?? copy.name
  if (change.level === 'watch') {
    const own = improved ? copy.improvedWatch : copy.worsenedWatch
    title = own ?? S.periods.watchOf(title)
  }
  return S.periods.changeTitle(scope, title)
}

export function unitOf(key: StyleMetricKey): StyleUnit {
  if (key === 'hang_episodes' || key === 'material_loss' || key === 'missed_capture' || key === 'allowed_mate1') {
    return 'per100'
  }
  if (key === 'score_in_tt' || key === 'score_in_tt_not_behind') return 'score'
  if (key === 'seconds_by_phase') return 'seconds'
  if (key === 'conversion_leaks') return 'count'
  return 'share'
}

/** Period chart order: metrics that test change first (server `CHANGE_KEYS`), the rest under "Show other metrics". */
export const PERIOD_MAIN_KEYS: readonly StyleMetricKey[] = [
  'time_trouble',
  'timeout_loss',
  'hang_episodes',
  'material_loss',
  'missed_capture',
  'missed_mate1',
  'allowed_mate1',
  'conversion',
  'castled',
]
export const PERIOD_MORE_KEYS: readonly StyleMetricKey[] = ['score_in_tt', 'opening_clock_share', 'comeback']

export const CHART_COPY = S.charts

// Deep look rules: name only tactics the server sends (10+ occurrences); assert no cause where no material changed
// hands (never "positional problem"); show unnamed losses with real counts; the clock co-occurs with mistakes, not causes them.

/** Duration → 'about 4 min'; under a minute, 'within a minute'. */
export function fmtDuration(seconds: number | null | undefined): string {
  if (!isNum(seconds)) return '—'
  return S.num.duration(seconds)
}

export const DEEP_SUBTYPE_COPY = S.deep.subtypes

/** Same as backend `deep.FEW_SEARCHES`: at or below this many new searches, say "only N". */
const DEEP_FEW_SEARCHES = 5

const D = S.deep
const RATE_KEYS = ['inaccuracy', 'mistake', 'blunder'] as const

export const DEEP_COPY = {
  ...D,
  choiceCost: (kind: StyleDeepChoiceKind, seconds: number, searches: number) => {
    const quick = seconds < 15 ? D.quick : fmtDuration(seconds)
    switch (kind) {
      case 'done':
        return D.costDone
      case 'pending':
        return D.costPending
      case 'reclassify':
        return D.costReclassify(quick)
      case 'few_searches':
        return searches <= DEEP_FEW_SEARCHES ? D.costFew(searches, quick) : D.costMany(searches, quick)
      default:
        return fmtDuration(seconds)
    }
  },
  startButton: (requested: number, games: number, todo: number) => {
    if (todo === 0) return D.startDone
    if (todo >= games) return D.startAll(requested)
    return D.startMore(requested, todo)
  },
  running: (tc: StyleTimeClass, n: number) => D.running(formatTimeClass(tc), n),
  otherRunning: (tc: StyleTimeClass) => D.otherRunning(formatTimeClass(tc)),
  eta: (seconds: number | null) => {
    if (!isNum(seconds)) return ''
    if (seconds < 30) return D.etaSoon
    return D.etaLeft(fmtDuration(seconds))
  },
  rateRows: RATE_KEYS.map((key) => ({ key, ...D.rate[key] })),
  /** Judgement name of an example chip (inaccuracy or worse only); null otherwise. */
  labelName: (label: string): string | null =>
    (RATE_KEYS as readonly string[]).includes(label) ? D.rate[label as (typeof RATE_KEYS)[number]].name : null,
  phaseValue: (value: number | null, n: number) => (n > 0 ? fmtPer100(value) : D.noMoves),
  clockLine: (lowMoves: number, low: number | null, ok: number | null) =>
    D.clockLine(lowMoves, fmtPer100(low), fmtPer100(ok)),
  clockVerdict: (z: number | null, low: number | null, ok: number | null) => {
    if (!isNum(z) || !isNum(low) || !isNum(ok) || Math.abs(z) < 1.96) return D.clockSame
    return low > ok ? D.clockMore : D.clockFewer
  },
  motifCount: (k: number, share: number | null) => D.motifCount(k, fmtShare(share)),
  quietLine: (k: number, n: number, share: number | null) => D.quietLine(k, n, fmtShare(share)),
}

/** Playstyle report response types (`/api/style/*`); see docs/WEBAPP_CONTRACT.md and docs/PLAYSTYLE.md. */

import type { Sq, Uci } from './core'

export const StyleTimeClass = {
  bullet: 'bullet',
  blitz: 'blitz',
  rapid: 'rapid',
} as const
export type StyleTimeClass = (typeof StyleTimeClass)[keyof typeof StyleTimeClass]

/** The server's order. */
export const STYLE_TIME_CLASSES: readonly StyleTimeClass[] = ['bullet', 'blitz', 'rapid']

type StyleIndexingState = 'idle' | 'running' | 'done'

/** `GET /api/style/status`: `total` = all my finished analysable games, `done` = rows computed with the current version. */
export type StyleStatus = {
  state: StyleIndexingState
  done: number
  total: number
  version: number
}

export type StyleMetricKey =
  | 'timeout_loss'
  | 'time_trouble'
  | 'score_in_tt'
  | 'score_in_tt_not_behind'
  | 'opening_clock_share'
  | 'seconds_by_phase'
  | 'hang_episodes'
  | 'material_loss'
  | 'missed_capture'
  | 'missed_mate1'
  | 'allowed_mate1'
  | 'conversion'
  | 'comeback'
  | 'conversion_leaks'
  | 'castled'
  | 'kingside_pawn_push_after_castle'
  | 'uncastled_open_center'

type StyleFamily = 'time' | 'tactics' | 'conversion' | 'habits'
/** `share` and `score` are 0–1; `per100` per 100 of my moves; `count` games per termination reason. */
export type StyleUnit = 'share' | 'per100' | 'score' | 'seconds' | 'count'
type StyleVerdict = 'strength' | 'weakness' | 'neutral'

export type PhaseSeconds = { opening: number | null; middlegame: number | null; endgame: number | null }

/** A number, per phase for `seconds_by_phase`, games per reason for `conversion_leaks`. */
type StyleMetricValue = number | PhaseSeconds | Record<string, number> | null

/** Subtype of a lost piece; also example kinds. */
export type StyleSubtype = 'moved_into_attack' | 'ignored_threat' | 'other'

/** Share is null without events; the Wilson interval is null under 20 events. */
type StyleSubtypeShare = { k: number; share: number | null; ci: [number, number] | null }

/** Games with a habit flag vs without; `mean` is score − expectation (`outcome`) or material-loss rate (`loss`). A side note, not a verdict. */
type StyleGroupDiff = {
  flagged: { n: number; mean: number | null }
  unflagged: { n: number; mean: number | null }
  /** flagged − unflagged; only when both groups have 20+ games. */
  diff: number | null
  ci: [number, number] | null
}

export type StyleMetricDetail = {
  /** `castled`: kingside castling share and median castling move. */
  kingside?: number | null
  median_move?: number | null
  /** `hang_episodes`, `material_loss`, `allowed_mate1`: already-unavoidable positions, left out of the rate. */
  unavoidable?: number
  /** `hang_episodes`, `material_loss`. */
  subtypes?: { n: number } & Record<StyleSubtype, StyleSubtypeShare>
  /** `missed_capture`: not counted because material was already +5 or more. */
  decided?: number
  /** `kingside_pawn_push_after_castle`: score − rating expectation, with the push vs without. */
  outcome?: StyleGroupDiff
  /** `uncastled_open_center`: share losing 2+ material within 10 moves. */
  loss?: StyleGroupDiff
}

export type StyleMetric = {
  key: StyleMetricKey
  family: StyleFamily
  unit: StyleUnit
  value: StyleMetricValue
  ci: [number, number] | null
  /** Denominator: games, my moves for per-move rates, positions with a mate in 1 for `missed_mate1`. */
  n: number
  events: number | null
  opp: { value: StyleMetricValue; ci: [number, number] | null; n: number; detail?: StyleMetricDetail }
  gap_z: number | null
  rel: number | null
  verdict: StyleVerdict
  has_examples: boolean
  detail?: StyleMetricDetail
}

type StylePeriod = {
  from: number | null
  to: number | null
  n: number
  median_rating: number | null
  metrics: Partial<Record<StyleMetricKey, { value: number | null; ci: [number, number] | null }>>
}

export type StyleChange = {
  key: StyleMetricKey
  kind: 'improved' | 'worsened'
  level: 'finding' | 'watch'
  before: number
  after: number
  z: number
  rel: number | null
  n_before: number
  n_after: number
  events_after: number
  gap_before: number | null
  gap_after: number | null
}

export type StyleOpening = {
  family: string
  n: number
  score: number
  ci: [number, number]
  expected: number | null
  diff: number | null
  claim: boolean
}

type StyleHighlight = {
  key: StyleMetricKey
  verdict: 'strength' | 'weakness'
  value: number | null
  opp_value: number | null
}

type StyleOverview = {
  games: number
  from: number | null
  to: number | null
  score: number
  expected: number | null
  score_minus_expected: number | null
  median_rating: number | null
  median_rating_latest: number | null
  window: number
  latest_games: number
}

export type StyleClassInfo = { time_class: StyleTimeClass; games: number; available: boolean }

/** Termination reasons of one side's losses, most first; `me` = games I lost, `opp` = games the opponent lost. */
type StyleLossSide = {
  games: number
  losses: number
  by: { termination: string; count: number; share: number }[]
}
type StyleLossCauses = { me: StyleLossSide; opp: StyleLossSide }

export type StyleReport = {
  time_class: StyleTimeClass
  available: boolean
  min_games: number
  /** Indexing is unfinished: `changes` is `[]` and other numbers may still move. */
  partial: boolean
  available_classes: StyleClassInfo[]
  indexing: StyleStatus
  overview: StyleOverview | null
  metrics: StyleMetric[]
  periods: StylePeriod[]
  changes: StyleChange[]
  openings: { white: StyleOpening[]; black: StyleOpening[] }
  highlights: StyleHighlight[]
  /** Not an opponent comparison; null for a time class without a report. */
  loss_causes: StyleLossCauses | null
}

export type StyleExampleKind =
  | 'hang'
  | 'material_loss'
  | 'missed_capture'
  | 'missed_mate1'
  | 'allowed_mate1'
  | 'kingside_pawn_push'
  | 'uncastled_open_center'
  | 'moved_into_attack'
  | 'ignored_threat'

/** One event of mine. `ply` starts at 1, so `fen_before` is the review page's `?ply=ply-1`. `better_uci` is the mating move or best capture, else null. */
export type StyleExample = {
  game_id: string
  ply: number
  end_time: number | null
  fen_before: string
  played_uci: Uci
  better_uci: Uci | null
  my_color: 'white' | 'black' | null
  opp_rating: number | null
  /** Hanging-piece and material-loss examples only (else null): the lost piece's square and its capturer's (best SEE capture for a hanging piece, the actual capture for material loss). */
  lost_square: Sq | null
  attacker_square: Sq | null
}

// Deep analysis (`/api/style/deep/*`)

type StyleDeepJobState = 'queued' | 'running' | 'done' | 'cancelled' | 'failed'

/** The app's single deep-analysis job; progress counts distinct positions. */
export type StyleDeepJob = {
  id: string
  time_class: StyleTimeClass
  requested: number
  state: StyleDeepJobState
  games_total: number
  games_done: number
  games_skipped: number
  positions_total: number
  positions_done: number
  failed: number
  games_failed: number
  created_at: number
  started_at: number | null
  finished_at: number | null
  elapsed_s: number | null
  /** Seconds left; `measured` = this run's throughput, `prior` = a survey estimate. null when finished. */
  eta_s: number | null
  eta_basis: 'measured' | 'prior' | null
  error: string | null
}

type StyleDeepChoice = {
  requested: number
  /** Games that can actually be picked (fewer when the time class has few). */
  games: number
  /** Games not fully measured yet. */
  todo: number
  /** Distinct positions of the remaining games (sum of plies for games never seen). */
  positions: number
  /** Positions the engine must search (not cached); 0 means only reclassifying. */
  searches: number
  seconds: number
  /** Position keys of seen games are still being built, so the time is ply-based. */
  pending: boolean
  /** Picks the wording (backend `deep.choice_kind`). */
  kind: StyleDeepChoiceKind
}

export type StyleDeepChoiceKind = 'done' | 'pending' | 'reclassify' | 'few_searches' | 'search'

export type StyleDeepStatus = {
  engine: boolean
  job: StyleDeepJob | null
  version: number
  budget_key: string
  workers: number
  seconds_per_position: number
  reclassify_seconds_per_game: number
  /** Only while no job is running. */
  estimate: { eligible: number; choices: StyleDeepChoice[]; pending: number } | null
}

/** The Wilson interval needs a denominator of 20+. */
type StyleDeepShare = { k: number; share: number | null; ci: [number, number] | null }

/** Per 100 moves; the interval is clustered by game. */
type StyleDeepRate = {
  k: number
  n: number
  games: number
  per100: number | null
  ci: [number, number] | null
  se: number | null
}

export type StyleDeepExample = {
  game_id: string
  ply: number
  end_time: number | null
  label: 'inaccuracy' | 'mistake' | 'blunder'
  drop: number | null
  san: string | null
  /** The opponent's for a refutation, mine for a missed tactic. */
  key_san: string | null
}

type StyleDeepMotif = StyleDeepShare & {
  motif: string
  name: string
  by_label: Record<'inaccuracy' | 'mistake' | 'blunder', number>
  examples: StyleDeepExample[]
  /** Hanging pieces only: branches with 10+ cases, and the rest. */
  subtypes?: { named: Record<string, number>; other: number }
}

export type StyleDeepDistribution = {
  n: number
  motifs: StyleDeepMotif[]
  /** Motifs not named because they have fewer than 10 cases. */
  rare: { k: number; kinds: number; share: number | null }
  abstain: Record<string, StyleDeepShare>
}

type StyleDeepLabelKey = 'inaccuracy' | 'mistake' | 'blunder' | 'errors' | 'serious'

export type StyleDeepReport =
  | { available: false; games: 0; time_class: StyleTimeClass; version: number; budget_key: string }
  | {
      available: true
      time_class: StyleTimeClass
      version: number
      budget_key: string
      games: number
      from: number | null
      to: number | null
      moves: number
      unjudged: number
      failed: number
      errors: number
      labels: Record<StyleDeepLabelKey, StyleDeepRate>
      phases: Record<'opening' | 'middlegame' | 'endgame', { errors: StyleDeepRate; serious: StyleDeepRate }>
      clock: {
        low: { errors: StyleDeepRate; serious: StyleDeepRate }
        ok: { errors: StyleDeepRate; serious: StyleDeepRate }
        comparable: boolean
        z: number | null
        unknown_moves: number
      }
      suffered: StyleDeepDistribution
      missed: StyleDeepDistribution
      quiet: StyleDeepShare & { n: number; examples: StyleDeepExample[] }
      min_named: number
    }

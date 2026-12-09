/** Analysis response and analysis stream event types. */

import type { ApiErrorBody, BudgetName, Color, San, Uci } from './core'

/** One MultiPV line. `score` is in pawns from my point of view (centipawns/100, clamped to ±10; mate is ±10). */
export type Line = {
  rank: number
  san: San
  uci: Uci
  /** Centipawns. null for a mate. */
  cp: number | null
  /** Moves to mate. null otherwise. */
  mate: number | null
  score: number
  pv_san: San[]
  pv_uci: Uci[]
  /** Absent on older cache rows. */
  depth?: number | null
  /** The node-budget search stopped mid-iteration, so this value is shallower than the top line's: never recommended or compared. */
  stale?: boolean
}

/**
 * The only move the UI calls "best" (it never reads `multipv[0]` itself). `reason` is `top` (MultiPV first) or
 * `avoids_draw` (next line, because the top line is the played move or allows the same draw).
 */
export type RecommendedMove = {
  uci: Uci
  san: San
  score: number | null
  mate: number | null
  pv_san: San[]
  pv_uci: Uci[]
  reason: 'top' | 'avoids_draw' | string
}

/** Why there is no recommended move; `played_best` means the played move is MultiPV first. */
export type NoRecommendation =
  | 'played_best'
  | 'played_equal'
  | 'saved_draw'
  | 'no_better'
  | 'terminal'
  | 'no_lines'

/** Fields the server adds to stream events (`depth`, `done`). */
type RankedLines = {
  recommended?: RecommendedMove | null
  no_recommendation?: NoRecommendation | string | null
}

export type Analysis = {
  /** First 5 FEN fields (without fullmove): the cache key. */
  pos_key: string
  /** 'sf-' + 12 chars of the exe SHA256 + '/T{threads}', plus '/H{mb}' when Hash is not 256 MB. */
  engine_id: string
  budget: BudgetName | string
  depth: number
  nodes: number
  time_ms: number
  /** False means the time cap hit or a bound applies, and the value was not cached. */
  exact: boolean
  multipv: Line[]
  cached: boolean
}

// The stream emits only at d6, d10, d14 and the end.
type AnalysisDepthEvent = {
  depth: number
  nodes: number
  time_ms: number
  multipv: Line[]
}

export type AnalysisEvent =
  | { type: 'depth'; data: AnalysisDepthEvent & RankedLines }
  | { type: 'done'; data: Analysis & RankedLines }
  | { type: 'error'; data: ApiErrorBody }

/** `POST /games/{id}/prewarm`; not shown in the UI. */
export type PrewarmStatus = {
  game_id: string
  state: 'queued' | 'running' | 'done' | 'cancelled' | 'failed'
  done: number
  total: number
}

/**
 * Effective evaluation of one mainline position (viewer's point of view). Game facts override the engine: a finished
 * game's final position is the result (±10, `mate` 0 for a mate); the position before a claimed draw is capped at a draw.
 */
export type MainlineEvalPoint = {
  /** 0 = starting position, N = after N plies. */
  ply: number
  /** Pawns (two decimals); ±10 for a mate. */
  score: number
  /** Moves to mate, signed from the viewer's side; null otherwise. */
  mate: number | null
  /** The draw cap changed this value (the position before the opponent's claimed draw); the UI adds a reason chip. */
  capped?: boolean
}

/** `GET /games/{id}/mainline-evals`: cache only, no engine; uncached plies are left out. */
export type MainlineEvals = {
  game_id: string
  /** `my_color`, white if unknown. */
  color: Color
  budget: BudgetName | string
  /** Mainline plies. */
  total: number
  points: MainlineEvalPoint[]
  /** null when another game is running or it has not been started. */
  prewarm: PrewarmStatus | null
}

/** Basic types shared by several responses (squares, moves, enums) and the error body; see `index.ts`. */

/** Square name like 'e4'; a plain string so chess.js's narrow union does not leak out. */
export type Sq = string

/** UCI move, 'e2e4' or 'e7e8q'. */
export type Uci = string

/** SAN move, 'Nf3'. */
export type San = string

export const Color = {
  white: 'white',
  black: 'black',
} as const
export type Color = (typeof Color)[keyof typeof Color]

export const TimeClass = {
  bullet: 'bullet',
  blitz: 'blitz',
  rapid: 'rapid',
  daily: 'daily',
} as const
export type TimeClass = (typeof TimeClass)[keyof typeof TimeClass]

export const GameResult = {
  win: 'win',
  loss: 'loss',
  draw: 'draw',
} as const
export type GameResult = (typeof GameResult)[keyof typeof GameResult]

export const Phase = {
  opening: 'opening',
  middlegame: 'middlegame',
  endgame: 'endgame',
} as const
export type Phase = (typeof Phase)[keyof typeof Phase]

/** The keys of `engine_loop.BUDGETS`. */
export const BudgetName = {
  base: 'base',
  chat: 'chat',
  threat: 'threat',
  screen: 'screen',
} as const
export type BudgetName = (typeof BudgetName)[keyof typeof BudgetName]

/** Drop (pawns) thresholds: 0.5 / 1 / 2. */
export const JudgementLabel = {
  best: 'best',
  ok: 'ok',
  inaccuracy: 'inaccuracy',
  mistake: 'mistake',
  blunder: 'blunder',
} as const
export type JudgementLabel = (typeof JudgementLabel)[keyof typeof JudgementLabel]

/** ECO code and English name from lichess `chess-openings`; separate from `label`, so a losing theory move is still a mistake. */
export type BookInfo = { eco: string | null; name: string | null }

export const AnalysisState = {
  none: 'none',
  queued: 'queued',
  running: 'running',
  done: 'done',
  failed: 'failed',
} as const
export type AnalysisState = (typeof AnalysisState)[keyof typeof AnalysisState]

/** Error body; the data of SSE `event: error` has the same shape. */
export type ApiErrorBody = {
  code: string
  message: string
  detail?: unknown
}

export type SquarePair = { from: Sq; to: Sq }

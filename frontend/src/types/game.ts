/** Game list, detail and judgement response types. */

import type { AnalysisState, BookInfo, Color, GameResult, JudgementLabel, San, TimeClass, Uci } from './core'

type PlayerRef = {
  name: string
  rating: number | null
}

export type GameAnalysisProgress = {
  state: AnalysisState
  done: number
  total: number
  /** The running job (queued/running); `state === 'running'` with null means the job died ("continue analysis"). */
  job_id?: string | null
  /** List response only: each side's accuracy (0–100, `analysis/accuracy.py`); null until every ply is judged. */
  accuracy?: GameAccuracy | null
}

/** A side without a counted move (all book moves, say) is null. */
export type GameAccuracy = { white: number | null; black: number | null }

/** Plies with a judgement versus all plies: all / some / none. */
export type AnalysisFilter = 'done' | 'partial' | 'none'

export type GameSummary = {
  id: string
  source: string
  url: string | null
  /** Epoch seconds. */
  end_time: number | null
  time_class: TimeClass | string
  rated: boolean
  white: PlayerRef
  black: PlayerRef
  /** null when I did not play, e.g. someone else's pasted game. */
  my_color: Color | null
  result: GameResult | string
  termination: string | null
  eco: string | null
  opening_family: string | null
  opening_name: string | null
  plies: number
  analyzable: boolean
  analysis: GameAnalysisProgress
}

type Ply = {
  /** From 1; odd plies are white's. */
  ply: number
  san: San
  uci: Uci
  /** The board uses only this, with no server round trip. */
  fen_after: string
  /** Seconds left after this move; null if unknown. */
  clock_s: number | null
  spent_s: number | null
  side: Color
}

/** Everything received when a game opens. `plies` is a count in the list but an array here. */
export type GameDetail = Omit<GameSummary, 'plies'> & {
  plies: Ply[]
  /** Position just before the first move; `[FEN]` games may start with black or not at move 1 (`ply` still counts from 1). Undefined means the standard start. */
  start_fen?: string
  /** The mainline's final position and draw cap are read from here, not guessed from the FEN; null for non-standard chess. */
  facts?: GameFacts | null
  /** Which engine judged the shown judgements, and whether to offer judging again with the running one. */
  judge_engine?: JudgeEngine
}

type EngineRef = {
  engine_id: string
  /** UCI `id name` recorded when that engine last ran; null if never recorded. */
  name: string | null
}

export type JudgeEngine = {
  /** The other engine with the most shown plies when `differs`, else the running engine; null if never judged. */
  judged_by: EngineRef | null
  /**
   * Null when no engine runs. `fallback`: the saved custom engine did not start and the bundled one stands in, so no
   * re-judge is offered.
   */
  running: (EngineRef & { fallback: boolean }) | null
  /** Shown plies judged by an engine other than the running one. */
  other_plies: number
  differs: boolean
  /** A game pass can start (engines up, analyzable game). */
  can_rejudge: boolean
  /** The user chose to keep these judgements while this engine runs. */
  declined: boolean
}

/** The ending position. Scores are pawns from white's side; the UI flips them to mine exactly once. */
type GameFinalFact = {
  ply: number
  kind:
    | 'checkmate'
    | 'stalemate'
    | 'insufficient_material'
    | 'fivefold'
    | 'seventyfive'
    | 'threefold'
    | 'fifty'
    | string
  winner: Color | null
  result: '1-0' | '0-1' | '1/2-1/2'
  /** White's side: white wins +10, black wins −10, draw 0. */
  score_white: number
  /** 0 for a mate on the board (the score carries who won), else null. */
  mate: number | null
  draw_rule: 'repetition' | 'fifty' | null
}

export type GameFacts = {
  /** Plies replayed. */
  plies: number
  /** False means the record was not replayed to the end, so there is no `final`. */
  complete: boolean
  final: GameFinalFact | null
  /** Set when the opponent's last move ended the game with a claimed draw: the positions `ply`..`until` (n−1, or from
   * the side's last move that was not forced) are capped at 0.0 for `side`, in the graph and the judgements. */
  draw_cap: DrawCap | null
  /** Every draw cap, `draw_cap` first; a forced claiming move caps the claimer too. */
  draw_caps?: DrawCap[]
}

export type DrawCap = {
  ply: number
  /** Last capped ply (n−1). */
  until?: number
  side: Color
  rule: 'repetition' | 'fifty'
  /** Whether the cap changed the stored judgement's value; absent without a judgement. */
  capped?: boolean
  /** With `capped`: 0.0, white's side. */
  score_white?: number
}

export type GamesQuery = {
  cursor?: string | null
  limit?: number
  time_class?: string
  opening?: string
  color?: Color
  /** My side for my games. */
  result?: 'win' | 'loss' | 'draw'
  analysis?: AnalysisFilter
  /** Epoch seconds. */
  since?: number
  until?: number
  q?: string
}

export type GamesPage = {
  items: GameSummary[]
  next_cursor: string | null
  total_estimate: number
}

export type Facets = {
  time_class: Record<string, number>
  opening_family: Record<string, number>
  color: Record<string, number>
  result?: Record<string, number>
  analysis?: Partial<Record<AnalysisFilter, number>>
}

/** One row of `GET /api/games/{id}/judgements`. */
export type Judgement = {
  ply: number
  /** Pawns, from the mover's side; null without a judgement. */
  drop: number | null
  label: JudgementLabel | string
  /** Within 0.2 pawns (2σ) of a threshold; the badge is drawn faintly. */
  near_threshold: boolean
  /** Pawns from the mover's side, so the sign flips every ply: normalise to mine before graphing. ±10 for a mate, `mate_*` = moves to mate (`0` = on the board). */
  score_before?: number | null
  score_after?: number | null
  mate_before?: number | null
  mate_after?: number | null
  /** MultiPV rank of the played move in the judging search (1 = top). */
  played_rank?: number | null
  best_san?: string | null
  /** Theory moves never get an inaccuracy. */
  book?: BookInfo | null
  /** In the best-move set, as the card decides it (`judgement.in_best_set`). */
  in_best_set?: boolean
}

export type ImportPgnResult = {
  game_id: string
  plies: number
}

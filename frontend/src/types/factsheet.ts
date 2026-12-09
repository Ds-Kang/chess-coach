/** Fact-sheet types (factsheet/v1.5). */

import type { Line, NoRecommendation, RecommendedMove } from './analysis'
import type { BookInfo, BudgetName, Color, JudgementLabel, Phase, San, Sq, TimeClass, Uci } from './core'

type FactLine = Line

type FactOpening = {
  eco: string | null
  name: string | null
  /** Always null (coverage.not_computed). */
  wikibooks_key: string | null
}

type FactClock = {
  my_remaining_s: number | null
  spent_on_move_s: number | null
  time_class: TimeClass | string
}

type FactContext = {
  game_id: string
  ply: number
  /** The side making this move, not the game owner's colour. */
  my_color: Color
  /** The game owner's (viewer's) colour; null for a one-off analysis outside a game. */
  viewer_color?: Color | null
  /** False when the viewer looks at the opponent's move; absent reads as true (as `card.select.viewer_moves`). */
  mover_is_viewer?: boolean
  /** False treats the viewer as white ("evaluation for white"); absent means true. */
  viewer_known?: boolean
  side_to_move: Color
  /** Never shown outside `/dev`. */
  fen: string
  phase: Phase | string
  opening: FactOpening
  /** Always null. */
  structure_types: string[] | null
  clock: FactClock
}

/** `honesty_text` is a sentence the LLM must follow as is. */
type FactJudgement = {
  /** Score loss (pawns, mover's side); negative means the move played was as good as the best line. */
  drop: number
  label: JudgementLabel | string
  near_threshold: boolean
  /** The two possible labels near a threshold, e.g. ['inaccuracy', 'mistake']. */
  label_band: [string, string]
  ok_moves: San[]
  honesty_text: string
  confidence: string
  /** Pawns from the mover's side; ±10 for a mate, with `mate_*` carrying the move count. */
  score_before?: number | null
  score_after?: number | null
  mate_before?: number | null
  mate_after?: number | null
  /** 'winning': +5 or more was kept, so not counted as a mistake; 'losing': judgement withheld. */
  decided?: 'winning' | 'losing' | null
  /** Moves within 0.2 pawns of the top MultiPV move, top first. */
  best_set?: San[]
  /** When true the UI shows "no loss" instead of the number (the raw `drop` stays). */
  in_best_set?: boolean
  /** Opening theory info, regardless of the label. */
  book?: BookInfo | null
  /** Only with `book`: every earlier move was a book move too (the run the theory badge marks). */
  book_run?: boolean
  /** The rule, if the game's last move made a claimed draw (threefold repetition, 50 moves). */
  draw?: 'repetition' | 'fifty'
  /** Only with `draw`: gave up a lead, saved a lost game, or level. */
  draw_outcome?: 'gave_up' | 'saved' | 'level'
  /** The rule, if the opponent claimed a draw after this move, which capped the after-move score at 0.0. */
  allowed_draw?: 'repetition' | 'fifty'
}

type FactEngine = {
  id: string
  budget: BudgetName | string
  limit: { nodes: number | null; depth: number | null; time_s: number }
  multipv: FactLine[]
  played: FactLine | null
  judgement: FactJudgement | null
  /** The only "best" the UI reads (card, [play this instead], board arrow); null with the reason in `no_recommendation`. The server already applied draw and stale-line exceptions. */
  recommended?: RecommendedMove | null
  no_recommendation?: NoRecommendation | string | null
  /** "Also fine" moves: good moves minus the recommended, played, draw-allowing and stale ones. */
  alternatives?: { uci: Uci; san: San; score: number | null; mate: number | null }[]
  /** Only on a move that allowed a draw: MultiPV moves after which the opponent can claim it (already excluded above). */
  draw_allowing?: Uci[]
}

/** One null-move threat probe; null when in check (no probe). */
type FactThreatProbe = {
  opp_best_if_null: San[]
  /** Score the mover loses (pawns, at most 10). */
  gain: number
  kind: string
  targets: Sq[]
  /** The threatening side's material gain on the line (pawns). */
  material?: number | null
  /** The line mates or wins material the eval confirms. */
  concrete?: boolean
} | null

type FactThreats = {
  /** The only null-move probe; a threat counts only if passing once loses 0.5 pawns or more and the line is concrete, else null (common). */
  before_my_move: FactThreatProbe
  /** Plain MultiPV 1, `gain` always 0; null for a single-move PV, listed in `coverage.not_computed`. */
  after_best?: FactThreatProbe
  /** Plain MultiPV 1; `gain` equals `judgement.drop` up to 10. */
  after_played?: FactThreatProbe
  /** The threat (SAN) that no longer works after the best move, only when the engine line backs it; usually null. */
  what_best_prevents: string | null
}

type FactDepthWidth = {
  detected_at_depth: number | null
  revealed_depth_plies: number | null
  width_ok_moves: number
  refutation_forcing: boolean
  class: string
}

type FactWorstPiece = {
  piece: string
  /** 0 to 1. */
  activity: number
  reason: string
}

type FactPawns = {
  isolated: Sq[]
  doubled: Sq[]
  backward: Sq[]
  passed: Sq[]
  open_files: string[]
}

type FactKingSafety = {
  /** null means "unknown" (no move record), not "the king has moved"; never read it as false. */
  castled: boolean | null
  /** What it was decided from (`features.castled_basis`). */
  castled_basis?: string | null
  castled_text?: string
  attackers_in_zone: number
}

type FactFeaturesNow = {
  /** Such as 'equal' or '+1'. */
  material: string
  /** Pawns, my point of view. */
  material_diff?: number
  bishop_pair: Record<Color, boolean>
  worst_piece: Partial<Record<Color, FactWorstPiece>>
  king_safety: Record<Color, FactKingSafety>
  pawns: FactPawns
  space: Record<Color, number>
  development: Record<Color, number>
}

/** One best-vs-played comparison row, worded from the mover's side; `fact_lines` rewords it for the viewer. */
type FactDelta = {
  feature: string
  best: string
  played: string
  /** Structured values of `best`/`played`. */
  best_data?: Record<string, unknown>
  played_data?: Record<string, unknown>
}

type FactFeatures = {
  now: FactFeaturesNow
  /** Advanced items are always null. */
  after_best_line: Record<string, unknown> | null
  after_played_line: Record<string, unknown> | null
  delta: FactDelta[]
}

type FactHanging = {
  square: Sq
  piece: string
  color: Color
  /** Pawns. */
  value: number
}

/** A pin on the current board; pieces are python-chess symbols (uppercase = white). */
type FactPin = {
  pinned_color: Color
  absolute: boolean
  pinner_square: Sq
  pinner_piece: string
  pinned_square: Sq
  pinned_piece: string
  behind_square: Sq
  behind_piece: string
  against: 'mover' | 'opponent'
}

/** A mate in 1 on the current board; `to_move: false` means the opponent mates if I pass once. */
type FactMateThreat = {
  color: Color
  to_move: boolean
  san: San
  uci: Uci
  by: 'mover' | 'opponent'
}

/** The motif explaining a line (`analysis/motifs.explain_line`); named only when it wins material or mates, else `FactMotifAbstain`. */
type FactMotif = {
  motif: string
  reason_key: string
  piece_square: Sq | null
  target_squares: Sq[]
  target_pieces: (string | null)[]
  line_plies: number
  gain: number
  start_ply: number
  key_ply: number | null
  move_uci: Uci | null
  move_san: San | null
  pre_uci: Uci[]
  captured: string | null
  sub?: string
  mate_in?: number
}

type FactMotifAbstain = {
  motif: 'none'
  why: 'no_material' | 'material_unexplained' | 'not_the_difference' | 'also_won_by_played' | 'same_capture_played'
  gain: number
  line_plies: number
}

type FactTactics = {
  /** On the board the review shows: after the move played, else the sheet's position (`hanging_basis`). */
  hanging: FactHanging[]
  /** Absent in old sheets, whose `hanging` is the position before the move. */
  hanging_basis?: 'after_played' | 'before'
  /** The opponent's best line after the move played; null (not measured) unless the judgement is bad. */
  refutation: FactMotif | FactMotifAbstain | null
  /** The best line before the move; null unless the judgement is bad or the move played was the best. */
  missed: FactMotif | FactMotifAbstain | null
  pins: FactPin[]
  mate_threats: FactMateThreat[]
  /** Deliberately never built (always null, listed in coverage). */
  forks_available: null
}

type FactPrinciples = {
  followed_by_played: string[]
  violated_by_played: string[]
  followed_by_best: string[]
} | null

type FactManeuver = {
  piece: string
  route: Sq[]
}

type FactEnginePlan = {
  maneuvers: FactManeuver[] | null
  pawn_breaks: Sq[] | null
  trades: San[]
  castling: string | null
}

type FactNote = {
  id: string
  title: string
  snippet: string
}

/** Ids of sections that were not computed go into `not_computed`. */
type FactCoverage = {
  not_computed: string[]
  computed?: string[]
}

/** Result of "X instead?"; arrives only through the chat stream's `factsheet` event. */
type FactCounterfactual = {
  san: San
  uci: Uci
  legal: boolean
  line: FactLine | null
  /** Pawns versus the mainline best move. */
  vs_best: number | null
} | null

/** One weakness / key-square fact about the board after the move; the UI sentence is the `positional` line of `fact_lines`. */
type FactPositionalItem = {
  kind: 'king_shelter' | 'passed_pawn' | 'outpost_piece' | 'weak_pawn' | 'rook_seventh'
  /** Relative to the viewer; for an outpost, passed pawn or invading rook it is 'me' when an opponent piece troubles me. */
  owner: 'me' | 'opponent'
  color: Color
  square: Sq
  [fact: string]: unknown
}

/** In a decided position `decided` is true and `items` is empty. */
type FactPositional = {
  basis: 'after_played' | 'before'
  viewer: Color
  decided: boolean
  items: FactPositionalItem[]
  none: boolean
}

export type FactSheet = {
  /** 'factsheet/v1.5' */
  schema: string
  context: FactContext
  engine: FactEngine
  threats: FactThreats
  depth_width: FactDepthWidth | null
  features: FactFeatures
  tactics: FactTactics
  /** Absent in old sheets. */
  positional?: FactPositional
  principles: FactPrinciples
  engine_plan: FactEnginePlan
  /** Always null. */
  notes: FactNote[] | null
  counterfactual?: FactCounterfactual
  coverage: FactCoverage
}

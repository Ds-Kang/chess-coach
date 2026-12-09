/**
 * The only contact point with chess.js (legal-move checks and SAN only); its types never leave this file. Boards use
 * each node's cached `node.fen` so stepping stays ≤ 16 ms with no server round trip.
 */

import { Chess, type Move, type Square } from 'chess.js'

import type { Color, San, Sq, SquarePair, Uci } from '../types'
import { FILES, isSquareName } from './squares'

export const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'

function sq(s: Sq): Square {
  return s as Square
}

function load(fen: string): Chess | null {
  try {
    return new Chess(fen)
  } catch {
    return null
  }
}

export function otherColor(c: Color): Color {
  return c === 'white' ? 'black' : 'white'
}

export function sideToMove(fen: string): Color {
  return fen.trim().split(/\s+/)[1] === 'b' ? 'black' : 'white'
}

function fullmoveOf(fen: string): number {
  const n = Number(fen.trim().split(/\s+/)[5])
  return Number.isFinite(n) && n > 0 ? n : 1
}

export function pliesBefore(fen: string): number {
  return (fullmoveOf(fen) - 1) * 2 + (sideToMove(fen) === 'black' ? 1 : 0)
}

function uciOf(m: { from: string; to: string; promotion?: string }): Uci {
  return m.from + m.to + (m.promotion ?? '')
}

type LegalMove = {
  from: Sq
  to: Sq
  san: San
  uci: Uci
  /** 'q'|'r'|'b'|'n' for a promotion move. */
  promotion: string | null
  captured: boolean
}

/** All legal moves, or those from `from` (none for a name that is not a square). */
export function legalMoves(fen: string, from?: Sq): LegalMove[] {
  const game = load(fen)
  if (!game) return []
  if (from !== undefined && !isSquareName(from)) return []
  let raw
  try {
    raw =
      from !== undefined
        ? game.moves({ square: sq(from), verbose: true })
        : game.moves({ verbose: true })
  } catch {
    return []
  }
  return raw.map((m) => ({
    from: m.from,
    to: m.to,
    san: m.san,
    uci: uciOf(m),
    promotion: m.promotion ?? null,
    captured: Boolean(m.captured),
  }))
}

function legalDestinations(fen: string, from: Sq): Sq[] {
  const seen = new Set<Sq>()
  for (const m of legalMoves(fen, from)) seen.add(m.to)
  return [...seen]
}

function needsPromotion(fen: string, from: Sq, to: Sq): boolean {
  return legalMoves(fen, from).some((m) => m.to === to && m.promotion !== null)
}

type AppliedMove = {
  san: San
  uci: Uci
  fen: string
  from: Sq
  to: Sq
  promotion: string | null
  captured: boolean
  isCheck: boolean
}

function applied(game: Chess, m: Move): AppliedMove {
  return {
    san: m.san,
    uci: uciOf(m),
    fen: game.fen(),
    from: m.from,
    to: m.to,
    promotion: m.promotion ?? null,
    captured: Boolean(m.captured),
    isCheck: game.isCheck(),
  }
}

/** Null if illegal; a needed but missing `promotion` is null, not a queen (the caller opens the dialog). */
function moveFrom(fen: string, from: Sq, to: Sq, promotion?: string): AppliedMove | null {
  if (!isSquareName(from) || !isSquareName(to)) return null
  if (!promotion && needsPromotion(fen, from, to)) return null
  const game = load(fen)
  if (!game) return null
  try {
    return applied(game, game.move({ from, to, promotion }))
  } catch {
    return null
  }
}

export function moveUci(fen: string, uci: Uci): AppliedMove | null {
  if (uci.length < 4) return null
  const from = uci.slice(0, 2)
  const to = uci.slice(2, 4)
  const promotion = uci.length > 4 ? uci[4].toLowerCase() : undefined
  return moveFrom(fen, from, to, promotion)
}

export function moveSan(fen: string, san: San): AppliedMove | null {
  const game = load(fen)
  if (!game) return null
  try {
    return applied(game, game.move(san))
  } catch {
    return null
  }
}

/** UCI -> { from, to }, dropping the promotion letter; checks neither square names nor legality. */
export function uciSquares(uci: string | null | undefined): SquarePair | null {
  if (!uci || uci.length < 4) return null
  return { from: uci.slice(0, 2), to: uci.slice(2, 4) }
}

export function sanOf(fen: string, uci: Uci): San | null {
  return moveUci(fen, uci)?.san ?? null
}

export function fenAfter(fen: string, uci: Uci): string | null {
  return moveUci(fen, uci)?.fen ?? null
}

export function isLegalUci(fen: string, uci: Uci): boolean {
  return moveUci(fen, uci) !== null
}

/** FEN with only the side to move switched and en passant cleared: the threat probe's "if I pass once". */
export function nullMoveFen(fen: string): string {
  const parts = fen.trim().split(/\s+/)
  if (parts.length < 2) return fen
  parts[1] = parts[1] === 'b' ? 'w' : 'b'
  if (parts.length > 3) parts[3] = '-'
  return parts.join(' ')
}

/** FEN placement -> piece letter per square; parsed without chess.js because the overlay calls it every render. */
function placement(fen: string): Map<Sq, string> {
  const out = new Map<Sq, string>()
  const rows = (fen.trim().split(/\s+/)[0] ?? '').split('/')
  if (rows.length !== 8) return out
  rows.forEach((row, i) => {
    const rank = 8 - i
    let file = 0
    for (const ch of row) {
      if (ch >= '1' && ch <= '8') {
        file += Number(ch)
        continue
      }
      if (file < 8) out.set(`${FILES[file]}${rank}`, ch)
      file += 1
    }
  })
  return out
}

function colorOfLetter(ch: string): Color {
  return ch === ch.toUpperCase() ? 'white' : 'black'
}

export function pieceColorAt(fen: string, square: Sq): Color | null {
  const ch = placement(fen).get(square)
  return ch ? colorOfLetter(ch) : null
}

function pieceAt(fen: string, square: Sq): string | null {
  return placement(fen).get(square) ?? null
}

/**
 * Where to play a from→to made by drag or taps: in `fen` if legal, else branching from `branchFen` (one move back)
 * when the same piece stands on `from` there (else the piece that just moved would play from an earlier position).
 * `illegal.turn` = piece of the side not to move, `rule` = against the rules; `branchTried` = also illegal one move back.
 */
export type BoardMoveResolution =
  | { kind: 'move'; uci: Uci; branch: boolean }
  | { kind: 'promotion'; from: Sq; to: Sq; branch: boolean }
  | { kind: 'illegal'; reason: 'turn' | 'rule' | 'empty'; color: Color | null; branchTried: boolean }

export function resolveBoardMove(
  fen: string,
  branchFen: string | null | undefined,
  from: Sq,
  to: Sq,
): BoardMoveResolution {
  const piece = pieceAt(fen, from)
  if (!piece) return { kind: 'illegal', reason: 'empty', color: null, branchTried: false }
  const color = colorOfLetter(piece)
  const here = moveFrom(fen, from, to)
  if (here) return { kind: 'move', uci: here.uci, branch: false }
  if (needsPromotion(fen, from, to)) return { kind: 'promotion', from, to, branch: false }
  if (color !== sideToMove(fen)) {
    const branchTried = Boolean(branchFen) && pieceAt(branchFen ?? '', from) === piece
    if (branchFen && branchTried) {
      const there = moveFrom(branchFen, from, to)
      if (there) return { kind: 'move', uci: there.uci, branch: true }
      if (needsPromotion(branchFen, from, to)) return { kind: 'promotion', from, to, branch: true }
    }
    return { kind: 'illegal', reason: 'turn', color, branchTried }
  }
  return { kind: 'illegal', reason: 'rule', color, branchTried: false }
}

/** Squares reachable from `from`; for a piece not on move, from `branchFen` (as `resolveBoardMove`). */
export function boardDestinations(fen: string, branchFen: string | null | undefined, from: Sq): Sq[] {
  const piece = pieceAt(fen, from)
  if (!piece) return []
  if (colorOfLetter(piece) === sideToMove(fen)) return legalDestinations(fen, from)
  if (branchFen && pieceAt(branchFen, from) === piece) return legalDestinations(branchFen, from)
  return []
}

/** Why a piece of the side to move has nowhere to go: 'over' (mate, stalemate), 'check' or 'pin'; null if merely blocked. */
export function stuckReason(fen: string, square: Sq): 'over' | 'check' | 'pin' | null {
  const color = pieceColorAt(fen, square)
  if (!color || color !== sideToMove(fen)) return null
  if (legalDestinations(fen, square).length > 0) return null
  const game = load(fen)
  if (!game) return null
  if (game.isGameOver() && legalMoves(fen).length === 0) return 'over'
  if (game.isCheck()) return 'check'
  try {
    game.remove(sq(square))
  } catch {
    return null
  }
  return game.isCheck() ? 'pin' : null
}

export function occupiedSquares(fen: string): Sq[] {
  return [...placement(fen).keys()]
}

/** Plays a line from `fen`, stopping at the first illegal move. */
function movesAlong<M>(fen: string, line: readonly M[], play: (fen: string, move: M) => AppliedMove | null): AppliedMove[] {
  const out: AppliedMove[] = []
  let cur = fen
  for (const move of line) {
    const m = play(cur, move)
    if (!m) break
    out.push(m)
    cur = m.fen
  }
  return out
}

export function movesAlongSan(fen: string, pvSan: readonly San[]): AppliedMove[] {
  return movesAlong(fen, pvSan, moveSan)
}

export function fensAlongUci(fen: string, pvUci: readonly Uci[]): string[] {
  return movesAlong(fen, pvUci, moveUci).map((m) => m.fen)
}

export function sansAlongUci(fen: string, pvUci: readonly Uci[]): San[] {
  return movesAlong(fen, pvUci, moveUci).map((m) => m.san)
}

export function isCheck(fen: string): boolean {
  return load(fen)?.isCheck() ?? false
}

export function isGameOver(fen: string): boolean {
  return load(fen)?.isGameOver() ?? false
}

const PIECE_VALUE: Record<string, number> = { p: 1, n: 3, b: 3, r: 5, q: 9, k: 0 }

export type MaterialDiff = {
  /** Pawns from White's view. */
  white: number
  /** From `me`'s view; same as white without `me`. */
  mine: number
  /** Counts per piece type I have more of. */
  byPiece: Record<string, number>
  /** Counts per piece type the opponent has more of; never shares a type with `byPiece`. */
  theirs: Record<string, number>
  /** Counted after the recaptures still due on the last move's square (`settledMaterialDiff`). */
  settled: boolean
}

/** Attacker order for an exchange: the cheapest piece takes first, the king last. */
const ATTACKER_ORDER: Record<string, number> = { p: 1, n: 3, b: 3, r: 5, q: 9, k: 100 }

/** The side to move's cheapest legal capture onto `square` (a pawn promotes to a queen), or null. */
function cheapestCapture(game: Chess, square: Square): Move | null {
  let best: Move | null = null
  for (const m of game.moves({ verbose: true })) {
    if (m.to !== square || !m.captured || m.isEnPassant() || (m.promotion && m.promotion !== 'q')) continue
    if (!best || ATTACKER_ORDER[m.piece] < ATTACKER_ORDER[best.piece]) best = m
  }
  return best
}

function captureValue(m: Move): number {
  return PIECE_VALUE[m.captured ?? 'p'] + (m.promotion ? PIECE_VALUE[m.promotion] - 1 : 0)
}

/** What the side to move wins by exchanging on `square` (static exchange, each side may stop), at least 0. */
function exchangeGain(game: Chess, square: Square): number {
  const m = cheapestCapture(game, square)
  if (!m) return 0
  game.move(m)
  const gain = captureValue(m) - exchangeGain(game, square)
  game.undo()
  return Math.max(0, gain)
}

/**
 * The position after the recaptures still due on the square where the last move captured, or null when there are
 * none: right after Nxd4 with Qxd4 to come, the material row would otherwise show a piece that is about to be taken back.
 */
function settledFen(beforeFen: string, lastUci: Uci, fen: string): string | null {
  const before = load(beforeFen)
  const game = load(fen)
  if (!before || !game || lastUci.length < 4) return null
  let last: Move
  try {
    last = before.move({ from: lastUci.slice(0, 2), to: lastUci.slice(2, 4), promotion: lastUci[4] })
  } catch {
    return null
  }
  const placement = (f: string) => f.split(' ').slice(0, 2).join(' ')
  if (!last.captured || placement(before.fen()) !== placement(game.fen())) return null
  const square = last.to
  let changed = false
  for (let m = cheapestCapture(game, square); m; m = cheapestCapture(game, square)) {
    game.move(m)
    if (captureValue(m) - exchangeGain(game, square) <= 0) {
      game.undo()
      break
    }
    changed = true
  }
  return changed ? game.fen() : null
}

/** `materialDiff` of the board after the move, counted after the recaptures still due on the move's square. */
export function settledMaterialDiff(fen: string, beforeFen: string | null, lastUci: Uci | null, me?: Color): MaterialDiff {
  const settled = beforeFen && lastUci ? settledFen(beforeFen, lastUci, fen) : null
  return settled ? { ...materialDiff(settled, me), settled: true } : materialDiff(fen, me)
}

/** Material difference for the display next to the board; independent of the fact sheet's `features.now.material`. */
export function materialDiff(fen: string, me?: Color): MaterialDiff {
  const game = load(fen)
  const byPiece: Record<string, number> = {}
  if (!game) return { white: 0, mine: 0, byPiece, theirs: {}, settled: false }
  let white = 0
  for (const row of game.board()) {
    for (const cell of row) {
      if (!cell) continue
      const v = PIECE_VALUE[cell.type] ?? 0
      const sign = cell.color === 'w' ? 1 : -1
      white += sign * v
      byPiece[cell.type] = (byPiece[cell.type] ?? 0) + sign
    }
  }
  const flip = me === 'black' ? -1 : 1
  const out: Record<string, number> = {}
  const theirs: Record<string, number> = {}
  for (const [k, v] of Object.entries(byPiece)) {
    const n = v * flip
    if (n > 0) out[k] = n
    else if (n < 0) theirs[k] = -n
  }
  return { white, mine: white * flip, byPiece: out, theirs, settled: false }
}

/** Mainline moves of a PGN body for the paste-import preview. */
export function pliesFromPgn(pgn: string): { san: San; uci: Uci; fen: string }[] {
  const game = new Chess()
  try {
    game.loadPgn(pgn)
  } catch {
    return []
  }
  const history = game.history({ verbose: true })
  return history.map((m) => ({ san: m.san, uci: uciOf(m), fen: m.after }))
}

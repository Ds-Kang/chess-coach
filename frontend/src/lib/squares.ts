/** Square names ('e4'). No dependencies — `board/coords.ts` (pure geometry) and `lib/chess.ts` share it. */

export const FILES = 'abcdefgh'
export const RANKS = '12345678'

/** Whether this looks like a square name such as 'e4'. Every value coming from outside goes through this. */
export function isSquareName(sq: unknown): sq is string {
  return typeof sq === 'string' && sq.length === 2 && FILES.includes(sq[0]) && RANKS.includes(sq[1])
}

/** A move in UCI form ('e2e4', 'e7e8q'). Shape only — legality needs a position (`lib/chess.ts`). */
export function isUciShape(value: string): boolean {
  return /^[a-h][1-8][a-h][1-8][qrbn]?$/.test(value)
}

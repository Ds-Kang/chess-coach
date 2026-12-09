/**
 * How many moves the eval graph covers (1..N; ply 0 is not a move). A game-ending last move has no engine lines, so it
 * counts as covered once any other point exists, or unjudged games could never reach "the whole game".
 */

type EvalCoverage = {
  covered: number
  total: number
  /** false when there are no moves. */
  complete: boolean
}

export function evalCoverage(
  points: readonly { ply: number }[],
  totalPlies: number,
  lastPlyTerminal = false,
): EvalCoverage {
  const total = Math.max(0, totalPlies)
  const seen = new Set<number>()
  for (const p of points) if (p.ply >= 1 && p.ply <= total) seen.add(p.ply)
  // With no points at all it is "no evaluation yet".
  if (lastPlyTerminal && seen.size > 0) seen.add(total)
  const covered = seen.size
  return { covered, total, complete: total > 0 && covered >= total }
}

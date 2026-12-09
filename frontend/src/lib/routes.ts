/** Paths of the app's screens, built in one place. */

/** The review screen of a game, optionally opened at a ply. */
export function reviewPath(gameId: string, ply?: number): string {
  const path = `/games/${encodeURIComponent(gameId)}`
  return ply === undefined ? path : `${path}?ply=${ply}`
}

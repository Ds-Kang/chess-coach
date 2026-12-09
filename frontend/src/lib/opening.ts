/** Opening names as the importers store them, shortened for one-line headers. */

/** The word that ends a family name in a name without a colon ("Caro Kann Defense", "Italian Game"). */
const FAMILY_END = /^(defen[cs]e|opening|game|gambit|attack|system)$/i
/** Kept after the family word: lichess treats "Queen's Gambit Declined" as its own family. */
const FAMILY_TAIL = /^(accepted|declined|refused)$/i

/**
 * The opening family: "Caro-Kann Defense: Advance Variation, Short Variation" gives "Caro-Kann Defense".
 *
 * Lichess names (the PGN `Opening` header and `shared/openings`) put the family before the first colon. Chess.com
 * names come from the ECO URL slug and have no colon ("Caro Kann Defense Advance Variation 3...Bf5"), so they are
 * cut after the first family word ("Defense", "Game", "Gambit" …), or before the move tokens when there is none.
 */
export function openingFamily(name: string | null | undefined): string {
  const full = (name ?? '').trim()
  const colon = full.indexOf(':')
  if (colon > 0) return full.slice(0, colon).trim()

  const tokens = full.split(/\s+/).filter(Boolean)
  const end = tokens.findIndex((token, i) => i > 0 && FAMILY_END.test(token))
  if (end > 0) {
    const tail = FAMILY_TAIL.test(tokens[end + 1] ?? '') ? 1 : 0
    return tokens.slice(0, end + 1 + tail).join(' ')
  }
  const moves = tokens.findIndex((token) => /\d/.test(token))
  return moves > 0 ? tokens.slice(0, moves).join(' ') : full
}

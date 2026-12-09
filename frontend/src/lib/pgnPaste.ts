/**
 * PGN paste preview: strip leading text, split games, read the first game (the only one the server imports).
 * The line rules mirror `importers/pgn_paste.py` and python-chess; `backend/tests/test_pgn_paste_parity.py` runs this file.
 */

import { pliesFromPgn } from './chess'

const SAN_TOKEN =
  /^(?:[NBRQK]?[a-h]?[1-8]?[-x]?[a-h][1-8](?:=?[NBRQ])?|[PNBRQK]?@[a-h][1-8]|[O0]-[O0](?:-[O0])?)$/
const MOVE_NUMBER = /^\d+\.+/
const MOVE_NUMBER_ONLY = /^\(*\d+\.+$/
const RESULT_TOKENS = new Set(['1-0', '0-1', '1/2-1/2'])
/** Byte order mark (U+FEFF), which Notepad puts at the start of the text. */
const BOM = String.fromCharCode(0xfeff)

type PgnLineKind = 'blank' | 'prose' | 'pgn' | 'mixed'

function isPgnWord(word: string): boolean {
  const token = word
    .replace(/^\(+/, '')
    .replace(MOVE_NUMBER, '')
    .replace(/[+#!?.,;:)]+$/, '')
  return RESULT_TOKENS.has(token) || SAN_TOKEN.test(token)
}

const stripBom = (text: string) => (text.startsWith(BOM) ? text.slice(1) : text)

/**
 * `prose` has no PGN word (move or result mark), `pgn` starts with a tag, `{` or a PGN word, `mixed` starts with text
 * but contains PGN words. A word that is only a move number is skipped.
 */
export function pgnLineKind(line: string): PgnLineKind {
  const text = stripBom(line.trim()).trim()
  if (!text) return 'blank'
  if (text[0] === '[' || text[0] === '{') return 'pgn'
  const words = text.split(/\s+/)
  const hits = words.map(isPgnWord)
  if (!hits.some(Boolean) && !text.includes('{')) return 'prose'
  const firstIndex = words.findIndex((word) => !MOVE_NUMBER_ONLY.test(word))
  return firstIndex >= 0 && hits[firstIndex] ? 'pgn' : 'mixed'
}

const isBlank = (line: string) => line.trim() === ''
const splitLines = (text: string) => text.split(/\r\n|\r|\n/)

/**
 * The body with leading text stripped; same as the server's `_skip_leading_prose`.
 * 1. With no result mark before the first tag line (outside comments), cut at that tag line.
 * 2. Otherwise skip blank and `prose` lines and cut at the first `pgn` line; a `mixed` line first, or no `pgn` line,
 *    strips nothing, so real moves are never dropped.
 */
export function skipLeadingProse(text: string): string {
  const body = stripBom(text.trim()).trim()
  const lines = splitLines(body)
  const cut = tagCut(lines)
  if (cut !== null) return cut === 0 ? body : lines.slice(cut).join('\n').trim()
  for (let i = 0; i < lines.length; i += 1) {
    const kind = pgnLineKind(lines[i])
    if (kind === 'pgn') return i === 0 ? body : lines.slice(i).join('\n').trim()
    if (kind === 'mixed') return body
  }
  return body
}

/** Index of the first tag line outside comments; null if a result mark comes first or there is no tag. A leading `*` followed by text is a bullet. */
function tagCut(lines: readonly string[]): number | null {
  let inComment = false
  for (let i = 0; i < lines.length; i += 1) {
    if (!inComment && stripBom(lines[i].trim()).trim().startsWith('[')) return i
    const [outside, open] = outsideComments(lines[i], inComment)
    inComment = open
    const words = outside.split(/\s+/).filter(Boolean)
    for (let k = 0; k < words.length; k += 1) {
      if (RESULT_TOKENS.has(words[k].replace(/[.,;:!?)]+$/, ''))) return null
      if (words[k] === '*' && !(k === 0 && words.length > 1)) return null
    }
  }
  return null
}

/** The text of a line outside comments (`{…}`, and `;` to end of line), and whether a `{` comment is still open. */
function outsideComments(line: string, open: boolean): [string, boolean] {
  let inComment = open
  let outside = ''
  for (const ch of line) {
    if (inComment) {
      if (ch === '}') {
        inComment = false
        outside += ' '
      }
    } else if (ch === '{') {
      inComment = true
      outside += ' '
    } else if (ch === ';') {
      break
    } else {
      outside += ch
    }
  }
  return [outside, inComment]
}

/** Whether a `{…}` comment is still open at the end of the line; braces after `;` are not counted. */
function commentOpenAfter(line: string, open: boolean): boolean {
  return outsideComments(line, open)[1]
}

/** A tag line or a PGN word outside comments; same as the server's `not_pgn` rule (`_MainlineErrorBuilder.saw_pgn`). */
function hasGameToken(lines: readonly string[]): boolean {
  let inComment = false
  for (const line of lines) {
    if (!inComment && line.startsWith('[')) return true
    const [outside, open] = outsideComments(line, inComment)
    inComment = open
    if (outside.split(/\s+/).some(isPgnWord)) return true
  }
  return false
}

/**
 * Pasted text → the text of each game. Later chunks count only with a `pgn` line (a closing remark is not a game). If
 * the first chunk has no game token the server rejects it with `not_pgn`, so the result is empty.
 */
function splitPgnGames(text: string): string[] {
  const lines = splitLines(skipLeadingProse(text))
  const games: string[] = []
  let chunks = 0
  let i = 0
  while (i < lines.length) {
    while (i < lines.length && isBlank(lines[i])) i += 1
    if (i >= lines.length) break
    const start = i
    lines[start] = stripBom(lines[start])
    // Tags: one blank line between them, or before the movetext, stays in the same game. `%`/`;` lines are skipped as
    // in python-chess (chess.js cannot read `%` lines).
    const kept: string[] = []
    while (i < lines.length) {
      if (lines[i].startsWith('%') || lines[i].startsWith(';')) {
        i += 1
      } else if (lines[i].startsWith('[')) {
        kept.push(lines[i])
        i += 1
      } else if (isBlank(lines[i]) && i > start && i + 1 < lines.length && !isBlank(lines[i + 1])) {
        kept.push(lines[i])
        i += 1
      } else {
        break
      }
    }
    // Movetext: ends at a blank line outside comments.
    let inComment = false
    while (i < lines.length && (inComment || !isBlank(lines[i]))) {
      // Outside comments python-chess skips a `%` line entirely, including any `{` in it.
      if (inComment || !lines[i].startsWith('%')) {
        inComment = commentOpenAfter(lines[i], inComment)
        kept.push(lines[i])
      }
      i += 1
    }
    const kinds = kept.map(pgnLineKind)
    const first = chunks === 0
    chunks += 1
    const hasToken = hasGameToken(kept)
    // The server rejects a first chunk of only text and comments, and the later games with it.
    if (first && !hasToken) return []
    if (hasToken && (kinds.includes('pgn') || (first && kinds.includes('mixed')))) {
      games.push(kept.join('\n'))
    }
  }
  return games
}

type PgnPastePreview = {
  /** Games recognised; 2 or more shows "only the first game is imported". */
  games: number
  /** Mainline plies of the first game; 0 if unreadable. */
  plies: number
  /** Final position of the first game; null if unreadable. */
  fen: string | null
}

export function pgnPastePreview(text: string): PgnPastePreview {
  const games = splitPgnGames(text)
  const plies = games.length > 0 ? pliesFromPgn(games[0]) : []
  return {
    games: games.length,
    plies: plies.length,
    fen: plies.length > 0 ? plies[plies.length - 1].fen : null,
  }
}

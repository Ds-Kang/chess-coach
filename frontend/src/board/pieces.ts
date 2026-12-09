/**
 * Piece SVGs. The react-chessboard dependency is confined to `Board.tsx` and this file.
 *
 * It reuses react-chessboard v5's public `defaultPieces` (each a single `<svg>` with `viewBox="0 0 45 45"`) so the same
 * images are not drawn twice, and falls back to a circle with a letter if one is missing, rather than leaving empty
 * squares on mini boards. The `.ts` extension means no JSX; elements are built with `createElement`.
 *
 * Never write Unicode chess characters (U+2654-U+265F) to the console or logs: the Windows console is cp949 and gives
 * a `UnicodeEncodeError` or garbled text.
 */

import { createElement, type CSSProperties, type ReactElement } from 'react'
import { defaultPieces } from 'react-chessboard'

import { FILES } from '../lib/squares'

/** Side length of react-chessboard's piece SVG coordinate system. */
const PIECE_BOX = 45

const PIECE_KEYS = [
  'wP',
  'wN',
  'wB',
  'wR',
  'wQ',
  'wK',
  'bP',
  'bN',
  'bB',
  'bR',
  'bQ',
  'bK',
] as const
type PieceKey = (typeof PIECE_KEYS)[number]

/** Promotion candidates, also the on-screen order (the queen is nearest the destination square). */
export const PROMOTION_PIECES = ['q', 'r', 'b', 'n'] as const
export type PromotionPiece = (typeof PROMOTION_PIECES)[number]

/** Letters for the fallback shapes, used instead of chess characters (cp949-safe). */
const PIECE_LETTER: Record<string, string> = {
  p: 'P',
  n: 'N',
  b: 'B',
  r: 'R',
  q: 'Q',
  k: 'K',
}

const KEY_SET = new Set<string>(PIECE_KEYS)

/** FEN placement character ('P' / 'p') to 'wP' / 'bP'; null otherwise. */
function pieceKeyOf(fenChar: string): PieceKey | null {
  if (typeof fenChar !== 'string' || fenChar.length !== 1) return null
  const upper = fenChar.toUpperCase()
  if (!'PNBRQK'.includes(upper)) return null
  const key = (fenChar === upper ? 'w' : 'b') + upper
  return KEY_SET.has(key) ? (key as PieceKey) : null
}

/** 'wN' to 'n'. */
function pieceTypeOf(key: PieceKey | string): string {
  return typeof key === 'string' && key.length === 2 ? key[1].toLowerCase() : ''
}

function pieceColorOf(key: PieceKey | string): 'white' | 'black' {
  return typeof key === 'string' && key[0] === 'b' ? 'black' : 'white'
}

type PlacedPiece = { square: string; piece: PieceKey }

/** FEN placement field to a piece per square. A broken FEN returns what was read so far, so the screen does not crash. */
export function piecesFromFen(fen: string): PlacedPiece[] {
  const out: PlacedPiece[] = []
  if (typeof fen !== 'string') return out
  const placement = fen.trim().split(/\s+/)[0]
  if (!placement) return out

  const rows = placement.split('/')
  for (let i = 0; i < rows.length && i < 8; i += 1) {
    const rank = 8 - i
    let file = 0
    for (const ch of rows[i]) {
      if (file > 7) break
      if (ch >= '1' && ch <= '8') {
        file += ch.charCodeAt(0) - 48
        continue
      }
      const key = pieceKeyOf(ch)
      if (key) {
        out.push({ square: FILES[file] + String(rank), piece: key })
        file += 1
      }
    }
  }
  return out
}

type PieceRenderer = (props?: {
  fill?: string
  square?: string
  svgStyle?: CSSProperties
}) => ReactElement

const RENDERERS = defaultPieces as unknown as Record<string, PieceRenderer | undefined>

/** A circle with one letter in a 45x45 coordinate system, used only when `defaultPieces` is unavailable. */
function fallbackPiece(key: PieceKey | string): ReactElement {
  const white = pieceColorOf(key) === 'white'
  const letter = PIECE_LETTER[pieceTypeOf(key)] ?? '?'
  return createElement(
    'svg',
    {
      xmlns: 'http://www.w3.org/2000/svg',
      viewBox: `0 0 ${PIECE_BOX} ${PIECE_BOX}`,
      width: '100%',
      height: '100%',
    },
    createElement('circle', {
      key: 'disc',
      cx: 22.5,
      cy: 22.5,
      r: 15,
      fill: white ? '#ffffff' : '#111111',
      stroke: '#000000',
      strokeWidth: 1.5,
    }),
    createElement(
      'text',
      {
        key: 'letter',
        x: 22.5,
        y: 23,
        textAnchor: 'middle',
        dominantBaseline: 'central',
        fontSize: 18,
        fontWeight: 700,
        fill: white ? '#111111' : '#ffffff',
        fontFamily: 'system-ui, sans-serif',
      },
      letter,
    ),
  )
}

/** One piece as an `<svg>` filling 100% of its container, so it can go straight into HTML (the promotion dialog). */
export function pieceNode(key: PieceKey | string): ReactElement {
  const render = RENDERERS[key]
  if (typeof render === 'function') {
    try {
      return render()
    } catch {
      return fallbackPiece(key)
    }
  }
  return fallbackPiece(key)
}

/**
 * One piece inside the board coordinate system (square side = 1.0), used by the mini board. The outer `<svg>` scales
 * `viewBox="0 0 45 45"` to `size x size` and the inner piece `<svg>` (100% wide and high) fills it.
 *
 * @param x top-left x of the square (board units)
 * @param y top-left y of the square (board units)
 */
export function pieceGlyph(
  key: PieceKey | string,
  x: number,
  y: number,
  size = 1,
  reactKey?: string,
): ReactElement {
  return createElement(
    'svg',
    {
      key: reactKey,
      x,
      y,
      width: size,
      height: size,
      viewBox: `0 0 ${PIECE_BOX} ${PIECE_BOX}`,
      overflow: 'visible',
    },
    pieceNode(key),
  )
}

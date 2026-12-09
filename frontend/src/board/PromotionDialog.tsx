/**
 * Choosing the promotion piece; react-chessboard v5 has no promotion UI. `lib/chess.ts`'s `moveFrom()` returns null
 * for a promotion without a piece instead of defaulting to a queen, which is the signal to open this dialog.
 *
 * A 4-square vertical stack is positioned absolutely over the target square, growing downwards near the top of the
 * board and upwards near the bottom so it never leaves the board. Each square is at least 56px to be tappable by
 * finger.
 */

import { useCallback, useEffect, useRef, type CSSProperties, type KeyboardEvent } from 'react'

import { m } from '../i18n'
import type { Color, Sq, Uci } from '../types'
import { squareColumn, squareRow } from './coords'
import { pieceNode, PROMOTION_PIECES, type PromotionPiece } from './pieces'

type PromotionDialogProps = {
  from: Sq
  to: Sq
  /** Black at the bottom (`orientation === 'black'`). */
  flip?: boolean
  /** The chosen piece. `uci` is already built as `from + to + piece`. */
  onSelect: (piece: PromotionPiece, uci: Uci) => void
  onCancel: () => void
}

/** One cell = 12.5% of the board. */
const CELL_PCT = 12.5
/** Minimum size of one cell in px (touch target). */
const MIN_TOUCH = 56

export function PromotionDialog({
  from,
  to,
  flip = false,
  onSelect,
  onCancel,
}: PromotionDialogProps) {
  const buttons = useRef<(HTMLButtonElement | null)[]>([])
  const cancelRef = useRef<HTMLButtonElement | null>(null)

  // Focus moves to the first piece on open and back on close (the aria-modal contract).
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    buttons.current[0]?.focus()
    return () => {
      if (previous?.isConnected) previous.focus()
    }
  }, [])

  const col = squareColumn(to, flip)
  const row = squareRow(to, flip)
  // The promoting side, from the destination rank (rank 8 = White).
  const side: Color = to[1] === '8' ? 'white' : 'black'

  const handleKeyDown = useCallback(
    (e: KeyboardEvent<HTMLDivElement>) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        e.stopPropagation()
        onCancel()
        return
      }
      // Focus trap: Tab cycles within cancel and the 4 pieces, not the buttons behind the board.
      if (e.key === 'Tab') {
        e.preventDefault()
        const ring = [cancelRef.current, ...buttons.current].filter(
          (b): b is HTMLButtonElement => b !== null,
        )
        const at = ring.findIndex((b) => b === document.activeElement)
        const step = e.shiftKey ? -1 : 1
        ring[(at + step + ring.length) % ring.length]?.focus()
        return
      }
      const delta = e.key === 'ArrowDown' || e.key === 'ArrowRight' ? 1 : e.key === 'ArrowUp' || e.key === 'ArrowLeft' ? -1 : 0
      if (delta === 0) return
      e.preventDefault()
      const list = buttons.current.filter((b): b is HTMLButtonElement => b !== null)
      const at = list.findIndex((b) => b === document.activeElement)
      const next = list[(at + delta + list.length) % list.length]
      next?.focus()
    },
    [onCancel],
  )

  if (col < 0 || row < 0) return null

  // Grows downwards in the top half of the board, upwards in the bottom half.
  const growDown = row <= 3

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={m.board.promotion.dialog(m.board.fromTo(from, to))}
      onKeyDown={handleKeyDown}
      style={{ position: 'absolute', inset: 0, zIndex: 40 }}
    >
      {/* Covers the whole board; clicking outside the pieces cancels. */}
      <button
        ref={cancelRef}
        type="button"
        aria-label={m.board.promotion.cancel}
        onClick={onCancel}
        style={{
          position: 'absolute',
          inset: 0,
          width: '100%',
          height: '100%',
          border: 'none',
          padding: 0,
          background: 'rgba(0, 0, 0, 0.42)',
          cursor: 'pointer',
        }}
      />

      {PROMOTION_PIECES.map((piece, i) => {
        const cellRow = growDown ? row + i : row - i
        const style: CSSProperties = {
          position: 'absolute',
          left: `${(col + 0.5) * CELL_PCT}%`,
          top: `${(cellRow + 0.5) * CELL_PCT}%`,
          transform: 'translate(-50%, -50%)',
          width: `${CELL_PCT}%`,
          height: `${CELL_PCT}%`,
          minWidth: MIN_TOUCH,
          minHeight: MIN_TOUCH,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: 2,
          border: '2px solid #000000',
          borderRadius: 6,
          background: '#FFFFFF',
          boxShadow: '0 2px 8px rgba(0, 0, 0, 0.45)',
          cursor: 'pointer',
        }
        const key = `${side === 'white' ? 'w' : 'b'}${piece.toUpperCase()}`
        const name = m.board.promotion.to(piece)
        return (
          <button
            key={piece}
            type="button"
            ref={(el) => {
              buttons.current[i] = el
            }}
            style={style}
            title={name}
            aria-label={name}
            onClick={() => onSelect(piece, `${from}${to}${piece}`)}
          >
            {pieceNode(key)}
          </button>
        )
      })}
    </div>
  )
}

/**
 * The main board. react-chessboard stays inside this file and `pieces.ts`; no `squareRenderer` (v5 then ignores
 * `squareStyles`) and no built-in `arrows` (no width or labels): `BoardOverlay` draws those. On a coarse pointer
 * dragging is off (tap-tap) and a horizontal swipe steps through moves. The FEN is never shown as text.
 */

import {
  memo,
  useCallback,
  useMemo,
  useRef,
  type ReactNode,
  type TouchEvent as ReactTouchEvent,
} from 'react'
import { Chessboard } from 'react-chessboard'

import {
  boardDestinations,
  occupiedSquares,
  pieceColorAt,
  resolveBoardMove,
  stuckReason,
  type BoardMoveResolution,
} from '../lib/chess'
import { UX_BUDGET } from '../lib/format'
import { useMediaQuery } from '../lib/hooks'
import { BOARD_COLORS } from '../lib/palette'
import { isSquareName } from '../lib/squares'
import type { Color, Sq, SquarePair, Uci } from '../types'
import BoardOverlay from './BoardOverlay'
import { emptyViz, interactionViz, mergeViz, vizSquareStyles, type VizSpec } from './viz'

export type IllegalMove = Extract<BoardMoveResolution, { kind: 'illegal' }>

type BoardProps = {
  fen: string
  orientation?: Color
  /** Without it, only interaction marks are drawn. */
  viz?: VizSpec | null
  interactive?: boolean
  /** A completed legal move as UCI; promotions arrive only once the piece is chosen. */
  onMove?: (uci: Uci) => void
  lastMove?: SquarePair | null
  selectedSquare?: Sq | null
  /** Selection changes only (`null` clears); clicks that complete a move go to `onMove`. */
  onSquareClick?: (square: Sq | null) => void
  /** Horizontal swipe; swiping left calls `onNext`. */
  onPrev?: () => void
  onNext?: () => void
  onPromotionNeeded?: (from: Sq, to: Sq) => void
  /** The position one move back; a move by the side not to move is played from there if legal (`resolveBoardMove`). */
  branchFen?: string | null
  /** A move that can't be played anywhere; drops always report it, tap-tap does not. */
  onIllegalMove?: (from: Sq, to: Sq, result: IllegalMove) => void
  /** A piece of the side to move with nowhere to go was tapped. */
  onStuckPiece?: (square: Sq, reason: 'over' | 'check' | 'pin') => void
  /** Rendered over the board inside `.board-frame`. */
  children?: ReactNode
}

const SWIPE_MIN_PX = 40
const SWIPE_RATIO = 1.5

export const Board = memo(function Board({
  fen,
  orientation = 'white',
  viz,
  interactive = true,
  onMove,
  lastMove,
  selectedSquare,
  onSquareClick,
  onPrev,
  onNext,
  onPromotionNeeded,
  branchFen = null,
  onIllegalMove,
  onStuckPiece,
  children,
}: BoardProps) {
  const coarse = useMediaQuery('(pointer: coarse)')
  // The animation time goes to react-chessboard from JS, so CSS cannot turn it off.
  const reduceMotion = useMediaQuery('(prefers-reduced-motion: reduce)')

  // For a piece of the side not to move, targets come from the position one move back (the move branches there).
  const legalTargets = useMemo(() => {
    if (!interactive || !selectedSquare) return []
    return boardDestinations(fen, branchFen, selectedSquare)
  }, [interactive, selectedSquare, fen, branchFen])

  const interaction = useMemo(
    () =>
      interactionViz({
        lastMove: lastMove ?? null,
        selected: selectedSquare ?? null,
        legalTargets,
      }),
    [lastMove, selectedSquare, legalTargets],
  )

  const merged = useMemo<VizSpec>(
    () => mergeViz(viz ?? emptyViz(), interaction.squares),
    [viz, interaction],
  )

  const squareStyles = useMemo(() => vizSquareStyles(merged), [merged])
  const occupied = useMemo(() => occupiedSquares(fen), [fen])

  const tryMove = useCallback(
    (from: Sq, to: Sq): 'move' | 'promotion' | IllegalMove => {
      const result = resolveBoardMove(fen, branchFen, from, to)
      if (result.kind === 'move') {
        onMove?.(result.uci)
        return 'move'
      }
      if (result.kind === 'promotion') {
        onPromotionNeeded?.(result.from, result.to)
        return 'promotion'
      }
      return result
    },
    [fen, branchFen, onMove, onPromotionNeeded],
  )

  const handleSquareClick = useCallback(
    ({ square }: { square: string }) => {
      if (!isSquareName(square)) return
      const there = pieceColorAt(fen, square)
      if (interactive && selectedSquare && selectedSquare !== square) {
        const result = tryMove(selectedSquare, square)
        if (typeof result === 'string') return
        if (!there) {
          onSquareClick?.(null)
          return
        }
        // Another piece that can't be captured: switch the selection to it.
      }
      onSquareClick?.(there ? square : null)
      // A newly selected piece with nowhere to go gets a reason; deselecting is quiet.
      if (interactive && there && square !== selectedSquare && onStuckPiece) {
        const reason = stuckReason(fen, square)
        if (reason) onStuckPiece(square, reason)
      }
    },
    [interactive, selectedSquare, tryMove, onSquareClick, onStuckPiece, fen],
  )

  const handlePieceDrop = useCallback(
    ({ sourceSquare, targetSquare }: { sourceSquare: string; targetSquare: string | null }) => {
      if (!interactive || !targetSquare) return false
      if (!isSquareName(sourceSquare) || !isSquareName(targetSquare)) return false
      if (sourceSquare === targetSquare) return false
      const result = tryMove(sourceSquare, targetSquare)
      // A promotion snaps back; the move completes when the dialog picks.
      if (typeof result === 'string') return result === 'move'
      // Never snap back silently.
      onIllegalMove?.(sourceSquare, targetSquare, result)
      return false
    },
    [interactive, tryMove, onIllegalMove],
  )

  const touchStart = useRef<{ x: number; y: number } | null>(null)

  const handleTouchStart = useCallback((e: ReactTouchEvent) => {
    if (e.touches.length !== 1) {
      touchStart.current = null
      return
    }
    touchStart.current = { x: e.touches[0].clientX, y: e.touches[0].clientY }
  }, [])

  const handleTouchEnd = useCallback(
    (e: ReactTouchEvent) => {
      const start = touchStart.current
      touchStart.current = null
      if (!start || e.changedTouches.length !== 1) return
      const dx = e.changedTouches[0].clientX - start.x
      const dy = e.changedTouches[0].clientY - start.y
      // No preventDefault: vertical gives way to scrolling.
      if (Math.abs(dx) <= SWIPE_MIN_PX || Math.abs(dx) <= SWIPE_RATIO * Math.abs(dy)) return
      if (dx < 0) onNext?.()
      else onPrev?.()
    },
    [onNext, onPrev],
  )

  const handleTouchCancel = useCallback(() => {
    touchStart.current = null
  }, [])

  const animationMs = reduceMotion ? 0 : UX_BUDGET.board_anim_ms

  return (
    <div
      className="board-frame"
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
      onTouchCancel={handleTouchCancel}
    >
      <Chessboard
        options={{
          id: 'main-board',
          position: fen,
          boardOrientation: orientation,
          squareStyles,
          darkSquareStyle: { backgroundColor: BOARD_COLORS.dark },
          lightSquareStyle: { backgroundColor: BOARD_COLORS.light },
          darkSquareNotationStyle: { color: BOARD_COLORS.light },
          lightSquareNotationStyle: { color: BOARD_COLORS.dark },
          showNotation: true,
          animationDurationInMs: animationMs,
          showAnimations: animationMs > 0,
          allowDragging: interactive && !coarse,
          allowDragOffBoard: false,
          // Right-click annotations only.
          allowDrawingArrows: true,
          onPieceDrop: handlePieceDrop,
          onSquareClick: handleSquareClick,
        }}
      />

      <BoardOverlay viz={merged} flip={orientation === 'black'} labels occupied={occupied} />

      {children}
    </div>
  )
})

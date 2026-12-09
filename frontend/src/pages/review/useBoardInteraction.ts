/** What the review board does on clicks, drags, line playback, hovers and pushed fact sheets. Stable callbacks. */

import { useCallback, type Dispatch, type SetStateAction } from 'react'

import type { IllegalMove } from '@/board/Board'
import type { LinePlayMoves } from '@/board/LineStrip'
import type { BoardView } from '@/board/viz'

import { isCheck, isLegalUci, legalMoves, moveSan, sideToMove } from '../../lib/chess'
import { moveLabel } from '../../lib/format'
import { matchesMedia } from '../../lib/hooks'
import type { FactHover } from '../../panels/FactPanel'
import type { MoveHover } from '../../panels/MoveList'
import { useGameStore, type NodeId } from '../../store/gameStore'
import { useUiStore } from '../../store/uiStore'
import type { FactSheet } from '../../types'
import { branchedNote, illegalMoveNote, stuckPieceNote } from './moveFeedback'
import type { PushedSheet } from './useNodeFactSheet'
import type { useNodeScoped } from './useNodeScoped'

type Scoped = ReturnType<typeof useNodeScoped>

export function useBoardInteraction({
  currentId,
  viewNow,
  steps,
  lineKeyNow,
  sceneView,
  sceneFen,
  hasParent,
  scoped,
  setPushedSheet,
  returnToGame,
  clearSelection,
}: {
  currentId: NodeId
  viewNow: BoardView
  /** Moves in the explained line (the step bar's length). */
  steps: number
  lineKeyNow: string
  sceneView: BoardView
  sceneFen: string
  /** The current node is not the root. */
  hasParent: boolean
  scoped: Pick<Scoped, 'setBoardView' | 'setWalk' | 'setPreview' | 'setNotice' | 'setMoveHover' | 'setFactHover'>
  setPushedSheet: Dispatch<SetStateAction<PushedSheet | null>>
  returnToGame: () => void
  clearSelection: () => void
}) {
  const { setBoardView, setWalk, setPreview, setNotice, setMoveHover, setFactHover } = scoped
  const setView = useCallback(
    (view: BoardView) => {
      setBoardView({ nodeId: currentId, view })
      setWalk(null)
      setPreview(null)
      // The selection and notice belong to one board, and a different view is a different position.
      useUiStore.getState().clearSelection()
      setNotice(null)
    },
    [currentId, setBoardView, setWalk, setPreview, setNotice],
  )
  const setStep = useCallback(
    (step: number) =>
      setWalk({ nodeId: currentId, view: viewNow, step: Math.max(0, Math.min(step, steps)), lineKey: lineKeyNow }),
    [currentId, viewNow, steps, lineKeyNow, setWalk],
  )

  /** SAN chip in an answer: the coach speaks about the position before the move, so play it from the parent node (the root in place). */
  const handlePlaySan = useCallback(
    (san: string) => {
      const state = useGameStore.getState()
      const node = state.nodes[state.currentId]
      const baseId = node?.parent ?? state.currentId
      const base = state.nodes[baseId]
      if (!base) return
      const applied = moveSan(base.fen, san)
      if (!applied) return
      state.goTo(baseId)
      useGameStore.getState().playMove(applied.uci)
    },
    [],
  )

  // The board is memoised: callbacks must be stable or every depth event and hover redraws it.
  const handleSquareClick = useCallback((square: string | null) => {
    const ui = useUiStore.getState()
    ui.selectSquare(square === null || square === ui.selectedSquare ? null : square)
  }, [])
  /**
   * A move on the board, same order as `resolveBoardMove`. Before-move board: played from the parent (an "instead"
   * variation). After-move board: from the current node, or from the parent with a note if only legal there.
   */
  const handleBoardMove = useCallback(
    (uci: string) => {
      const state = useGameStore.getState()
      const node = state.nodes[state.currentId]
      if (!node) return
      const parent = node.parent ? state.nodes[node.parent] : undefined
      let baseId = state.currentId
      let auto = false
      if (sceneView === 'before' && parent) {
        baseId = parent.id
      } else if (!isLegalUci(node.fen, uci) && parent && isLegalUci(parent.fen, uci)) {
        baseId = parent.id
        auto = true
      }
      if (baseId !== state.currentId) state.goTo(baseId)
      const newId = useGameStore.getState().playMove(uci)
      clearSelection()
      // Replaying the game's own move lands on the same node; switch to the after-move board so something visibly happens.
      if (sceneView === 'before' && newId === node.id) {
        setBoardView({ nodeId: node.id, view: 'after' })
        setWalk(null)
      }
      if (!auto || newId === null) return
      // The board jumped back one move; say so at the new spot.
      const after = useGameStore.getState()
      const played = after.nodes[newId]
      if (!played || played.isMainline) return
      const offset = after.plyOffset
      setNotice({
        nodeId: newId,
        text: branchedNote(moveLabel(played.ply + offset, played.san), moveLabel(node.ply + offset, node.san)),
        seq: Date.now(),
      })
    },
    [sceneView, clearSelection, setBoardView, setWalk, setNotice],
  )
  /** A move that cannot be played anywhere: a one-line reason, so the piece does not snap back silently. */
  const handleIllegalMove = useCallback(
    (_from: string, _to: string, result: IllegalMove) => {
      clearSelection()
      const text = illegalMoveNote(result, {
        turn: sideToMove(sceneFen),
        view: sceneView,
        hasParent,
        inCheck: isCheck(sceneFen),
        // Only a fact about this board (mate, stalemate); the game's end, claimed draws included, is `resultNow`.
        gameOver: legalMoves(sceneFen).length === 0,
      })
      if (text) setNotice({ nodeId: currentId, text, seq: Date.now() })
    },
    [clearSelection, sceneFen, sceneView, hasParent, currentId, setNotice],
  )
  /** [Back to the game]: the mainline move the variation replaced, in the after-move view (a stored "before" would open the position before it). */
  const handleReturnToGame = useCallback(() => {
    returnToGame()
    setBoardView(null)
    setWalk(null)
    setPreview(null)
    setNotice(null)
  }, [returnToGame, setBoardView, setWalk, setPreview, setNotice])
  const handleStuckPiece = useCallback(
    (_square: string, reason: 'over' | 'check' | 'pin') =>
      setNotice({ nodeId: currentId, text: stuckPieceNote(reason), seq: Date.now() }),
    [currentId, setNotice],
  )
  const handlePlayLine = useCallback(
    (fen: string | null, step: number, moves?: LinePlayMoves) => {
      setPreview(fen ? { nodeId: currentId, fen, prev: moves?.prev ?? null, next: moves?.next ?? null } : null)
      // On phones the card sits below the board, so scroll the board into view.
      if (fen && step === 0) revealBoard()
    },
    [currentId, setPreview],
  )
  /** Steps one move; true if it moved, so press-and-hold repeat stops at the end. */
  const stepGame = useCallback((dir: 1 | -1): boolean => {
    const state = useGameStore.getState()
    // No stepping while choosing a promotion, as with the keyboard (`lib/boardKeys.ts`).
    if (useUiStore.getState().pendingPromotion) return false
    const before = state.currentId
    if (dir > 0) state.next()
    else state.prev()
    return useGameStore.getState().currentId !== before
  }, [])
  const stepPrev = useCallback(() => stepGame(-1), [stepGame])
  const stepNext = useCallback(() => stepGame(1), [stepGame])
  const handleMoveHover = useCallback(
    (hover: MoveHover) => setMoveHover(hover ? { nodeId: currentId, hover } : null),
    [currentId, setMoveHover],
  )
  const handleFactHover = useCallback(
    (hover: FactHover) => setFactHover(hover ? { nodeId: currentId, hover } : null),
    [currentId, setFactHover],
  )
  const handlePushedSheet = useCallback((sheet: FactSheet, ply: number, line: string) => {
    setPushedSheet({ ply, line, sheet })
    // An "X instead?" move belongs to the before-move position: set that view on the sheet's node (not the current one,
    // if the user moved on while waiting).
    if (sheet.counterfactual) {
      const nodeId = useGameStore.getState().nodeOfFactTarget(ply, line)
      if (nodeId === null) return
      setBoardView({ nodeId, view: 'before' })
      setWalk((w) => (w && w.nodeId === nodeId ? null : w))
    }
  }, [setBoardView, setWalk, setPushedSheet])

  return {
    setView,
    setStep,
    handlePlaySan,
    handleSquareClick,
    handleBoardMove,
    handleIllegalMove,
    handleReturnToGame,
    handleStuckPiece,
    handlePlayLine,
    stepPrev,
    stepNext,
    handleMoveHover,
    handleFactHover,
    handlePushedSheet,
  }
}

/** Scrolls the main board into view if less than half of it is visible (the pinned phone board is left alone). */
function revealBoard(): void {
  const board = document.querySelector('.board-notice-anchor .board-frame')
  if (!(board instanceof HTMLElement)) return
  const r = board.getBoundingClientRect()
  const header = document.querySelector('.app-header')?.getBoundingClientRect().bottom ?? 0
  const visible = Math.min(r.bottom, window.innerHeight) - Math.max(r.top, header)
  if (r.height <= 0 || visible >= r.height * 0.5) return
  const reduce = matchesMedia('(prefers-reduced-motion: reduce)')
  board.scrollIntoView({ block: 'start', behavior: reduce ? 'auto' : 'smooth' })
}

/**
 * Review state of one node (board view, line step, playback, hovers, notice). Each carries a `nodeId` and is read only
 * while it matches the current node, so it vanishes in the same frame the move changes (an effect would be a frame late).
 */

import { useCallback, useEffect, useState } from 'react'

import type { LinePlayMoves } from '@/board/LineStrip'
import type { BoardView } from '@/board/viz'

import type { FactHover } from '../../panels/FactPanel'
import type { MoveHover } from '../../panels/MoveList'
import { useGameStore, type NodeId } from '../../store/gameStore'

export function useNodeScoped(currentId: NodeId) {
  // Hovers carry a `nodeId` too: stepping removes the row without a mouseleave.
  const [moveHover, setMoveHover] = useState<{ nodeId: NodeId; hover: MoveHover } | null>(null)
  const [factHover, setFactHover] = useState<{ nodeId: NodeId; hover: FactHover } | null>(null)
  /** The position shown during line-strip playback, with that scene's previous and next move. */
  const [preview, setPreview] = useState<
    ({ nodeId: NodeId; fen: string } & LinePlayMoves) | null
  >(null)
  const [boardView, setBoardView] = useState<{ nodeId: NodeId; view: BoardView } | null>(null)
  const [walk, setWalk] = useState<{ nodeId: NodeId; view: BoardView; step: number; lineKey: string } | null>(
    null,
  )
  /** `seq` restarts the timer when the same text shows again. */
  const [notice, setNotice] = useState<{ nodeId: NodeId; text: string; seq: number } | null>(null)

  const previewNow = preview && preview.nodeId === currentId ? preview : null
  const viewNow: BoardView = boardView && boardView.nodeId === currentId ? boardView.view : 'after'
  const walkNow = walk && walk.nodeId === currentId && walk.view === viewNow ? walk : null
  const noticeNow = notice && notice.nodeId === currentId ? notice : null
  const factHoverNow = factHover && factHover.nodeId === currentId ? factHover.hover : null
  const moveHoverNow = moveHover && moveHover.nodeId === currentId ? moveHover.hover : null

  return {
    setMoveHover,
    setFactHover,
    setPreview,
    setBoardView,
    setWalk,
    notice,
    setNotice,
    previewNow,
    viewNow,
    walkNow,
    noticeNow,
    factHoverNow,
    moveHoverNow,
  }
}

type Notice = { nodeId: NodeId; text: string; seq: number } | null

/** The board notice's life: dropped when the move changes, gone after a few seconds. */
export function useNoticeLifetime(notice: Notice, setNotice: (update: (cur: Notice) => Notice) => void) {
  /** The notice sits below the board, or inside it at the bottom when that spot is off screen; measured once per `seq`. */
  const placeNotice = useCallback((el: HTMLSpanElement | null) => {
    const box = el?.parentElement
    if (!el || !box) return
    box.removeAttribute('data-inside')
    if (el.getBoundingClientRect().bottom > window.innerHeight) box.setAttribute('data-inside', 'true')
  }, [])

  // Drop on a move change; matching `nodeId` alone would revive it on returning within 4.5 s.
  useEffect(
    () =>
      useGameStore.subscribe((state, prev) => {
        if (state.currentId === prev.currentId) return
        setNotice((cur) => (cur && cur.nodeId === state.currentId ? cur : null))
      }),
    [setNotice],
  )

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice((cur) => (cur && cur.seq === notice.seq ? null : cur)), 4500)
    return () => window.clearTimeout(timer)
  }, [notice, setNotice])

  return placeNotice
}

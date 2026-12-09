/**
 * The move panel: a `strip` of mini-board thumbnails (the primary way to pick a move is pictures) or a space-saving
 * `list`. The strip mounts only the current ply +-12 (a long game would mean over 100 mini boards).
 */

import { Fragment, useEffect, useMemo, useRef, type ReactNode } from 'react'

import { MiniBoard } from '@/board/MiniBoard'

import { m } from '../i18n'
import type { PieceKind } from '../i18n/schema'
import { uciSquares } from '../lib/chess'
import { formatDrop, fullMoves, judgementSpoken, moveLabel, moveNumberLabel } from '../lib/format'
import { recommendedOf } from '../lib/judgement'
import { isMistakeLabel, judgementsByPly, moverOf, theirsMove } from '../lib/mistakes'
import { judgementStyleOf } from '../lib/palette'
import {
  selectCurrentId,
  selectMainlineIds,
  selectMyColor,
  selectMyColorKnown,
  selectNodes,
  selectPlyOffset,
  mainlineOf,
  splitUciStable,
  useGameStore,
  type MoveNode,
  type NodeId,
} from '../store/gameStore'
import { selectOrientation, useUiStore } from '../store/uiStore'
import type { FactSheet, Judgement, San, Sq } from '../types'
import { JudgementBadge } from './JudgementBadge'
import { EmptyState } from '../ui/Feedback'
import { Panel } from '../ui/Panel'
import { Segmented } from '../ui/Segmented'

export type MoveListMode = 'strip' | 'list'

export type MoveHover = {
  from: Sq
  to: Sq
  san: San
  ply: number
} | null

type MoveListProps = {
  mode?: MoveListMode
  onModeChange?: (mode: MoveListMode) => void
  judgements: Judgement[]
  /** The current move's fact sheet: the note names its recommended move, as the card does. */
  factsheet?: FactSheet | null
  /** Draws the hovered move on the board; null on leave. Only next moves from the current position, else the arrow would leave an empty square. */
  onHoverMove?: (hover: MoveHover) => void
  /** Moves mounted on each side of the current ply in the strip. */
  radius?: number
}

/** White is the hollow glyph, Black the filled one: fill, not colour, carries the side. */
const PIECE_GLYPH: Record<string, { white: string; black: string; piece: PieceKind }> = {
  K: { white: '♔', black: '♚', piece: 'k' },
  Q: { white: '♕', black: '♛', piece: 'q' },
  R: { white: '♖', black: '♜', piece: 'r' },
  B: { white: '♗', black: '♝', piece: 'b' },
  N: { white: '♘', black: '♞', piece: 'n' },
  P: { white: '♙', black: '♟', piece: 'p' },
}

const say = m.review.moves

/** Castling counts as the king. */
function pieceOfSan(san: San): string {
  if (!san) return 'P'
  if (san.startsWith('O-O')) return 'K'
  const head = san[0]
  return 'KQRBN'.includes(head) ? head : 'P'
}

/**
 * Scrolls only `box` so `el` is visible (`scrollIntoView` would scroll the window and push the board off screen).
 * Centres horizontally (strip), minimally vertically (list); in a hidden tab the rects are 0 and it does nothing.
 */
function keepInView(box: HTMLElement, el: HTMLElement): void {
  const b = box.getBoundingClientRect()
  const e = el.getBoundingClientRect()
  if (box.scrollWidth > box.clientWidth) {
    box.scrollLeft += e.left + e.width / 2 - (b.left + b.width / 2)
  }
  if (box.scrollHeight > box.clientHeight) {
    if (e.top < b.top) box.scrollTop -= b.top - e.top
    else if (e.bottom > b.bottom) box.scrollTop += e.bottom - b.bottom
  }
}

export function MoveList({
  mode = 'strip',
  onModeChange,
  judgements,
  factsheet = null,
  onHoverMove,
  radius = 12,
}: MoveListProps): ReactNode {
  const nodes = useGameStore(selectNodes)
  const mainlineIds = useGameStore(selectMainlineIds)
  const currentId = useGameStore(selectCurrentId)
  const myColor = useGameStore(selectMyColor)
  const myColorKnown = useGameStore(selectMyColorKnown)
  /** Numbers and colours count from the absolute ply (`node.ply + plyOffset`), for `[FEN]` games. */
  const plyOffset = useGameStore(selectPlyOffset)
  const goTo = useGameStore((s) => s.goTo)
  const rootId = useGameStore((s) => s.rootId)
  const orientation = useUiStore(selectOrientation)

  const currentPly = nodes[currentId]?.ply ?? 0

  const theirsOf = (ply: number): string | undefined => theirsMove(ply, plyOffset, myColor, myColorKnown)

  const judgementByPly = useMemo(() => judgementsByPly(judgements), [judgements])

  const mainline: MoveNode[] = useMemo(() => mainlineOf(nodes, mainlineIds), [nodes, mainlineIds])

  // Keeps the current move in view; a callback ref takes the element from either mode.
  const activeRef = useRef<HTMLElement | null>(null)
  const scrollRef = useRef<HTMLDivElement | null>(null)
  const setActive = (el: HTMLElement | null) => {
    activeRef.current = el
  }
  // A move judged inaccuracy or worse gets one line under its row: label · drop · the card's recommended move. Until
  // this move's sheet is in, the judging search's top move stands in unless it is the move played.
  const currentJudgement = judgementByPly.get(currentPly)
  const sheetHere = factsheet?.context?.ply === currentPly ? factsheet : null
  const bestSan = sheetHere
    ? (recommendedOf(sheetHere.engine)?.san ?? null)
    : currentJudgement?.best_san && currentJudgement.best_san !== nodes[currentId]?.san
      ? currentJudgement.best_san
      : null
  const currentNote =
    nodes[currentId] && mainlineIds.includes(currentId) && isMistakeLabel(currentJudgement?.label)
      ? [judgementStyleOf(currentJudgement).name, formatDrop(currentJudgement?.drop), bestSan ? say.best(bestSan) : null]
          .filter(Boolean)
          .join(' · ')
      : null

  const noteRef = useRef<HTMLElement | null>(null)
  useEffect(() => {
    const box = scrollRef.current
    const el = activeRef.current
    if (!box || !el) return
    // The note first, then the move: when both cannot fit, the move wins.
    if (noteRef.current) keepInView(box, noteRef.current)
    keepInView(box, el)
  }, [currentId, mode, currentNote])
  const hasMoves = mainline.length > 0
  // A hidden tab has zero rects, so align again when it opens and the box gets a size.
  useEffect(() => {
    const box = scrollRef.current
    if (!box || typeof ResizeObserver === 'undefined') return
    let wasHidden = box.clientWidth === 0
    const observer = new ResizeObserver(() => {
      const hidden = box.clientWidth === 0
      if (wasHidden && !hidden && activeRef.current) keepInView(box, activeRef.current)
      wasHidden = hidden
    })
    observer.observe(box)
    return () => observer.disconnect()
  }, [mode, hasMoves])

  const select = (id: NodeId) => {
    goTo(id)
    onHoverMove?.(null)
  }

  const hover = (node: MoveNode | null) => {
    if (!onHoverMove) return
    // Only the next move from the current spot is drawn (see `onHoverMove`).
    if (!node || node.parent !== currentId) {
      onHoverMove(null)
      return
    }
    const sq = uciSquares(node.uci)
    onHoverMove(sq ? { ...sq, san: node.san, ply: node.ply } : null)
  }

  const modeToggle = (
    <Segmented
      as="span"
      label={say.viewLabel}
      value={mode}
      onChange={(next) => onModeChange?.(next)}
      options={[
        { value: 'strip', label: say.view.strip },
        { value: 'list', label: say.view.list },
      ]}
    />
  )

  if (mainline.length === 0) {
    return (
      <Panel title={say.title} actions={modeToggle}>
        <EmptyState>{say.empty}</EmptyState>
      </Panel>
    )
  }

  if (mode === 'strip') {
    const lo = Math.max(0, currentPly - radius)
    const hi = Math.min(mainline.length, currentPly + radius)
    const visible = mainline.slice(lo, hi)
    const showStart = lo === 0

    return (
      <Panel title={say.title} actions={modeToggle}>
        <div className="panel-body">
          <div className="line-strip" ref={scrollRef}>
            {showStart ? (
              <button
                type="button"
                className="move-thumb"
                ref={currentPly === 0 ? setActive : undefined}
                aria-current={currentPly === 0 ? 'true' : undefined}
                aria-label={m.review.page.startPosition}
                onClick={() => select(rootId)}
              >
                <MiniBoard fen={nodes[rootId]?.fen ?? ''} orientation={orientation} caption={say.start} decorative />
              </button>
            ) : null}

            {visible.map((node) => {
              // A stable object per square pair, so the memoised mini-board does not redraw on every depth event.
              const sq = splitUciStable(node.uci) ?? null
              const judgement = judgementByPly.get(node.ply)
              const isCurrent = node.id === currentId
              const label = moveLabel(node.ply + plyOffset, node.san)
              const spoken = judgementSpoken(judgement, theirsOf(node.ply))
              return (
                <button
                  key={node.id}
                  type="button"
                  className="move-thumb"
                  ref={isCurrent ? setActive : undefined}
                  aria-current={isCurrent ? 'true' : undefined}
                  aria-label={spoken ? `${label} · ${spoken}` : label}
                  onClick={() => select(node.id)}
                  onMouseEnter={() => hover(node)}
                  onMouseLeave={() => hover(null)}
                  onFocus={() => hover(node)}
                  onBlur={() => hover(null)}
                >
                  <MiniBoard fen={node.fen} orientation={orientation} lastMove={sq} caption={label} decorative />
                  {judgement ? (
                    <span className="move-thumb-badge">
                      <JudgementBadge judgement={judgement} theirs={theirsOf(node.ply)} />
                    </span>
                  ) : null}
                </button>
              )
            })}
          </div>
          <p className="progress-label" style={{ marginTop: 'var(--sp-2)' }}>
            <span>
              {/* A `[FEN]` game shows only the starting move number and the count; "moves 40-42 / 3 total" confused. */}
              {plyOffset > 0
                ? say.fromMove(fullMoves(1, plyOffset) ?? 0, fullMoves(mainline.length) ?? 0)
                : say.range(fullMoves(lo + 1) ?? 0, fullMoves(hi) ?? 0, fullMoves(mainline.length) ?? 0)}
            </span>
            <span className="num">
              {myColorKnown ? say.myColor(m.format.color[myColor]) : say.notMine}
            </span>
          </p>
        </div>
      </Panel>
    )
  }

  const rows: { moveNo: number; white?: MoveNode; black?: MoveNode }[] = []
  for (const node of mainline) {
    const abs = node.ply + plyOffset
    const moveNo = Math.floor((abs + 1) / 2)
    const last = rows[rows.length - 1]
    const isWhite = abs % 2 === 1
    if (isWhite || !last || last.moveNo !== moveNo) {
      rows.push(isWhite ? { moveNo, white: node } : { moveNo, black: node })
    } else {
      last.black = node
    }
  }

  const cell = (node: MoveNode | undefined) => {
    if (!node) return <td />
    const piece = pieceOfSan(node.san)
    const side = moverOf(node.ply, plyOffset)
    const glyph = PIECE_GLYPH[piece] ?? PIECE_GLYPH.P
    const isCurrent = node.id === currentId
    return (
      <td>
        <button
          type="button"
          className="move-btn"
          aria-current={isCurrent ? 'true' : undefined}
          ref={isCurrent ? setActive : undefined}
          onClick={() => select(node.id)}
          onMouseEnter={() => hover(node)}
          onMouseLeave={() => hover(null)}
          onFocus={() => hover(node)}
          onBlur={() => hover(null)}
        >
          <span aria-hidden="true" className="move-btn-glyph">
            {side === 'white' ? glyph.white : glyph.black}
          </span>
          <span className="san">{node.san}</span>
          <span className="visually-hidden">
            {say.piece(side, glyph.piece)}
          </span>
          <JudgementBadge judgement={judgementByPly.get(node.ply)} theirs={theirsOf(node.ply)} />
        </button>
      </td>
    )
  }

  return (
    <Panel title={say.title} actions={modeToggle}>
      <div className="panel-body panel-scroll move-list-body" ref={scrollRef}>
        <table className="table move-table">
          <caption className="visually-hidden">
            {say.caption}
          </caption>
          <tbody>
            {rows.map((row) => {
              const note = [row.white, row.black].some((n) => n?.id === currentId) ? currentNote : null
              return (
                <Fragment key={row.moveNo}>
                  <tr>
                    <th scope="row" className="num">
                      {moveNumberLabel(row.moveNo * 2 - 1)}
                    </th>
                    {cell(row.white)}
                    {cell(row.black)}
                  </tr>
                  {note ? (
                    <tr className="move-note-row" ref={(el) => void (noteRef.current = el)}>
                      <td colSpan={3}>
                        <span className="move-note">{note}</span>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

export default MoveList

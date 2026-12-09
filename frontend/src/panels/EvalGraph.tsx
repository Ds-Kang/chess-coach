/**
 * The eval graph (inline SVG): click or drag to a ply. Gaps are grey dashes, never invented values. Coverage says
 * "evaluation", not "analysis" (the [Analyse] base pass). Markers are HTML dots over the SVG, since
 * `preserveAspectRatio="none"` squashes circles. One `role="slider"` overlay handles all interaction; keys call
 * `preventDefault` so the page shortcuts (`lib/boardKeys.ts`) do not also move.
 */

import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type FocusEvent,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
  type RefObject,
} from 'react'
import { createPortal } from 'react-dom'

import { MiniBoard, type MiniBoardBadge } from '../board/MiniBoard'
import { m } from '../i18n'
import { otherColor, uciSquares } from '../lib/chess'
import { evalCoverage } from '../lib/evalCoverage'
import { formatScore, judgementSpoken, scoreToRatio } from '../lib/format'
import { NARROW_SCREEN, useMediaQuery } from '../lib/hooks'
import { isMoveBy, judgementsByPly, moverOf, sideWords, theirsMove } from '../lib/mistakes'
import { placeAboveOrBelow } from '../lib/placement'
import { inkOn, judgementStyle, judgementStyleOf } from '../lib/palette'
import type { Color, Judgement } from '../types'
import { JudgementBadge } from './JudgementBadge'

export type EvalPoint = {
  ply: number
  /** Pawns from my side; +-10 for mate. */
  score: number
  /** Positive = I deliver it, 0 = mate on the board. */
  mate?: number | null
}

type EvalGraphProps = {
  /** Plies of the whole main line (the x axis). */
  totalPlies: number
  /** Only evaluated plies; may be empty. */
  points: EvalPoint[]
  /** The game ended with the last move; that spot counts as covered without a point (`evalCoverage`). */
  lastPlyTerminal?: boolean
  judgements: Judgement[]
  currentPly: number
  onSelectPly: (ply: number) => void
  height?: number
  /** `gameStore.plyOffset`, so `[FEN]` games are numbered like "20...". */
  plyOffset?: number
  /** Colour of "my" moves; their markers are filled. */
  mineColor?: Color
  /** If false the wording is "White/Black" instead of "my/opponent". */
  mineKnown?: boolean
  /** Main-line moves (index = ply - 1): post-move FEN + move, for the hover/focus preview board. */
  plies?: readonly PreviewPly[]
  /** Preview of move 0; without it that board slot stays empty. */
  startFen?: string
  /** Preview board orientation (same as the main board). */
  orientation?: Color
}

type PreviewPly = { fen_after: string; uci: string; san: string }

const VIEW_W = 1000
/** Snap distance (px) to a marker on press, from the edge of the drawn dot. Dots are wider than a move's slot (2-4px), so unsnapped presses hit a neighbour. */
const SNAP_PX = 3
const SNAP_TOUCH_PX = 8
/** A mouse or pen must move more than this to drag. */
const MOUSE_DRAG_PX = 2
/** A finger moving this far sideways is a drag; before that, tap vs scroll is unknown (`touch-action: pan-y`). */
const TOUCH_DRAG_PX = 6

const KEY_STEP: Record<string, number> = {
  ArrowLeft: -1,
  ArrowDown: -1,
  ArrowRight: 1,
  ArrowUp: 1,
  PageDown: -10,
  PageUp: 10,
}

export function EvalGraph({
  totalPlies,
  points,
  judgements,
  currentPly,
  onSelectPly,
  height = 104,
  plyOffset = 0,
  mineColor = 'white',
  mineKnown = true,
  lastPlyTerminal = false,
  plies,
  startFen,
  orientation = 'white',
}: EvalGraphProps): ReactNode {
  const words = sideWords(mineKnown, mineColor)
  const say = m.review.graph
  const aheadUp = say.ahead[mineKnown ? 'me' : mineColor]
  const aheadDown = say.ahead[mineKnown ? 'opponent' : otherColor(mineColor)]
  const span = Math.max(1, totalPlies)
  const descId = useId()
  const plotRef = useRef<HTMLDivElement | null>(null)
  /** The band (border included) the preview box must not cover. */
  const boxRef = useRef<HTMLDivElement | null>(null)

  const x = (ply: number) => (ply / span) * VIEW_W
  const y = (score: number) => height - scoreToRatio(score) * height

  const byPly = useMemo(() => {
    const map = new Map<number, EvalPoint>()
    for (const p of points) map.set(p.ply, p)
    return map
  }, [points])

  /** Unbroken runs; a gap starts a new run instead of a straight fill. */
  const segments = useMemo(() => {
    const sorted = [...points].sort((a, b) => a.ply - b.ply)
    const out: EvalPoint[][] = []
    let run: EvalPoint[] = []
    let prev = Number.NaN
    for (const p of sorted) {
      if (run.length > 0 && p.ply !== prev + 1) {
        out.push(run)
        run = []
      }
      run.push(p)
      prev = p.ply
    }
    if (run.length > 0) out.push(run)
    return out
  }, [points])

  const judgementByPly = useMemo(() => judgementsByPly(judgements), [judgements])
  const theirsOf = (ply: number) => theirsMove(ply, plyOffset, mineColor, mineKnown)

  const markers = useMemo(
    () =>
      judgements
        .map((j) => ({
          judgement: j,
          style: judgementStyle(j.label),
          mine: isMoveBy(j.ply, plyOffset, mineColor),
        }))
        .filter((marker) => marker.style.glyph !== ''),
    [judgements, plyOffset, mineColor],
  )
  const mineCount = markers.filter((marker) => marker.mine).length
  const theirsCount = markers.length - mineCount

  const coverage = evalCoverage(points, totalPlies, lastPlyTerminal)
  const coverageLine =
    coverage.covered === 0
      ? say.noEval
      : coverage.complete
        ? say.allEvaluated
        : say.someEvaluated(coverage.covered, coverage.total)

  /** The slider's spoken value and the mouse tooltip. */
  const valueTextOf = (ply: number): string => {
    if (ply <= 0) return previewTitle(ply, plyOffset)
    const spoken = judgementSpoken(judgementByPly.get(ply), theirsOf(ply))
    return (
      `${previewTitle(ply, plyOffset)} · ${previewScore(ply, byPly.get(ply), words.mine)}` +
      (spoken ? ` · ${spoken}` : '')
    )
  }

  /** Screen position -> move: markers first with `snapPx` (`markerAt`), else the nearest by x. */
  const plyAt = (clientX: number, clientY: number, snapPx: number | null): number | null => {
    const plot = plotRef.current
    if (!plot) return null
    const r = plot.getBoundingClientRect()
    if (r.width <= 0) return null
    const snapped = snapPx === null ? null : markerAt(plot, clientX, clientY, snapPx)
    if (snapped !== null) return snapped
    const fx = Math.max(0, Math.min(1, (clientX - r.left) / r.width))
    return Math.round(fx * span)
  }

  const drag = useRef<{ id: number; touch: boolean; startX: number; moved: boolean; last: number | null } | null>(null)
  /** None for fingers. */
  const [hover, setHover] = useState<{ ply: number; left: number; width: number } | null>(null)
  /** `:focus-visible` on the slider, not focus from a mouse press. */
  const [keyFocus, setKeyFocus] = useState(false)
  const narrow = useMediaQuery(NARROW_SCREEN)
  const previewSize = narrow ? 136 : 176
  /** The preview fit neither above nor below the graph, so the text tooltip shows. */
  const [noRoom, setNoRoom] = useState(false)
  /** The mouse wins; with the keyboard, the current move. */
  const previewPly = hover ? hover.ply : keyFocus ? Math.max(0, Math.min(span, currentPly)) : null
  const previewOn = previewPly !== null && plies !== undefined

  // Floating content must be closable without moving the pointer, even without focus.
  useEffect(() => {
    if (!hover) return
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      event.preventDefault()
      setHover(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [hover])

  /** Snaps to markers and sends even the current move, so on a variation it returns to the game. */
  const press = (clientX: number, clientY: number, touch: boolean) => {
    const ply = plyAt(clientX, clientY, touch ? SNAP_TOUCH_PX : SNAP_PX)
    if (ply === null) return
    if (drag.current) drag.current.last = ply
    onSelectPly(ply)
  }
  /** No snapping while dragging, so every move stays reachable. */
  const slide = (clientX: number) => {
    const ply = plyAt(clientX, 0, null)
    const d = drag.current
    if (ply === null || !d || d.last === ply) return
    d.last = ply
    onSelectPly(ply)
  }

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.pointerType === 'mouse' && event.button !== 0) return
    const touch = event.pointerType === 'touch'
    drag.current = { id: event.pointerId, touch, startX: event.clientX, moved: false, last: null }
    // The main board follows while pressing, so fold the preview.
    setHover(null)
    setKeyFocus(false)
    // A finger cannot yet tell tap from drag from scroll; mouse and pen go at once.
    if (!touch) {
      event.currentTarget.setPointerCapture?.(event.pointerId)
      press(event.clientX, event.clientY, false)
    }
  }

  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (!d || d.id !== event.pointerId) {
      if (event.pointerType === 'mouse') {
        const plot = plotRef.current
        const ply = plyAt(event.clientX, event.clientY, SNAP_PX)
        if (plot && ply !== null) {
          const width = plot.getBoundingClientRect().width
          setHover({ ply, left: (ply / span) * width, width })
        }
      }
      return
    }
    if (!d.moved) {
      if (Math.abs(event.clientX - d.startX) <= (d.touch ? TOUCH_DRAG_PX : MOUSE_DRAG_PX)) return
      d.moved = true
      if (d.touch) event.currentTarget.setPointerCapture?.(event.pointerId)
    }
    d.moved = true
    slide(event.clientX)
  }

  const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    const d = drag.current
    if (!d || d.id !== event.pointerId) return
    if (d.touch && !d.moved) press(event.clientX, event.clientY, true)
    drag.current = null
  }

  const onPointerCancel = () => {
    // The browser took over for scrolling.
    drag.current = null
  }

  const onFocus = (event: FocusEvent<HTMLDivElement>) => {
    if (event.currentTarget.matches(':focus-visible')) setKeyFocus(true)
  }
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return
    if (event.key === 'Escape') {
      if (keyFocus || hover) {
        event.preventDefault()
        setKeyFocus(false)
        setHover(null)
      }
      return
    }
    let next: number | null = null
    if (event.key in KEY_STEP) next = currentPly + KEY_STEP[event.key]
    else if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = span
    if (next === null) return
    // The page-wide shortcuts (`lib/boardKeys.ts`) skip `defaultPrevented` events.
    event.preventDefault()
    setHover(null)
    setKeyFocus(true)
    const clamped = Math.max(0, Math.min(span, next))
    if (clamped !== currentPly) onSelectPly(clamped)
  }

  return (
    <div>
      <div className="eval-graph" ref={boxRef}>
        {/* Markers are placed in % of this box, and the slider measures presses against it. */}
        <div className="eval-graph-plot" ref={plotRef} style={{ height }}>
          <svg
            viewBox={`0 0 ${VIEW_W} ${height}`}
            preserveAspectRatio="none"
            width="100%"
            height={height}
            aria-hidden="true"
            focusable="false"
            style={{ display: 'block', overflow: 'visible' }}
          >
            <line
              x1={0}
              x2={VIEW_W}
              y1={height / 2}
              y2={height / 2}
              stroke="var(--border-strong)"
              strokeWidth={1}
              strokeDasharray="6 5"
              vectorEffect="non-scaling-stroke"
            />

            {/* Not-computed base: grey dashes over the whole span, solid runs on top. */}
            <line
              x1={0}
              x2={VIEW_W}
              y1={height / 2}
              y2={height / 2}
              stroke="var(--text-faint)"
              strokeWidth={2}
              strokeDasharray="3 6"
              vectorEffect="non-scaling-stroke"
              opacity={0.7}
            />

            {segments.map((seg) => (
              <polygon
                key={`area-${seg[0].ply}`}
                points={[
                  `${x(seg[0].ply)},${height / 2}`,
                  ...seg.map((p) => `${x(p.ply)},${y(p.score)}`),
                  `${x(seg[seg.length - 1].ply)},${height / 2}`,
                ].join(' ')}
                fill="var(--graph-area)"
                stroke="none"
              />
            ))}

            {segments.map((seg) => (
              <polyline
                key={`seg-${seg[0].ply}`}
                points={seg.map((p) => `${x(p.ply)},${y(p.score)}`).join(' ')}
                fill="none"
                stroke="var(--text)"
                strokeWidth={1.75}
                strokeLinejoin="round"
                vectorEffect="non-scaling-stroke"
              />
            ))}

            <line
              x1={x(currentPly)}
              x2={x(currentPly)}
              y1={0}
              y2={height}
              stroke="var(--accent)"
              strokeWidth={2}
              vectorEffect="non-scaling-stroke"
            />
          </svg>

          <span className="eval-graph-axis is-up" aria-hidden="true">
            {aheadUp}
          </span>
          <span className="eval-graph-axis is-down" aria-hidden="true">
            {aheadDown}
          </span>

          {markers.map(({ judgement, style, mine }) => {
            const point = byPly.get(judgement.ply)
            // My moves are 22px circles holding the glyph, the opponent's 14px hollow rings, so my mistakes stand out.
            const dot = mine ? 22 : 14
            const cy = Math.max(dot / 2, Math.min(height - dot / 2, point === undefined ? height / 2 : y(point.score)))
            // High-contrast ink only on a solid fill (my move).
            const ink = mine ? inkOn(style.color) : 'var(--text)'
            return (
              <span
                key={`mk-${judgement.ply}`}
                className="graph-marker"
                aria-hidden="true"
                data-ply={judgement.ply}
                data-current={judgement.ply === currentPly ? 'true' : undefined}
                style={{
                  left: `${(judgement.ply / span) * 100}%`,
                  top: cy,
                  width: dot,
                  height: dot,
                  zIndex: mine ? 2 : 1,
                  color: ink,
                  borderWidth: mine ? 2 : 2.5,
                  borderStyle: 'solid',
                  borderColor: style.color,
                  background: mine ? style.color : 'var(--bg-raised)',
                }}
              >
                {mine ? style.glyph : null}
              </span>
            )
          })}

          {hover && (!previewOn || noRoom) ? (
            <span
              className="graph-tip"
              aria-hidden="true"
              // Hugs one side at either end so it stays inside the graph.
              style={{
                left: hover.left,
                transform:
                  hover.left < 90 ? 'translateX(-8px)' : hover.left > hover.width - 90 ? 'translateX(calc(-100% + 8px))' : 'translateX(-50%)',
              }}
            >
              {valueTextOf(hover.ply)}
            </span>
          ) : null}
        </div>

        <div
          className="eval-graph-slider"
          role="slider"
          tabIndex={0}
          aria-label={say.slider}
          aria-describedby={descId}
          aria-orientation="horizontal"
          aria-valuemin={0}
          aria-valuemax={span}
          aria-valuenow={Math.max(0, Math.min(span, currentPly))}
          aria-valuetext={valueTextOf(currentPly)}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerCancel}
          onPointerLeave={() => setHover(null)}
          onLostPointerCapture={() => {
            drag.current = null
          }}
          onFocus={onFocus}
          onBlur={() => setKeyFocus(false)}
          onKeyDown={onKeyDown}
        />
      </div>

      {previewOn && previewPly !== null ? (
        <GraphPreview
          ply={previewPly}
          span={span}
          size={previewSize}
          fen={previewPly === 0 ? (startFen ?? null) : (plies?.[previewPly - 1]?.fen_after ?? null)}
          move={previewPly === 0 ? null : (plies?.[previewPly - 1] ?? null)}
          orientation={orientation}
          judgement={judgementByPly.get(previewPly)}
          theirs={theirsOf(previewPly)}
          title={previewTitle(previewPly, plyOffset)}
          scoreLine={previewScore(previewPly, byPly.get(previewPly), words.mine)}
          plotRef={plotRef}
          boxRef={boxRef}
          onNoRoom={setNoRoom}
        />
      ) : null}

      <p id={descId} className="visually-hidden">
        {say.description(coverageLine, words.mine, mineCount, words.theirs, theirsCount)}
      </p>

      {/* Visual only; the description above is what is read aloud. */}
      {markers.length > 0 ? (
        <div className="legend" style={{ marginTop: 'var(--sp-1)' }} aria-hidden="true">
          <span className="legend-item">
            <span className="graph-key graph-key-mine" /> {m.review.ownerMoves(words.mine)}
          </span>
          <span className="legend-item">
            <span className="graph-key graph-key-theirs" /> {m.review.ownerMoves(words.theirs)}
          </span>
        </div>
      ) : null}

      {/* Said only while the graph has gaps; a full graph needs no note (the description still says it). The move
          list marks the current move, so no move number here. */}
      {coverage.complete ? null : (
        <div className="progress-label">
          <span>{coverageLine}</span>
        </div>
      )}
    </div>
  )
}

/**
 * The marker at the pressed spot, measured on the drawn dots (`.graph-marker`): 22px dots two moves apart overlap, so
 * centre distance would pick a neighbour. Inside a dot: the one on top; outside: the nearest edge within `snapPx`.
 */
function markerAt(plot: HTMLElement, clientX: number, clientY: number, snapPx: number): number | null {
  let inside: { ply: number; z: number } | null = null
  let near: { ply: number; d: number; z: number } | null = null
  for (const el of plot.querySelectorAll<HTMLElement>('.graph-marker')) {
    const b = el.getBoundingClientRect()
    const radius = b.width / 2
    const d = Math.hypot(clientX - (b.left + radius), clientY - (b.top + b.height / 2)) - radius
    const ply = Number(el.dataset.ply)
    const z = Number(el.style.zIndex) || 0
    // Document order is drawing order: on equal z the later one is on top (`>=`).
    if (d <= 0) {
      if (!inside || z >= inside.z) inside = { ply, z }
    } else if (d <= snapPx && (!near || d < near.d || (d === near.d && z > near.z))) {
      near = { ply, d, z }
    }
  }
  return inside?.ply ?? near?.ply ?? null
}

/** First line of the preview: "move 18 Black" or "start position". */
function previewTitle(ply: number, plyOffset: number): string {
  if (ply <= 0) return m.review.page.startPosition
  return m.review.graph.moveTitle(Math.ceil((ply + plyOffset) / 2), moverOf(ply, plyOffset))
}

/** Second line of the preview: "my evaluation -1.2" or "not evaluated yet"; null at the start. */
function previewScore(ply: number, point: EvalPoint | undefined, owner: string): string | null {
  if (ply <= 0) return null
  return point === undefined
    ? m.review.graph.notEvaluated
    : m.review.graph.score(owner, formatScore(point.score, point.mate))
}

/**
 * Preview box in `document.body`, fixed to the screen so no clipping ancestor cuts it; placed in a layout effect and
 * again on scroll/resize. `aria-hidden`: the slider's spoken value says the same.
 */
function GraphPreview({
  ply,
  span,
  size,
  fen,
  move,
  orientation,
  judgement,
  theirs,
  title,
  scoreLine,
  plotRef,
  boxRef,
  onNoRoom,
}: {
  ply: number
  span: number
  size: number
  fen: string | null
  move: PreviewPly | null
  orientation: Color
  judgement: Judgement | undefined
  theirs: string | undefined
  title: string
  scoreLine: string | null
  plotRef: RefObject<HTMLDivElement | null>
  boxRef: RefObject<HTMLDivElement | null>
  onNoRoom: (noRoom: boolean) => void
}): ReactNode {
  const cardRef = useRef<HTMLDivElement | null>(null)

  useLayoutEffect(() => {
    const card = cardRef.current
    const plot = plotRef.current
    const box = boxRef.current
    if (!card || !plot || !box) return
    const place = () => {
      const p = plot.getBoundingClientRect()
      const b = box.getBoundingClientRect()
      const header = document.querySelector('.app-header')?.getBoundingClientRect().bottom ?? 0
      const at = placeAboveOrBelow({
        anchorX: p.left + (ply / span) * p.width,
        avoidTop: b.top,
        avoidBottom: b.bottom,
        box: { width: card.offsetWidth, height: card.offsetHeight },
        viewport: { width: document.documentElement.clientWidth, height: window.innerHeight, top: Math.max(0, header) },
      })
      card.style.visibility = at ? 'visible' : 'hidden'
      if (at) {
        card.style.left = `${at.left}px`
        card.style.top = `${at.top}px`
        card.dataset.side = at.side
      }
      onNoRoom(at === null)
    }
    place()
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [ply, span, size, plotRef, boxRef, onNoRoom])

  useEffect(() => () => onNoRoom(false), [onNoRoom])

  const style = judgementStyleOf(judgement)
  const squares = uciSquares(move?.uci)
  const from = squares?.from
  const to = squares?.to
  // Memoised so the mini-board does not redraw on every pointer move.
  const badge = useMemo((): MiniBoardBadge | null => {
    const s = judgementStyleOf(judgement)
    return to && judgement && s.glyph ? { square: to, glyph: s.glyph, color: s.color, text: inkOn(s.color) } : null
  }, [to, judgement])
  const lastMove = useMemo(() => (from && to ? { from, to } : null), [from, to])
  const arrow = useMemo(() => (from && to ? { from, to, kind: 'played' } : null), [from, to])

  return createPortal(
    <div ref={cardRef} className="graph-preview" aria-hidden="true" style={{ width: size + 18 }}>
      {fen ? (
        <MiniBoard
          fen={fen}
          size={size}
          orientation={orientation}
          arrow={arrow}
          lastMove={lastMove}
          badge={badge}
          decorative
          className="graph-preview-board"
        />
      ) : (
        <span className="graph-preview-board" style={{ width: size, height: size }} />
      )}
      <span className="graph-preview-line">
        <strong>{title}</strong>
        {move ? <span className="san"> {move.san}</span> : null}
      </span>
      {/* A fixed 3 lines keep the box the same size for every move, so its place does not jump. */}
      <span className="graph-preview-line num">{scoreLine ?? ''}</span>
      <span className="graph-preview-line">
        {judgement && style.glyph ? (
          <>
            <JudgementBadge judgement={judgement} theirs={theirs} />
            <span>{style.name}</span>
          </>
        ) : judgement && judgement.label !== 'unjudged' ? (
          <span className="graph-preview-quiet">{style.name}</span>
        ) : null}
      </span>
    </div>,
    document.body,
  )
}

export default EvalGraph

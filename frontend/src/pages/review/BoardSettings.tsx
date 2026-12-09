/**
 * The gear next to the game navigation row and its small popover: how the board is shown (flip, faint arrows, the
 * before / after view) and short help (the arrow legend, how evals are counted). Non-modal: Escape or a press outside
 * closes it, and focus goes back to the gear when it was inside. It opens above the gear (over the board) when it fits
 * there, else below; on a short screen it takes the roomier side and scrolls inside itself (`lib/placement.ts`).
 */

import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'

import type { BoardView, VizLegendItem } from '@/board/viz'

import { m } from '../../i18n'
import { BOARD_COLORS } from '../../lib/palette'
import { placePopover } from '../../lib/placement'
import { Button } from '../../ui/Button'
import { ChipButton } from '../../ui/Chip'
import { Segmented } from '../../ui/Segmented'

/** Arrow swatch: a solid segment + a faint segment (per-role dash pattern). Dashes scale with one square side = 20px. */
function RoleSwatch({ item }: { item: VizLegendItem }): ReactNode {
  const dash = item.dash
    ? item.dash
        .split(/\s+/)
        .map((v) => Number(v) * 20)
        .join(' ')
    : undefined
  return (
    <svg width="40" height="12" viewBox="0 0 40 12" aria-hidden="true" focusable="false">
      {/* The swatch sits on the board's light square, so it looks the same as on the board in either theme. */}
      <rect x="0" y="0" width="40" height="12" rx="3" style={{ fill: BOARD_COLORS.light }} />
      <line x1="3" y1="6" x2="16" y2="6" stroke="#000" strokeOpacity="0.85" strokeWidth="5" strokeLinecap="round" />
      <line x1="3" y1="6" x2="16" y2="6" stroke={item.color} strokeWidth="3" strokeLinecap="round" />
      <line x1="21" y1="6" x2="38" y2="6" stroke={item.color} strokeWidth="2" strokeDasharray={dash} opacity="0.75" />
    </svg>
  )
}

function GearIcon(): ReactNode {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
      <path
        d="M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z M19.4 13.5l1.9 1.5-2 3.4-2.3-.9a7.6 7.6 0 0 1-2.2 1.3L14.5 21.5h-4l-.4-2.7a7.6 7.6 0 0 1-2.2-1.3l-2.3.9-2-3.4 1.9-1.5a7.7 7.7 0 0 1 0-3L3.6 9l2-3.4 2.3.9a7.6 7.6 0 0 1 2.2-1.3l.4-2.7h4l.4 2.7a7.6 7.6 0 0 1 2.2 1.3l2.3-.9 2 3.4-1.9 1.5a7.7 7.7 0 0 1 0 3Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
    </svg>
  )
}

export function BoardSettings({
  legend,
  showGhosts,
  onToggleGhosts,
  onFlip,
  view,
  onView,
  myColorKnown,
}: {
  legend: readonly VizLegendItem[]
  showGhosts: boolean
  onToggleGhosts: () => void
  onFlip: () => void
  /** The before / after switch; null when the move has no "before" board. */
  view: BoardView | null
  onView: (view: BoardView) => void
  myColorKnown: boolean
}): ReactNode {
  const say = m.review.settings
  const [open, setOpen] = useState(false)
  const boxRef = useRef<HTMLDivElement>(null)
  const gearRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const panelId = useId()
  const titleId = useId()

  // Before the first paint of an open panel: pick the side with room and cap the height to it. The default gap of 8
  // matches the --sp-2 offset in board.css.
  useLayoutEffect(() => {
    const panel = panelRef.current
    const gear = gearRef.current
    if (!open || !panel || !gear) return
    const place = () => {
      const anchor = gear.getBoundingClientRect()
      const placement = placePopover({
        anchorTop: anchor.top,
        anchorBottom: anchor.bottom,
        // scrollHeight is the full content even when capped; the rest is the border.
        height: panel.scrollHeight + panel.offsetHeight - panel.clientHeight,
        viewport: {
          height: window.innerHeight,
          top: document.querySelector('.app-header')?.getBoundingClientRect().bottom ?? 0,
        },
      })
      panel.dataset.side = placement.side
      panel.style.maxHeight = `${placement.maxHeight}px`
    }
    place()
    window.addEventListener('resize', place)
    return () => window.removeEventListener('resize', place)
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      setOpen(false)
      gearRef.current?.focus()
    }
    const onPointer = (event: PointerEvent) => {
      if (!boxRef.current?.contains(event.target as Node)) setOpen(false)
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('pointerdown', onPointer)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('pointerdown', onPointer)
    }
  }, [open])

  return (
    <div className="board-settings" ref={boxRef}>
      <Button
        ref={gearRef}
        variant="quiet"
        className="board-settings-gear"
        aria-label={say.title}
        title={say.title}
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen(!open)}
      >
        <GearIcon />
      </Button>
      <div
        ref={panelRef}
        id={panelId}
        className="board-settings-panel"
        role="dialog"
        aria-labelledby={titleId}
        hidden={!open}
      >
        <h2 className="board-settings-title" id={titleId}>
          {say.title}
        </h2>

        <div className="board-settings-row">
          <Button onClick={onFlip} aria-keyshortcuts="f">
            {m.review.page.flip}
          </Button>
          <ChipButton pressed={showGhosts} onClick={onToggleGhosts} aria-describedby={`${panelId}-ghosts`}>
            {m.review.legend.showGhosts}
          </ChipButton>
        </div>

        {view ? (
          <section className="board-settings-section" aria-label={m.review.stepper.viewLabel}>
            <Segmented
              label={m.review.stepper.viewLabel}
              value={view}
              onChange={onView}
              options={[
                { value: 'before', label: m.review.stepper.view.before },
                { value: 'after', label: m.review.stepper.view.after },
              ]}
            />
            <p className="caption-line">{m.review.stepper.viewNote[view]}</p>
          </section>
        ) : null}

        <section className="board-settings-section">
          <h3 className="board-settings-subtitle">{say.arrows}</h3>
          {legend.length > 0 ? (
            <ul className="legend">
              {legend.map((item) => (
                <li className="legend-item" key={item.kind}>
                  <RoleSwatch item={item} />
                  <span aria-hidden="true" style={{ fontWeight: 700, color: item.color }}>
                    {item.glyph}
                  </span>
                  {item.label}
                </li>
              ))}
            </ul>
          ) : null}
          <p id={`${panelId}-ghosts`} className="caption-line">
            {m.review.legend.ghostNote}
          </p>
        </section>

        <section className="board-settings-section">
          <h3 className="board-settings-subtitle">{say.evals}</h3>
          <p className="caption-line">
            {m.review.page.scoreScale} {m.review.page.scoreSign(myColorKnown)}
          </p>
        </section>
      </div>
    </div>
  )
}

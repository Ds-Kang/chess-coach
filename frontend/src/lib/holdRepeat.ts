/**
 * Buttons that repeat while held (⏮ ◀ ▶ ⏭); timings are `shared/ux_budget.json` `hold_repeat_*`. Stops on release, leave,
 * cancel, blur, hidden tab, unmount and when the step returns false. Keyboard presses (`click` detail 0) step once.
 * `holdRepeatDelay` is pure; a backend test ports it (`test_review_ui_parity.py`).
 */

import {
  hold_repeat_factor,
  hold_repeat_first_ms,
  hold_repeat_floor_ms,
  hold_repeat_next_ms,
} from '@shared/ux_budget.json'
import { useCallback, useEffect, useRef, type MouseEvent, type PointerEvent } from 'react'

type HoldRepeatTiming = {
  firstMs: number
  nextMs: number
  factor: number
  floorMs: number
}

const HOLD_REPEAT: HoldRepeatTiming = {
  firstMs: hold_repeat_first_ms,
  nextMs: hold_repeat_next_ms,
  factor: hold_repeat_factor,
  floorMs: hold_repeat_floor_ms,
}

/** Integer ms to wait before the next repeat after `done` repeats; `done = 0` is press to first repeat. */
export function holdRepeatDelay(done: number, timing: HoldRepeatTiming = HOLD_REPEAT): number {
  if (done <= 0) return timing.firstMs
  return Math.max(timing.floorMs, Math.round(timing.nextMs * timing.factor ** (done - 1)))
}

type HoldRepeatHandlers = {
  onPointerDown: (event: PointerEvent<HTMLButtonElement>) => void
  /** Stops when the pointer leaves the button while held. */
  onPointerLeave: () => void
  onClick: (event: MouseEvent<HTMLButtonElement>) => void
  onContextMenu: (event: MouseEvent<HTMLButtonElement>) => void
}

/** Press-and-hold handling for one button; `step` returns true if it moved (false stops the repeat). */
export function useHoldRepeat(step: () => boolean): HoldRepeatHandlers {
  const stepRef = useRef(step)
  useEffect(() => {
    stepRef.current = step
  }, [step])
  const timer = useRef<number | null>(null)
  const detach = useRef<(() => void) | null>(null)

  const stop = useCallback(() => {
    if (timer.current !== null) window.clearTimeout(timer.current)
    timer.current = null
    detach.current?.()
    detach.current = null
  }, [])

  useEffect(() => stop, [stop])

  const onPointerDown = useCallback(
    (event: PointerEvent<HTMLButtonElement>) => {
      if (event.pointerType === 'mouse' && event.button !== 0) return
      stop()
      if (!stepRef.current()) return
      let done = 0
      const tick = () => {
        if (!stepRef.current()) {
          stop()
          return
        }
        done += 1
        timer.current = window.setTimeout(tick, holdRepeatDelay(done))
      }
      timer.current = window.setTimeout(tick, holdRepeatDelay(0))
      // Listen on the window: a disabled button never gets pointerup.
      const end = () => stop()
      const onVisibility = () => {
        if (document.visibilityState !== 'visible') stop()
      }
      window.addEventListener('pointerup', end)
      window.addEventListener('pointercancel', end)
      window.addEventListener('blur', end)
      document.addEventListener('visibilitychange', onVisibility)
      detach.current = () => {
        window.removeEventListener('pointerup', end)
        window.removeEventListener('pointercancel', end)
        window.removeEventListener('blur', end)
        document.removeEventListener('visibilitychange', onVisibility)
      }
    },
    [stop],
  )

  const onClick = useCallback((event: MouseEvent<HTMLButtonElement>) => {
    // A pointer press already moved; only keyboard presses (detail 0) step here.
    if (event.detail !== 0) return
    stepRef.current()
  }, [])

  const onContextMenu = useCallback((event: MouseEvent<HTMLButtonElement>) => event.preventDefault(), [])

  return { onPointerDown, onPointerLeave: stop, onClick, onContextMenu }
}

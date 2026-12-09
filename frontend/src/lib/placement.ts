/**
 * Pure geometry in screen px for boxes that float next to something.
 *
 * `placeAboveOrBelow` places a small floating box (the eval graph's preview board).
 * It goes above the band it must not cover (below is the fallback), centred on `anchorX` and kept inside the screen.
 * If it fits neither side, null: no box beats a clipped one or one covering the pointed point.
 */

type FloatingBox = { width: number; height: number }

type FloatingInput = {
  /** Screen x of the pointed spot. */
  anchorX: number
  /** Top and bottom (screen y) of the band that must not be covered. */
  avoidTop: number
  avoidBottom: number
  box: FloatingBox
  /** `top` is the bottom of the fixed header; space below it is usable. */
  viewport: { width: number; height: number; top?: number }
  /** Distance to keep from the screen edges. Default 8. */
  margin?: number
  /** Distance to keep from the band. Default 8. */
  gap?: number
}

type FloatingPlacement = { left: number; top: number; side: 'above' | 'below' }

export function placeAboveOrBelow(input: FloatingInput): FloatingPlacement | null {
  const margin = input.margin ?? 8
  const gap = input.gap ?? 8
  const { width, height } = input.box
  const vw = input.viewport.width
  const vh = input.viewport.height
  const minTop = (input.viewport.top ?? 0) + margin
  if (width + 2 * margin > vw) return null
  const left = Math.min(Math.max(input.anchorX - width / 2, margin), vw - margin - width)
  const maxBottom = vh - margin
  // Both ends must be on screen: a graph scrolled out of view drops both spots.
  const fits = (top: number) => top >= minTop && top + height <= maxBottom
  const above = input.avoidTop - gap - height
  if (fits(above)) return { left: Math.round(left), top: Math.round(above), side: 'above' }
  const below = input.avoidBottom + gap
  if (fits(below)) return { left: Math.round(left), top: Math.round(below), side: 'below' }
  return null
}

type PopoverInput = {
  /** Top and bottom (screen y) of the button the popover opens from. */
  anchorTop: number
  anchorBottom: number
  /** The popover's full height, uncapped. */
  height: number
  /** `top` is the bottom of the fixed header; space below it is usable. */
  viewport: { height: number; top?: number }
  /** Distance to keep from the screen edges. Default 8. */
  margin?: number
  /** Distance to keep from the button. Default 8. */
  gap?: number
}

type PopoverPlacement = { side: 'above' | 'below'; maxHeight: number }

/**
 * Places a popover that must always open (the board settings): above its button when it fits there, else below, else
 * on the roomier side. `maxHeight` is the room on the chosen side, so the popover stays on screen and scrolls inside
 * itself when its content is taller.
 */
export function placePopover(input: PopoverInput): PopoverPlacement {
  const margin = input.margin ?? 8
  const gap = input.gap ?? 8
  const minTop = (input.viewport.top ?? 0) + margin
  const above = Math.max(0, Math.floor(input.anchorTop - gap - minTop))
  const below = Math.max(0, Math.floor(input.viewport.height - margin - input.anchorBottom - gap))
  if (input.height <= above) return { side: 'above', maxHeight: above }
  if (input.height <= below) return { side: 'below', maxHeight: below }
  return above >= below ? { side: 'above', maxHeight: above } : { side: 'below', maxHeight: below }
}

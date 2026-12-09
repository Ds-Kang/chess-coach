import { describe, expect, it } from 'vitest'

import { placePopover } from './placement'

/** A 740px-high phone with a 52px header; the anchor is a 44px button. */
const popover = (anchorTop: number, height: number, viewportHeight = 740) =>
  placePopover({ anchorTop, anchorBottom: anchorTop + 44, height, viewport: { height: viewportHeight, top: 52 } })

describe('placePopover', () => {
  it('opens above when the room above fits it', () => {
    // Above: 600 - 8 - 52 - 8 = 532.
    expect(popover(600, 400)).toEqual({ side: 'above', maxHeight: 532 })
  })

  it('opens below when only the room below fits it', () => {
    // Above: 200 - 68 = 132; below: 740 - 8 - 244 - 8 = 480.
    expect(popover(200, 400)).toEqual({ side: 'below', maxHeight: 480 })
  })

  it('takes the roomier side and caps the height when neither side fits', () => {
    // Above: 380 - 68 = 312; below: 740 - 8 - 424 - 8 = 300.
    expect(popover(380, 450)).toEqual({ side: 'above', maxHeight: 312 })
    // Above: 340 - 68 = 272; below: 740 - 8 - 384 - 8 = 340.
    expect(popover(340, 450)).toEqual({ side: 'below', maxHeight: 340 })
  })

  it('keeps the whole box between the header and the bottom of the screen', () => {
    for (let top = 60; top < 680; top += 20) {
      const { side, maxHeight } = popover(top, 450)
      const [boxTop, boxBottom] =
        side === 'above' ? [top - 8 - maxHeight, top - 8] : [top + 44 + 8, top + 44 + 8 + maxHeight]
      expect(boxTop).toBeGreaterThanOrEqual(52 + 8)
      expect(boxBottom).toBeLessThanOrEqual(740 - 8)
    }
  })

  it('reports no room rather than a negative height', () => {
    expect(popover(20, 450, 60).maxHeight).toBe(0)
  })
})

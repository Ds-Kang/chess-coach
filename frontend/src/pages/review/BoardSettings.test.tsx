import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { m } from '../../i18n'
import { BoardSettings } from './BoardSettings'

const NAME = m.review.settings.title

function renderSettings() {
  return render(
    <>
      <p>outside</p>
      <BoardSettings
        legend={[]}
        showGhosts={false}
        onToggleGhosts={() => {}}
        onFlip={() => {}}
        view="after"
        onView={() => {}}
        myColorKnown
      />
    </>,
  )
}

/** jsdom does no layout: puts the gear at `gearTop` on a `height`-pixel screen and gives the panel `panelHeight`. */
function layout({ gearTop, height, panelHeight }: { gearTop: number; height: number; panelHeight: number }) {
  vi.stubGlobal('innerHeight', height)
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const top = this.classList.contains('board-settings-gear') ? gearTop : 0
    return DOMRect.fromRect({ x: 0, y: top, width: 44, height: 44 })
  })
  vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function (this: HTMLElement) {
    return this.classList.contains('board-settings-panel') ? panelHeight : 0
  })
}

describe('BoardSettings', () => {
  it('opens above the gear when it fits there', async () => {
    layout({ gearTop: 600, height: 740, panelHeight: 400 })
    const user = userEvent.setup()
    renderSettings()
    await user.click(screen.getByRole('button', { name: NAME }))
    const panel = screen.getByRole('dialog', { name: NAME })
    expect(panel).toHaveAttribute('data-side', 'above')
    // 600 - 8 gap - 8 edge (no header in this test).
    expect(panel.style.maxHeight).toBe('584px')
  })

  it('on a short screen takes the roomier side and caps its height so it stays on screen', async () => {
    layout({ gearTop: 250, height: 640, panelHeight: 450 })
    const user = userEvent.setup()
    renderSettings()
    await user.click(screen.getByRole('button', { name: NAME }))
    const panel = screen.getByRole('dialog', { name: NAME })
    // Above: 250 - 16 = 234; below: 640 - 8 - 294 - 8 = 330.
    expect(panel).toHaveAttribute('data-side', 'below')
    expect(panel.style.maxHeight).toBe('330px')
  })

  it('closes on Escape with focus back on the gear, and on a press outside', async () => {
    layout({ gearTop: 600, height: 740, panelHeight: 400 })
    const user = userEvent.setup()
    renderSettings()
    const gear = screen.getByRole('button', { name: NAME })

    await user.click(gear)
    expect(gear).toHaveAttribute('aria-expanded', 'true')
    await user.tab()
    expect(gear).not.toHaveFocus()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(gear).toHaveFocus()

    await user.click(gear)
    expect(screen.getByRole('dialog', { name: NAME })).toBeInTheDocument()
    await user.click(screen.getByText('outside'))
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

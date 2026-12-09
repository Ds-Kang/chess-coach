import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { m } from '../i18n'
import { NARROW_SCREEN } from '../lib/hooks'
import { THEME_LABEL, THEME_STORAGE_KEY } from '../lib/theme'
import { ThemeToggle } from './ThemeToggle'

/** A `matchMedia` that answers the dark-scheme query with `dark` and the phone-width query with `narrow`. */
function systemPrefersDark(dark: boolean, narrow = false): void {
  vi.stubGlobal(
    'matchMedia',
    vi.fn((query: string) => ({
      matches: (dark && query.includes('dark')) || (narrow && query === NARROW_SCREEN),
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })),
  )
}

const label = (pref: keyof typeof THEME_LABEL) => m.theme.button(THEME_LABEL[pref])

describe('ThemeToggle', () => {
  beforeEach(() => {
    systemPrefersDark(true)
  })

  it('starts on auto and follows the system setting', () => {
    render(<ThemeToggle />)
    expect(screen.getByRole('button', { name: label('system') })).toBeInTheDocument()
    expect(document.documentElement.dataset.themePref).toBe('system')
    expect(document.documentElement.dataset.theme).toBe('dark')
  })

  it('cycles auto -> light -> dark -> auto and keeps the choice in this browser', async () => {
    const user = userEvent.setup()
    render(<ThemeToggle />)
    const button = screen.getByRole('button')

    await user.click(button)
    expect(button).toHaveTextContent(label('light'))
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('light')

    await user.click(button)
    expect(button).toHaveTextContent(label('dark'))
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')

    await user.click(button)
    expect(button).toHaveTextContent(label('system'))
    // "Auto" is the absence of a choice.
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBeNull()
  })

  it('restores a saved choice on the next visit', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'light')
    render(<ThemeToggle />)
    expect(screen.getByRole('button')).toHaveTextContent(label('light'))
    expect(document.documentElement.dataset.theme).toBe('light')
  })

  it('ignores a corrupt stored value', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'neon')
    render(<ThemeToggle />)
    expect(screen.getByRole('button')).toHaveTextContent(label('system'))
  })

  it('follows a choice made in another tab', () => {
    render(<ThemeToggle />)
    act(() => {
      window.localStorage.setItem(THEME_STORAGE_KEY, 'dark')
      window.dispatchEvent(new StorageEvent('storage', { key: THEME_STORAGE_KEY }))
    })
    expect(screen.getByRole('button')).toHaveTextContent(label('dark'))
  })

  it('shows the full text on a wide screen', () => {
    render(<ThemeToggle />)
    const button = screen.getByRole('button', { name: label('system') })
    expect(button.querySelector('svg')).toBeNull()
    expect(button).not.toHaveAttribute('title')
  })

  it('becomes an icon on a phone and keeps the value as its name and tooltip', async () => {
    systemPrefersDark(true, true)
    const user = userEvent.setup()
    render(<ThemeToggle />)
    const button = screen.getByRole('button', { name: label('system') })
    expect(button).toHaveAttribute('title', label('system'))
    expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
    // The words are there only for assistive technology.
    expect(screen.getByText(label('system'))).toHaveClass('visually-hidden')

    await user.click(button)
    expect(screen.getByRole('button', { name: label('light') })).toHaveAttribute('title', label('light'))
    expect(document.documentElement.dataset.theme).toBe('light')
  })
})

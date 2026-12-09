/**
 * The theme button at the right end of the header. Each press cycles auto → light → dark. The choice is kept in this
 * browser (`lib/theme.ts`). The text says the current value ("theme: auto"). On a phone the header has no room for
 * it, so the button shows an icon for the current value and keeps the text as its accessible name and tooltip.
 */

import type { ReactNode } from 'react'

import { m } from '../i18n'
import type { ThemePref } from '../i18n/schema'
import { NARROW_SCREEN, useMediaQuery } from '../lib/hooks'
import { THEME_LABEL, useThemePref } from '../lib/theme'
import { Button } from '../ui/Button'

/** Auto: a half-filled circle; light: a sun; dark: a crescent moon. */
function ThemeIcon({ pref }: { pref: ThemePref }): ReactNode {
  return (
    <svg
      className="theme-toggle-icon"
      viewBox="0 0 24 24"
      width="18"
      height="18"
      aria-hidden="true"
      focusable="false"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {pref === 'system' ? (
        <>
          <circle cx="12" cy="12" r="8.5" />
          <path d="M12 3.5a8.5 8.5 0 0 1 0 17Z" fill="currentColor" />
        </>
      ) : pref === 'light' ? (
        <>
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8" />
        </>
      ) : (
        <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z" />
      )}
    </svg>
  )
}

export function ThemeToggle(): ReactNode {
  const [pref, cycle] = useThemePref()
  const compact = useMediaQuery(NARROW_SCREEN)
  const text = m.theme.button(THEME_LABEL[pref])
  if (!compact) {
    return (
      <Button variant="quiet" className="theme-toggle" onClick={cycle}>
        {text}
      </Button>
    )
  }
  return (
    <Button variant="quiet" className="theme-toggle theme-toggle-compact" title={text} onClick={cycle}>
      <ThemeIcon pref={pref} />
      <span className="visually-hidden">{text}</span>
    </Button>
  )
}

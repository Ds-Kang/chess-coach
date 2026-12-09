/**
 * Small React hooks shared by several screens. Where `matchMedia` is missing (tests, SSR) the media hooks report no
 * match.
 */

import { useCallback, useEffect, useState } from 'react'

import { m } from '../i18n'

/** Phones: the review screen and the eval graph shrink their boards below this width. */
export const NARROW_SCREEN = '(max-width: 599px)'

/** Whether a CSS media query matches right now (read once). */
export function matchesMedia(query: string): boolean {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(query).matches
}

/** Re-renders when the media query's match changes. */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => matchesMedia(query))
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
    const mql = window.matchMedia(query)
    const onChange = () => setMatches(mql.matches)
    onChange()
    mql.addEventListener('change', onChange)
    return () => mql.removeEventListener('change', onChange)
  }, [query])
  return matches
}

/** The tail of the tab title and the default `<title>` of `index.html`. */
const APP_TITLE = m.app.title

/**
 * Gives each screen its own tab title (`"<page> — <app>"`); an empty value gives just the app name. Tabs and history
 * tell screens apart, and screen readers learn from the title that the screen changed.
 */
export function useDocumentTitle(page: string | null | undefined): void {
  useEffect(() => {
    if (typeof document === 'undefined') return
    document.title = page ? `${page} — ${APP_TITLE}` : APP_TITLE
  }, [page])
}

/** A set of open keys (rows, panels) with a stable toggle. */
export function useToggleSet(): [ReadonlySet<string>, (key: string) => void] {
  const [open, setOpen] = useState<ReadonlySet<string>>(() => new Set())
  const toggle = useCallback((key: string) => {
    setOpen((was) => {
      const next = new Set(was)
      if (!next.delete(key)) next.add(key)
      return next
    })
  }, [])
  return [open, toggle]
}

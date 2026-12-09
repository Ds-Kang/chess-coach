/**
 * Light/dark choice (auto · light · dark) and the Appearance colours, applied as attributes on `<html>`.
 *
 * - `data-theme` always holds **the real theme** (light|dark). A dark background (Settings › Appearance) is dark
 *   whatever the choice; otherwise "auto" follows the system setting. Light backgrounds shown in the dark theme use
 *   the Night background.
 * - `data-bg`, `data-board`, `data-accent` pick the colour blocks in ui/theme.css.
 * - The light/dark choice is kept **in this browser only** (localStorage); in restricted environments it is quietly
 *   "auto". `data-theme-pref` holds the choice (for checks and debugging).
 * - To keep the first screen from flashing, the first script in index.html does the same first — change the storage
 *   keys or values there too.
 */

import { useCallback, useEffect, useState } from 'react'

import { m } from '../i18n'
import type { ThemePref } from '../i18n/schema'
import {
  APPEARANCE_STORAGE_KEY,
  BACKGROUNDS,
  cacheAppearance,
  isDarkBackground,
  readCachedAppearance,
  resolveAppearance,
  type Appearance,
} from './appearance'
import { matchesMedia } from './hooks'

export type { ThemePref } from '../i18n/schema'

/** Same key as the first script in index.html. */
export const THEME_STORAGE_KEY = 'chess-tutor-theme'

const ORDER: readonly ThemePref[] = ['system', 'light', 'dark']

/** Button labels: auto · light · dark. */
export const THEME_LABEL: Record<ThemePref, string> = m.theme.label

const DARK_QUERY = '(prefers-color-scheme: dark)'

function isPref(value: unknown): value is ThemePref {
  return value === 'system' || value === 'light' || value === 'dark'
}

function readThemePref(): ThemePref {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY)
    return isPref(stored) ? stored : 'system'
  } catch {
    return 'system'
  }
}

function writeThemePref(pref: ThemePref): void {
  try {
    if (pref === 'system') window.localStorage.removeItem(THEME_STORAGE_KEY)
    else window.localStorage.setItem(THEME_STORAGE_KEY, pref)
  } catch {
    // Even when storage is blocked, the choice applies to this page.
  }
}

function systemDark(): boolean {
  return matchesMedia(DARK_QUERY)
}

/** Sets the theme attributes on `<html>` from the light/dark choice and the Appearance colours. */
function applyTheme(pref: ThemePref, appearance: Appearance): void {
  const root = document.documentElement
  const { bg, board, accent } = resolveAppearance(appearance)
  const dark = isDarkBackground(bg) || pref === 'dark' || (pref === 'system' && systemDark())
  const shownBg = dark && !isDarkBackground(bg) ? 'night' : bg
  root.dataset.theme = dark ? 'dark' : 'light'
  root.dataset.themePref = pref
  root.dataset.bg = shownBg
  root.dataset.board = board
  root.dataset.accent = accent
  // The address-bar colour follows the header (--bg-raised) of what is actually shown.
  const chrome = BACKGROUNDS.find((b) => b.id === shownBg)?.raised ?? '#ffffff'
  for (const meta of document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')) meta.content = chrome
}

function applyThemePref(pref: ThemePref): void {
  applyTheme(pref, readCachedAppearance())
}

/** Applies and remembers a new Appearance choice (the caller saves it on the server). */
export function applyAppearance(appearance: Appearance): void {
  cacheAppearance(appearance)
  applyTheme(readThemePref(), appearance)
}

/** [choice, cycle to the next]. With "auto" it follows the system setting as it changes. */
export function useThemePref(): [ThemePref, () => void] {
  const [pref, setPref] = useState<ThemePref>(readThemePref)

  // Follow a choice made in another tab (the storage event only reaches the other tabs).
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key === THEME_STORAGE_KEY || event.key === null) setPref(readThemePref())
      else if (event.key === APPEARANCE_STORAGE_KEY) applyThemePref(readThemePref())
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  useEffect(() => {
    applyThemePref(pref)
    if (pref !== 'system' || typeof window.matchMedia !== 'function') return
    const mql = window.matchMedia(DARK_QUERY)
    const onChange = () => applyThemePref('system')
    mql.addEventListener('change', onChange)
    return () => mql.removeEventListener('change', onChange)
  }, [pref])

  const cycle = useCallback(() => {
    const next = ORDER[(ORDER.indexOf(pref) + 1) % ORDER.length]
    writeThemePref(next)
    setPref(next)
  }, [pref])

  return [pref, cycle]
}

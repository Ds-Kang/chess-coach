import { useEffect } from 'react'

import { useSettings } from './api'
import { normalizeAppearance, readCachedAppearance, sameAppearance } from './appearance'
import { applyAppearance } from './theme'

/** Applies the server's choice when it differs from this browser's copy (e.g. after a browser reset). */
export function useAppearanceSync(): void {
  const settings = useSettings()
  const stored = settings.data?.appearance
  useEffect(() => {
    if (!stored) return
    const server = normalizeAppearance(stored)
    if (!sameAppearance(server, readCachedAppearance())) applyAppearance(server)
  }, [stored])
}

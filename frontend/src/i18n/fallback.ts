/**
 * English fills what a pack leaves out. `withFallback(en, pack)` is the pack laid over English section by section, so
 * a missing message is the English one; a message the pack gives (a string, a function, an array) replaces English's
 * whole. See docs/I18N.md, "Frontend packs".
 */

import type { Messages, Translation } from './schema'

/** Paths a pack gives whole or not at all (`MetricText` in `schema.ts`): never filled in from English key by key. */
const WHOLE = /^style\.metrics\.[^.]+$/

type Tree = Record<string, unknown>

function isTree(value: unknown): value is Tree {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function fill(base: unknown, own: unknown, path: string): unknown {
  if (own === undefined) return base
  if (!isTree(base) || !isTree(own) || WHOLE.test(path)) return own
  const out: Tree = { ...base }
  for (const [key, value] of Object.entries(own)) out[key] = fill(base[key], value, path ? `${path}.${key}` : key)
  return out
}

/** `pack` over `base` (English): what the pack gives wins, what it leaves out is `base`'s. */
export function withFallback(base: Messages, pack: Translation): Messages {
  return fill(base, pack, '') as Messages
}

/** Paths of the messages `pack` leaves to `base`, in `base`'s order (informational: a pack may leave out any). */
export function untranslated(base: Messages, pack: Translation): string[] {
  const out: string[] = []
  const walk = (b: unknown, own: unknown, path: string) => {
    if (own === undefined) {
      out.push(path)
      return
    }
    if (!isTree(b) || !isTree(own) || WHOLE.test(path)) return
    for (const key of Object.keys(b)) walk(b[key], own[key], path ? `${path}.${key}` : key)
  }
  walk(base, pack, '')
  return out
}

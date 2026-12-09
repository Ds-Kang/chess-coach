/**
 * Frontend i18n entry. Components and copy modules read text from `m`:
 *
 *   import { m } from '@/i18n'
 *   m.gameList.title                 // a string
 *   m.gameList.activeFilters(3)      // a message function with typed parameters
 *
 * The pack is chosen at build time (`VITE_LOCALE`, default `en`). English is complete; whatever another pack leaves
 * out is English (`withFallback`). See docs/I18N.md, "Frontend packs".
 */

import en from './en/index'
import { withFallback } from './fallback'
import pack from './pack'
import type { Messages, Translation } from './schema'

export type { Messages, Translation } from './schema'

const selected: Translation = pack

/** Messages of the active pack, with English where it has no translation. */
export const m: Messages = selected === en ? en : withFallback(en, selected)

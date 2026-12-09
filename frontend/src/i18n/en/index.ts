/**
 * The English pack (`VITE_LOCALE=en`, the default), the one complete pack: every other pack falls back to it message
 * by message (`i18n/fallback.ts`). `localePack()` in `vite.config.ts` swaps `i18n/pack.ts` for the selected pack.
 */

import type { Messages } from '../schema'
import { board } from './board'
import { api, app, format, num, sync, theme } from './common'
import { gameList, importAccounts, importPgn } from './games'
import { judgement, palette } from './palette'
import { review } from './review'
import { settings } from './settings'
import { style } from './style'

const en = {
  app,
  theme,
  num,
  format,
  api,
  sync,
  gameList,
  importAccounts,
  importPgn,
  review,
  judgement,
  palette,
  board,
  style,
  settings,
} satisfies Messages

export default en

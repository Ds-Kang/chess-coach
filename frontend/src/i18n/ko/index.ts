/**
 * The Korean pack (`VITE_LOCALE=ko`), a `Translation`: a message it leaves out is the English one (`i18n/fallback.ts`).
 * `localePack()` in `vite.config.ts` swaps `i18n/pack.ts` for the selected pack.
 */

import type { Translation } from '../schema'
import { board } from './board'
import { api, app, format, num, sync, theme } from './common'
import { gameList, importAccounts, importPgn } from './games'
import { judgement, palette } from './palette'
import { review } from './review'
import { settings } from './settings'
import { style } from './style'

const ko = {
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
} satisfies Translation

export default ko

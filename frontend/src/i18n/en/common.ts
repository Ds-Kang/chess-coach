/** English for the app chrome, the theme switch, shared formats, API errors and the automatic account check. */

import type { Messages } from '../schema'
import { count, plural } from './grammar'
import { META } from './meta'

export const app = {
  title: META.appTitle,
  loading: 'Loading…',
  mainMenu: 'Main menu',
  navGames: 'Games',
  navStyle: 'Playstyle',
  navDev: 'Dev',
  navSettings: 'Settings',
  errorTitle: 'Something went wrong',
  notFoundTitle: "This page doesn't exist",
  notFoundDocTitle: 'Page not found',
  serverError: (status) => `The server had an error (${status})`,
  backToList: 'Back to your games',
} satisfies Messages['app']

export const theme = {
  label: { system: 'Auto', light: 'Light', dark: 'Dark' },
  button: (label) => `Theme: ${label}`,
} satisfies Messages['theme']

/** One decimal for millions and billions, none for thousands: 800000 -> '800K', 1230000 -> '1.2M'. */
export function compact(n: number): string {
  const one = (x: number) => x.toFixed(1).replace(/\.0$/, '')
  if (n < 999_500) return `${count(Math.round(n / 1000))}K`
  if (n < 999_950_000) return `${one(n / 1_000_000)}M`
  return `${one(n / 1_000_000_000)}B`
}

export const num = {
  count,
  compact,
} satisfies Messages['num']

export const format = {
  timeClass: {
    bullet: 'Bullet',
    blitz: 'Blitz',
    rapid: 'Rapid',
    classical: 'Classical',
    daily: 'Daily',
  },
  result: { win: 'Win', loss: 'Loss', draw: 'Draw' },
  termination: {
    checkmate: 'Checkmate',
    resign: 'Resigned',
    abandon: 'Abandoned',
    draw_agreed: 'Draw agreed',
    draw_repetition: 'Repetition',
    draw_stalemate: 'Stalemate',
    draw_insufficient: 'Insufficient material',
    draw_50move: '50-move rule',
    resignation: 'Resigned',
    timeout: 'Lost on time',
    abandoned: 'Abandoned',
    agreed: 'Draw agreed',
    stalemate: 'Stalemate',
    repetition: 'Repetition',
    insufficient: 'Insufficient material',
    fifty_move: '50-move rule',
    timevsinsufficient: 'Time out vs. insufficient material',
  },
  opponentTermination: { resign: 'Opponent resigned', timeout: 'Opponent lost on time', abandon: 'Opponent left' },
  whiteResult: { win: 'White won', loss: 'Black won', draw: 'Draw' },
  color: { white: 'White', black: 'Black' },
  httpFallback: (status) => {
    if (status === 0) return "Couldn't reach the server. Please check your network."
    if (status === 404) return "There's nothing at that address."
    if (status === 429) return 'Too many requests. Please try again in a moment.'
    if (status === 502 || status === 503 || status === 504) {
      return "Couldn't reach the server. Please check that the app is running."
    }
    if (status >= 500) return `Something went wrong inside the server (${status}). Please try again in a moment.`
    return `The request was refused (${status}).`
  },
} satisfies Messages['format']

export const api = {
  network: "Couldn't reach the server. Please check that the app is running.",
  emptyStream: 'The server sent an empty response. Please try again.',
} satisfies Messages['api']

export const sync = {
  checking: 'Checking for new games…',
  failed: "Couldn't check",
  justNow: 'Checked just now',
  minutesAgo: (minutes) => `Checked ${minutes} ${plural(minutes, 'minute')} ago`,
  hoursAgo: (hours) => `Checked ${hours} ${plural(hours, 'hour')} ago`,
  newGames: (n) => `${count(n)} new ${plural(n, 'game')}`,
  noNewGames: 'No new games',
  justNowWith: (result) => `Checked just now · ${result}`,
} satisfies Messages['sync']

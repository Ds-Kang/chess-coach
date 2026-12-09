/**
 * The game list's filters. They live in the URL search parameters (written with `replace`, so filter touches add no
 * history entries); the search box is screen state while typing and reaches the URL after the debounce.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigationType, useSearchParams } from 'react-router'

import { m } from '../../i18n'
import { useFacets } from '../../lib/api'
import { UX_BUDGET } from '../../lib/format'
import type { AnalysisFilter, Color, GamesQuery } from '../../types'

export /** Games without an ECO URL have an empty family. Left blank, the row looks cut off. */
const UNKNOWN_OPENING = m.gameList.unknownOpening

export const TIME_CLASSES = ['bullet', 'blitz', 'rapid', 'daily'] as const
export const RESULTS = ['win', 'loss', 'draw'] as const
type ResultFilter = (typeof RESULTS)[number]
export const ANALYSIS_FILTERS: readonly { key: AnalysisFilter; ko: string }[] = (['done', 'partial', 'none'] as const).map(
  (key) => ({ key, ko: m.gameList.analysisFilter[key] }),
)

/** A date parameter from the URL. Ignored unless `YYYY-MM-DD`, so values the date input cannot read never reach the server. */
function dateParam(value: string | null): string {
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value)) ? value : ''
}

/** Filter -> URL search parameter name. Kept short so shared and bookmarked URLs stay short. */
const FILTER_PARAM = {
  timeClass: 'tc',
  opening: 'opening',
  color: 'color',
  result: 'result',
  analysis: 'analysis',
  since: 'since',
  until: 'until',
  q: 'q',
} as const

/** 9999-12-31T23:59:59Z. The same upper bound as the backend's `MAX_EPOCH_S`. */
const MAX_EPOCH_S = 253_402_300_799

/** A pause this long during Hangul composition searches with the character still being composed. Longer than the debounce. */
const COMPOSING_PAUSE_MS = 600

/**
 * Date input -> epoch seconds (local time). With `endOfDay`, 23:59:59 of that day: an end date sent as midnight would
 * make the server's `end_time <= until` drop every game played that day.
 */
function toEpoch(dateText: string, endOfDay = false): number | undefined {
  if (!dateText) return undefined
  const ms = Date.parse(`${dateText}T${endOfDay ? '23:59:59' : '00:00:00'}`)
  if (!Number.isFinite(ms)) return undefined
  // The server rejects anything outside 0 – 9999-12-31 with 422. Clamp so a six-digit year typed into the date input
  // doesn't break the list.
  return Math.min(MAX_EPOCH_S, Math.max(0, Math.floor(ms / 1000)))
}

type FilterPatch = Partial<Record<keyof typeof FILTER_PARAM, string>>

export type GameFilters = ReturnType<typeof useGameFilters>

export function useGameFilters() {
  const [searchParams, setSearchParams] = useSearchParams()
  // Unknown values from hand-edited URLs or old bookmarks are ignored (no empty list), as are values with no chip on
  // screen.
  const tcParam = searchParams.get(FILTER_PARAM.timeClass) ?? ''
  const timeClass = (TIME_CLASSES as readonly string[]).includes(tcParam) ? tcParam : ''
  // Only openings present in the facets are accepted: an unknown value gives 0 games while the select shows "All".
  // Once the facets arrive it is dropped, from the URL too. Before they arrive (or if they fail) the URL value is
  // trusted, so a filter restored by going back isn't fetched twice.
  const facetsQuery = useFacets()
  const openingParam = searchParams.get(FILTER_PARAM.opening) ?? ''
  const openingFacets = facetsQuery.data?.opening_family
  const openingUnknown = openingParam !== '' && openingFacets !== undefined && !Object.hasOwn(openingFacets, openingParam)
  const opening = openingUnknown ? '' : openingParam
  const colorParam = searchParams.get(FILTER_PARAM.color)
  const color: Color | '' = colorParam === 'white' || colorParam === 'black' ? colorParam : ''
  const resultParam = searchParams.get(FILTER_PARAM.result) ?? ''
  const result: ResultFilter | '' = (RESULTS as readonly string[]).includes(resultParam)
    ? (resultParam as ResultFilter)
    : ''
  const analysisParam = searchParams.get(FILTER_PARAM.analysis) ?? ''
  const analysis: AnalysisFilter | '' = ANALYSIS_FILTERS.some((f) => f.key === analysisParam)
    ? (analysisParam as AnalysisFilter)
    : ''
  const since = dateParam(searchParams.get(FILTER_PARAM.since))
  const until = dateParam(searchParams.get(FILTER_PARAM.until))
  /** The search text sent to the server (the value in the URL). */
  const debouncedSearch = searchParams.get(FILTER_PARAM.q) ?? ''

  /** Write one (or more) filters to the URL. Empty values remove the parameter. No history entries are added. */
  const setFilters = useCallback(
    (patch: FilterPatch) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          for (const [key, value] of Object.entries(patch)) {
            const name = FILTER_PARAM[key as keyof typeof FILTER_PARAM]
            if (value) next.set(name, value)
            else next.delete(name)
          }
          return next
        },
        // Changing a filter doesn't scroll the window to the top (ScrollRestoration scrolls up on every new location).
        { replace: true, preventScrollReset: true },
      )
    },
    [setSearchParams],
  )

  useEffect(() => {
    if (openingUnknown) setFilters({ opening: '' })
  }, [openingUnknown, setFilters])

  // The search box shows what is typed; the URL (= the server request) follows 180ms later.
  //
  // URL → search box is synced only on navigation from outside (forward/back = POP, link = PUSH); our own writes are
  // all REPLACE and skipped. Comparing on every URL change let an older value arriving 180ms later overwrite what had
  // been typed in between ("Defense" became "Dfne"). The search box isn't touched during Hangul composition either.
  // Synced during render; an effect would be a frame late.
  const location = useLocation()
  const navigationType = useNavigationType()
  const [search, setSearch] = useState(debouncedSearch)
  const [seenKey, setSeenKey] = useState(location.key)
  if (seenKey !== location.key) {
    setSeenKey(location.key)
    if (navigationType !== 'REPLACE' && search.trim() !== debouncedSearch) setSearch(debouncedSearch)
  }

  // During Hangul composition (`compositionstart` – `compositionend`) nothing is written to the URL right away, or
  // half-composed jamo would become the search text (a lone jamo in `q`). When composition ends, the debounce restarts with that
  // value. But a COMPOSING_PAUSE_MS pause during composition searches with those characters: the last character isn't
  // committed until the next key, so typing a Korean opening name and waiting would leave the list unchanged. The URL
  // is written once with the paused value; if composition then ends with the same value
  // (`trimmed === debouncedSearch`), it isn't written again.
  const [composing, setComposing] = useState(false)
  useEffect(() => {
    const trimmed = search.trim()
    if (trimmed === debouncedSearch) return
    const wait = composing ? COMPOSING_PAUSE_MS : UX_BUDGET.debounce_analysis_ms
    const id = window.setTimeout(() => setFilters({ q: trimmed }), wait)
    return () => window.clearTimeout(id)
  }, [search, debouncedSearch, setFilters, composing])

  const filters: Omit<GamesQuery, 'cursor'> = useMemo(
    () => ({
      limit: 50,
      time_class: timeClass || undefined,
      opening: opening || undefined,
      color: color || undefined,
      result: result || undefined,
      analysis: analysis || undefined,
      since: toEpoch(since),
      until: toEpoch(until, true),
      q: debouncedSearch || undefined,
    }),
    [timeClass, opening, color, result, analysis, since, until, debouncedSearch],
  )

  /** Number of active filters, shown on the collapsed "Filters" row so a folded list is known to be filtered. */
  const activeFilters = [timeClass, opening, color, result, analysis, debouncedSearch, since || until].filter(
    Boolean,
  ).length
  const noFilters = activeFilters === 0

  const resetFilters = () => {
    setSearch('')
    setFilters({ timeClass: '', opening: '', color: '', result: '', analysis: '', since: '', until: '', q: '' })
  }


  return {
    facetsQuery,
    values: { timeClass, opening, color, result, analysis, since, until },
    debouncedSearch,
    search,
    setSearch,
    setComposing,
    setFilters,
    filters,
    activeFilters,
    noFilters,
    resetFilters,
  }
}

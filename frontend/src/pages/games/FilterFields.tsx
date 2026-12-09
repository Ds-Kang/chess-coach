/** The game list's filter fields: search, chip groups, opening, period, reset. */

import { useMemo, type ReactNode } from 'react'

import { m } from '../../i18n'
import { formatColor, formatCount, formatResult, formatTimeClass } from '../../lib/format'
import { Button } from '../../ui/Button'
import { Segmented } from '../../ui/Segmented'
import { ANALYSIS_FILTERS, RESULTS, TIME_CLASSES, UNKNOWN_OPENING, type GameFilters } from './useGameFilters'

/** One chip group. The group name labels its buttons, so the repeated "All" still reads as belonging to its group. */
function ChipGroup<T extends string>({
  id,
  label,
  value,
  options,
  onChange,
}: {
  id: string
  label: string
  value: T | ''
  options: readonly { key: T; ko: string; count?: number }[]
  onChange: (value: T | '') => void
}): ReactNode {
  return (
    <div>
      <span id={id} className="list-field-label">
        {label}
      </span>
      {/* Segmented control: one choice per group. The pressed option is raised and gets a ✓. */}
      <Segmented<T | ''>
        className="chip-row"
        labelledBy={id}
        value={value}
        // Pressing the chosen option again goes back to "all".
        onChange={(next) => onChange(next === value ? '' : next)}
        options={[
          { value: '', label: m.gameList.all },
          ...options.map((option) => ({
            value: option.key,
            label: (
              <>
                {option.ko}
                {option.count ? <span className="num"> {formatCount(option.count)}</span> : null}
              </>
            ),
          })),
        ]}
      />
    </div>
  )
}

export function FilterFields({ state }: { state: GameFilters }): ReactNode {
  const { values } = state
  const openingOptions = useMemo(() => {
    const raw = state.facetsQuery.data?.opening_family ?? {}
    return Object.entries(raw)
      .sort((a, b) => b[1] - a[1])
      .map(([key, count]) => ({ key, count, label: key || UNKNOWN_OPENING }))
  }, [state.facetsQuery.data])

  const timeClassCounts = state.facetsQuery.data?.time_class ?? {}
  const colorCounts = state.facetsQuery.data?.color ?? {}
  const resultCounts = state.facetsQuery.data?.result ?? {}
  const analysisCounts = state.facetsQuery.data?.analysis ?? {}

  return (
    <div className="list-filters">
      <div>
        <label htmlFor="q" className="list-field-label list-search-label">
          {m.gameList.searchLabel}
        </label>
        <input
          id="q"
          className="list-input"
          type="search"
          value={state.search}
          placeholder={m.gameList.searchPlaceholder}
          autoComplete="off"
          spellCheck={false}
          onChange={(event) => state.setSearch(event.target.value)}
          onCompositionStart={() => state.setComposing(true)}
          onCompositionEnd={(event) => {
            state.setComposing(false)
            // In some browsers the last `input` doesn't follow `compositionend`, so take the final value here too.
            state.setSearch(event.currentTarget.value)
          }}
          onBlur={() => state.setComposing(false)}
        />
      </div>

      <ChipGroup
        id="filter-result"
        label={m.gameList.filterResult}
        value={values.result}
        options={RESULTS.map((key) => ({ key, ko: formatResult(key), count: resultCounts[key] }))}
        onChange={(value) => state.setFilters({ result: value })}
      />

      <ChipGroup
        id="filter-analysis"
        label={m.gameList.filterAnalysis}
        value={values.analysis}
        options={ANALYSIS_FILTERS.map((f) => ({ ...f, count: analysisCounts[f.key] }))}
        onChange={(value) => state.setFilters({ analysis: value })}
      />

      <ChipGroup
        id="filter-color"
        label={m.gameList.filterColor}
        value={values.color}
        options={(['white', 'black'] as const).map((key) => ({ key, ko: formatColor(key), count: colorCounts[key] }))}
        onChange={(value) => state.setFilters({ color: value })}
      />

      <ChipGroup
        id="filter-time-class"
        label={m.gameList.filterTimeClass}
        value={values.timeClass as (typeof TIME_CLASSES)[number] | ''}
        options={TIME_CLASSES.map((key) => ({ key, ko: formatTimeClass(key), count: timeClassCounts[key] }))}
        onChange={(value) => state.setFilters({ timeClass: value })}
      />

      <div>
        <label htmlFor="opening" className="list-field-label">
          {m.gameList.filterOpening}
        </label>
        <select
          id="opening"
          className="list-input"
          value={values.opening}
          onChange={(event) => state.setFilters({ opening: event.target.value })}
        >
          <option value="">{m.gameList.all}</option>
          {openingOptions.map((option) => (
            <option key={option.key || '(none)'} value={option.key}>
              {option.label} ({option.count})
            </option>
          ))}
        </select>
        {state.facetsQuery.isPending ? <span className="defer-indicator chip">{m.gameList.facetsLoading}</span> : null}
      </div>

      <div role="group" aria-labelledby="filter-period" className="list-period">
        <span id="filter-period" className="list-field-label">
          {m.gameList.filterPeriod}
        </span>
        <input
          aria-label={m.gameList.since}
          className="list-input"
          type="date"
          value={values.since}
          onChange={(event) => state.setFilters({ since: event.target.value })}
        />
        <input
          aria-label={m.gameList.until}
          className="list-input"
          type="date"
          value={values.until}
          onChange={(event) => state.setFilters({ until: event.target.value })}
        />
      </div>

      <div>
        <Button variant="quiet" onClick={state.resetFilters} disabled={state.noFilters && !state.search}>
          {m.gameList.resetFilters}
        </Button>
      </div>
    </div>
  )
}

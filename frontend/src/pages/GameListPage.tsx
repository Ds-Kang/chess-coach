/**
 * The game list (thousands of games).
 *
 * - Cursor pagination, 50 at a time, with infinite scroll; never the whole set at once.
 * - The opening filter is a combo box built from the `/api/games/facets` values, so it only offers openings that exist.
 * - Search and filter input is debounced by `debounce_analysis_ms` (180 ms) so the server is not hit per keystroke.
 * - The only loading indicator is a skeleton; no spinners.
 * - Filters live in the URL search parameters (`?tc=&opening=&color=&result=&analysis=&since=&until=&q=`) so they
 *   survive list → review → back. Changes use `replace`; one history entry per filter touch would make back go to the
 *   wrong list. The search text is screen state while typing and moves to the URL after 180 ms.
 * - Below 1024px (one column), filters and "import games" fold into a `<details>` row (filters folded, import
 *   unfolded when the DB is empty) with the list right below. Below 768px rows become cards, because the 8-column
 *   table needs ~750px to avoid clipping. Wide screens keep the table with the whole row clickable.
 * - The three analysis states look different: "analysed" (accent chip with my accuracy, the opponent's beside it) / "not analysed"
 *   (dim text) / "stopped" (warning colour + "open to continue").
 */

import { useCallback, useMemo, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router'

import { m } from '../i18n'
import { syncStatusText, useAccountSync, useSyncStatus } from '../lib/accountSync'
import { useAccounts, useGames } from '../lib/api'
import { useDocumentTitle, useMediaQuery } from '../lib/hooks'
import { reviewPath } from '../lib/routes'
import ImportAccounts from '../panels/ImportAccounts'
import ImportPgn from '../panels/ImportPgn'
import type { GameSummary } from '../types'
import { Button } from '../ui/Button'
import { EmptyState, ErrorBanner, SkeletonList } from '../ui/Feedback'
import { Panel } from '../ui/Panel'
import { FilterFields } from './games/FilterFields'
import { GameCard, GameRow } from './games/gameRows'
import { ToolsRow } from './games/ToolsRow'
import { useGameFilters } from './games/useGameFilters'
import { useInfiniteSentinel } from './games/useInfiniteSentinel'
import { Welcome } from './games/Welcome'

export default function GameListPage(): ReactNode {
  const navigate = useNavigate()
  useDocumentTitle(m.gameList.docTitle)
  // Checks saved usernames on entry and when the tab becomes visible again. The review page doesn't.
  useAccountSync()
  const sync = useSyncStatus()
  /** The check status is reported only when usernames are saved (a failed request isn't reported either). */
  const hasAccounts = (useAccounts().data?.accounts.length ?? 0) > 0
  /** 1024 and up: imports and the filter bar sit open above the list. Narrower: two collapsible rows + the list. */
  const sidebar = useMediaQuery('(min-width: 1024px)')
  /** Below 768: cards instead of the table (the 8-column table needs ~750px to avoid clipping). */
  const cards = useMediaQuery('(max-width: 767px)')

  const filterState = useGameFilters()
  const { debouncedSearch, filters, activeFilters, noFilters, resetFilters } = filterState

  const gamesQuery = useGames(filters)

  const items = useMemo(
    () => (gamesQuery.data?.pages ?? []).flatMap((page) => page.items),
    [gamesQuery.data],
  )
  const totalEstimate = gamesQuery.data?.pages?.[0]?.total_estimate ?? 0

  const { isFetchNextPageError, fetchNextPage } = gamesQuery
  const sentinelRef = useInfiniteSentinel(gamesQuery)

  /** Zero games with no filter set means the DB is empty (first run). Not the filters' fault. */
  const emptyDb = noFilters && !gamesQuery.isPending && !gamesQuery.isError && items.length === 0

  /** Collapsible rows. null = the user hasn't touched it yet → filters folded, import unfolded only when the DB is empty. */
  const [filtersOpen, setFiltersOpen] = useState<boolean | null>(null)
  const [importOpen, setImportOpen] = useState<boolean | null>(null)
  /** The wide screen's collapsible "Paste PGN" row. Unfolded from the start when the DB is empty. */
  const [pgnOpen, setPgnOpen] = useState<boolean | null>(null)

  const openGame = useCallback((game: GameSummary) => navigate(reviewPath(game.id)), [navigate])
  const openImported = (gameId: string) => navigate(reviewPath(gameId))

  /** The empty list's "Go add a username": unfolds the import row if folded and focuses the first username input. */
  const focusImport = () => {
    setImportOpen(true)
    // Look it up on the frame after unfolding (inputs inside a folded <details> can't take focus).
    requestAnimationFrame(() => {
      // With saved usernames, the input is inside the account card's folded "Manage usernames"; unfold it first. The
      // card picks up the open state from the `toggle` event.
      const manage = document.querySelector<HTMLDetailsElement>('details.import-manage')
      if (manage && !manage.open) manage.open = true
      // An empty input if there is one (the place to type), otherwise the first.
      const inputs = [...document.querySelectorAll<HTMLInputElement>('.import-form .import-input')]
      const input = inputs.find((el) => el.value.trim() === '') ?? inputs[0]
      if (!input) return
      input.focus()
      input.scrollIntoView({ block: 'center' })
    })
  }

  const filterFields = <FilterFields state={filterState} />

  const imports = (
    <>
      {/* When an import finishes, the panel invalidates the list, facets (`['games']`) and saved usernames itself. */}
      <ImportAccounts />
      <ImportPgn onImported={openImported} />
    </>
  )

  const list = (
    <div className="list-main">
      {/* If only the next page failed, the list already loaded stays. That error is reported separately below the list. */}
      {gamesQuery.isError && !isFetchNextPageError ? (
        <ErrorBanner>{gamesQuery.error?.messageKo ?? m.gameList.listFailed}</ErrorBanner>
      ) : null}

      {gamesQuery.isPending ? (
        <SkeletonList className="defer-indicator" count={4} label={m.gameList.listLoading} />
      ) : null}

      {/* On error the empty-list text isn't shown: it isn't "no games" but "couldn't load". The empty state has one
          next-step button: on first run, to the username input; if filtered, clear the filters. */}
      {!gamesQuery.isPending && !gamesQuery.isError && items.length === 0 ? (
        <EmptyState icon="♙">
          {noFilters ? (
            <>
              <p>{m.gameList.emptyDb}</p>
              <Button onClick={focusImport}>{m.gameList.emptyDbAction}</Button>
            </>
          ) : (
            <>
              <p>{m.gameList.emptyFiltered}</p>
              <Button onClick={resetFilters}>{m.gameList.clearFilters}</Button>
            </>
          )}
        </EmptyState>
      ) : null}

      {items.length > 0 && cards ? (
        <ul className="game-cards" aria-label={m.gameList.listLabel}>
          {items.map((game) => (
            <GameCard key={game.id} game={game} />
          ))}
        </ul>
      ) : null}

      {items.length > 0 && !cards ? (
        <Panel>
          {/* The 8-column table overflows at narrow widths; `.table-scroll` scrolls horizontally instead of widening
              the page. It is `position: relative` so the off-screen text inside doesn't widen the page. */}
          <div className="table-scroll">
            <table className="table table-games">
              <caption className="visually-hidden">{m.gameList.tableCaption}</caption>
              <thead>
                <tr>
                  <th>{m.gameList.columns.result}</th>
                  <th>{m.gameList.columns.opponent}</th>
                  <th className="num">{m.gameList.columns.rating}</th>
                  <th>{m.gameList.columns.opening}</th>
                  <th className="num">{m.gameList.columns.moves}</th>
                  <th>{m.gameList.columns.time}</th>
                  <th className="num">{m.gameList.columns.date}</th>
                  <th>{m.gameList.columns.analysis}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((game) => (
                  <GameRow key={game.id} game={game} onOpen={openGame} />
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      ) : null}

      <div ref={sentinelRef} style={{ height: 1 }} />

      {isFetchNextPageError ? (
        <ErrorBanner
          style={{ marginTop: 'var(--sp-3)' }}
          onRetry={() => void fetchNextPage()}
          retryLabel={m.gameList.retry}
        >
          <span>{gamesQuery.error?.messageKo ?? m.gameList.nextFailed}</span>
        </ErrorBanner>
      ) : null}

      {gamesQuery.isFetchingNextPage ? (
        <SkeletonList className="defer-indicator" count={2} style={{ marginTop: 'var(--sp-3)' }} />
      ) : null}

      {!gamesQuery.hasNextPage && items.length > 0 ? (
        <p className="list-end">{m.gameList.end}</p>
      ) : null}
    </div>
  )

  const head = (
    <div className="list-head">
      <h1 className="list-title">{m.gameList.title}</h1>
      <span className="num list-count">
        {items.length > 0 ? m.gameList.count(items.length, totalEstimate) : ''}
      </span>
    </div>
  )

  // First run (no games, no filters, no search): a welcome with three steps instead of an empty list. The list layout
  // comes back with the first page of games (the import card reattaches to a running import on remount).
  if (emptyDb && !debouncedSearch) {
    return <Welcome onImported={openImported} />
  }

  // Wide screens: one column. Imports (username · PGN) in one row at the top, the filter bar below, then the list.
  if (sidebar) {
    return (
      <>
        {head}
        <div className="list-layout">
          {/* One import row: account card (a one-line summary when usernames are saved) | Paste PGN (collapsible).
              Saves height so the list fits on the first screen. */}
          <div className="list-imports">
            <ImportAccounts />
            <ToolsRow
              className="list-pgn"
              open={pgnOpen ?? emptyDb}
              onToggle={setPgnOpen}
              summary={
                <>
                  <h2 className="panel-title">{m.gameList.pgnTitle}</h2>
                  <span className="list-tools-hint">{m.gameList.pgnHint}</span>
                </>
              }
            >
              <ImportPgn onImported={openImported} />
            </ToolsRow>
          </div>
          {/* The filter bar is one surface with no header row — saves height so the list fits on the first screen. The
              heading stays for screen readers. */}
          <Panel className="list-filterbar" title={m.gameList.filters} titleId="filters-title" hideTitle>
            <div className="panel-body">{filterFields}</div>
          </Panel>
          {list}
        </div>
      </>
    )
  }

  // One column: the list right below two collapsible rows (filters · import). The first card is on the first screen.
  const importCollapsed = !(importOpen ?? emptyDb)
  const syncText = sync.manual ? m.gameList.importing : syncStatusText(sync)
  const importHint = importCollapsed && hasAccounts && syncText ? syncText : m.gameList.importHint
  return (
    <>
      {head}
      <ToolsRow
        open={filtersOpen ?? false}
        onToggle={setFiltersOpen}
        summary={
          <>
            <h2 className="panel-title">{m.gameList.filters}</h2>
            {activeFilters > 0 ? (
              <span className="chip chip-accent">{m.gameList.activeFilters(activeFilters)}</span>
            ) : null}
          </>
        }
      >
        {filterFields}
      </ToolsRow>
      <ToolsRow
        open={importOpen ?? emptyDb}
        onToggle={setImportOpen}
        summary={
          <>
            <span>{m.gameList.importTitle}</span>
            {/* The automatic check's result goes in the hint slot only while folded; unfolded, a line inside the card
                shows and announces the same text. During a manual import it just says so. */}
            <span className="list-tools-hint">{importHint}</span>
          </>
        }
      >
        {imports}
      </ToolsRow>
      {list}
    </>
  )
}

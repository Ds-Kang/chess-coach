/**
 * The route table.
 *
 * - `/`            the game list
 * - `/games/:id`   review
 * - `/style`       playstyle (`?tc=bullet|blitz|rapid`)
 * - `/settings`    settings: accounts and sync, auto-sync, coach (AI) provider
 * - `/dev/*`       the developer page; registered at all only when `VITE_DEV_TOOLS === '1'`
 *                  (the backend also mounts `/api/dev` only with `CHESS_TUTOR_DEV=1`)
 *
 * In production FastAPI falls back to `index.html` for GETs other than `/api` and `/assets`.
 */

import { lazy, Suspense, type ReactNode } from 'react'
import {
  createBrowserRouter,
  Link,
  Outlet,
  ScrollRestoration,
  NavLink,
  isRouteErrorResponse,
  useRouteError,
} from 'react-router'

import { m } from './i18n'
import { useDocumentTitle } from './lib/hooks'
import { ThemeToggle } from './panels/ThemeToggle'
import { useAppearanceSync } from './lib/appearanceSync'

const GameListPage = lazy(() => import('./pages/GameListPage'))
const ReviewPage = lazy(() => import('./pages/ReviewPage'))
/**
 * New screens go in an object: every capitalised top-level lazy constant adds one oxlint only-export-components
 * warning.
 */
const pages = {
  Playstyle: lazy(() => import('./pages/PlaystylePage')),
  Settings: lazy(() => import('./pages/SettingsPage')),
}

/** Whether the developer pages go into the bundle. When off, the `/dev/*` routes do not exist at all. */
const DEV_TOOLS = import.meta.env.VITE_DEV_TOOLS === '1'

/**
 * `lazy()` is not marked as a side-effect-free call, so calling it unconditionally creates the developer chunks
 * (DevLabPage, tabs) even in a build with it off. When `DEV_TOOLS` folds to false at build time this whole ternary
 * disappears and no dev-screen text is left in the production bundle.
 */
const DevLabPage = DEV_TOOLS ? lazy(() => import('./pages/DevLabPage')) : null

/** The loading indicator is a skeleton, not a spinner: a spinning circle gives no progress information. */
function PageSkeleton(): ReactNode {
  return (
    <div className="page-skeleton" aria-busy="true" aria-live="polite">
      <span className="visually-hidden">{m.app.loading}</span>
      <div className="skeleton skeleton-title" />
      <div className="skeleton skeleton-line" />
      <div className="skeleton skeleton-line" />
      <div className="skeleton skeleton-block" />
    </div>
  )
}

function RootLayout(): ReactNode {
  useAppearanceSync()
  return (
    <div className="app-shell">
      <header className="app-header">
        <Link className="app-brand" to="/">
          {/* App icon (the same picture as the favicon and the exe). The text next to it gives the name; on the
              narrowest phones it is hidden visually but still names the link. */}
          <img className="app-brand-icon" src="/favicon.svg" alt="" width={22} height={22} />
          <span className="app-brand-name">{m.app.title}</span>
        </Link>
        {/* NavLink puts aria-current="page" on the current screen's link — weight and an underline bar, not text
            underlining, mark where you are. */}
        <nav className="app-nav" aria-label={m.app.mainMenu}>
          <NavLink to="/" end>
            {m.app.navGames}
          </NavLink>
          <NavLink to="/style">{m.app.navStyle}</NavLink>
          <NavLink to="/settings">{m.app.navSettings}</NavLink>
          {DEV_TOOLS ? <NavLink to="/dev">{m.app.navDev}</NavLink> : null}
        </nav>
        <ThemeToggle />
      </header>
      <main className="app-main">
        <Suspense fallback={<PageSkeleton />}>
          <Outlet />
        </Suspense>
      </main>
      {/* A new screen starts at the top, and going back returns to where you left.
          Without this, the review page opened scrolled down as far as you had scrolled in the list. */}
      <ScrollRestoration />
    </div>
  )
}

function ErrorPage(): ReactNode {
  const error = useRouteError()
  let title = m.app.errorTitle
  let detail = ''

  if (isRouteErrorResponse(error)) {
    title = error.status === 404 ? m.app.notFoundTitle : m.app.serverError(error.status)
    detail = typeof error.data === 'string' ? error.data : ''
  } else if (error instanceof Error) {
    detail = error.message
  }
  useDocumentTitle(title)

  return (
    <div className="error-page" role="alert">
      <h1>{title}</h1>
      {detail ? <p className="error-detail">{detail}</p> : null}
      <Link to="/">{m.app.backToList}</Link>
    </div>
  )
}

function NotFound(): ReactNode {
  useDocumentTitle(m.app.notFoundDocTitle)
  return (
    <div className="error-page">
      <h1>{m.app.notFoundTitle}</h1>
      <Link to="/">{m.app.backToList}</Link>
    </div>
  )
}

const devRoutes = DevLabPage ? [{ path: 'dev/*', element: <DevLabPage /> }] : []

export const router = createBrowserRouter([
  {
    path: '/',
    element: <RootLayout />,
    errorElement: <ErrorPage />,
    children: [
      { index: true, element: <GameListPage /> },
      { path: 'games/:gameId', element: <ReviewPage /> },
      { path: 'style', element: <pages.Playstyle /> },
      { path: 'settings', element: <pages.Settings /> },
      ...devRoutes,
      { path: '*', element: <NotFound /> },
    ],
  },
])

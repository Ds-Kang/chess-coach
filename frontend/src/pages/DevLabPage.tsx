/**
 * The developer page `/dev/*`: a place to experiment and measure performance. Of the user-facing rules only "never
 * show FENs" is lifted; no spinners, no meaning by colour alone, and the LLM only when a button is pressed still hold.
 *
 * - The red `SimBar` on top (simulator, engine pools, running experiments) stays across tab switches.
 * - Every tab is `React.lazy`, so nothing mixes into the main bundle unless `/dev` is opened. The router registers
 *   this page only when `VITE_DEV_TOOLS === '1'`.
 * - Tab addresses are `/dev/<id>`.
 */

import { Suspense, lazy, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router'

import { DEV_ENABLED } from '../lib/api'
import { useDocumentTitle } from '../lib/hooks'
import { SimBar } from '../dev/SimBar'

const HealthTab = lazy(() => import('../dev/HealthTab'))
const EngineLabTab = lazy(() => import('../dev/EngineLabTab'))
const BenchTab = lazy(() => import('../dev/BenchTab'))
const PerfTab = lazy(() => import('../dev/PerfTab'))
const FactSheetTab = lazy(() => import('../dev/FactSheetTab'))
const PromptLabTab = lazy(() => import('../dev/PromptLabTab'))
const OverlayGalleryTab = lazy(() => import('../dev/OverlayGalleryTab'))

type TabId = 'health' | 'engine' | 'bench' | 'perf' | 'factsheet' | 'prompt' | 'overlay'

const TABS: { id: TabId; label: string; hint: string }[] = [
  { id: 'health', label: 'Health', hint: 'engine pools · LLM provider · DB · processes' },
  { id: 'engine', label: 'Engine lab', hint: 'overlay settings A/B on one board' },
  { id: 'bench', label: 'Bench', hint: 'docs/bench · private/bench viewer + new runs' },
  { id: 'perf', label: 'Performance', hint: 'p50/p95/p99 per route' },
  { id: 'factsheet', label: 'Fact sheet', hint: 'board + JSON + linter' },
  { id: 'prompt', label: 'Prompt lab', hint: 'compare providers (calls only on button press)' },
  { id: 'overlay', label: 'Overlays', hint: 'every colour and line shape + colour-vision simulator' },
]

function tabFromPath(pathname: string): TabId {
  const rest = pathname.replace(/^\/dev\/?/, '').split('/')[0]
  const hit = TABS.find((t) => t.id === rest)
  return hit ? hit.id : 'health'
}

function TabSkeleton(): ReactNode {
  return (
    <div className="page-skeleton" aria-busy="true" aria-live="polite">
      <span className="visually-hidden">loading the tab</span>
      <div className="skeleton skeleton-title" />
      <div className="skeleton skeleton-line" />
      <div className="skeleton skeleton-block" />
    </div>
  )
}

function renderTab(tab: TabId): ReactNode {
  switch (tab) {
    case 'engine':
      return <EngineLabTab />
    case 'bench':
      return <BenchTab />
    case 'perf':
      return <PerfTab />
    case 'factsheet':
      return <FactSheetTab />
    case 'prompt':
      return <PromptLabTab />
    case 'overlay':
      return <OverlayGalleryTab />
    case 'health':
    default:
      return <HealthTab />
  }
}

export default function DevLabPage(): ReactNode {
  const location = useLocation()
  const tab = tabFromPath(location.pathname)
  const current = TABS.find((t) => t.id === tab)
  useDocumentTitle(current ? `Dev · ${current.label}` : 'Dev')

  return (
    <div style={{ display: 'grid', gap: 'var(--sp-3)' }}>
      <SimBar />

      {!DEV_ENABLED ? (
        <p className="error-banner" role="alert">
          <code className="mono">VITE_DEV_TOOLS</code> is not '1'. The backend <code className="mono">/api/dev</code>
          is also mounted only with <code className="mono">CHESS_TUTOR_DEV=1</code> — both must be on for this screen to work.
        </p>
      ) : null}

      <nav
        aria-label="Dev tabs"
        style={{
          display: 'flex',
          gap: 4,
          flexWrap: 'wrap',
          padding: '0 var(--gutter)',
          borderBottom: '1px solid var(--border)',
        }}
      >
        {TABS.map((t) => {
          const on = t.id === tab
          return (
            <Link
              key={t.id}
              to={`/dev/${t.id}`}
              title={t.hint}
              aria-current={on ? 'page' : undefined}
              style={{
                padding: '6px 10px',
                borderRadius: 'var(--radius-row) var(--radius-row) 0 0',
                border: '1px solid',
                borderColor: on ? 'var(--border)' : 'transparent',
                borderBottomColor: on ? 'var(--bg)' : 'transparent',
                marginBottom: -1,
                background: on ? 'var(--bg)' : 'transparent',
                color: on ? 'var(--text)' : 'var(--text-muted)',
                fontWeight: on ? 700 : 400,
                textDecoration: 'none',
                fontSize: 'var(--fs-sm)',
              }}
            >
              {t.label}
            </Link>
          )
        })}
      </nav>

      <div style={{ padding: '0 var(--gutter) var(--sp-6)' }}>
        <p className="text-muted text-sm" style={{ margin: '0 0 var(--sp-3)' }}>
          {current?.hint}
        </p>
        <Suspense fallback={<TabSkeleton />}>{renderTab(tab)}</Suspense>
      </div>
    </div>
  )
}

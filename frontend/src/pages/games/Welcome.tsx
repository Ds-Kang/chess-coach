/** First run: no games yet — a welcome with three steps instead of an empty list. */

import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { m } from '../../i18n'
import ImportAccounts from '../../panels/ImportAccounts'
import ImportPgn from '../../panels/ImportPgn'
import { cx } from '../../ui/cx'

/** One numbered step of the first-run welcome. */
function WelcomeStep({
  n,
  title,
  current = false,
  children,
}: {
  n: number
  title: ReactNode
  current?: boolean
  children: ReactNode
}): ReactNode {
  return (
    <li className={cx('welcome-step', current && 'is-current')}>
      <span className="welcome-num" aria-hidden="true">
        {n}
      </span>
      <div className="welcome-body">
        <h2 className="welcome-step-title">{title}</h2>
        {children}
      </div>
    </li>
  )
}

export function Welcome({ onImported }: { onImported: (gameId: string) => void }): ReactNode {
  const w = m.gameList.welcome
  return (
    <div className="welcome">
      <h1 className="welcome-title">{w.title}</h1>
      <p className="welcome-lead">{w.lead}</p>
      <ol className="welcome-steps" aria-label={w.stepsLabel}>
        <WelcomeStep n={1} title={w.step1} current>
          <ImportAccounts />
          <details className="welcome-pgn">
            <summary>{w.pgn}</summary>
            <ImportPgn onImported={onImported} />
          </details>
        </WelcomeStep>
        <WelcomeStep
          n={2}
          title={
            <>
              {w.step2} <span className="welcome-optional">{w.optional}</span>
            </>
          }
        >
          <p>
            {w.step2Body} <Link to="/settings">{w.step2Link}</Link>
          </p>
        </WelcomeStep>
        <WelcomeStep n={3} title={w.step3}>
          <p>{w.step3Body}</p>
        </WelcomeStep>
      </ol>
    </div>
  )
}

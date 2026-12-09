/** One saved username in "Manage usernames": its record, [new games only], [re-import from scratch], [remove]. */

import type { ReactNode } from 'react'

import { formatDateTime, platformName } from '../../lib/format'
import { accountKeyOf } from '../../store/importStore'
import type { Account, ImportPlatform } from '../../types'
import { Button } from '../../ui/Button'
import { InlineConfirm } from '../../ui/InlineConfirm'
import { coveredText, T, toEpochSeconds, type ConfirmKind } from './importCopy'

export function AccountRow({
  account,
  platform,
  importingThis,
  busy,
  confirming,
  removePending,
  removeError,
  onStart,
  onRefetch,
  onRemove,
  onOpenConfirm,
  onCloseConfirm,
}: {
  account: Account
  /** null for a platform this screen cannot import from. */
  platform: ImportPlatform | null
  /** This username is being imported now (it cannot be removed meanwhile). */
  importingThis: boolean
  /** An import of this platform is starting or running. */
  busy: boolean
  confirming: ConfirmKind | null
  removePending: boolean
  /** Why removing this row failed, or null. */
  removeError: string | null
  onStart: () => void
  onRefetch: () => void
  onRemove: () => void
  onOpenConfirm: (kind: ConfirmKind) => void
  onCloseConfirm: (kind: ConfirmKind) => void
}): ReactNode {
  const key = accountKeyOf(account.platform, account.username)
  const nameId = `import-name-${key}`
  const lastAt = toEpochSeconds(account.last_import_at)
  return (
        <li className="import-account">
          <div className="import-account-name" id={nameId}>
            <span className="chip">{platformName(account.platform)}</span>
            <strong className="import-username">{account.username}</strong>
          </div>
          <div className="import-account-meta">
            <span>
              {T.lastImport}{' '}
              <span className="num">{lastAt ? formatDateTime(lastAt) : T.never}</span>
            </span>
            <span className="num">{T.games(account.games)}</span>
          </div>
          <p className="import-account-range">{coveredText(account)}</p>

          {confirming === 'refetch' && platform ? (
            <InlineConfirm
              className="import-actions"
              labelledBy={nameId}
              text={T.refetchConfirm}
              textClassName="import-confirm-text"
              confirmLabel={T.refetchGo}
              confirmDisabled={busy}
              onConfirm={() => {
                if (!busy) onRefetch()
              }}
              keepId={`import-keep-${key}`}
              keepLabel={T.keep}
              onCancel={() => onCloseConfirm('refetch')}
            />
          ) : confirming === 'remove' ? (
            <InlineConfirm
              className="import-actions"
              labelledBy={nameId}
              text={T.removeConfirm}
              textClassName="import-confirm-text"
              confirmLabel={removePending ? T.removing : T.removeGo}
              confirmDisabled={removePending}
              onConfirm={onRemove}
              keepId={`import-keep-${key}`}
              keepLabel={T.keep}
              onCancel={() => onCloseConfirm('remove')}
              blocked={removePending}
            />
          ) : (
            <div className="import-actions">
              {platform ? (
                <Button
                  aria-describedby={nameId}
                  aria-disabled={busy || undefined}
                  onClick={onStart}
                >
                  {T.newOnly}
                </Button>
              ) : null}
              {platform ? (
                // Not the default action. Kept as a quiet button and confirmed once more.
                <Button
                  variant="quiet"
                  id={`import-refetch-${key}`}
                  aria-describedby={nameId}
                  aria-disabled={busy || undefined}
                  onClick={() => {
                    if (!busy) onOpenConfirm('refetch')
                  }}
                >
                  {T.refetch}
                </Button>
              ) : null}
              <Button
                variant="quiet"
                id={`import-remove-${key}`}
                aria-describedby={nameId}
                aria-disabled={importingThis || undefined}
                onClick={() => {
                  if (!importingThis) onOpenConfirm('remove')
                }}
              >
                {T.remove}
              </Button>
            </div>
          )}

          {removeError !== null ? (
            <p className="import-field-error" role="alert">
              {removeError}
            </p>
          ) : null}
        </li>
  )
}

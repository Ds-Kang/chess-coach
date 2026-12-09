/**
 * Import by username (Lichess, Chess.com): each filled field starts its own import, after the server's username regex
 * passes. Coming back reattaches with the id in `importStore`, never a new import. Imports started by the automatic
 * check (`lib/accountSync.ts`) attach quietly (`AutoImportWatch`); [Import] takes them over with a bar (`takeOver`).
 */

import { useLayoutEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { flushSync } from 'react-dom'
import { useQueryClient } from '@tanstack/react-query'

import { createImport, errorMessage, fetchImport, qk, useAccounts, useDeleteAccount } from '../lib/api'
import { useSyncStatus } from '../lib/accountSync'
import { platformName } from '../lib/format'
import { accountKeyOf, isImportLive, isTerminalImportState, useImportStore } from '../store/importStore'
import type { Account, ImportPlatform } from '../types'
import { Button } from '../ui/Button'
import { ErrorBanner } from '../ui/Feedback'
import { Panel } from '../ui/Panel'
import { AccountRow } from './imports/AccountRow'
import {
  announceText,
  asPlatform,
  coveredText,
  PLATFORMS,
  recency,
  T,
  USERNAME_HINT,
  USERNAME_RE,
  type ByPlatform,
  type ConfirmKind,
} from './imports/importCopy'
import { AutoImportWatch, ImportRun } from './imports/ImportRun'
import { FinishedOnlyNote, UsernameFields } from './imports/UsernameFields'

export function ImportAccounts(): ReactNode {
  const queryClient = useQueryClient()
  const accountsQuery = useAccounts()
  const removal = useDeleteAccount()
  const byPlatform = useImportStore((s) => s.byPlatform)
  const begin = useImportStore((s) => s.begin)
  const apply = useImportStore((s) => s.apply)
  const takeOver = useImportStore((s) => s.takeOver)
  const autoChecks = useImportStore((s) => s.autoChecks)
  const sync = useSyncStatus()

  /** User edits only; untouched inputs show saved usernames, computed in render rather than copied in an effect. */
  const [drafts, setDrafts] = useState<ByPlatform<string>>({})
  const [fieldErrors, setFieldErrors] = useState<ByPlatform<string>>({})
  const [startErrors, setStartErrors] = useState<ByPlatform<string>>({})
  const [starting, setStarting] = useState<ByPlatform<boolean>>({})
  /** The hint when submitted with empty inputs. */
  const [formError, setFormError] = useState<string | null>(null)
  /** The row confirming "Remove" or "Re-import"; inline, no dialog. */
  const [confirm, setConfirm] = useState<{ key: string; kind: ConfirmKind } | null>(null)

  /** With saved usernames the card is a one-line summary that keeps the game list on the first screen. */
  const [manageOpen, setManageOpen] = useState(false)

  const inputRefs = useRef<ByPlatform<HTMLInputElement | null>>({})
  /** Decides whether to move focus when the card turns into the one-line summary. */
  const submittedRef = useRef(false)
  const submitRef = useRef<HTMLButtonElement | null>(null)
  const savedTitleRef = useRef<HTMLHeadingElement | null>(null)

  const accounts = useMemo(
    () => [...(accountsQuery.data?.accounts ?? [])].sort((a, b) => recency(b) - recency(a)),
    [accountsQuery.data],
  )
  const prefill = useMemo(() => {
    const out: ByPlatform<string> = {}
    for (const account of accounts) {
      const platform = asPlatform(account.platform)
      if (platform && out[platform] === undefined) out[platform] = account.username
    }
    return out
  }, [accounts])

  const valueOf = (platform: ImportPlatform) => drafts[platform] ?? prefill[platform] ?? ''
  const busy = (platform: ImportPlatform) =>
    Boolean(starting[platform]) || isImportLive(byPlatform[platform])
  const targets = PLATFORMS.filter((p) => !busy(p) && valueOf(p).trim() !== '')

  /** `full` is for "Re-import from scratch"; the default fetches only games newer than the imported period. */
  const start = async (platform: ImportPlatform, username: string, full = false) => {
    if (busy(platform)) return
    setStarting((prev) => ({ ...prev, [platform]: true }))
    setStartErrors((prev) => ({ ...prev, [platform]: undefined }))
    try {
      // A running import for the same username returns its id (the automatic check's too), so it never runs twice.
      const created = await createImport(platform, username, full)
      takeOver(created.import_id)
      begin(platform, created.import_id, username, created.state)
      void queryClient.invalidateQueries({ queryKey: qk.accounts() })
      if (isTerminalImportState(created.state)) {
        // Ended at once, so no stream is opened: fetch one snapshot for the summary or failure reason.
        const snapshot = await fetchImport(created.import_id).catch(() => null)
        if (snapshot) apply(platform, created.import_id, snapshot)
      }
    } catch (error) {
      setStartErrors((prev) => ({
        ...prev,
        [platform]: errorMessage(error, T.startFailed),
      }))
    } finally {
      setStarting((prev) => ({ ...prev, [platform]: false }))
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (targets.length === 0) {
      const blank = PLATFORMS.filter((p) => !busy(p))
      if (blank.length > 0 && blank.every((p) => valueOf(p).trim() === '')) {
        setFormError(T.needUsername)
        // Inputs in the folded "Manage usernames" can't take focus.
        flushSync(() => setManageOpen(true))
        inputRefs.current[blank[0]]?.focus()
      }
      return
    }
    setFormError(null)
    const errors: ByPlatform<string> = {}
    for (const platform of targets) {
      if (!USERNAME_RE[platform].test(valueOf(platform).trim())) {
        errors[platform] = USERNAME_HINT[platform]
      }
    }
    setFieldErrors(errors)
    const firstBad = PLATFORMS.find((p) => errors[p])
    if (firstBad) {
      flushSync(() => setManageOpen(true))
      inputRefs.current[firstBad]?.focus()
      return
    }
    submittedRef.current = !compact
    for (const platform of targets) void start(platform, valueOf(platform).trim())
  }

  const openConfirm = (key: string, kind: ConfirmKind) => {
    // Not while another row is being removed: a reset would skip that row's completion.
    if (kind === 'remove' && !removal.isPending) removal.reset()
    flushSync(() => setConfirm({ key, kind }))
    document.getElementById(`import-keep-${key}`)?.focus()
  }

  /** Returns focus to the button that opened the confirmation. */
  const closeConfirm = (key: string, kind: ConfirmKind) => {
    flushSync(() => setConfirm(null))
    document.getElementById(`import-${kind}-${key}`)?.focus()
  }

  const refetch = (platform: ImportPlatform, account: Account) => {
    const key = accountKeyOf(account.platform, account.username)
    closeConfirm(key, 'refetch')
    void start(platform, account.username, true)
  }

  const remove = (account: Account) => {
    if (removal.isPending) return
    removal.mutate(
      { platform: account.platform, username: account.username },
      {
        onSuccess: () => {
          setConfirm(null)
          // The row is gone; focus the list heading, else the import button.
          window.requestAnimationFrame(() => (savedTitleRef.current ?? submitRef.current)?.focus())
        },
      },
    )
  }

  const compact = accounts.length > 0

  // When the first username is saved the pressed [Import] disappears; focus the summary's [Import] so it does not fall to
  // <body>. Only after a submit from this card: usernames arriving late on a refresh must not take focus (Enter would
  // start an import).
  const wasCompact = useRef(compact)
  useLayoutEffect(() => {
    const became = compact && !wasCompact.current
    wasCompact.current = compact
    if (!became || !submittedRef.current) return
    submittedRef.current = false
    const active = document.activeElement
    if (!active || active === document.body) submitRef.current?.focus()
  }, [compact])

  const onFieldChange = (platform: ImportPlatform, next: string) => {
    setDrafts((prev) => ({ ...prev, [platform]: next }))
    if (fieldErrors[platform]) setFieldErrors((prev) => ({ ...prev, [platform]: undefined }))
    if (formError) setFormError(null)
  }
  const usernameFields = (
    <UsernameFields
      valueOf={valueOf}
      busy={busy}
      errors={fieldErrors}
      formError={formError}
      onChange={onFieldChange}
      inputRefs={inputRefs}
    />
  )

  const announce = PLATFORMS.map((p) => {
    const entry = byPlatform[p]
    return entry ? announceText(p, entry) : ''
  })
    .filter(Boolean)
    .join(' ')

  return (
    <Panel className="import-card" title={T.title} titleId="import-accounts-title">
      <div className="panel-body import-body">
        {compact ? (
          <div className="import-summary">
            <div className="import-summary-text">
              <ul className="import-summary-list">
                {accounts.map((account) => (
                  <li key={accountKeyOf(account.platform, account.username)}>
                    <span className="chip">{platformName(account.platform)}</span>{' '}
                    <strong className="import-username">{account.username}</strong>{' '}
                    <span className="import-account-range">{coveredText(account)}</span>
                  </li>
                ))}
              </ul>
              <FinishedOnlyNote />
              {/* Quiet status: no alert role; only state-change text is live, not "N minutes ago". */}
              <p className="import-sync-status">
                {sync.quiet}
                {sync.quiet && sync.live ? ' · ' : null}
                <span aria-live="polite" aria-atomic="true">
                  {sync.live}
                </span>
              </p>
            </div>
            <Button
              variant="primary"
              ref={submitRef}
              type="submit"
              form="import-form"
              aria-disabled={targets.length === 0 || undefined}
            >
              {T.submit}
            </Button>
          </div>
        ) : null}

        {compact ? (
          <details
            className="import-manage"
            open={manageOpen}
            onToggle={(event) => setManageOpen(event.currentTarget.open)}
          >
            <summary>{T.manage}</summary>
            <div className="import-manage-body">
              <form id="import-form" className="import-form" onSubmit={submit} noValidate>
                {usernameFields}
                {/* The only submit button is the summary row's [Import], tied by its `form` attribute. */}
              </form>

              {accounts.length > 0 ? (
                <div>
                  <h3 id="import-saved-title" ref={savedTitleRef} tabIndex={-1} className="import-subhead">
                    {T.saved}
                  </h3>
                  <ul className="import-accounts" aria-labelledby="import-saved-title">
                    {accounts.map((account) => {
                      const key = accountKeyOf(account.platform, account.username)
                      const platform = asPlatform(account.platform)
                      const entry = platform ? byPlatform[platform] : undefined
                      const importingThis =
                        isImportLive(entry) && entry?.username.toLowerCase() === account.username.toLowerCase()
                      const confirming = confirm?.key === key ? confirm.kind : null
                      const removeFailed =
                        removal.isError &&
                        removal.variables !== undefined &&
                        accountKeyOf(removal.variables.platform, removal.variables.username) === key
                      return (
                        <AccountRow
                          key={key}
                          account={account}
                          platform={platform}
                          importingThis={importingThis}
                          busy={platform ? busy(platform) : false}
                          confirming={confirming}
                          removePending={removal.isPending}
                          removeError={removeFailed ? (removal.error?.messageKo ?? T.removeFailed) : null}
                          onStart={() => {
                            if (platform) void start(platform, account.username)
                          }}
                          onRefetch={() => {
                            if (platform) refetch(platform, account)
                          }}
                          onRemove={() => remove(account)}
                          onOpenConfirm={(kind) => openConfirm(key, kind)}
                          onCloseConfirm={(kind) => closeConfirm(key, kind)}
                        />
                      )
                    })}
                  </ul>
                </div>
              ) : null}
            </div>
          </details>
        ) : (
          <>
            <FinishedOnlyNote />

            <form id="import-form" className="import-form" onSubmit={submit} noValidate>
              {usernameFields}
              <div className="import-submit">
                {/* aria-disabled keeps focus on the button after pressing. */}
                <Button
                  variant="primary"
                  ref={submitRef}
                  type="submit"
                  aria-disabled={targets.length === 0 || undefined}
                >
                  {T.submit}
                </Button>
              </div>
            </form>
          </>
        )}

        {PLATFORMS.map((platform) =>
          startErrors[platform] ? (
            <ErrorBanner key={platform}>
              {platformName(platform)}: {startErrors[platform]}
            </ErrorBanner>
          ) : null,
        )}

        {PLATFORMS.map((platform) => {
          const entry = byPlatform[platform]
          return entry ? (
            <ImportRun
              key={entry.importId}
              platform={platform}
              entry={entry}
              onDismissed={() => submitRef.current?.focus()}
            />
          ) : null
        })}

        {Object.values(autoChecks).map((check) => (
          // `gen` remounts on reattach so a given-up connection state doesn't linger.
          <AutoImportWatch key={`${check.importId}:${check.gen}`} check={check} />
        ))}

        {accountsQuery.isError ? (
          <p className="import-muted">{T.accountsFailed}</p>
        ) : null}

        {/* Always rendered so it is read; changes only with the state, not each game count. */}
        <p className="visually-hidden" role="status" aria-live="polite" aria-atomic="true">
          {announce}
        </p>
      </div>
    </Panel>
  )
}

export default ImportAccounts

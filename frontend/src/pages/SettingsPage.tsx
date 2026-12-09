/**
 * The Settings page (`/settings`).
 *
 * - Accounts and sync: saved Lichess / Chess.com usernames with game counts and last sync, a "Sync now" button
 *   (`POST /api/accounts/sync {force: true}`, skipping the 5-minute cooldown) and the auto-sync switch. Adding a
 *   username stays on the Games page, where the import card shows the progress.
 * - Coach (AI): which provider writes the coach answers, its API key and model. A key is written, never read back (the
 *   server sends only whether it is set and its last four characters). "Test connection" lists the provider's models,
 *   costs no tokens and runs only on a click.
 * - Engine: the bundled Stockfish or the user's own UCI engine, applied on the next start (`panels/EngineSection.tsx`).
 * - Appearance: presets plus background / board / highlight colour (`panels/AppearanceSection.tsx`).
 */

import { useEffect, useId, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'

import { m } from '../i18n'
import {
  fetchImport,
  qk,
  setProviderKey,
  syncAccounts,
  testProvider,
  useAccounts,
  useSettings,
  useSettingsMutation,
  useUpdateSettings,
} from '../lib/api'
import { formatDateTime, platformName } from '../lib/format'
import { useDocumentTitle } from '../lib/hooks'
import { AppearanceSection } from '../panels/AppearanceSection'
import { EngineSection } from '../panels/EngineSection'
import { SettingsSection } from '../panels/SettingsSection'
import { isTerminalImportState, useImportStore } from '../store/importStore'
import type { AppSettings, ProviderId, ProviderInfo, ProviderTest } from '../types'
import { Button } from '../ui/Button'
import { cx } from '../ui/cx'
import { ErrorBanner } from '../ui/Feedback'

const POLL_MS = 2000

function AccountsSection({ settings }: { settings: AppSettings | undefined }): ReactNode {
  const accounts = useAccounts()
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [watching, setWatching] = useState<string[]>([])
  const autoSync = useUpdateSettings()

  // Started imports are polled until they end; then the counts and the game list are read again.
  useEffect(() => {
    if (watching.length === 0) return
    const timer = window.setInterval(async () => {
      const states = await Promise.all(watching.map((id) => fetchImport(id).then((s) => s.state).catch(() => 'failed')))
      if (states.every((state) => isTerminalImportState(state))) {
        setWatching([])
        setBusy(false)
        void qc.invalidateQueries({ queryKey: qk.accounts() })
        void qc.invalidateQueries({ queryKey: qk.allGames() })
      }
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [watching, qc])

  async function syncNow(): Promise<void> {
    setBusy(true)
    setNote('')
    try {
      const result = await syncAccounts(true)
      useImportStore.getState().syncResult(result.accounts)
      const ids = result.accounts.map((a) => a.import_id).filter((id): id is string => typeof id === 'string')
      setNote(m.settings.syncStarted(ids.length))
      if (ids.length > 0) setWatching(ids)
      else setBusy(false)
    } catch {
      setNote(m.settings.syncFailed)
      setBusy(false)
    }
  }

  const list = accounts.data?.accounts ?? []
  return (
    <SettingsSection title={m.settings.accountsTitle} titleId="settings-accounts" lead={m.settings.accountsLead}>
      {list.length === 0 && !accounts.isPending ? (
        <p className="settings-muted">
          {m.settings.noAccounts} <Link to="/">{m.settings.addAccounts}</Link>
        </p>
      ) : (
        <ul className="settings-accounts">
          {list.map((account) => (
            <li key={`${account.platform}/${account.username}`} className="settings-account">
              <span className="chip">{platformName(account.platform)}</span>
              <strong className="settings-account-name">{account.username}</strong>
              <span className="settings-muted num">{m.settings.games(account.games ?? 0)}</span>
              <span className="settings-muted">
                {account.last_import_at
                  ? m.settings.lastSync(formatDateTime(account.last_import_at))
                  : m.settings.neverSynced}
              </span>
            </li>
          ))}
        </ul>
      )}
      <div className="settings-row">
        <Button variant="primary" onClick={() => void syncNow()} disabled={busy || list.length === 0}>
          {busy ? m.settings.syncing : m.settings.syncNow}
        </Button>
        <span className="settings-muted" role="status">
          {note}
        </span>
      </div>
      <label className="settings-toggle">
        <input
          type="checkbox"
          checked={settings?.auto_sync ?? true}
          disabled={!settings || autoSync.isPending}
          onChange={(event) => autoSync.mutate({ auto_sync: event.target.checked })}
        />
        <span>
          <span className="settings-toggle-label">{m.settings.autoSync}</span>
          <span className="settings-muted settings-toggle-hint">{m.settings.autoSyncHint}</span>
        </span>
      </label>
    </SettingsSection>
  )
}

function ProviderCard({ info, settings }: { info: ProviderInfo; settings: AppSettings }): ReactNode {
  const name = m.settings.provider[info.id].name
  const keyId = useId()
  const modelId = useId()
  const listId = useId()
  const active = settings.llm.provider === info.id
  const [key, setKey] = useState('')
  const [model, setModel] = useState(active ? (settings.llm.model ?? '') : '')
  const [test, setTest] = useState<ProviderTest | null>(null)
  const [testing, setTesting] = useState(false)
  const [savedNote, setSavedNote] = useState('')
  const saveKey = useSettingsMutation((value: string) => setProviderKey(info.id, value))
  const choose = useUpdateSettings()

  async function runTest(): Promise<void> {
    setTesting(true)
    try {
      setTest(await testProvider(info.id))
    } catch (error) {
      setTest({ ok: false, models: [], message: error instanceof Error ? error.message : String(error) })
    } finally {
      setTesting(false)
    }
  }

  function onSaveKey(event: FormEvent): void {
    event.preventDefault()
    if (!key.trim()) return
    saveKey.mutate(key.trim(), { onSuccess: () => setKey('') })
  }

  function onSaveModel(event: FormEvent): void {
    event.preventDefault()
    choose.mutate({ provider: info.id, model: model.trim() || null }, { onSuccess: () => setSavedNote(m.settings.saved) })
  }

  return (
    <li className={cx('settings-provider', active && 'is-active')}>
      <div className="settings-provider-head">
        <div>
          <h3 className="settings-provider-name">{name}</h3>
          <p className="settings-muted">{m.settings.provider[info.id].hint}</p>
        </div>
        {active ? (
          <span className="chip chip-on">{m.settings.inUse}</span>
        ) : (
          <Button
            disabled={choose.isPending}
            onClick={() => choose.mutate({ provider: info.id, model: null })}
          >
            {m.settings.useThis}
          </Button>
        )}
      </div>

      {info.needs_key ? (
        <form className="settings-row" onSubmit={onSaveKey}>
          <label className="visually-hidden" htmlFor={keyId}>
            {m.settings.keyLabel(name)}
          </label>
          <input
            id={keyId}
            className="settings-input"
            type="password"
            autoComplete="off"
            spellCheck={false}
            placeholder={m.settings.keyPlaceholder}
            value={key}
            onChange={(event) => setKey(event.target.value)}
          />
          <Button type="submit" disabled={!key.trim() || saveKey.isPending}>
            {m.settings.saveKey}
          </Button>
          {info.key_source === 'settings' ? (
            <Button variant="quiet" onClick={() => saveKey.mutate('')} disabled={saveKey.isPending}>
              {m.settings.removeKey}
            </Button>
          ) : null}
        </form>
      ) : null}
      {info.key_set ? (
        <p className="settings-muted">
          {info.key_source === 'env' ? m.settings.keyFromEnv(info.key_hint) : m.settings.keySet(info.key_hint)}
        </p>
      ) : null}

      <div className="settings-row">
        <Button onClick={() => void runTest()} disabled={testing}>
          {testing ? m.settings.testing : m.settings.test}
        </Button>
        <span className={test && !test.ok ? 'settings-error' : 'settings-muted'} role="status">
          {test ? (test.ok && test.models.length > 0 ? `${test.message} ${m.settings.modelsFound(test.models.length)}` : test.message) : ''}
        </span>
      </div>

      {active ? (
        <form className="settings-row" onSubmit={onSaveModel}>
          <label htmlFor={modelId}>{m.settings.modelLabel}</label>
          <input
            id={modelId}
            className="settings-input"
            list={listId}
            placeholder={m.settings.modelPlaceholder}
            value={model}
            onChange={(event) => {
              setModel(event.target.value)
              setSavedNote('')
            }}
          />
          <datalist id={listId}>
            {(test?.models ?? []).map((id) => (
              <option key={id} value={id} />
            ))}
          </datalist>
          <Button type="submit" disabled={choose.isPending}>
            {m.settings.saveModel}
          </Button>
          <span className="settings-muted" role="status">
            {savedNote}
          </span>
        </form>
      ) : null}
    </li>
  )
}

function CoachSection({ settings }: { settings: AppSettings }): ReactNode {
  const backToEnv = useUpdateSettings()
  const { provider, removed, source } = settings.llm
  const known = settings.providers.some((p) => p.id === provider)
  const envName = known ? m.settings.provider[provider as ProviderId].name : provider
  return (
    <SettingsSection title={m.settings.aiTitle} titleId="settings-ai" lead={m.settings.aiLead}>
      {removed ? (
        <p className="settings-error" role="alert">
          {m.settings.claudeCodeRemoved}
        </p>
      ) : null}
      {source === 'env' ? (
        envName ? (
          <p className="settings-muted">{m.settings.fromEnv(envName)}</p>
        ) : null
      ) : (
        <Button variant="quiet" onClick={() => backToEnv.mutate({ use_env: true })}>
          {m.settings.useEnv}
        </Button>
      )}
      <ul className="settings-providers">
        {settings.providers.map((info) => (
          <ProviderCard key={info.id} info={info} settings={settings} />
        ))}
      </ul>
    </SettingsSection>
  )
}

export default function SettingsPage(): ReactNode {
  useDocumentTitle(m.settings.docTitle)
  const settings = useSettings()
  return (
    <div className="settings-page">
      <h1 className="settings-title">{m.settings.title}</h1>
      {settings.error ? <ErrorBanner>{settings.error.messageKo}</ErrorBanner> : null}
      <AccountsSection settings={settings.data} />
      {settings.data ? <CoachSection settings={settings.data} /> : null}
      {settings.data ? <EngineSection settings={settings.data} /> : null}
      <AppearanceSection />
    </div>
  )
}

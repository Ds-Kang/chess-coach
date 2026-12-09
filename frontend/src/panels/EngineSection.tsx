/**
 * Settings › Engine: the bundled Stockfish (default) or the user's own UCI engine executable.
 *
 * The server reads the choice once at startup, so the page shows the engine that actually runs, and a note when the
 * saved choice applies only after a restart. "Test connection" starts the file, does the UCI handshake and quits it;
 * it saves nothing. Saving checks only that the path is an absolute path to an existing file (the server says why not).
 */

import { useId, useState, type FormEvent, type ReactNode } from 'react'

import { m } from '../i18n'
import { ApiError, testEngine, useUpdateSettings } from '../lib/api'
import type { AppSettings, EngineTest } from '../types'
import { Button } from '../ui/Button'
import { SettingsSection } from './SettingsSection'

const copy = m.settings.engine

function activeLabel(active: NonNullable<AppSettings['engine']['active']>): string {
  if (!active.custom) return copy.bundled(active.name)
  return active.name ?? copy.customUnnamed
}

export function EngineSection({ settings }: { settings: AppSettings }): ReactNode {
  const engine = settings.engine
  const inputId = useId()
  const [path, setPath] = useState(engine.path ?? '')
  const [test, setTest] = useState<EngineTest | null>(null)
  const [testing, setTesting] = useState(false)
  const [savedNote, setSavedNote] = useState('')
  const save = useUpdateSettings()

  const typed = path.trim()
  const unchanged = typed === (engine.path ?? '')

  async function runTest(): Promise<void> {
    setTesting(true)
    setTest(null)
    try {
      setTest(await testEngine(typed))
    } catch (error) {
      const message = error instanceof ApiError ? error.messageKo : error instanceof Error ? error.message : String(error)
      setTest({ ok: false, name: null, message })
    } finally {
      setTesting(false)
    }
  }

  function onSave(event: FormEvent): void {
    event.preventDefault()
    if (!typed) return
    setSavedNote('')
    save.mutate(
      { engine_path: typed },
      {
        onSuccess: (next) => {
          setPath(next.engine.path ?? '')
          setSavedNote(m.settings.saved)
        },
      },
    )
  }

  function onReset(): void {
    setSavedNote('')
    save.mutate(
      { engine_path: null },
      {
        onSuccess: () => {
          setPath('')
          setTest(null)
          setSavedNote(m.settings.saved)
        },
      },
    )
  }

  return (
    <SettingsSection title={copy.title} titleId="settings-engine" lead={copy.lead}>
      <div className="settings-engine-current">
        <span className="settings-muted">{copy.inUse}</span>
        {engine.active ? (
          <>
            <strong>{activeLabel(engine.active)}</strong>
            {engine.active.custom && engine.active.path ? (
              <span className="settings-muted settings-engine-path">{engine.active.path}</span>
            ) : null}
          </>
        ) : (
          <span className="settings-error">{copy.none}</span>
        )}
      </div>
      {engine.fallback ? <p className="settings-error">{copy.fallback}</p> : null}
      {engine.restart_needed ? <p className="settings-muted">{copy.restartNote}</p> : null}

      <form className="settings-engine-form" onSubmit={onSave}>
        <label className="settings-field-label" htmlFor={inputId}>
          {copy.pathLabel}
        </label>
        <div className="settings-row">
          <input
            id={inputId}
            className="settings-input settings-engine-input"
            autoComplete="off"
            spellCheck={false}
            placeholder={copy.pathPlaceholder}
            value={path}
            onChange={(event) => {
              setPath(event.target.value)
              setTest(null)
              setSavedNote('')
            }}
          />
          <Button onClick={() => void runTest()} disabled={testing || !typed}>
            {testing ? m.settings.testing : m.settings.test}
          </Button>
          <Button variant="primary" type="submit" disabled={!typed || unchanged || save.isPending}>
            {copy.save}
          </Button>
        </div>
      </form>
      <p className={test && !test.ok ? 'settings-error' : 'settings-muted'} role="status">
        {test ? test.message : ''}
      </p>
      <div className="settings-row">
        {engine.path ? (
          <Button variant="quiet" onClick={onReset} disabled={save.isPending}>
            {copy.reset}
          </Button>
        ) : null}
        <span className={save.error ? 'settings-error' : 'settings-muted'} role="status">
          {save.error ? save.error.messageKo : savedNote}
        </span>
      </div>
    </SettingsSection>
  )
}

import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { m } from '../i18n'
import { fakeApi, json, type FakeRequest } from '../test/fakeApi'
import { renderWithApp } from '../test/render'
import type { AccountList, AppSettings, EngineTest, ProviderId } from '../types'
import SettingsPage from './SettingsPage'

function baseSettings(): AppSettings {
  return {
    auto_sync: true,
    appearance: { preset: null, bg: null, board: null, accent: null },
    engine: {
      path: null,
      active: { path: '/app/tools/stockfish', name: 'Stockfish 17', custom: false },
      restart_needed: false,
      fallback: false,
    },
    llm: { provider: 'ollama', model: null, source: 'settings', removed: null },
    providers: [
      { id: 'anthropic', needs_key: true, key_set: false, key_source: null, key_hint: '' },
      { id: 'openai', needs_key: true, key_set: true, key_source: 'env', key_hint: 'wxyz' },
      { id: 'ollama', needs_key: false, key_set: false, key_source: null, key_hint: '' },
    ],
  }
}

const ACCOUNTS: AccountList = {
  accounts: [
    {
      platform: 'lichess',
      username: 'test-player',
      added_at: 1_700_000_000,
      last_import_at: null,
      fetched_from: null,
      fetched_until: null,
      games: 12,
    },
  ],
}

/** A backend that keeps its settings in memory, like the real one. */
function settingsBackend(overrides: Record<string, unknown> = {}, initial: AppSettings = baseSettings()) {
  let settings = initial
  return fakeApi({
    'GET /api/settings': () => settings,
    'GET /api/accounts': ACCOUNTS,
    'POST /api/settings': ({ body }: FakeRequest) => {
      const patch = body as Partial<{
        auto_sync: boolean
        provider: ProviderId
        model: string | null
        appearance: AppSettings['appearance']
        engine_path: string | null
      }>
      // Like the server: the running engine stays the bundled one until a restart.
      const engine =
        'engine_path' in patch
          ? { ...settings.engine, path: patch.engine_path ?? null, restart_needed: (patch.engine_path ?? null) !== null }
          : settings.engine
      settings = {
        ...settings,
        auto_sync: patch.auto_sync ?? settings.auto_sync,
        appearance: patch.appearance ?? settings.appearance,
        engine,
        llm: patch.provider
          ? { provider: patch.provider, model: patch.model ?? null, source: 'settings', removed: null }
          : settings.llm,
      }
      return settings
    },
    'POST /api/settings/keys/anthropic': ({ body }: FakeRequest) => {
      const key = (body as { key: string }).key
      settings = {
        ...settings,
        providers: settings.providers.map((p) =>
          p.id === 'anthropic'
            ? { ...p, key_set: key !== '', key_source: key ? 'settings' : null, key_hint: key.slice(-4) }
            : p,
        ),
      }
      return settings
    },
    'POST /api/accounts/sync': {
      accounts: [
        {
          platform: 'lichess',
          username: 'test-player',
          state: 'queued',
          import_id: 'imp-1',
          reason: null,
          last_checked_at: null,
        },
      ],
    },
    'GET /api/imports/imp-1': { import_id: 'imp-1', state: 'running' },
    ...overrides,
  })
}

async function engineSection() {
  return within(await screen.findByRole('region', { name: m.settings.engine.title }))
}

function providerCard(id: ProviderId): HTMLElement {
  const heading = screen.getByRole('heading', { name: m.settings.provider[id].name })
  const card = heading.closest('li')
  if (!card) throw new Error(`no card for ${id}`)
  return card
}

describe('SettingsPage', () => {
  it('shows the saved accounts and every provider', async () => {
    settingsBackend()
    renderWithApp(<SettingsPage />)

    expect(await screen.findByText('test-player')).toBeInTheDocument()
    expect(screen.getByText(m.settings.platform.lichess)).toBeInTheDocument()
    expect(screen.getByText(m.settings.games(12))).toBeInTheDocument()
    expect(screen.getByText(m.settings.neverSynced)).toBeInTheDocument()

    for (const id of ['anthropic', 'openai', 'ollama'] as const) {
      expect(await screen.findByRole('heading', { name: m.settings.provider[id].name })).toBeInTheDocument()
    }
    // The provider in use is marked; a key from .env shows only its last four characters.
    expect(within(providerCard('ollama')).getByText(m.settings.inUse)).toBeInTheDocument()
    expect(within(providerCard('openai')).getByText(m.settings.keyFromEnv('wxyz'))).toBeInTheDocument()
    // A provider without a key has no key field.
    expect(within(providerCard('ollama')).queryByLabelText(/API/)).toBeNull()
    expect(screen.queryByText(m.settings.claudeCodeRemoved)).toBeNull()
  })

  it('a removed Claude Code choice says so until another provider is picked', async () => {
    const api = settingsBackend({}, {
      ...baseSettings(),
      llm: { provider: null, model: null, source: 'env', removed: 'claude_code' },
    })
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)

    expect(await screen.findByRole('alert')).toHaveTextContent(m.settings.claudeCodeRemoved)
    // No provider is in use until the user picks one.
    expect(screen.queryByText(m.settings.inUse)).toBeNull()

    await user.click(within(providerCard('anthropic')).getByRole('button', { name: m.settings.useThis }))
    await waitFor(() => expect(api.calls('POST /api/settings')).toHaveLength(1))
    expect(api.calls('POST /api/settings')[0].body).toEqual({ provider: 'anthropic', model: null })
    await waitFor(() => expect(screen.queryByText(m.settings.claudeCodeRemoved)).toBeNull())
    expect(within(providerCard('anthropic')).getByText(m.settings.inUse)).toBeInTheDocument()
  })

  it('"Sync now" forces a sync and reports how many accounts are being checked', async () => {
    const api = settingsBackend()
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)

    const button = await screen.findByRole('button', { name: m.settings.syncNow })
    await waitFor(() => expect(button).toBeEnabled())
    await user.click(button)

    await waitFor(() => expect(api.calls('POST /api/accounts/sync')).toHaveLength(1))
    expect(api.calls('POST /api/accounts/sync')[0].body).toEqual({ force: true })
    expect(await screen.findByText(m.settings.syncStarted(1))).toBeInTheDocument()
    // While the started import runs, the button says so and cannot be pressed again.
    expect(screen.getByRole('button', { name: m.settings.syncing })).toBeDisabled()
  })

  it('reports a failed sync and lets the user try again', async () => {
    settingsBackend({ 'POST /api/accounts/sync': () => json({ code: 'boom', message: 'boom' }, 500) })
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)

    const button = await screen.findByRole('button', { name: m.settings.syncNow })
    await waitFor(() => expect(button).toBeEnabled())
    await user.click(button)
    expect(await screen.findByText(m.settings.syncFailed)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: m.settings.syncNow })).toBeEnabled()
  })

  it('disables "Sync now" when there is no account to sync', async () => {
    settingsBackend({ 'GET /api/accounts': { accounts: [] } })
    renderWithApp(<SettingsPage />)
    expect(await screen.findByText(m.settings.noAccounts, { exact: false })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: m.settings.syncNow })).toBeDisabled()
  })

  it('the auto-sync switch posts the new value and reflects the saved settings', async () => {
    const api = settingsBackend()
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)

    const toggle = await screen.findByRole('checkbox', { name: new RegExp(m.settings.autoSync) })
    await waitFor(() => expect(toggle).toBeEnabled())
    expect(toggle).toBeChecked()

    await user.click(toggle)
    await waitFor(() => expect(api.calls('POST /api/settings')).toHaveLength(1))
    expect(api.calls('POST /api/settings')[0].body).toEqual({ auto_sync: false })
    await waitFor(() => expect(toggle).not.toBeChecked())
  })

  it('saving an API key posts it, clears the field and shows the key as set', async () => {
    const api = settingsBackend()
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)

    const name = m.settings.provider.anthropic.name
    const input = await screen.findByLabelText(m.settings.keyLabel(name))
    const card = providerCard('anthropic')
    const save = within(card).getByRole('button', { name: m.settings.saveKey })
    expect(save).toBeDisabled()

    await user.type(input, '  sk-test-1234  ')
    expect(save).toBeEnabled()
    await user.click(save)

    await waitFor(() => expect(api.calls('POST /api/settings/keys/anthropic')).toHaveLength(1))
    expect(api.calls('POST /api/settings/keys/anthropic')[0].body).toEqual({ key: 'sk-test-1234' })
    await waitFor(() => expect(input).toHaveValue(''))
    expect(await within(card).findByText(m.settings.keySet('1234'))).toBeInTheDocument()

    // A key typed on this page can be removed again.
    await user.click(within(card).getByRole('button', { name: m.settings.removeKey }))
    await waitFor(() => expect(api.calls('POST /api/settings/keys/anthropic')).toHaveLength(2))
    expect(api.calls('POST /api/settings/keys/anthropic')[1].body).toEqual({ key: '' })
  })

  it('"Test connection" shows the server message and the number of models', async () => {
    settingsBackend({
      'POST /api/settings/test/anthropic': { ok: true, models: ['model-a', 'model-b'], message: 'Connected.' },
    })
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)

    await screen.findByRole('heading', { name: m.settings.provider.anthropic.name })
    const card = providerCard('anthropic')
    await user.click(within(card).getByRole('button', { name: m.settings.test }))
    expect(await within(card).findByText(`Connected. ${m.settings.modelsFound(2)}`)).toBeInTheDocument()
  })

  it('"Test connection" shows a failure as an error', async () => {
    settingsBackend({
      'POST /api/settings/test/anthropic': { ok: false, models: [], message: 'The key was rejected.' },
    })
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)

    await screen.findByRole('heading', { name: m.settings.provider.anthropic.name })
    const card = providerCard('anthropic')
    await user.click(within(card).getByRole('button', { name: m.settings.test }))
    const message = await within(card).findByText('The key was rejected.')
    expect(message).toHaveClass('settings-error')
  })

  it('"Use this" switches the provider and its model can be saved', async () => {
    const api = settingsBackend()
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)

    await screen.findByRole('heading', { name: m.settings.provider.anthropic.name })
    await user.click(within(providerCard('anthropic')).getByRole('button', { name: m.settings.useThis }))
    await waitFor(() => expect(api.calls('POST /api/settings')).toHaveLength(1))
    expect(api.calls('POST /api/settings')[0].body).toEqual({ provider: 'anthropic', model: null })
    expect(await within(providerCard('anthropic')).findByText(m.settings.inUse)).toBeInTheDocument()

    const model = within(providerCard('anthropic')).getByLabelText(m.settings.modelLabel)
    await user.type(model, 'model-b')
    await user.click(within(providerCard('anthropic')).getByRole('button', { name: m.settings.saveModel }))
    await waitFor(() => expect(api.calls('POST /api/settings')).toHaveLength(2))
    expect(api.calls('POST /api/settings')[1].body).toEqual({ provider: 'anthropic', model: 'model-b' })
    expect(await screen.findByText(m.settings.saved)).toBeInTheDocument()
  })

  it('Appearance: a preset and a colour apply at once and are saved', async () => {
    const api = settingsBackend()
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)
    const copy = m.settings.appearance
    const section = within(await screen.findByRole('region', { name: copy.title }))
    const root = document.documentElement

    await user.click(section.getByRole('button', { name: copy.preset.garden }))
    expect(root.dataset).toMatchObject({ bg: 'sage', board: 'green', accent: 'gold' })
    expect(section.getByRole('button', { name: copy.preset.garden })).toHaveAttribute('aria-pressed', 'true')

    await user.click(section.getByRole('button', { name: copy.boards.wood }))
    expect(root.dataset.board).toBe('wood')
    // An override un-presses the preset and offers the way back.
    expect(section.getByRole('button', { name: copy.preset.garden })).toHaveAttribute('aria-pressed', 'false')
    await waitFor(() =>
      expect(api.calls('POST /api/settings').at(-1)?.body).toEqual({
        appearance: { preset: 'garden', bg: null, board: 'wood', accent: null },
      }),
    )

    const backgrounds = within(section.getByRole('group', { name: copy.background }))
    await user.click(backgrounds.getByRole('button', { name: copy.bg.night }))
    expect(root.dataset.theme).toBe('dark')

    await user.click(section.getByRole('button', { name: copy.reset }))
    expect(root.dataset).toMatchObject({ theme: 'light', bg: 'sage', board: 'green' })
    expect(section.queryByRole('button', { name: copy.reset })).toBeNull()
  })

  it('Engine: shows the bundled engine in use, with no note on how judgements are calibrated', async () => {
    settingsBackend()
    renderWithApp(<SettingsPage />)
    const engine = await engineSection()
    const copy = m.settings.engine

    expect(engine.getByText(copy.bundled('Stockfish 17'))).toBeInTheDocument()
    // Only the lead and the engine's name mention Stockfish: no sentence about what the judgements are tuned for.
    const mentions = engine.getAllByText(/Stockfish/).map((node) => node.textContent)
    expect(new Set(mentions)).toEqual(new Set([copy.lead, copy.bundled('Stockfish 17')]))
    expect(engine.getByLabelText(copy.pathLabel)).toHaveValue('')
    // Nothing saved: no way back to offer, nothing to save, no restart pending.
    expect(engine.queryByRole('button', { name: copy.reset })).toBeNull()
    expect(engine.getByRole('button', { name: copy.save })).toBeDisabled()
    expect(engine.queryByText(copy.restartNote)).toBeNull()
  })

  it('Engine: saving a path posts it and says it applies after a restart', async () => {
    const api = settingsBackend()
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)
    const engine = await engineSection()
    const copy = m.settings.engine

    await user.type(engine.getByLabelText(copy.pathLabel), '  C:\\Engines\\fake.exe ')
    await user.click(engine.getByRole('button', { name: copy.save }))

    await waitFor(() => expect(api.calls('POST /api/settings')).toHaveLength(1))
    expect(api.calls('POST /api/settings')[0].body).toEqual({ engine_path: 'C:\\Engines\\fake.exe' })
    expect(await engine.findByText(copy.restartNote)).toBeInTheDocument()
    expect(engine.getByText(m.settings.saved)).toBeInTheDocument()
    expect(engine.getByLabelText(copy.pathLabel)).toHaveValue('C:\\Engines\\fake.exe')
    // Until the restart the bundled engine keeps running.
    expect(engine.getByText(copy.bundled('Stockfish 17'))).toBeInTheDocument()
    expect(engine.getByRole('button', { name: copy.save })).toBeDisabled()
  })

  it('Engine: a path the server refuses shows its message', async () => {
    settingsBackend({
      'POST /api/settings': () => json({ code: 'bad_engine_path', message: 'No file at that path.' }, 400),
    })
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)
    const engine = await engineSection()

    await user.type(engine.getByLabelText(m.settings.engine.pathLabel), 'C:\\missing.exe')
    await user.click(engine.getByRole('button', { name: m.settings.engine.save }))
    const message = await engine.findByText('No file at that path.')
    expect(message).toHaveClass('settings-error')
    expect(engine.queryByText(m.settings.engine.restartNote)).toBeNull()
  })

  it('Engine: "Test connection" sends the typed path and shows the handshake result', async () => {
    let reply: EngineTest = { ok: true, name: 'Fake 1.0', message: 'It answered as a UCI engine: Fake 1.0' }
    const api = settingsBackend({ 'POST /api/settings/engine/test': () => reply })
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)
    const engine = await engineSection()

    const test = engine.getByRole('button', { name: m.settings.test })
    expect(test).toBeDisabled()
    await user.type(engine.getByLabelText(m.settings.engine.pathLabel), 'C:\\Engines\\fake.exe')
    await user.click(test)

    await waitFor(() => expect(api.calls('POST /api/settings/engine/test')).toHaveLength(1))
    expect(api.calls('POST /api/settings/engine/test')[0].body).toEqual({ path: 'C:\\Engines\\fake.exe' })
    expect(await engine.findByText(reply.message)).toHaveClass('settings-muted')
    // The test saves nothing.
    expect(api.calls('POST /api/settings')).toHaveLength(0)

    reply = { ok: false, name: null, message: 'No UCI answer within 5 s.' }
    await user.click(engine.getByRole('button', { name: m.settings.test }))
    expect(await engine.findByText(reply.message)).toHaveClass('settings-error')
  })

  it('Engine: "Use the bundled engine" resets a saved path', async () => {
    const api = settingsBackend({
      'GET /api/settings': () => ({
        ...baseSettings(),
        engine: {
          path: 'C:\\Engines\\fake.exe',
          active: { path: 'C:\\Engines\\fake.exe', name: null, custom: true },
          restart_needed: false,
          fallback: false,
        },
      }),
      'POST /api/settings': () => ({ ...baseSettings(), engine: { ...baseSettings().engine, restart_needed: true } }),
    })
    const user = userEvent.setup()
    renderWithApp(<SettingsPage />)
    const engine = await engineSection()
    const copy = m.settings.engine

    // A custom engine without an `id name` shows a generic name and its path.
    expect(engine.getByText(copy.customUnnamed)).toBeInTheDocument()
    expect(engine.getByLabelText(copy.pathLabel)).toHaveValue('C:\\Engines\\fake.exe')

    await user.click(engine.getByRole('button', { name: copy.reset }))
    await waitFor(() => expect(api.calls('POST /api/settings')).toHaveLength(1))
    expect(api.calls('POST /api/settings')[0].body).toEqual({ engine_path: null })
    expect(await engine.findByText(copy.restartNote)).toBeInTheDocument()
    expect(engine.getByLabelText(copy.pathLabel)).toHaveValue('')
    expect(engine.queryByRole('button', { name: copy.reset })).toBeNull()
  })

  it('Engine: a saved engine that could not start is reported', async () => {
    settingsBackend({
      'GET /api/settings': () => ({
        ...baseSettings(),
        engine: { ...baseSettings().engine, path: 'C:\\Engines\\broken.exe', fallback: true },
      }),
    })
    renderWithApp(<SettingsPage />)
    const engine = await engineSection()
    expect(engine.getByText(m.settings.engine.fallback)).toHaveClass('settings-error')
    expect(engine.queryByText(m.settings.engine.restartNote)).toBeNull()
  })

  it('shows the server error when the settings cannot be read', async () => {
    settingsBackend({ 'GET /api/settings': () => json({ code: 'broken', message: 'Settings are broken.' }, 500) })
    renderWithApp(<SettingsPage />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Settings are broken.')
  })
})

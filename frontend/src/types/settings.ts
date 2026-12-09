/** Settings page (`/settings`). `GET /api/settings` never carries a whole API key. */

/** Settings › Appearance as the server stores it: ids are checked against lib/appearance.ts on read. */
type StoredAppearance = { preset: string | null; bg: string | null; board: string | null; accent: string | null }

export type ProviderId = 'anthropic' | 'gemini' | 'openai' | 'ollama'

export type ProviderInfo = {
  id: ProviderId
  needs_key: boolean
  key_set: boolean
  /** Where the key comes from: typed on this page, or the `.env` file. */
  key_source: 'settings' | 'env' | null
  /** Last four characters, or '' for short keys. */
  key_hint: string
}

/** Settings › Engine. The server reads the choice once at startup, so it can differ from the running engine. */
type EngineSettings = {
  /** The saved choice: an absolute path to the user's own UCI engine, or null for the bundled Stockfish. */
  path: string | null
  /** The engine this server runs (null when no engine started). `name` is its UCI `id name`, when it sent one. */
  active: { path: string | null; name: string | null; custom: boolean } | null
  /** The saved choice is not the one the server started with: it applies after restarting the app. */
  restart_needed: boolean
  /** A custom engine was saved but could not be used at startup, so the bundled engine runs instead. */
  fallback: boolean
}

export type AppSettings = {
  auto_sync: boolean
  appearance: StoredAppearance
  engine: EngineSettings
  /**
   * `removed` names a provider the app does not offer that the saved choice or `.env` still names; `provider` is then
   * null (the coach has none) unless `.env` names a valid one.
   */
  llm: { provider: string | null; model: string | null; source: 'settings' | 'env'; removed: string | null }
  providers: ProviderInfo[]
}

export type SettingsPatch = {
  auto_sync?: boolean
  provider?: ProviderId
  model?: string | null
  /** Go back to `.env` (`LLM_PROVIDER`, `LLM_MODEL`). */
  use_env?: boolean
  /** Replaces the whole Appearance choice. */
  appearance?: StoredAppearance
  /** An absolute path to the user's own UCI engine; null goes back to the bundled Stockfish. */
  engine_path?: string | null
}

export type ProviderTest = { ok: boolean; models: string[]; message: string }

/** `POST /api/settings/engine/test`: the UCI handshake result. `message` is shown as is. */
export type EngineTest = { ok: boolean; name: string | null; message: string }

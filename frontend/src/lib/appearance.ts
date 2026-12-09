/**
 * Settings › Appearance: a preset plus optional background / board / highlight overrides.
 *
 * The options here must match the attribute blocks in ui/theme.css (ui/theme.test.ts checks ids and swatches). The
 * server stores the choice in `app_settings.json`; this browser keeps a resolved copy in localStorage so the first
 * script in index.html can paint the right colours before React starts.
 */

export const BACKGROUNDS = [
  { id: 'white', swatch: '#fafaf9', raised: '#ffffff', dark: false },
  { id: 'paper', swatch: '#f5f1e8', raised: '#ffffff', dark: false },
  { id: 'mist', swatch: '#eef2f6', raised: '#ffffff', dark: false },
  { id: 'sage', swatch: '#eef1ea', raised: '#ffffff', dark: false },
  { id: 'slate', swatch: '#1e232b', raised: '#262c36', dark: true },
  { id: 'night', swatch: '#121212', raised: '#1a1a1a', dark: true },
] as const

export const BOARDS = [
  { id: 'grey', light: '#ececea', dark: '#a6a6a2' },
  { id: 'wood', light: '#f0d9b5', dark: '#b58863' },
  { id: 'green', light: '#e9edda', dark: '#7d9967' },
  { id: 'blue', light: '#dee6ee', dark: '#8ca2b8' },
  { id: 'sand', light: '#f1e8d6', dark: '#c7ae84' },
  { id: 'dusk', light: '#a3a39f', dark: '#6b6b67' },
] as const

export const ACCENTS = [
  { id: 'orange', swatch: '#ff4f1f' },
  { id: 'red', swatch: '#e5484d' },
  { id: 'blue', swatch: '#2f5bea' },
  { id: 'green', swatch: '#26774a' },
  { id: 'violet', swatch: '#8a3fd1' },
  { id: 'gold', swatch: '#e8a317' },
] as const

type BackgroundId = (typeof BACKGROUNDS)[number]['id']
type BoardId = (typeof BOARDS)[number]['id']
type AccentId = (typeof ACCENTS)[number]['id']

export const PRESETS = [
  { id: 'signal', bg: 'white', board: 'grey', accent: 'orange' },
  { id: 'classic', bg: 'white', board: 'wood', accent: 'red' },
  { id: 'paper', bg: 'paper', board: 'sand', accent: 'blue' },
  { id: 'garden', bg: 'sage', board: 'green', accent: 'gold' },
  { id: 'harbor', bg: 'mist', board: 'blue', accent: 'orange' },
  { id: 'night', bg: 'night', board: 'dusk', accent: 'orange' },
] as const satisfies readonly { id: string; bg: BackgroundId; board: BoardId; accent: AccentId }[]

type PresetId = (typeof PRESETS)[number]['id']

/** What the user picked. A missing override means "the preset's". */
export type Appearance = {
  preset: PresetId
  bg: BackgroundId | null
  board: BoardId | null
  accent: AccentId | null
}

/** What gets painted. */
type ResolvedAppearance = { bg: BackgroundId; board: BoardId; accent: AccentId }

export const DEFAULT_APPEARANCE: Appearance = { preset: 'signal', bg: null, board: null, accent: null }

export const APPEARANCE_STORAGE_KEY = 'chess-tutor-appearance'

function pick<T extends string>(ids: readonly { id: T }[], value: unknown): T | null {
  return ids.find((o) => o.id === value)?.id ?? null
}

/** Reads a stored or server value; unknown ids fall back to the preset (or the default preset). */
export function normalizeAppearance(raw: unknown): Appearance {
  const src = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}
  return {
    preset: pick(PRESETS, src.preset) ?? DEFAULT_APPEARANCE.preset,
    bg: pick(BACKGROUNDS, src.bg),
    board: pick(BOARDS, src.board),
    accent: pick(ACCENTS, src.accent),
  }
}

export function resolveAppearance(a: Appearance): ResolvedAppearance {
  const preset = PRESETS.find((p) => p.id === a.preset) ?? PRESETS[0]
  return { bg: a.bg ?? preset.bg, board: a.board ?? preset.board, accent: a.accent ?? preset.accent }
}

export function isDarkBackground(id: BackgroundId): boolean {
  return BACKGROUNDS.find((b) => b.id === id)?.dark ?? false
}

export function sameAppearance(a: Appearance, b: Appearance): boolean {
  return a.preset === b.preset && a.bg === b.bg && a.board === b.board && a.accent === b.accent
}

/** The stored copy: the choice plus what it resolves to (index.html reads `resolved` without the preset table). */
export function readCachedAppearance(): Appearance {
  try {
    const raw = window.localStorage.getItem(APPEARANCE_STORAGE_KEY)
    return raw ? normalizeAppearance(JSON.parse(raw)?.choice) : DEFAULT_APPEARANCE
  } catch {
    return DEFAULT_APPEARANCE
  }
}

export function cacheAppearance(a: Appearance): void {
  try {
    window.localStorage.setItem(APPEARANCE_STORAGE_KEY, JSON.stringify({ choice: a, resolved: resolveAppearance(a) }))
  } catch {
    // Storage may be blocked; the server copy still restores it on the next start.
  }
}

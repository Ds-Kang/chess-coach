import { fileURLToPath, URL } from 'node:url'

import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv, normalizePath, type Plugin } from 'vite'

import { META as EN_META } from './src/i18n/en/meta.ts'
import { META as KO_META } from './src/i18n/ko/meta.ts'

// shared/viz_palette.json is the same file Python reads.
const SHARED = fileURLToPath(new URL('../shared', import.meta.url))
const SRC = fileURLToPath(new URL('./src', import.meta.url))
const ROOT = fileURLToPath(new URL('.', import.meta.url))

/**
 * In production builds, strips the `*_ko` description keys from shared/*.json; the UI reads none of them (the names of
 * the palette entries come from the packs). Kept when `VITE_DEV_TOOLS=1`, since the overlay gallery shows them.
 */
function stripSharedNotes(): Plugin {
  const prune = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(prune)
    if (value && typeof value === 'object') {
      return Object.fromEntries(
        Object.entries(value)
          .filter(([key]) => !key.endsWith('_ko'))
          .map(([key, inner]) => [key, prune(inner)]),
      )
    }
    return value
  }
  const sharedDir = normalizePath(SHARED)
  return {
    name: 'strip-shared-notes',
    enforce: 'pre',
    apply: (_config, env) => env.command === 'build' && loadEnv(env.mode, ROOT).VITE_DEV_TOOLS !== '1',
    transform(code, id) {
      const file = normalizePath(id.split('?')[0])
      if (!file.startsWith(sharedDir) || !file.endsWith('.json')) return null
      return { code: JSON.stringify(prune(JSON.parse(code))), map: null }
    },
  }
}

/** A new pack creates `src/i18n/<tag>/` and adds its `meta.ts` label here. */
const LOCALES = { ko: KO_META, en: EN_META } as const
type LocaleTag = keyof typeof LOCALES
const DEFAULT_LOCALE: LocaleTag = 'en'

/** `VITE_LOCALE` to pack name: 'ko-KR' maps to 'ko'; empty or unknown gives 'en' (unknown warns). */
export function resolveLocale(raw: string | undefined): LocaleTag {
  const tag = (raw ?? '').trim().toLowerCase().replace('_', '-').split('-')[0]
  if (!tag) return DEFAULT_LOCALE
  if (Object.hasOwn(LOCALES, tag)) return tag as LocaleTag
  console.warn(`[locale-pack] unknown VITE_LOCALE "${raw}", using "${DEFAULT_LOCALE}"`)
  return DEFAULT_LOCALE
}

/**
 * One language per bundle: swaps `src/i18n/pack.ts` for the chosen pack so other translations stay out of the bundle;
 * English is always in it as the fallback (`tsc` and the backend TS runner read `pack.ts` as written, `en`). Also sets
 * `index.html`'s `lang` and `<title>`.
 */
function localePack(): Plugin {
  let tag: LocaleTag = DEFAULT_LOCALE
  const packFile = normalizePath(fileURLToPath(new URL('./src/i18n/pack.ts', import.meta.url)))
  return {
    name: 'locale-pack',
    enforce: 'pre',
    config(_config, env) {
      tag = resolveLocale(loadEnv(env.mode, ROOT).VITE_LOCALE)
    },
    load(id) {
      if (normalizePath(id.split('?')[0]) !== packFile) return null
      return `export { default } from './${tag}/index.ts'`
    },
    transformIndexHtml(html) {
      return html
        .replace(/<html lang="[^"]*">/, `<html lang="${LOCALES[tag].tag}">`)
        .replace(/<title>[^<]*<\/title>/, `<title>${LOCALES[tag].appTitle}</title>`)
    },
  }
}

export default defineConfig({
  plugins: [stripSharedNotes(), localePack(), react()],
  resolve: {
    // '@shared' must precede '@': Vite matches aliases in key order.
    alias: {
      '@shared': SHARED,
      '@': SRC,
    },
  },
  server: {
    port: 5173,
    // The backend runs on 8000 without --reload (prevents orphaned engines); all streaming is SSE, so ws is off.
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: false,
        ws: false,
      },
    },
    // Allow only frontend/ and shared/: opening '..' would expose data/tutor.db through /@fs/.
    fs: {
      allow: [ROOT, SHARED],
    },
  },
  build: {
    // FastAPI serves frontend/dist from the same origin.
    outDir: 'dist',
    sourcemap: true,
  },
})

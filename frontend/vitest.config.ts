/**
 * Vitest reuses the Vite config (the `@` / `@shared` aliases, the locale-pack plugin, React) and adds a DOM (jsdom).
 * `src/test/setup.ts` replaces `fetch` before every test, so no test can reach a real server.
 *
 * The tests run with the Korean pack (`VITE_LOCALE=ko`, set here whatever the shell or `.env` says): the screen tests
 * assert Korean text. Tests that need another pack import it directly (`i18n/*.test.ts`).
 */

import { defineConfig, mergeConfig } from 'vitest/config'

import viteConfig from './vite.config.ts'

// Read by `localePack()` when the config is resolved, after this module has run.
process.env.VITE_LOCALE = 'ko'

export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: 'jsdom',
      include: ['src/**/*.test.{ts,tsx}'],
      setupFiles: ['./src/test/setup.ts'],
      restoreMocks: true,
      unstubGlobals: true,
      // CSS is stubbed out in tests; the theme and token tests read the stylesheets as text (`?raw`), so let those
      // through.
      css: { include: [/src[/\\](ui|styles)[/\\][^/\\]+\.css/] },
    },
  }),
)

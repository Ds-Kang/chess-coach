/**
 * Shared test setup (vitest + jsdom).
 *
 * - jest-dom matchers (`toBeInTheDocument`, `toBeDisabled`, …).
 * - **No real network.** `fetch` is replaced before every test with a stub that fails loudly; a test that talks to the
 *   API installs its own fake (`src/test/fakeApi.ts`). Nothing can reach Chess.com, Lichess, an LLM or the backend.
 * - The DOM and browser storage are reset after every test; `vitest.config.ts` restores mocks and stubbed globals.
 */

import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'

// jsdom does no layout. Browsers have these and the panels call them while keeping things in view.
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {}
window.scrollBy = () => {}

beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) =>
      Promise.reject(new Error(`unexpected network call in a test: ${String(input)}`)),
    ),
  )
})

afterEach(() => {
  cleanup()
  window.localStorage.clear()
  window.sessionStorage.clear()
})

/** Direct calls to /dev endpoints that `lib/api` does not wrap. */

import { ApiError, requestJson } from '../../lib/api'

/** Developer texts used instead of the app's when the server sends no message. */
const DEV_MESSAGES = {
  network: 'Could not reach the server. Check that the backend is running.',
  http: (status: number) => `The server returned ${status}. Check that /api/dev is mounted (CHESS_TUTOR_DEV=1).`,
}

/**
 * fetch for /dev requests the `lib/api` wrappers cannot express (offset/limit on bench rows, confirm on
 * `POST /api/dev/llm/probe`). Never add code here that calls an LLM automatically; the probe runs only from a click.
 */
export function devJson<T>(path: string, init?: RequestInit): Promise<T> {
  return requestJson<T>(path, init, DEV_MESSAGES)
}

/** Error text on one line, with the code, since this is a developer page. */
export function errorText(error: unknown): string {
  if (error instanceof ApiError) return `${error.messageKo} (${error.code})`
  if (error instanceof Error) return error.message
  return String(error)
}

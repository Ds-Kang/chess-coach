/**
 * Chat sessions and messages. **`sendChat()` is the only call outside /dev that reaches the LLM** (the /dev prompt
 * lab's probe is the other one).
 */

import type { ChatEvent, ChatSessionCreated } from '../../types'
import type { StreamHandle } from '../sse'
import { post } from './http'
import { openTypedStream } from './streams'

const CHAT_EVENT_NAMES = [
  'open',
  'factsheet',
  'template',
  'status',
  // Arrives every 0.25 s while the model thinks; without it the progress line looks frozen for minutes.
  'thinking',
  'delta',
  'verification',
  'done',
  'error',
] as const

export function createChatSession(input: {
  game_id: string
  ply: number
  line?: string
}): Promise<ChatSessionCreated> {
  return post<ChatSessionCreated>('/chat/sessions', {
    game_id: input.game_id,
    ply: input.ply,
    line: input.line ?? '',
  })
}

/**
 * Outside /dev only this function calls the LLM (the `get_llm()` path). Call it only when the user sends a chat
 * message, never as a prefetch, warm-up or on-mount call. Do not wrap it in `useQuery`/`usePrefetch`:
 * automatic retries and focus refetches would call the LLM again.
 *
 * Event order: open → factsheet → template → status → delta×N → verification → done. `template` comes first so the
 * screen is not empty while waiting for the LLM's first token, which can take several seconds.
 *
 * No reconnect after a drop: the partial text is kept and only a "Send again" button (a user click) is offered.
 */
export function sendChat(
  sessionId: string,
  text: string,
  onEvent: (event: ChatEvent) => void,
  onError?: (error: unknown) => void,
): StreamHandle {
  return openTypedStream(`/chat/sessions/${encodeURIComponent(sessionId)}/messages`, CHAT_EVENT_NAMES, onEvent, {
    method: 'POST',
    body: { text },
    onError,
  })
}

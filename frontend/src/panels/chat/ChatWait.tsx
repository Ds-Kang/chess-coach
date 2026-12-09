/**
 * While waiting for the coach: a deterministic bar up to the expected time; past it the bar folds into elapsed seconds
 * + the usual wait. Nothing spins. The whole block is decoration — the panel's status line is what is read.
 */

import type { ReactNode } from 'react'

import { m } from '../../i18n'
import { formatMs, UX_BUDGET } from '../../lib/format'
import { ProgressBar } from '../../ui/Feedback'
import { lastMeasuredTtftMs } from './useChatThread'

const say = m.review.chat.wait

export function ChatWait({
  overdue,
  ratio,
  thinking,
  status,
  elapsedS,
}: {
  /** The expected time has passed. */
  overdue: boolean
  ratio: number
  thinking: { chars: number; deltas: number } | null
  status: string
  elapsedS: number
}): ReactNode {
  const lastTtft = lastMeasuredTtftMs()
  return (
    <div style={{ marginTop: 'var(--sp-2)' }} aria-hidden="true" data-testid="chat-wait">
      {overdue ? null : <ProgressBar ratio={ratio} />}
      <div className="progress-label">
        <span>
          {thinking ? say.thinking : status || say.asking}
          {/* Thinking volume (chars/chunks) only in the dev build — users just need a "still alive" signal. */}
          {import.meta.env.DEV && thinking
            ? ` · ${thinking.chars > 0 ? say.devChars(thinking.chars) : say.devChunks(thinking.deltas)}`
            : ''}
        </span>
        <span className="num">
          {overdue ? `${say.overdue(elapsedS)} · ${say.usual}` : m.review.format.seconds(String(elapsedS))}
          {import.meta.env.DEV
            ? ` · ${lastTtft === null ? say.devExpected(formatMs(UX_BUDGET.llm_ttft_ms)) : say.devLast(formatMs(lastTtft))}`
            : ''}
        </span>
      </div>
    </div>
  )
}

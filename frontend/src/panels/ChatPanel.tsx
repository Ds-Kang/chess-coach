/**
 * Coach chat. `sendChat()` in `chat/useChatThread.ts` is the only LLM call in the frontend: never on mount, focus or
 * prefetch (contract section 0); the session is created on first send. SSE order: factsheet → template ("summary") →
 * status/thinking → delta ("coach" answer below the summary) → verification → done. No reconnect on a disconnect:
 * the partial text stays with a "send again" click. Conversations are kept per (game, ply, line); a slow answer
 * (seconds to minutes) lands in its original spot's conversation.
 */

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'

import { m } from '../i18n'
import { formatMs } from '../lib/format'
import { useToggleSet } from '../lib/hooks'
import type { FactSheet, San } from '../types'
import { Button } from '../ui/Button'
import { ChipButton } from '../ui/Chip'
import { EmptyState, ErrorBanner } from '../ui/Feedback'
import { Panel } from '../ui/Panel'
import { ChatWait } from './chat/ChatWait'
import { AnswerText } from './chat/SanChips'
import { useChatThread } from './chat/useChatThread'
import { useStickToBottom } from './chat/useStickToBottom'
import { VerificationCheck } from './chat/VerificationCheck'

const say = m.review.chat

type ChatPanelProps = {
  gameId: string
  /** Fact-sheet ply; the session is tied to this spot. */
  ply: number
  /** `gameStore.lineKey()`; '' on the main line. */
  line: string
  /** The position just before the move (`selectBeforeFen`); only used to check that answer SANs are legal. */
  fen: string
  /** Carries its own spot, since the user may have moved while waiting. */
  onFactSheet?: (sheet: FactSheet, ply: number, line: string) => void
  onPlaySan?: (san: San) => void
}

/** Pressing one sends that sentence; nothing sends by itself (contract section 0). */
const QUESTION_CHIPS = [say.questions.why, say.questions.best, say.questions.threat]

export function ChatPanel({
  gameId,
  ply,
  line,
  fen,
  onFactSheet,
  onPlaySan,
}: ChatPanelProps): ReactNode {
  const sessionKey = `${gameId}|${ply}|${line}`
  /** `turn.id`s whose check is expanded. */
  const [openChecks, toggleCheck] = useToggleSet()
  const [draft, setDraft] = useState('')

  // A ref keeps the answer body's memo valid when the parent passes a new function every render.
  const playSanRef = useRef(onPlaySan)
  useEffect(() => {
    playSanRef.current = onPlaySan
  }, [onPlaySan])
  const playSan = useCallback((san: San) => playSanRef.current?.(san), [])
  const hasPlaySan = Boolean(onPlaySan)

  const thread = useChatThread({ gameId, ply, line, sessionKey, onFactSheet })
  const { turns, busy, inflightHere, elapsed, expectMs, status, thinking, firstDelta, errorHere } = thread
  const { scrollRef, onScroll, stick } = useStickToBottom({ sessionKey, turns, elapsed, thinking })

  /** `keepDraft`: a question chip or "send again" does not clear the typed draft. */
  const send = (text: string, keepDraft = false): Promise<void> =>
    thread.send(text, () => {
      stick()
      if (!keepDraft) setDraft('')
    })

  const waiting = inflightHere && !firstDelta
  // Past the expected time the bar folds into elapsed seconds; a bar stuck at 98% reads as stalled.
  const overdue = elapsed >= expectMs
  const progressRatioNow = Math.max(0, Math.min(1, elapsed / Math.max(1, expectMs)))
  const elapsedS = Math.floor(elapsed / 1000)

  return (
    <Panel title={m.review.page.coach} actions={<span className="panel-hint">{say.hint}</span>}>

      {/* Screen-reader status; read only when the stage changes, so no fast-changing numbers. */}
      <p className="visually-hidden" role="status">
        {inflightHere
          ? firstDelta
            ? say.status.answering
            : thinking
              ? say.status.thinking
              : say.status.asking
          : ''}
      </p>

      <div className="panel-body panel-scroll" ref={scrollRef} onScroll={onScroll}>
        {turns.length === 0 ? (
          <EmptyState>
            {say.empty}
            <br />
            <span className="text-sm">{say.emptyNote}</span>
          </EmptyState>
        ) : null}

        {/* aria-busy holds the log while an answer streams, so it is read once when done. */}
        <div role="log" aria-live="polite" aria-label={say.log} aria-busy={inflightHere}>
          {turns.map((turn, index) => {
            if (turn.role === 'user') {
              return (
                <p
                  key={turn.id}
                  style={{
                    margin: '0 0 var(--sp-2)',
                    padding: 'var(--sp-2) var(--sp-3)',
                    background: 'var(--accent-weak)',
                    borderRadius: 'var(--radius-control)',
                  }}
                >
                  {turn.text}
                </p>
              )
            }

            const asked = index > 0 && turns[index - 1].role === 'user' ? turns[index - 1].text : ''
            const streaming = inflightHere && index === turns.length - 1
            return (
              <div key={turn.id} style={{ margin: '0 0 var(--sp-4)' }}>
                {/* The summary stays when the LLM answer arrives: text being read must not change. */}
                {turn.template ? (
                  <div>
                    <p className="chat-answer-label">
                      {say.summary} <span className="chat-answer-note">{say.summaryNote}</span>
                    </p>
                    <p className="chat-answer chat-answer-summary">
                      <AnswerText
                        text={turn.template}
                        fen={fen}
                        onPlaySan={hasPlaySan ? playSan : undefined}
                        // The verification reads this summary only when there is no coach answer (`chat.py`).
                        opponentMoves={turn.text ? undefined : turn.verification?.opponent_moves}
                        moverIsViewer={turn.moverIsViewer}
                      />
                    </p>
                  </div>
                ) : null}

                {turn.text ? (
                  <div style={{ marginTop: turn.template ? 'var(--sp-3)' : 0 }}>
                    <p className="chat-answer-label">{m.review.page.coach}</p>
                    <p className="chat-answer">
                      <AnswerText
                        text={turn.text}
                        fen={fen}
                        onPlaySan={hasPlaySan ? playSan : undefined}
                        opponentMoves={turn.verification?.opponent_moves}
                        moverIsViewer={turn.moverIsViewer}
                        // Until verified, chips are drawn unpressable.
                        pending={streaming && !turn.verification}
                      />
                    </p>
                  </div>
                ) : null}

                <VerificationCheck
                  verification={turn.verification}
                  fen={fen}
                  onPlaySan={hasPlaySan ? playSan : undefined}
                  answer={turn.text || turn.template}
                  moverIsViewer={turn.moverIsViewer}
                  open={openChecks.has(turn.id)}
                  onToggle={() => toggleCheck(turn.id)}
                >
                  {import.meta.env.DEV && turn.ttftMs !== null ? (
                    <span className="depth-chip">{say.devFirstToken(formatMs(turn.ttftMs))}</span>
                  ) : null}
                  {import.meta.env.DEV && turn.totalMs !== null ? (
                    <span className="depth-chip">{say.devTotal(formatMs(turn.totalMs))}</span>
                  ) : null}
                </VerificationCheck>

                {turn.error || turn.interrupted ? (
                  <ErrorBanner
                    className="chat-error"
                    style={{ marginTop: 'var(--sp-2)' }}
                    onRetry={() => void send(asked, true)}
                    retryLabel={say.retry}
                    retryDisabled={busy || !asked}
                  >
                    <span>{say.kept(turn.error ?? say.lost)}</span>
                  </ErrorBanner>
                ) : null}
              </div>
            )
          })}
        </div>

        {waiting ? (
          <ChatWait
            overdue={overdue}
            ratio={progressRatioNow}
            thinking={thinking}
            status={status}
            elapsedS={elapsedS}
          />
        ) : null}

        {errorHere ? <ErrorBanner>{errorHere}</ErrorBanner> : null}
      </div>

      {busy && !inflightHere ? (
        // An answer about another move is still coming.
        <p className="progress-label" style={{ margin: 0, padding: '0 var(--sp-3)' }}>
          <span>{say.otherMove}</span>
          <span className="num">{m.review.format.seconds((elapsed / 1000).toFixed(0))}</span>
        </p>
      ) : null}

      <div className="chat-chips" role="group" aria-label={say.questionsLabel}>
        {QUESTION_CHIPS.map((question) => (
          <ChipButton key={question} className="chat-chip" disabled={busy} onClick={() => void send(question, true)}>
            {question}
          </ChipButton>
        ))}
      </div>

      <form
        className="panel-body"
        style={{ display: 'flex', gap: 'var(--sp-2)' }}
        onSubmit={(event) => {
          event.preventDefault()
          void send(draft)
        }}
      >
        <label className="visually-hidden" htmlFor="chat-input">
          {say.inputLabel}
        </label>
        <textarea
          id="chat-input"
          className="text-field"
          rows={2}
          value={draft}
          placeholder={say.placeholder}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            // Enter during Hangul IME composition commits the character; sending then doubles or drops a syllable.
            if (event.nativeEvent.isComposing || event.keyCode === 229) return
            if (event.key === 'Enter' && !event.shiftKey) {
              event.preventDefault()
              void send(draft)
            }
          }}
          style={{ flex: '1 1 auto' }}
        />
        <Button variant="primary" type="submit" className="chat-send" disabled={busy || draft.trim() === ''}>
          {say.send}
        </Button>
      </form>
    </Panel>
  )
}

export default ChatPanel

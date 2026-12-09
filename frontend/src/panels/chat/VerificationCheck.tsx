import { useEffect, useId, useMemo, useRef, type ReactNode } from 'react'

import { m } from '../../i18n'
import { normalizeSan, opponentRoleTokens } from '../../lib/opponentRoles'
import type { San, Verification } from '../../types'
import { IssueToken } from './SanChips'
import { SAN_TOKEN } from './sanPattern'

/** Issue kinds whose flagged word is a move; other kinds point at squares or pieces and are never played. */
const MOVE_ISSUE_KINDS = new Set(['unsupported_move', 'illegal_move', 'role_mismatch'])

const say = m.review.chat.check

/** Label and expanded content of a flagged answer-check result. */
type CheckView = {
  label: string
  details: ReactNode
}

function checkView(
  verification: Verification,
  fen: string,
  onPlaySan?: (san: San) => void,
  roleTokens?: ReadonlySet<string>,
): CheckView {
  // The checker can be wrong too: say "needs checking", never "wrong".
  return {
    label: say.issues(verification.issues.length),
    details: (
      <>
        <p className="verify-heading">{say.issuesHeading}</p>
        <ul className="verify-list">
          {verification.issues.map((issue, index) => (
            <li key={`${issue.kind}-${index}`}>
              {issue.token && SAN_TOKEN.test(issue.token) ? (
                <IssueToken
                  token={issue.token}
                  playable={
                    MOVE_ISSUE_KINDS.has(issue.kind) &&
                    !verification.opponent_moves?.includes(normalizeSan(issue.token)) &&
                    !roleTokens?.has(normalizeSan(issue.token))
                  }
                  fen={fen}
                  onPlaySan={onPlaySan}
                />
              ) : null}
              <span className="verify-detail">{issue.detail}</span>
            </li>
          ))}
        </ul>
      </>
    ),
  }
}

/**
 * Height (px) to keep above the expanded list (its `scroll-margin-top`): the collapse chip row, so a tall list does not
 * push the chip out of view, plus the sticky review board on phones (`scroll-padding-top` counts only the header).
 */
function revealMarginPx(details: HTMLElement): number {
  const row = details.parentElement?.getBoundingClientRect().top ?? details.getBoundingClientRect().top
  const chipRow = Math.max(0, details.getBoundingClientRect().top - row)
  const board = document.querySelector<HTMLElement>('.review-sticky-board')
  const cover = board && getComputedStyle(board).position === 'sticky' ? board.offsetHeight : 0
  return cover + chipRow
}

/**
 * Answer-check chip; pressing it expands the details (a `title` tooltip would exclude touch, keyboard and screen
 * readers). The panel keeps `open` per answer. `children` sit next to the chip (dev measurement chips).
 */
export function VerificationCheck({
  verification,
  fen,
  onPlaySan,
  answer,
  moverIsViewer,
  open,
  onToggle,
  children,
}: {
  verification: Verification | null
  fen: string
  onPlaySan?: (san: San) => void
  /** The text verification read; the body's client rule drops opponent-move tokens from it. */
  answer: string
  moverIsViewer: boolean
  open: boolean
  onToggle: () => void
  children?: ReactNode
}): ReactNode {
  const detailsId = useId()
  const detailsRef = useRef<HTMLDivElement | null>(null)
  // Set by pressing the chip, so a list drawn already expanded does not scroll.
  const revealRef = useRef(false)
  // Scroll just enough to show the expanded list; otherwise it opens below the screen on phones.
  useEffect(() => {
    const details = detailsRef.current
    if (!open || !revealRef.current || !details) return
    revealRef.current = false
    details.style.scrollMarginTop = `${revealMarginPx(details)}px`
    details.scrollIntoView({ block: 'nearest' })
  }, [open])
  // The elapsed timer redraws every 0.1 s; recheck flagged-word legality (chess.js) only when the result changes.
  const view = useMemo(
    () =>
      verification && !verification.ok
        ? checkView(verification, fen, onPlaySan, opponentRoleTokens(answer, moverIsViewer))
        : null,
    [verification, fen, onPlaySan, answer, moverIsViewer],
  )
  // A passed check is a plain status with nothing to expand; a partial pass (no verifier lexicon) shows nothing.
  const passed = !!verification?.ok && !verification.partial
  if (!view && !passed && !children) return null
  return (
    <div className="verify">
      <div className="verify-row">
        {passed ? <span className="verify-status">{say.ok}</span> : null}
        {view ? (
          <button
            type="button"
            className="verify-toggle verify-toggle-issues"
            aria-expanded={open}
            aria-controls={detailsId}
            onClick={() => {
              revealRef.current = !open
              onToggle()
            }}
          >
            <span>{view.label}</span>
            <span className="verify-caret" aria-hidden="true" />
          </button>
        ) : null}
        {children}
      </div>
      {view ? (
        <div
          id={detailsId}
          ref={detailsRef}
          className="verify-details verify-details-issues"
          hidden={!open}
        >
          {view.details}
        </div>
      ) : null}
    </div>
  )
}

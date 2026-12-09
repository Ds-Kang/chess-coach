/** SAN tokens in coach answers become pressable chips (only the ones legal from the reference position). */

import { memo, useMemo, type ReactNode } from 'react'

import { m } from '../../i18n'
import { moveSan } from '../../lib/chess'
import { normalizeSan, opponentRoleTokens } from '../../lib/opponentRoles'
import type { San } from '../../types'
import { ChipButton } from '../../ui/Chip'
import { SAN_PATTERN } from './sanPattern'

/**
 * Only moves legal from the reference position become chips. `blocked` tokens (called opponent moves) never do.
 * With `pending`, chips keep their shape but cannot be pressed, so the text does not shift when verification arrives.
 */
function renderWithSanChips(
  text: string,
  fen: string,
  onPlaySan?: (san: San) => void,
  blocked?: ReadonlySet<string>,
  pending = false,
): ReactNode[] {
  if (!text) return []
  const out: ReactNode[] = []
  // Cache legality per token so chess.js runs once per distinct token.
  const legal = new Map<string, boolean>()
  let cursor = 0
  let key = 0
  SAN_PATTERN.lastIndex = 0
  for (const match of text.matchAll(SAN_PATTERN)) {
    const raw = match[0]
    const at = match.index ?? 0
    let ok = legal.get(raw)
    if (ok === undefined) {
      ok = !blocked?.has(normalizeSan(raw)) && moveSan(fen, raw) !== null
      legal.set(raw, ok)
    }
    if (!ok) continue
    if (at > cursor) out.push(text.slice(cursor, at))
    out.push(
      <ChipButton
        key={`san-${key++}`}
        className="san"
        title={pending ? m.review.chat.playPending : m.review.chat.playSan(raw)}
        aria-disabled={pending || undefined}
        data-pending={pending || undefined}
        style={{ cursor: onPlaySan && !pending ? 'pointer' : 'default', opacity: pending ? 0.6 : undefined }}
        onClick={onPlaySan && !pending ? () => onPlaySan(raw) : undefined}
      >
        {raw}
      </ChipButton>,
    )
    cursor = at + raw.length
  }
  if (cursor < text.length) out.push(text.slice(cursor))
  return out
}

/** Memoized: the elapsed timer redraws the panel every 0.1 s, so chip parsing runs only when the body changes. */
export const AnswerText = memo(function AnswerText({
  text,
  fen,
  onPlaySan,
  opponentMoves,
  moverIsViewer,
  pending = false,
}: {
  text: string
  fen: string
  onPlaySan?: (san: San) => void
  /** Verification's `opponent_moves`: never made into chips. */
  opponentMoves?: string[]
  moverIsViewer: boolean
  pending?: boolean
}): ReactNode {
  // Arrays arrive fresh with every event, so depend on their joined content.
  const blockedKey = opponentMoves?.join(' ') ?? ''
  const nodes = useMemo(() => {
    // Client rule plus verification result, so a token filtered early stays plain text when verification arrives.
    const blocked = opponentRoleTokens(text, moverIsViewer)
    for (const san of blockedKey ? blockedKey.split(' ') : []) blocked.add(san)
    return renderWithSanChips(text, fen, onPlaySan, blocked, pending)
  }, [text, fen, onPlaySan, blockedKey, moverIsViewer, pending])
  return <>{nodes}</>
})

/** The flagged word of an issue line: a SAN chip when playable, else a plain non-pressable chip. */
export function IssueToken({
  token,
  playable,
  fen,
  onPlaySan,
}: {
  token: string
  playable: boolean
  fen: string
  onPlaySan?: (san: San) => void
}): ReactNode {
  const chip = playable ? renderWithSanChips(token, fen, onPlaySan) : []
  if (chip.length === 1 && typeof chip[0] !== 'string') return chip[0]
  return <span className="chip verify-token">{token}</span>
}

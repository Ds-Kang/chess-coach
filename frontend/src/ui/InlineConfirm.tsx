/**
 * A confirmation asked inside the row (no dialog): the question, [confirm] and [keep]. Escape and [keep] cancel; focus
 * goes to [keep] when it opens (the caller focuses `keepId`, and moves focus back on cancel).
 * `blocked` (e.g. while the confirmed request runs) keeps the row open: Escape and [keep] do nothing then.
 */

import type { ReactNode } from 'react'

import { Button } from './Button'

type InlineConfirmProps = {
  as?: 'div' | 'span'
  className: string
  /** The group's name: an id of a visible label, or a label of its own. */
  labelledBy?: string
  label?: string
  text: ReactNode
  textClassName?: string
  confirmLabel: ReactNode
  /** Accessible name of [confirm] when its text alone does not say what is confirmed. */
  confirmName?: string
  /** `aria-disabled` on [confirm] (focus stays on it); `onConfirm` still runs and decides. */
  confirmDisabled?: boolean
  onConfirm: () => void
  keepId: string
  keepLabel: ReactNode
  onCancel: () => void
  blocked?: boolean
}

export function InlineConfirm({
  as: Tag = 'div',
  className,
  labelledBy,
  label,
  text,
  textClassName,
  confirmLabel,
  confirmName,
  confirmDisabled = false,
  onConfirm,
  keepId,
  keepLabel,
  onCancel,
  blocked = false,
}: InlineConfirmProps): ReactNode {
  return (
    <Tag
      className={className}
      role="group"
      aria-labelledby={labelledBy}
      aria-label={label}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && !blocked) onCancel()
      }}
    >
      <span className={textClassName}>{text}</span>
      <Button aria-label={confirmName} aria-disabled={confirmDisabled || undefined} onClick={onConfirm}>
        {confirmLabel}
      </Button>
      <Button
        variant="quiet"
        id={keepId}
        aria-disabled={blocked || undefined}
        onClick={() => {
          if (!blocked) onCancel()
        }}
      >
        {keepLabel}
      </Button>
    </Tag>
  )
}

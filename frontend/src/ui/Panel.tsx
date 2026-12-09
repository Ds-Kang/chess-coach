/**
 * Panel over `ui/panel.css`: the `.panel` surface with an optional header — a level-2 title (the panel's accessible
 * name) and, on its right, `actions` (a chip, a hint, a toggle). The body is the caller's: `.panel-body`,
 * `.panel-scroll`, an `.empty-state` …
 *
 * - `hideTitle` keeps the title for screen readers only (a panel whose look has no header row).
 * - `titleId` fixes the title's id when something else points at it; otherwise one is generated.
 * - `focusableTitle` lets code move focus to the title (`tabIndex=-1`), e.g. when the pressed control vanished.
 */

import { useId, type HTMLAttributes, type ReactNode } from 'react'

import { cx } from './cx'

type PanelProps = Omit<HTMLAttributes<HTMLElement>, 'title'> & {
  title?: ReactNode
  titleId?: string
  hideTitle?: boolean
  actions?: ReactNode
  focusableTitle?: boolean
}

export function Panel({
  title,
  titleId,
  hideTitle = false,
  actions,
  focusableTitle = false,
  className,
  children,
  ...rest
}: PanelProps) {
  const generated = useId()
  const id = titleId ?? `panel-title${generated}`
  const hasTitle = title !== undefined && title !== null
  return (
    <section className={cx('panel', className)} aria-labelledby={hasTitle ? id : undefined} {...rest}>
      {hasTitle && hideTitle ? (
        <h2 className="visually-hidden" id={id}>
          {title}
        </h2>
      ) : null}
      {hasTitle && !hideTitle ? (
        <div className="panel-header">
          <h2 className="panel-title" id={id} tabIndex={focusableTitle ? -1 : undefined}>
            {title}
          </h2>
          {actions}
        </div>
      ) : null}
      {children}
    </section>
  )
}

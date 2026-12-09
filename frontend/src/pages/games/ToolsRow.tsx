import type { ReactNode } from 'react'

import { cx } from '../../ui/cx'

export /** A collapsible row (`<details>`) of the one-column layout: filters, imports, Paste PGN. */
function ToolsRow({
  summary,
  open,
  onToggle,
  className,
  children,
}: {
  summary: ReactNode
  open: boolean
  onToggle: (open: boolean) => void
  className?: string
  children: ReactNode
}): ReactNode {
  return (
    <details className={cx('list-tools', className)} open={open} onToggle={(event) => onToggle(event.currentTarget.open)}>
      <summary>{summary}</summary>
      <div className="list-tools-body">{children}</div>
    </details>
  )
}

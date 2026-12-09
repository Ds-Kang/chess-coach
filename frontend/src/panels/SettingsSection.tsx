/** One section of the Settings page: a panel with a lead sentence above the section's own rows. */

import type { ReactNode } from 'react'

import { Panel } from '../ui/Panel'

export function SettingsSection({
  title,
  titleId,
  lead,
  children,
}: {
  title: string
  titleId: string
  lead: ReactNode
  children: ReactNode
}): ReactNode {
  return (
    <Panel className="settings-section" title={title} titleId={titleId}>
      <div className="panel-body">
        <p className="settings-lead">{lead}</p>
        {children}
      </div>
    </Panel>
  )
}

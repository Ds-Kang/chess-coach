import type { ReactNode } from 'react'

import type { Scene } from '@/board/viz'

import { m } from '../../i18n'
import { roleLegendItem } from '../../lib/palette'
import { Button } from '../../ui/Button'

/**
 * Compact line step `Line ◀ k/N ▶` + the solid arrow as text, shown with the summary card's lines. It walks the
 * explained line on the main board; people who cannot read the board picture learn here "which move is shown now".
 */
export function LineStepper({
  caption,
  step,
  steps,
  onStep,
}: {
  /** Caption of the scene without hover, so pointing at a fact line does not change the text. */
  caption: Scene['caption']
  step: number
  steps: number
  onStep: (step: number) => void
}): ReactNode {
  const say = m.review.stepper
  return (
    <div className="line-stepper">
      <div className="stepper" role="group" aria-label={say.stepsLabel}>
        {/* Visible name "Line", so it is not confused with the game move buttons under the board. The group's
            aria-label already gives the accessible name. */}
        <span className="stepper-label" aria-hidden="true">
          {say.line}
        </span>
        <Button variant="quiet" aria-label={say.back} disabled={steps === 0 || step <= 0} onClick={() => onStep(step - 1)}>
          ◀
        </Button>
        {/* The board summary (aria-live) already reads the step as "line step k/N"; making this live too would read it twice. */}
        <span className="num">{steps > 0 ? `${step}/${steps}` : '—'}</span>
        <Button
          variant="quiet"
          aria-label={say.forward}
          disabled={steps === 0 || step >= steps}
          onClick={() => onStep(step + 1)}
        >
          ▶
        </Button>
      </div>
      <span className="stepper-caption">
        {caption ? (
          <span>
            <span aria-hidden="true" style={{ fontWeight: 700, color: roleLegendItem(caption.role).color }}>
              {caption.glyph}
            </span>{' '}
            {caption.label}
            {caption.san ? <span className="san"> {caption.san}</span> : null}
          </span>
        ) : steps > 0 && step >= steps ? (
          <span>{say.lineEnd}</span>
        ) : null}
      </span>
    </div>
  )
}

/**
 * Pressable chip over `ui/chip.css` (`button.chip`): a filter, a toggle, a question to send. `pressed` sets
 * `aria-pressed` (filled with a ✓ when true); leave it out for a chip that only acts. `type` defaults to "button".
 * Label chips stay plain `<span className="chip">`.
 */

import { forwardRef, type ButtonHTMLAttributes } from 'react'

import { cx } from './cx'

type ChipButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { pressed?: boolean }

export const ChipButton = forwardRef<HTMLButtonElement, ChipButtonProps>(function ChipButton(
  { pressed, type = 'button', className, ...rest },
  ref,
) {
  return <button ref={ref} type={type} className={cx('chip', className)} aria-pressed={pressed} {...rest} />
})

/**
 * Segmented control over `ui/chip.css` (`.segmented`): one choice per group, the chosen cell raised with a ✓. Each
 * option is a pressable chip; `onChange` gets the pressed option's value (a group that toggles back to "all" decides
 * that itself). The group needs a name — `label` (aria-label) or `labelledBy` (id of a visible label).
 */

import type { ReactNode } from 'react'

import { ChipButton } from './Chip'
import { cx } from './cx'

type SegmentedOption<T extends string> = { value: T; label: ReactNode; disabled?: boolean }

type SegmentedProps<T extends string> = {
  options: readonly SegmentedOption<T>[]
  value: T | null | undefined
  onChange: (value: T) => void
  label?: string
  labelledBy?: string
  /** `nav` for a tab row that switches views; `span` inside a line of text. */
  as?: 'div' | 'span' | 'nav'
  className?: string
}

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  label,
  labelledBy,
  as: Tag = 'div',
  className,
}: SegmentedProps<T>) {
  return (
    <Tag
      className={cx('segmented', className)}
      role={Tag === 'nav' ? undefined : 'group'}
      aria-label={label}
      aria-labelledby={labelledBy}
    >
      {options.map((option) => (
        <ChipButton
          key={option.value}
          pressed={value === option.value}
          disabled={option.disabled}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </ChipButton>
      ))}
    </Tag>
  )
}

export type ButtonVariant = 'default' | 'primary' | 'quiet' | 'soft'

/** The classes of a `Button` variant — also for a link that looks like a button (`<Link className={buttonClass()}>`). */
export function buttonClass(variant: ButtonVariant = 'default', className?: string): string {
  return cx('btn', variant !== 'default' && `btn-${variant}`, className)
}

/** Joins class names, skipping empty and false values: `cx('btn', primary && 'btn-primary')`. */
export function cx(...names: (string | false | null | undefined)[]): string {
  return names.filter(Boolean).join(' ')
}

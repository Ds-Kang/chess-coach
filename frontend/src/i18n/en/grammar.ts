/** English number and grammar helpers: thousands separators, plurals, lists, percentages. */

export function count(n: number): string {
  return n.toLocaleString('en-US')
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return n === 1 ? one : many
}

export function counted(n: number, one: string, many = `${one}s`): string {
  return `${count(n)} ${plural(n, one, many)}`
}

/** ['a', 'b', 'c'] -> 'a, b and c'. */
export function join(items: readonly string[], word = 'and'): string {
  if (items.length <= 1) return items.join('')
  return `${items.slice(0, -1).join(', ')} ${word} ${items[items.length - 1]}`
}

export function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** 0.4027 -> '40%'. A non-zero value that rounds to 0 is 'under 1%'. */
export function share(value: number): string {
  const pct = Math.round(value * 100)
  if (pct === 0 && value > 0) return 'under 1%'
  return `${pct}%`
}

function signedPoints(value: number): string {
  const p = Math.round(value * 100)
  if (p === 0) return '0'
  return `${p > 0 ? '+' : '−'}${Math.abs(p)}`
}

/** 0.0412 -> '+4 percentage points'. Spelled out because "2 points" on the same page means material. */
export function pts(value: number): string {
  const p = Math.abs(Math.round(value * 100))
  return `${signedPoints(value)} percentage ${p === 1 ? 'point' : 'points'}`
}

export function ptsRange(ci: [number, number]): string {
  return `${signedPoints(ci[0])} to ${signedPoints(ci[1])} percentage points`
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

export function month(d: Date): string {
  return `${MONTHS[d.getMonth()]} ${d.getFullYear()}`
}

export function monthShort(d: Date): string {
  return `${MONTHS[d.getMonth()]} '${String(d.getFullYear()).slice(2)}`
}

/** Two values -> '35–45%' (one unit when both share it) or 'Aug 2023 – Oct 2026'. */
export function range(lo: string, hi: string): string {
  if (lo.endsWith('%') && hi.endsWith('%') && !lo.includes(' ') && !hi.includes(' ')) return `${lo.slice(0, -1)}–${hi}`
  return lo.includes(' ') || hi.includes(' ') ? `${lo} – ${hi}` : `${lo}–${hi}`
}

export function per100(value: number): string {
  return `${value.toFixed(1)} per 100 moves`
}

export function duration(seconds: number): string {
  if (seconds < 60) return 'under a minute'
  return `about ${Math.round(seconds / 60)} min`
}

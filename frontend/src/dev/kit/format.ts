/** Byte count as 'B'/'KB'/'MB'; '—' if not a number. */
export function formatBytes(n: unknown): string {
  // `Number(null)` and `Number('')` are 0, so only numeric strings are converted.
  const v = typeof n === 'number' ? n : typeof n === 'string' && n.trim() !== '' ? Number(n) : NaN
  if (!Number.isFinite(v)) return '—'
  if (v < 1024) return `${v} B`
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`
  return `${(v / (1024 * 1024)).toFixed(1)} MB`
}

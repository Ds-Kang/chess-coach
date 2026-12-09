import { describe, expect, it } from 'vitest'

import { formatBytes } from './format'

describe('formatBytes', () => {
  it('formats numbers and numeric strings', () => {
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes('2048')).toBe('2.0 KB')
    expect(formatBytes(3 * 1024 * 1024)).toBe('3.0 MB')
  })

  it('shows a dash for a missing value instead of 0 B', () => {
    for (const missing of [null, undefined, '', '  ', 'n/a', {}]) expect(formatBytes(missing)).toBe('—')
  })
})

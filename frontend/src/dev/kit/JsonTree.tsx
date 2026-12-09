import { useState, type ReactNode } from 'react'

type JsonPathHandler = (path: string, value: unknown) => void

function typeOf(v: unknown): string {
  if (v === null) return 'null'
  if (Array.isArray(v)) return 'array'
  return typeof v
}

function preview(v: unknown): string {
  const t = typeOf(v)
  if (t === 'array') return `[${(v as unknown[]).length}]`
  if (t === 'object') return `{${Object.keys(v as object).length}}`
  if (t === 'string') {
    const s = v as string
    return s.length > 40 ? `"${s.slice(0, 40)}…"` : `"${s}"`
  }
  return String(v)
}

/** Collapsible JSON tree. Clicking a row calls `onSelect(path, value)`; the fact sheet tab uses it to change the board highlights. */
export function JsonTree({
  value,
  name = '',
  path = '',
  depth = 0,
  openDepth = 1,
  onSelect,
  selectedPath,
}: {
  value: unknown
  name?: string
  path?: string
  depth?: number
  openDepth?: number
  onSelect?: JsonPathHandler
  selectedPath?: string
}): ReactNode {
  const [open, setOpen] = useState(depth < openDepth)
  const t = typeOf(value)
  const branch = t === 'object' || t === 'array'
  const selected = selectedPath !== undefined && selectedPath === path && path !== ''

  const row = (
    <span
      style={{
        cursor: onSelect ? 'pointer' : 'default',
        background: selected ? 'var(--accent-weak)' : 'transparent',
        borderRadius: 3,
        padding: '0 3px',
        outline: selected ? '1px solid var(--accent)' : 'none',
      }}
      onClick={(e) => {
        e.stopPropagation()
        onSelect?.(path, value)
      }}
    >
      {name ? <b style={{ color: 'var(--text)' }}>{name}</b> : null}
      {name ? ': ' : ''}
      <span style={{ color: branch ? 'var(--text-faint)' : 'var(--accent)' }}>{preview(value)}</span>
    </span>
  )

  if (!branch) {
    return (
      <div className="mono" style={{ fontSize: 'var(--fs-sm)', paddingLeft: depth * 12 }}>
        {row}
      </div>
    )
  }

  const entries: [string, unknown][] = Array.isArray(value)
    ? value.map((v, i) => [String(i), v])
    : Object.entries(value as Record<string, unknown>)

  return (
    <div className="mono" style={{ fontSize: 'var(--fs-sm)', paddingLeft: depth * 12 }}>
      <span>
        <button
          type="button"
          className="btn-quiet"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          style={{ padding: '0 4px', minWidth: 18, fontFamily: 'var(--font-mono)' }}
        >
          {open ? '▾' : '▸'}
        </button>{' '}
        {row}
      </span>
      {open
        ? entries.map(([k, v]) => (
            <JsonTree
              key={k}
              name={k}
              value={v}
              path={Array.isArray(value) ? `${path}[${k}]` : path ? `${path}.${k}` : k}
              depth={depth + 1}
              openDepth={openDepth}
              onSelect={onSelect}
              selectedPath={selectedPath}
            />
          ))
        : null}
    </div>
  )
}

import { describe, expect, it } from 'vitest'

const sheets = import.meta.glob(['./*.css', '../styles/*.css'], { query: '?raw', import: 'default', eager: true }) as Record<
  string,
  string
>

/** Custom properties declared anywhere outside an `@media` block, and those declared only inside one. */
function declarations(css: string): { always: Set<string>; mediaOnly: Set<string> } {
  const always = new Set<string>()
  const inMedia = new Set<string>()
  const stack: boolean[] = [] // per open brace: is it (inside) an @media block?
  let i = 0
  let start = 0
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '')
  while (i < text.length) {
    const ch = text[i]
    if (ch === '{') {
      const prelude = text.slice(start, i).trim()
      const parentMedia = stack.length > 0 && stack[stack.length - 1]
      stack.push(parentMedia || prelude.startsWith('@media'))
      start = i + 1
    } else if (ch === '}') {
      stack.pop()
      start = i + 1
    } else if (ch === ';') {
      const decl = /^\s*(--[a-z0-9-]+)\s*:/.exec(text.slice(start, i))
      if (decl) (stack[stack.length - 1] ? inMedia : always).add(decl[1])
      start = i + 1
    }
    i += 1
  }
  return { always, mediaOnly: new Set([...inMedia].filter((name) => !always.has(name))) }
}

describe('design tokens', () => {
  it('reads every stylesheet', () => {
    expect(Object.keys(sheets).length).toBeGreaterThan(10)
    expect(sheets['./tokens.css']).toContain('--sp-1')
  })

  it('no variable used without a fallback is declared only inside an @media block', () => {
    // A token with only a media-query value (e.g. `--hit` under `pointer: coarse`) is invalid everywhere else, and
    // `min-height: var(--hit)` silently becomes `auto`.
    const always = new Set<string>()
    const mediaOnly = new Set<string>()
    for (const css of Object.values(sheets)) {
      const d = declarations(css)
      d.always.forEach((name) => always.add(name))
      d.mediaOnly.forEach((name) => mediaOnly.add(name))
    }
    const used = new Set<string>()
    for (const css of Object.values(sheets)) {
      for (const m of css.matchAll(/var\((--[a-z0-9-]+)\s*\)/g)) used.add(m[1])
    }
    const broken = [...used].filter((name) => mediaOnly.has(name) && !always.has(name))
    expect(broken).toEqual([])
    expect(always.has('--hit')).toBe(true)
  })

  it('every text input class gets finger size under pointer: coarse, from the last stylesheet', () => {
    // iOS zooms the page when an input under 16px gets focus; the rule must come after every input definition.
    const coarse = /@media \(pointer: coarse\) \{([\s\S]*?)\{/.exec(sheets['./a11y.css'])?.[1] ?? ''
    const inputs = new Set<string>()
    for (const css of Object.values(sheets)) {
      for (const m of css.matchAll(/\.([a-z-]*-input|text-field)\b/g)) inputs.add(m[1])
    }
    expect(inputs.size).toBeGreaterThan(3)
    for (const name of inputs) expect(coarse, name).toContain(`.${name}`)
    const imports = [...sheets['../styles/index.css'].matchAll(/@import '([^']+)'/g)].map((m) => m[1])
    expect(imports.at(-1)).toBe('../ui/a11y.css')
  })
})

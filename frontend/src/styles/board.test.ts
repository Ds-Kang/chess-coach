import { describe, expect, it } from 'vitest'

import boardCss from './board.css?raw'

type Rule = { at: string[]; selectors: string[]; body: string }

/** Style rules with their selectors, declarations and the at-rule preludes (`@media …`, `@container …`) around them. */
function rules(css: string): Rule[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '')
  const out: Rule[] = []
  const stack: string[] = []
  let start = 0
  for (let i = 0; i < text.length; i += 1) {
    if (text[i] === '{') {
      stack.push(text.slice(start, i).trim())
      start = i + 1
    } else if (text[i] === '}') {
      const prelude = stack.pop() ?? ''
      if (!prelude.startsWith('@')) {
        out.push({ at: [...stack], selectors: prelude.split(',').map((s) => s.trim()), body: text.slice(start, i) })
      }
      start = i + 1
    }
  }
  return out
}

const all = rules(boardCss)
const matching = (selector: string, at: (preludes: string[]) => boolean = (p) => p.length === 0) =>
  all.filter((rule) => rule.selectors.includes(selector) && at(rule.at))
const maxWidth = (prelude: string) => Number(/max-width:\s*(\d+)px/.exec(prelude)?.[1] ?? NaN)

describe('board toolbar styles', () => {
  it('lays the settings gear out as an item of the navigation row', () => {
    const row = matching('.board-toolbar-row').map((rule) => rule.body).join(';')
    expect(row).toMatch(/display:\s*flex/)
    expect(row).toMatch(/flex-wrap:\s*wrap/)
    // No grid cell or absolute position that could put the gear over the next-mistake button.
    const gear = all.filter((rule) => rule.selectors.some((s) => /\.board-settings(-gear)?$/.test(s)))
    expect(gear.length).toBeGreaterThan(0)
    for (const rule of gear) expect(rule.body).not.toMatch(/position:\s*absolute|grid-column|justify-self/)
  })

  it('centres the navigation with a spacer as wide as the gear', () => {
    const gear = matching('.board-settings > .board-settings-gear')[0].body
    const spacer = matching('.board-toolbar-row::before')[0].body
    expect(gear).toMatch(/\bwidth:\s*var\(--hit\)/)
    expect(gear).toMatch(/padding:\s*0;/)
    expect(spacer).toMatch(/max-width:\s*calc\(var\(--hit\) \+ var\(--sp-2\)\)/)
    expect(spacer).toMatch(/margin-right:\s*calc\(-1 \* var\(--sp-2\)\)/)
  })

  it('drops the previous / next words when the row itself is narrow, later with a mouse than with touch', () => {
    expect(matching('.board-toolbar')[0].body).toMatch(/container-type:\s*inline-size/)
    const hides = (rule: Rule) => /position:\s*absolute/.test(rule.body) && /clip-path:\s*inset\(50%\)/.test(rule.body)
    const mouse = matching('.game-nav-text', (at) => at.length === 1 && at[0].startsWith('@container')).filter(hides)
    const touch = matching(
      '.game-nav-text',
      (at) => at.length === 2 && at[0] === '@media (pointer: coarse)' && at[1].startsWith('@container'),
    ).filter(hides)
    expect(mouse).toHaveLength(1)
    expect(touch).toHaveLength(1)
    // 44px targets make the full row wider, so the words drop at a wider row.
    expect(maxWidth(touch[0].at[1])).toBeGreaterThan(maxWidth(mouse[0].at[0]))
    // The words are not dropped by the viewport width: the row is narrower than the screen in the wide layouts.
    expect(matching('.game-nav-text', (at) => at.some((p) => p.startsWith('@media (max-width')))).toEqual([])
  })
})

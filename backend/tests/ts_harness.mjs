// A test runner that runs pure frontend TS functions **as is**. No new packages — only Node's type stripping
// (`stripTypeScriptTypes`) and module hooks (`registerHooks`, Node 23.5+). Called by `backend/tests/test_review_ui_parity.py`.
//
// Input (stdin, JSON): [{id, module, fn, args}] or [{id, scenario: 'hold', ...}]. Output (stdout, JSON): {id: result}.
// - `--locale=<tag>` does what the Vite plugin `localePack()` does: `i18n/pack.ts` re-exports `i18n/<tag>/index.ts`.
//   Without it the pack named in `pack.ts` (the default) is used.
// - `@shared/x.json` resolves to a module with named exports, extensionless relative paths to `.ts`, and `react` to a stand-in that only imitates hooks.
// - `chess.js` is looked up in `frontend/node_modules`. Without it the Python side does not send those calls and skips them (`CHESS_JS`).
import { readFileSync, existsSync } from 'node:fs'
import * as nodeModule from 'node:module'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const SRC = path.join(REPO, 'frontend', 'src')
const SHARED = path.join(REPO, 'shared')
const REACT_STUB = 'harness:react'
const JSON_MARK = '?harness-json'
const PACK_URL = pathToFileURL(path.join(SRC, 'i18n', 'pack.ts')).href
const LOCALE = process.argv.find((arg) => arg.startsWith('--locale='))?.slice('--locale='.length)
if (LOCALE !== undefined && !/^[a-z]{2,8}$/.test(LOCALE)) throw new Error(`bad --locale ${LOCALE}`)

const REACT_SRC = `
export const __effects = []
export function useRef(v) { return { current: v } }
export function useCallback(f) { return f }
export function useMemo(f) { return f() }
export function useEffect(f) { __effects.push(f) }
export function useLayoutEffect(f) { __effects.push(f) }
export function useState(v) { return [typeof v === 'function' ? v() : v, () => {}] }
export default {}
`

if (typeof nodeModule.registerHooks !== 'function' || typeof nodeModule.stripTypeScriptTypes !== 'function') {
  process.stdout.write(JSON.stringify({ __skip: `node ${process.version} has no registerHooks/stripTypeScriptTypes` }))
  process.exit(0)
}

nodeModule.registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'react') return { url: REACT_STUB, shortCircuit: true }
    if (specifier.startsWith('@shared/')) {
      return { url: pathToFileURL(path.join(SHARED, specifier.slice(8))).href + JSON_MARK, shortCircuit: true }
    }
    let spec = specifier
    if (spec.startsWith('@/')) spec = pathToFileURL(path.join(SRC, spec.slice(2))).href
    if ((spec.startsWith('.') || spec.startsWith('file:')) && context.parentURL?.startsWith('file:')) {
      const base = new URL(spec, context.parentURL)
      if (!path.extname(base.pathname)) {
        for (const ext of ['.ts', '/index.ts']) {
          const url = new URL(base.href + ext)
          if (existsSync(fileURLToPath(url))) return { url: url.href, shortCircuit: true }
        }
      }
    }
    return nextResolve(spec, context)
  },
  load(url, context, nextLoad) {
    if (url === REACT_STUB) return { format: 'module', source: REACT_SRC, shortCircuit: true }
    if (LOCALE && url === PACK_URL) {
      return { format: 'module', source: `export { default } from './${LOCALE}/index.ts'\n`, shortCircuit: true }
    }
    if (url.endsWith(JSON_MARK)) {
      const data = JSON.parse(readFileSync(fileURLToPath(url.slice(0, -JSON_MARK.length)), 'utf8'))
      let source = `const d = ${JSON.stringify(data)}\nexport default d\n`
      for (const key of Object.keys(data)) {
        if (/^[A-Za-z_$][\w$]*$/.test(key)) source += `export const ${key} = d[${JSON.stringify(key)}]\n`
      }
      return { format: 'module', source, shortCircuit: true }
    }
    if (url.startsWith('file:') && url.endsWith('.ts')) {
      const ts = readFileSync(fileURLToPath(url), 'utf8')
      return { format: 'module', source: nodeModule.stripTypeScriptTypes(ts), shortCircuit: true }
    }
    return nextLoad(url, context)
  },
})

// --- fake clock and window (press-and-hold repeat) ---------------------------------------
function fakeWindow() {
  let now = 0
  let seq = 0
  const timers = new Map()
  const listeners = { window: new Map(), document: new Map() }
  const add = (where) => (type, fn) => {
    if (!listeners[where].has(type)) listeners[where].set(type, new Set())
    listeners[where].get(type).add(fn)
  }
  const remove = (where) => (type, fn) => listeners[where].get(type)?.delete(fn)
  globalThis.window = {
    setTimeout(fn, ms) { seq += 1; timers.set(seq, { at: now + ms, fn }); return seq },
    clearTimeout(id) { timers.delete(id) },
    addEventListener: add('window'),
    removeEventListener: remove('window'),
  }
  globalThis.document = { visibilityState: 'visible', addEventListener: add('document'), removeEventListener: remove('document') }
  return {
    get now() { return now },
    advanceTo(t) {
      for (;;) {
        let next = null
        for (const [id, timer] of timers) if (timer.at <= t && (!next || timer.at < next[1].at)) next = [id, timer]
        if (!next) break
        timers.delete(next[0])
        now = next[1].at
        next[1].fn()
      }
      now = t
    },
    dispatch(where, type) {
      for (const fn of [...(listeners[where].get(type) ?? [])]) fn({})
    },
    listenerCount() {
      let n = 0
      for (const where of Object.values(listeners)) for (const set of where.values()) n += set.size
      return n
    },
    timerCount() { return timers.size },
  }
}

async function holdScenario(c) {
  const react = await import('react')
  const { useHoldRepeat } = await import(pathToFileURL(path.join(SRC, 'lib', 'holdRepeat.ts')).href)
  const env = fakeWindow()
  const steps = []
  const step = () => {
    if (c.maxSteps !== undefined && steps.length >= c.maxSteps) return false
    steps.push(env.now)
    return true
  }
  react.__effects.length = 0
  const handlers = useHoldRepeat(step)
  const cleanups = react.__effects.map((f) => f()).filter((f) => typeof f === 'function')
  if (c.click !== undefined) {
    handlers.onClick({ detail: c.click })
  } else {
    handlers.onPointerDown({ pointerType: c.pointerType ?? 'mouse', button: c.button ?? 0 })
  }
  if (c.eventAt !== undefined) {
    env.advanceTo(c.eventAt)
    if (c.event === 'pointerup') env.dispatch('window', 'pointerup')
    else if (c.event === 'pointercancel') env.dispatch('window', 'pointercancel')
    else if (c.event === 'blur') env.dispatch('window', 'blur')
    else if (c.event === 'hidden') { document.visibilityState = 'hidden'; env.dispatch('document', 'visibilitychange') }
    else if (c.event === 'leave') handlers.onPointerLeave()
    else if (c.event === 'unmount') for (const f of cleanups) f()
  }
  env.advanceTo(c.until ?? 2000)
  return { steps, listeners: env.listenerCount(), timers: env.timerCount(), keys: Object.keys(handlers).sort() }
}

const calls = JSON.parse(readFileSync(0, 'utf8'))
const out = {}
for (const c of calls) {
  try {
    if (c.scenario === 'hold') out[c.id] = await holdScenario(c)
    else {
      const mod = await import(pathToFileURL(path.join(SRC, ...c.module.split('/'))).href)
      out[c.id] = mod[c.fn](...(c.args ?? []))
    }
  } catch (err) {
    out[c.id] = { error: String(err?.stack ?? err) }
  }
}
process.stdout.write(JSON.stringify(out))

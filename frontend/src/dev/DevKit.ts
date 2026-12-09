/**
 * Shared parts for the `/dev` page only; re-exports `./kit/`. Rules: inline SVG charts, no new dependencies, no
 * spinners (none, skeleton or deterministic progress), meaning never by colour alone, board SVGs use `viewBox="0 0 8 8"`.
 */

export * from './kit/http'
export * from './kit/DevBoard'
export * from './kit/cvd'
export * from './kit/CvdFilters'
export * from './kit/JsonTree'
export * from './kit/charts'
export * from './kit/ui'
export * from './kit/format'
export { uciSquares } from '../lib/chess'

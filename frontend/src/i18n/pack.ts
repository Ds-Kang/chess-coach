/**
 * The active locale pack. `tsc` and the backend's TS harness read the default below (`en`); the Vite build replaces
 * this module with `./<VITE_LOCALE>/index.ts` (`localePack()` in `vite.config.ts`). A bundle carries that pack and
 * English, which fills what the pack leaves out (`index.ts`).
 */
export { default } from './en/index'

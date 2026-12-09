/**
 * The English pack's name tag. It must import nothing: `vite.config.ts` reads this file at build time to set
 * `index.html`'s `lang` and `<title>`.
 */
export const META = {
  tag: 'en',
  appTitle: 'Chess Coach',
} as const

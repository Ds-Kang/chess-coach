/** Colour-vision simulator: the mode list and the style of the wrapped element. The SVG filters are in `CvdFilters.tsx`. */

export const CvdMode = {
  none: 'none',
  protanopia: 'protanopia',
  deuteranopia: 'deuteranopia',
  tritanopia: 'tritanopia',
  grayscale: 'grayscale',
} as const
export type CvdMode = (typeof CvdMode)[keyof typeof CvdMode]

export const CVD_LABEL_KO: Record<CvdMode, string> = {
  none: 'original',
  protanopia: 'protanopia',
  deuteranopia: 'deuteranopia',
  tritanopia: 'tritanopia',
  grayscale: 'greyscale (lightness only)',
}

/** Classic Vienot/Brettel approximation matrices; not an exact simulation, for review only. */
export const CVD_MATRIX: Record<string, string> = {
  protanopia: '0.567 0.433 0 0 0  0.558 0.442 0 0 0  0 0.242 0.758 0 0  0 0 0 1 0',
  deuteranopia: '0.625 0.375 0 0 0  0.700 0.300 0 0 0  0 0.300 0.700 0 0  0 0 0 1 0',
  tritanopia: '0.950 0.050 0 0 0  0 0.433 0.567 0 0  0 0.475 0.525 0 0  0 0 0 1 0',
}

/** A style for the wrapping element; empty for `none`. */
export function cvdFilterStyle(mode: CvdMode): { filter?: string } {
  if (mode === 'none') return {}
  if (mode === 'grayscale') return { filter: 'grayscale(1)' }
  return { filter: `url(#cvd-${mode})` }
}

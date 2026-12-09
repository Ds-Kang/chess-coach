import type { ReactNode } from 'react'

import { CVD_MATRIX } from './cvd'

/** SVG filter definitions rendered once in the document; `cvdFilterStyle()` points at their ids. */
export function CvdFilters(): ReactNode {
  return (
    <svg aria-hidden="true" focusable="false" width="0" height="0" style={{ position: 'absolute' }}>
      <defs>
        {Object.entries(CVD_MATRIX).map(([name, values]) => (
          <filter key={name} id={`cvd-${name}`} colorInterpolationFilters="linearRGB">
            <feColorMatrix type="matrix" values={values} />
          </filter>
        ))}
      </defs>
    </svg>
  )
}

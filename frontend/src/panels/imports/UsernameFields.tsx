import type { ReactNode, RefObject } from 'react'

import { platformName } from '../../lib/format'
import type { ImportPlatform } from '../../types'
import { PLATFORMS, T, type ByPlatform } from './importCopy'

export function FinishedOnlyNote(): ReactNode {
  return (
    <p className="import-muted">
      {T.finishedOnlyLead}
      <strong>{T.finishedOnly}</strong>
      {T.finishedOnlyTail}
    </p>
  )
}

/** One username input per platform, then the form-level hint. Shared by the open form and "Manage usernames". */
export function UsernameFields({
  valueOf,
  busy,
  errors,
  formError,
  onChange,
  inputRefs,
}: {
  valueOf: (platform: ImportPlatform) => string
  busy: (platform: ImportPlatform) => boolean
  errors: ByPlatform<string>
  formError: string | null
  onChange: (platform: ImportPlatform, value: string) => void
  inputRefs: RefObject<ByPlatform<HTMLInputElement | null>>
}): ReactNode {
  return (
    <>
      {PLATFORMS.map((platform) => {
        const inputId = `import-${platform}`
        const errorId = `${inputId}-error`
        const error = errors[platform]
        return (
          <div className="import-field" key={platform}>
            <label htmlFor={inputId}>{T.usernameLabel(platformName(platform))}</label>
            <input
              id={inputId}
              ref={(node) => {
                inputRefs.current[platform] = node
              }}
              className="import-input"
              type="text"
              value={valueOf(platform)}
              // Not editable while running. readOnly rather than disabled, so focus isn't lost.
              readOnly={busy(platform)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? errorId : formError ? 'import-form-error' : undefined}
              autoComplete="off"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              onChange={(event) => onChange(platform, event.target.value)}
            />
            {error ? (
              <p id={errorId} className="import-field-error">
                {error}
              </p>
            ) : null}
          </div>
        )
      })}
      {formError ? (
        <p id="import-form-error" className="import-field-error" role="alert">
          {formError}
        </p>
      ) : null}
    </>
  )
}

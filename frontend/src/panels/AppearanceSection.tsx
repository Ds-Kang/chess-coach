/**
 * Settings › Appearance: presets plus three colour rows (background, board, highlight). Every swatch is a button with
 * its name written under it, so no choice is told by colour alone. A pick applies at once and is saved on the server.
 */

import { useEffect, useState, type ReactNode } from 'react'

import { m } from '../i18n'
import { useSettings, useUpdateSettings } from '../lib/api'
import {
  ACCENTS,
  BACKGROUNDS,
  BOARDS,
  DEFAULT_APPEARANCE,
  PRESETS,
  normalizeAppearance,
  readCachedAppearance,
  resolveAppearance,
  type Appearance,
} from '../lib/appearance'
import { applyAppearance } from '../lib/theme'
import { Button } from '../ui/Button'
import { SettingsSection } from './SettingsSection'

const copy = m.settings.appearance

function Swatch({
  label,
  pressed,
  onPick,
  children,
}: {
  label: string
  pressed: boolean
  onPick: () => void
  children: ReactNode
}): ReactNode {
  return (
    <button type="button" className="swatch" aria-pressed={pressed} onClick={onPick}>
      <span className="swatch-sample" aria-hidden="true">
        {children}
      </span>
      <span className="swatch-name">{label}</span>
    </button>
  )
}

function Row({ title, children }: { title: string; children: ReactNode }): ReactNode {
  return (
    <fieldset className="swatch-row">
      <legend className="swatch-row-title">{title}</legend>
      <div className="swatch-list">{children}</div>
    </fieldset>
  )
}

/** A 2×2 checker of the board's two colours. */
function boardSwatch(board: { dark: string; light: string }): string {
  return `conic-gradient(${board.dark} 0 25%, ${board.light} 0 50%, ${board.dark} 0 75%, ${board.light} 0)`
}

export function AppearanceSection(): ReactNode {
  const settings = useSettings()
  const save = useUpdateSettings()
  const [choice, setChoice] = useState<Appearance>(() =>
    settings.data ? normalizeAppearance(settings.data.appearance) : readCachedAppearance(),
  )
  const stored = settings.data?.appearance
  useEffect(() => {
    if (stored) setChoice(normalizeAppearance(stored))
  }, [stored])

  const shown = resolveAppearance(choice)
  const custom = choice.bg !== null || choice.board !== null || choice.accent !== null

  function pick(next: Appearance): void {
    setChoice(next)
    applyAppearance(next)
    save.mutate({ appearance: next })
  }

  return (
    <SettingsSection title={copy.title} titleId="settings-appearance" lead={copy.lead}>
      <Row title={copy.presets}>
        {PRESETS.map((p) => {
          const board = BOARDS.find((b) => b.id === p.board)!
          return (
            <Swatch
              key={p.id}
              label={copy.preset[p.id]}
              pressed={choice.preset === p.id && !custom}
              onPick={() => pick({ ...DEFAULT_APPEARANCE, preset: p.id })}
            >
              <span
                className="swatch-preset"
                style={{ background: BACKGROUNDS.find((b) => b.id === p.bg)!.swatch }}
              >
                <span
                  className="swatch-board"
                  style={{ background: boardSwatch(board) }}
                />
                <span className="swatch-dot" style={{ background: ACCENTS.find((a) => a.id === p.accent)!.swatch }} />
              </span>
            </Swatch>
          )
        })}
      </Row>

      <Row title={copy.background}>
        {BACKGROUNDS.map((b) => (
          <Swatch key={b.id} label={copy.bg[b.id]} pressed={shown.bg === b.id} onPick={() => pick({ ...choice, bg: b.id })}>
            <span className="swatch-fill" style={{ background: b.swatch }} />
          </Swatch>
        ))}
      </Row>
      <p className="settings-muted">{copy.darkNote}</p>

      <Row title={copy.board}>
        {BOARDS.map((b) => (
          <Swatch
            key={b.id}
            label={copy.boards[b.id]}
            pressed={shown.board === b.id}
            onPick={() => pick({ ...choice, board: b.id })}
          >
            <span
              className="swatch-fill"
              style={{ background: boardSwatch(b) }}
            />
          </Swatch>
        ))}
      </Row>

      <Row title={copy.accent}>
        {ACCENTS.map((a) => (
          <Swatch
            key={a.id}
            label={copy.accents[a.id]}
            pressed={shown.accent === a.id}
            onPick={() => pick({ ...choice, accent: a.id })}
          >
            <span className="swatch-fill" style={{ background: a.swatch }} />
          </Swatch>
        ))}
      </Row>

      <div className="settings-row">
        {custom ? (
          <Button variant="quiet" onClick={() => pick({ ...DEFAULT_APPEARANCE, preset: choice.preset })}>
            {copy.reset}
          </Button>
        ) : null}
        {save.isError ? (
          <span className="settings-error" role="alert">
            {copy.saveFailed}
          </span>
        ) : null}
      </div>
    </SettingsSection>
  )
}

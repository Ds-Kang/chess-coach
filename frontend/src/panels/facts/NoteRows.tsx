/** The card's numbered note rows (tactics, weaknesses, evidence), their numbers after the "why", and detail rows. */

import type { ReactNode } from 'react'

import { m } from '../../i18n'
import { arrowStyle } from '../../lib/palette'
import { cx } from '../../ui/cx'
import { hoverProps, noteProps, type FactHover, type FactLine, type Notes } from './factLines'

const say = m.review.facts

/** One numbered note row of the card (tactic, weakness or evidence): number, optional glyph, text, hover note. */
function NoteRow({
  line,
  n,
  notes,
  onHover,
  className,
  favours,
  glyph,
  hoverNote,
  children,
}: {
  line: FactLine
  n: number
  notes: Notes
  onHover?: (hover: FactHover) => void
  className?: string
  favours?: string
  glyph?: string
  hoverNote: string
  children: ReactNode
}): ReactNode {
  const { hoverable, active, props } = noteProps(line, n, notes, onHover)
  return (
    <li
      id={`${notes.idBase}-${n}`}
      className={cx('fact-motif', className, active && 'is-active')}
      data-kind={line.kind}
      data-favours={favours}
      {...props}
    >
      <span className="fact-note-num" aria-hidden="true">
        {n}
      </span>
      {glyph ? (
        <span className="fact-motif-glyph" aria-hidden="true">
          {glyph}
        </span>
      ) : null}
      <span className="fact-motif-text">{children}</span>
      {hoverable ? <span className="visually-hidden">{hoverNote}</span> : null}
    </li>
  )
}

export function EvidenceRows({
  lines,
  onHover,
  notes,
  start,
}: {
  lines: FactLine[]
  onHover?: (hover: FactHover) => void
  notes: Notes
  start: number
}): ReactNode {
  if (lines.length === 0) return null
  return (
    <ul className="fact-motifs fact-evidence" aria-label={say.evidence}>
      {lines.map((line, i) => {
        const tag = say.kind[line.kind]
        return (
          <NoteRow
            key={`${line.kind}-${i}`}
            line={line}
            n={start + i}
            notes={notes}
            onHover={onHover}
            hoverNote={say.hoverNote}
          >
            {tag ? <span className="chip fact-positional-tag">{tag}</span> : null} {line.text}
          </NoteRow>
        )
      })}
    </ul>
  )
}

/**
 * The card's tactic lines: a small glyph + a short name. The glyph comes from the palette `semantic` (✕ opponent's
 * move, ● my move, ⊘ pin) and the text carries the meaning, so it does not rely on colour. Pointing at one (mouse,
 * focus, tap) takes the board to the scene where the tactic starts.
 */
export function MotifRows({
  lines,
  onHover,
  notes,
  start = 1,
}: {
  lines: FactLine[]
  onHover?: (hover: FactHover) => void
  notes: Notes
  /** Footnote number of the first row. */
  start?: number
}): ReactNode {
  if (lines.length === 0) return null
  return (
    <ul className="fact-motifs" aria-label={say.motifs}>
      {lines.map((line, i) => (
        <NoteRow
          key={`${line.kind}-${i}`}
          line={line}
          n={start + i}
          notes={notes}
          onHover={onHover}
          glyph={line.motif ? arrowStyle(line.motif.semantic).glyph : ''}
          hoverNote={say.hoverNote}
        >
          {line.text}
        </NoteRow>
      ))}
    </ul>
  )
}

/**
 * The card's "weaknesses/key squares" group (up to 2 lines). The glyph comes from the palette `semantic` (● good for me
 * · ✕ good for the opponent), and the tag ("opponent weakness"/"my weakness"/"key square") and sentence carry the
 * meaning, so it does not rely on colour. Board marks appear only while a line is pointed at (mouse, focus, tap), so
 * the tactic arrows stay clean. With no items the group does not exist.
 */
export function PositionalRows({
  lines,
  onHover,
  notes,
  start = 1,
}: {
  lines: FactLine[]
  onHover?: (hover: FactHover) => void
  notes: Notes
  /** Footnote number of the first row. */
  start?: number
}): ReactNode {
  if (lines.length === 0) return null
  return (
    <section className="fact-positional" aria-label={say.positional}>
      <h3 className="fact-positional-title">{say.positional}</h3>
      <ul className="fact-motifs">
        {lines.map((line, i) => {
          const pos = line.positional
          return (
            <NoteRow
              key={`positional-${i}`}
              line={line}
              n={start + i}
              notes={notes}
              onHover={onHover}
              className="fact-positional-row"
              favours={pos?.favours}
              glyph={pos ? arrowStyle(pos.semantic).glyph : ''}
              hoverNote={say.positionalHoverNote}
            >
              {pos ? <span className="chip fact-positional-tag">{pos.tag}</span> : null} {line.text}
            </NoteRow>
          )
        })}
      </ul>
    </section>
  )
}

export function NoteRefs({
  lines,
  notes,
  onHover,
}: {
  lines: FactLine[]
  notes: Notes
  onHover?: (hover: FactHover) => void
}): ReactNode {
  if (lines.length === 0) return null
  return (
    <span className="fact-note-refs">
      {lines.map((line, i) => {
        const n = i + 1
        const { active, props } = noteProps(line, n, notes, onHover)
        return (
          <button
            key={n}
            type="button"
            className={cx('fact-note-ref', active && 'is-active')}
            aria-label={say.noteRef(n)}
            aria-describedby={`${notes.idBase}-${n}`}
            {...props}
            tabIndex={undefined}
          >
            {n}
          </button>
        )
      })}
    </span>
  )
}

export function FactRow({
  line,
  onHover,
}: {
  line: FactLine
  onHover?: (hover: FactHover) => void
}): ReactNode {
  const { hoverable, props } = hoverProps(line, onHover)
  const tag = say.kind[line.kind]
  // Lines that can be pointed at brighten on hover and focus (`.fact-row[tabindex]`).
  return (
    <li {...props} className="fact-row">
      {tag ? <span className="chip">{tag}</span> : null}
      <span style={{ minWidth: 0 }}>{line.text}</span>
      {hoverable ? <span className="visually-hidden">{say.hoverNote}</span> : null}
    </li>
  )
}

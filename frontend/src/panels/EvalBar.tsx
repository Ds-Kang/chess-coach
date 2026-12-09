/**
 * The eval bar: a score in pawns from my point of view, drawn as White's/Black's share (full at +-5, `scoreToRatio`;
 * no win chance). Mate is `M3` (I deliver it) / `-M3`. White is light and Black dark whatever the theme (a dark "my
 * share" made a winning White read as Black winning). The bottom colour's share grows from the bottom and follows the
 * board flip. Who I am is told in text at both ends, never by colour alone; with no known colour (pasted game) the
 * labels and spoken text are White's view. Before analysis the bar sits at half.
 */

import type { CSSProperties, ReactNode } from 'react'

import { m } from '../i18n'
import { otherColor } from '../lib/chess'
import { formatScore, isNum, scoreToRatio } from '../lib/format'
import { EVAL_BAR, OUTLINE } from '../lib/palette'
import type { Color } from '../types'

type EvalBarProps = {
  /** Pawns from my side; null if unknown. */
  score: number | null | undefined
  /** Positive = I deliver mate. */
  mate?: number | null
  /** Point of view of `score`/`mate`; White when my colour is unknown. */
  myColor?: Color
  /** If false, the end labels get no "me"/"opponent". */
  myColorKnown?: boolean
  /** Colour at the bottom of the board; defaults to my colour. */
  orientation?: Color
  depth?: number | null
  /** False adds an "in progress" mark. */
  final?: boolean
}

const RAIL_WIDTH = 18

const say = m.review.evalBar

const FILL: Record<Color, string> = { white: EVAL_BAR.white, black: EVAL_BAR.black }

/** Spoken mate text; positive means `pov` delivers it. Says "White/Black" when my colour is unknown. */
function mateText(mate: number | null | undefined, pov: Color, povKnown: boolean): string | null {
  if (!isNum(mate) || mate === 0) return null
  const n = Math.abs(Math.trunc(mate))
  const mine = povKnown ? 'me' : pov
  const theirs = povKnown ? 'opponent' : otherColor(pov)
  return say.mate(mate > 0 ? mine : theirs, n)
}

/** Outer border so the bar never melts into the background (measured: 1.1-1.3:1 without it); colour from `--evalbar-edge` (ui/tokens.css). */
const barBorder = `1px solid var(--evalbar-edge, ${OUTLINE.color}${Math.round(OUTLINE.alpha * 255)
  .toString(16)
  .padStart(2, '0')})`

/** Body text colour on the page background, so both themes exceed 4.5:1. */
const endLabelStyle: CSSProperties = {
  fontSize: 'var(--fs-sm)',
  color: 'var(--text)',
  whiteSpace: 'nowrap',
  lineHeight: 1.2,
}

export function EvalBar({
  score,
  mate,
  myColor = 'white',
  myColorKnown = true,
  orientation,
  depth,
  final = true,
}: EvalBarProps): ReactNode {
  const known = isNum(score)
  const ratio = known ? scoreToRatio(score) : 0.5
  const myPercent = Math.round(ratio * 100)
  const mateLabel = mateText(mate, myColor, myColorKnown)
  const valueText = known ? formatScore(score, mate) : '—'
  const scoreName = say.score(myColorKnown ? 'me' : myColor)
  const sentence = known
    ? mateLabel
      ? `${scoreName} ${valueText} — ${mateLabel}`
      : `${scoreName} ${valueText}`
    : m.review.evalStatus.notYet

  // The bar is painted by colour share; the number and sentence stay from my side.
  const shareOf = (c: Color): number => (c === myColor ? myPercent : 100 - myPercent)
  const bottom: Color = orientation ?? myColor
  const top = otherColor(bottom)
  const nameOf = (c: Color): string => say.end(c, myColorKnown ? c === myColor : null)

  // The bar is a picture; the sentence is the source.
  const aria = {
    role: 'img' as const,
    'aria-label': known ? say.spoken(sentence) : say.notAnalysed,
  }

  const railStyle: CSSProperties = {
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    gap: 'var(--sp-1)',
    alignSelf: 'stretch',
    minHeight: 160,
  }

  const endName = (c: Color): ReactNode => (
    <span
      className="num"
      style={{ ...endLabelStyle, fontWeight: myColorKnown && c === myColor ? 700 : 400 }}
      title={say.share(c)}
    >
      {nameOf(c)}
    </span>
  )
  const endValue = (c: Color): ReactNode =>
    c === myColor ? (
      <span className="num" style={endLabelStyle}>
        {valueText}
      </span>
    ) : null

  return (
    <div style={railStyle} data-evalbar-bottom={bottom}>
      {endName(top)}
      {endValue(top)}

      <div
        {...aria}
        style={{
          position: 'relative',
          flex: '1 1 auto',
          width: RAIL_WIDTH,
          borderRadius: 999,
          border: barBorder,
          background: FILL[top],
          overflow: 'hidden',
        }}
      >
        <div
          className="evalbar-fill"
          data-axis="y"
          style={{
            transform: `scaleY(${shareOf(bottom) / 100})`,
            background: FILL[bottom],
            opacity: known ? 1 : 0.35,
          }}
        />
        {/* 50% tick, drawn as a line, not colour. */}
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: '50%',
            borderTop: '1px dashed var(--border-strong)',
            opacity: 0.8,
          }}
        />
      </div>

      {endName(bottom)}
      {endValue(bottom)}
      {import.meta.env.DEV && !final && depth ? <span className="depth-chip">d{depth}</span> : null}
    </div>
  )
}

export default EvalBar

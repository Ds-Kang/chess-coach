/**
 * Draws a line (PV) as one compact row of moves joined by arrows, like `18... Rf7 → 19. h4 → 19... Nc5`; no board
 * pictures, so a line takes one or two text rows.
 *
 * 'Play' runs on the main board at 1 move / 700 ms and returns to where it was when it ends; the move being shown is
 * highlighted in the row. The strip cannot touch the main board, so it reports through `onPlay(fen, step, moves)`
 * (`fen === null` means return). `moves` are the moves played up to that scene and the next move; the main board draws
 * only the next move as a solid arrow.
 */

import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { fensAlongUci, movesAlongSan, pliesBefore, sansAlongUci } from '../lib/chess'
import { m } from '../i18n'
import { moveLabel } from '../lib/format'
import type { San, Uci } from '../types'
import { Button } from '../ui/Button'

/** Playback interval (ms); the fastest at which one move can still be followed by eye. */
const PLAY_STEP_MS = 700

/** The moves before and after one playback scene. */
export type LinePlayMoves = { prev: Uci | null; next: Uci | null }

type LineStripProps = {
  /** SAN line for the text. Without `pvUci`, the UCI line is rebuilt from this. */
  pvSan?: readonly San[]
  /** UCI line. Without it, `pvSan` is played from the start position. */
  pvUci?: readonly Uci[]
  /** The position the line starts from. Never shown as text. */
  startFen?: string
  /** The most moves to write out; the rest is counted ("+3 more steps"). Playback still runs the whole line. */
  maxMoves?: number
  /**
   * The position to show on the main board during playback; `fen === null && step === -1` means return to where it
   * was. `moves.prev` is the move played up to this scene (last-move mark), `moves.next` the move to play next (one
   * solid arrow). Without this prop the play button is not drawn.
   */
  onPlay?: (fen: string | null, step: number, moves?: LinePlayMoves) => void
  /** Line name for screen readers and the play button. */
  label?: string
  /** Set when the parent owns the playing state (controlled mode), so it can let only one of several lines play. */
  playing?: boolean
  /** Called by the play button and at the end of playback; in controlled mode the parent updates `playing` from it. */
  onPlayingChange?: (playing: boolean) => void
}

export const LineStrip = memo(function LineStrip({
  pvSan,
  pvUci,
  startFen,
  maxMoves = 8,
  onPlay,
  label = m.board.line.label,
  playing: playingProp,
  onPlayingChange,
}: LineStripProps) {
  const [playingOwn, setPlayingOwn] = useState(false)
  const playing = playingProp ?? playingOwn
  const changeRef = useRef(onPlayingChange)
  useEffect(() => {
    changeRef.current = onPlayingChange
  }, [onPlayingChange])
  const setPlaying = useCallback((next: boolean) => {
    setPlayingOwn(next)
    changeRef.current?.(next)
  }, [])
  const [step, setStep] = useState(-1)

  // `onPlay` lives in a ref so the timer does not restart when it is a new function every render.
  const playRef = useRef(onPlay)
  useEffect(() => {
    playRef.current = onPlay
  }, [onPlay])

  const from = startFen ?? ''

  // Lines are compared by content: the parent re-renders during playback and may pass a new array of the same line,
  // which would otherwise restart the playback effect from the first move.
  const uciKey = (pvUci ?? []).filter((u) => typeof u === 'string' && u.length >= 4).join(' ')
  const sanKey = (pvSan ?? []).join(' ')
  const uci = useMemo(() => {
    if (uciKey) return uciKey.split(' ')
    return from && sanKey ? movesAlongSan(from, sanKey.split(' ')).map((mv) => mv.uci) : []
  }, [uciKey, sanKey, from])

  const fens = useMemo(() => fensAlongUci(from, uci), [from, uci])
  const sans = useMemo(() => {
    if (pvSan && pvSan.length >= fens.length) return pvSan.slice(0, fens.length)
    return sansAlongUci(from, uci)
  }, [pvSan, fens.length, from, uci])

  // Ply of the first move.
  const firstPly = from ? pliesBefore(from) + 1 : 1
  const shown = Math.min(Math.max(0, maxMoves), fens.length)

  const notify = useCallback((position: string | null, at: number, moves?: LinePlayMoves) => {
    setStep(at)
    playRef.current?.(position, at, moves)
  }, [])

  useEffect(() => {
    if (!playing || fens.length === 0) return
    let i = 0
    // The first scene is only reported out; `step` was already set to 0 on the button press, and another setState here
    // would cost an extra render.
    const movesAt = (at: number): LinePlayMoves => ({ prev: uci[at] ?? null, next: uci[at + 1] ?? null })
    playRef.current?.(fens[0], 0, movesAt(0))
    const id = window.setInterval(() => {
      i += 1
      if (i >= fens.length) {
        setPlaying(false)
        return
      }
      notify(fens[i], i, movesAt(i))
    }, PLAY_STEP_MS)
    return () => {
      window.clearInterval(id)
      // Finished or stopped midway, return to where it was.
      notify(null, -1)
    }
  }, [playing, fens, uci, notify, setPlaying])

  if (shown === 0) {
    return (
      <p className="line-moves" aria-label={m.board.line.none(label)}>
        <span className="text-faint">{m.board.line.empty}</span>
      </p>
    )
  }

  const more = fens.length - shown

  return (
    <div>
      <ol className="line-moves" aria-label={label}>
        {sans.slice(0, shown).map((san, i) => (
          <li key={`${i}-${uci[i]}`} className={playing && step === i ? 'is-active' : undefined}>
            {moveLabel(firstPly + i, san)}
          </li>
        ))}
        {more > 0 ? <li className="line-moves-more">{m.board.line.more(more)}</li> : null}
      </ol>

      {onPlay && (
        <div className="board-side">
          <Button
            variant="quiet"
            aria-pressed={playing}
            disabled={fens.length === 0}
            onClick={() => {
              if (!playing) setStep(0)
              setPlaying(!playing)
            }}
          >
            {playing ? m.board.line.stop : m.board.line.play}
          </Button>
          <span className="mini-caption" style={{ margin: 0 }}>
            {playing
              ? m.board.line.playing(Math.max(step + 1, 1), fens.length)
              : m.board.line.playOn(fens.length)}
          </span>
        </div>
      )}
    </div>
  )
})

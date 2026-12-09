/** The board picture: the scene for the current spot, with hover and line playback on top (`buildScene`). */

import { useMemo } from 'react'

import { buildScene, type BoardView, type Scene, type SceneHover, type SceneInput } from '@/board/viz'

import type { FactHover } from '../../panels/FactPanel'
import type { MoveHover } from '../../panels/MoveList'
import type { Color, FactSheet, Judgement } from '../../types'
import type { EngineView } from './useEngineView'

export function useBoardScene({
  factsheet,
  viewNow,
  currentFen,
  lastMoveUci,
  beforeFen,
  engineView,
  engineFinal,
  myColor,
  walkNow,
  showGhosts,
  currentJudgement,
  factHoverNow,
  moveHoverNow,
  previewNow,
}: {
  factsheet: FactSheet | null
  viewNow: BoardView
  currentFen: string
  lastMoveUci: string | undefined
  beforeFen: string
  engineView: EngineView | null
  engineFinal: boolean
  myColor: Color
  walkNow: { step: number; lineKey: string } | null
  showGhosts: boolean
  currentJudgement: Judgement | undefined
  factHoverNow: FactHover
  moveHoverNow: MoveHover
  previewNow: { fen: string; prev: string | null; next: string | null } | null
}) {
  /** The scene input without hover and playback. The screen-reader summary reads the scene built from this. */
  const sceneBase: SceneInput = useMemo(
    () => ({
      sheet: factsheet,
      view: viewNow,
      afterFen: currentFen,
      // The root has no before-move position.
      beforeFen: lastMoveUci ? beforeFen : null,
      playedUci: lastMoveUci ?? null,
      // Live analysis belongs to the current node (the after-move board) and fills the solid and faint candidates
      // before the fact sheet arrives. With a fact sheet only final-depth values are used, so faint arrows do not
      // change and the summary is not re-read on every depth event.
      live: engineView && (engineView.final || !factsheet) ? engineView.multipv : null,
      viewer: myColor,
      // The step survives only while the line it was set on (`lineKey`) is unchanged; otherwise `buildScene` resets it
      // to 0 and clamps it to the length.
      step: walkNow?.step ?? 0,
      stepLineKey: walkNow?.lineKey ?? null,
      showGhosts,
      // Judgement badge only after final depth; stored judgements (baseline pass) are final by definition.
      finalized: Boolean(currentJudgement) || engineFinal,
      judgement: currentJudgement
        ? { label: currentJudgement.label, book: currentJudgement.book ?? null }
        : null,
    }),
    [
      factsheet,
      viewNow,
      currentFen,
      lastMoveUci,
      beforeFen,
      engineView,
      myColor,
      walkNow,
      showGhosts,
      currentJudgement,
      engineFinal,
    ],
  )

  /** The scene without hover or playback. The step bar's line length and the off-screen summary use it. */
  const baseScene: Scene = useMemo(() => buildScene(sceneBase), [sceneBase])

  /** Fact line or move-list hover. The fact line wins (it is what the user is reading now). */
  const hoverNow: SceneHover | null = useMemo(() => {
    if (factHoverNow && (factHoverNow.moves.length > 0 || factHoverNow.squares.length > 0)) {
      return {
        source: 'fact',
        kind: factHoverNow.kind,
        squares: factHoverNow.squares,
        moves: factHoverNow.moves.map((m) => ({ uci: m.uci, san: m.san, role: m.role })),
        motif: factHoverNow.motif ?? null,
        positional: factHoverNow.positional ?? null,
      }
    }
    if (moveHoverNow) {
      return {
        source: 'move',
        squares: [],
        moves: [{ uci: `${moveHoverNow.from}${moveHoverNow.to}`, san: moveHoverNow.san, role: 'played' }],
      }
    }
    return null
  }, [factHoverNow, moveHoverNow])

  /** The scene to put on the board now. Precedence: playback > hover > line step > step 0. */
  const scene: Scene = useMemo(() => {
    if (!hoverNow && !previewNow) return baseScene
    return buildScene({
      ...sceneBase,
      hover: hoverNow,
      playback: previewNow ? { fen: previewNow.fen, prev: previewNow.prev, next: previewNow.next } : null,
    })
  }, [baseScene, sceneBase, hoverNow, previewNow])

  /**
   * The board summary is read to screen readers only once settled; changing it on every depth event (d6·d10·d14…)
   * would read it four or five times per move. Hover arrows are not included either. View and step changes are user
   * actions, so they are read immediately.
   */
  const announceViz = factsheet !== null || engineFinal

  const steps = baseScene.line?.uci.length ?? 0

  return { baseScene, scene, announceViz, steps }
}

/**
 * The review screen's live analysis stream and the engine values of the current node. Requests are debounced and the
 * previous one aborted. Values carry a `nodeId` compared during render, so a ply change never shows the previous move's
 * (clearing in an effect is a frame late). The state is the page's, because loading a new game clears it.
 */

import { useEffect, type Dispatch, type SetStateAction } from 'react'

import { m } from '../../i18n'
import { errorMessage, streamAnalysis, type StreamHandle } from '../../lib/api'
import { UX_BUDGET } from '../../lib/format'
import { useGameStore, type NodeId } from '../../store/gameStore'
import type { Color, Line, RecommendedMove } from '../../types'

/** Final evaluation of one main-line position (my perspective, pawns): a graph point. */
export type ScoreAt = { score: number; mate: number | null }

/** Engine values of one node; render drops them if `nodeId` is not the current node. */
export type EngineView = {
  nodeId: NodeId
  depths: number[]
  depth: number | null
  /** Engine order; lines shallower than the top line get `stale`. */
  multipv: Line[]
  /** The top line (`recommended` in stream events); the bar and graph point use it. */
  recommended: RecommendedMove | null
  final: boolean
  errorKo: string | null
}

function errorView(nodeId: NodeId, errorKo: string): EngineView {
  return { nodeId, depths: [], depth: null, multipv: [], recommended: null, final: false, errorKo }
}

type EngineViewInput = {
  gameId: string | undefined
  currentId: NodeId
  currentFen: string
  /** Perspective colour for score and mate, sent as `color`. */
  myColor: Color
  /** False for a non-standard game: no stream. */
  analyzable: boolean
  /** A main-line spot where the game is over (server game facts): no stream, since a claimed draw gives odd values and the screen shows the result. */
  gameOver?: boolean
  /** A change reopens the stream. */
  analysisRetry: number
  engine: EngineView | null
  setEngine: Dispatch<SetStateAction<EngineView | null>>
  /** Collects each main-line ply's final evaluation for the graph. */
  setScoreByPly: Dispatch<SetStateAction<Map<number, ScoreAt>>>
}

/** Runs the analysis stream; returns the current node's engine values, or null if they belong to another node. */
export function useEngineView({
  gameId,
  currentId,
  currentFen,
  myColor,
  analyzable,
  gameOver = false,
  analysisRetry,
  engine,
  setEngine,
  setScoreByPly,
}: EngineViewInput): EngineView | null {
  // The debounce and abort stop requests piling up while arrowing through moves. The stream's perspective is my colour
  // (the server default is White's, which would flip the bar and mate notation in Black games), so consumers use its
  // score and mate as is: never flip the sign elsewhere.
  useEffect(() => {
    if (!currentFen || !gameId || !analyzable || gameOver) return
    const nodeId = currentId
    const fen = currentFen
    let handle: StreamHandle | null = null

    const timer = window.setTimeout(() => {
      handle = streamAnalysis(
        fen,
        'chat',
        (event) => {
          if (event.type === 'depth') {
            setEngine((prev) => {
              const depths = prev?.nodeId === nodeId ? prev.depths : []
              return {
                nodeId,
                depths: depths.includes(event.data.depth) ? depths : [...depths, event.data.depth],
                depth: event.data.depth,
                multipv: event.data.multipv,
                recommended: event.data.recommended ?? null,
                final: false,
                errorKo: null,
              }
            })
          } else if (event.type === 'done') {
            setEngine((prev) => ({
              nodeId,
              depths: prev?.nodeId === nodeId ? prev.depths : [],
              depth: event.data.depth,
              multipv: event.data.multipv,
              recommended: event.data.recommended ?? null,
              final: true,
              errorKo: null,
            }))
            // The evaluation is the `recommended` top line, the same as the prewarmed graph and judgements.
            const top = event.data.recommended ?? null
            const score = top?.score
            const mate = typeof top?.mate === 'number' ? top.mate : null
            const node = useGameStore.getState().nodes[nodeId]
            // Node ids are reused (n1, n2...) in every game, so the FEN must match too.
            if (node?.isMainline && node.fen === fen && typeof score === 'number' && Number.isFinite(score)) {
              setScoreByPly((prev) => {
                const old = prev.get(node.ply)
                if (old && old.score === score && old.mate === mate) return prev
                const next = new Map(prev)
                next.set(node.ply, { score, mate })
                return next
              })
            }
          } else if (event.type === 'error') {
            setEngine(errorView(nodeId, event.data.message))
          }
        },
        (error) => {
          // A server reason (e.g. 503 engine not ready) shows as is.
          setEngine(errorView(nodeId, errorMessage(error, m.review.page.analysisLost)))
        },
        myColor,
      )
    }, UX_BUDGET.debounce_analysis_ms)

    return () => {
      window.clearTimeout(timer)
      handle?.abort()
    }
  }, [currentId, currentFen, gameId, myColor, analysisRetry, analyzable, gameOver, setEngine, setScoreByPly])

  return engine && engine.nodeId === currentId ? engine : null
}

/**
 * The review screen; layout classes `.review-*` are in styles/review-layout.css. Stepping makes no server round trip.
 * The game header is a title row above the columns at every width. Columns: >=1200 facts/coach | board column |
 * my moves/graph/moves; narrower widths stack, and under 600 the board is pinned with tabs.
 * The LLM is called only by ChatPanel's send button.
 */

import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useParams } from 'react-router'

import { Board } from '@/board/Board'
import { PromotionDialog } from '@/board/PromotionDialog'
import { sceneSummary } from '@/board/viz'

import { m } from '../i18n'
import { isLiveState, useGame, useJudgements } from '../lib/api'
import { legalMoves, settledMaterialDiff } from '../lib/chess'
import { formatDate, moveLabel } from '../lib/format'
import { evalCoverage } from '../lib/evalCoverage'
import { factPlies, finalResult } from '../lib/gameFacts'
import { matchesMedia, NARROW_SCREEN, useDocumentTitle, useMediaQuery } from '../lib/hooks'
import { judgementsByPly, mistakePliesOf, moveCountsOf, sideWords } from '../lib/mistakes'
import { rejudgeOffered } from '../lib/rejudge'
import AnalysisProgress from '../panels/AnalysisProgress'
import ChatPanel from '../panels/ChatPanel'
import EvalBar from '../panels/EvalBar'
import EvalGraph, { type EvalPoint } from '../panels/EvalGraph'
import FactPanel, { type FactPanelPart } from '../panels/FactPanel'
import GameHeader from '../panels/GameHeader'
import GameNav from '../panels/GameNav'
import MyMoves from '../panels/MyMoves'
import MoveList, { type MoveListMode } from '../panels/MoveList'
import RejudgeBanner from '../panels/RejudgeBanner'
import VariationTree from '../panels/VariationTree'
import {
  gameMoveOf,
  selectBeforeFen,
  selectCurrentFen,
  selectCurrentId,
  selectCurrentPly,
  selectDetail,
  selectLastMoveUci,
  selectMyColor,
  selectMyColorKnown,
  selectNextMistakePly,
  selectOnMainline,
  selectPlyOffset,
  selectPrevMistakePly,
  useGameStore,
  type MoveNode,
} from '../store/gameStore'
import {
  selectOrientation,
  selectPendingPromotion,
  selectSelectedSquare,
  selectShowGhosts,
  useUiStore,
} from '../store/uiStore'
import type { GameDetail } from '../types'
import { Button } from '../ui/Button'
import { EmptyState, ErrorBanner } from '../ui/Feedback'
import { Panel } from '../ui/Panel'
import { Segmented } from '../ui/Segmented'
import { BoardSettings } from './review/BoardSettings'
import { mergeEvalPoints } from './review/evalPoints'
import { PositionStrip } from './review/PositionStrip'
import { LineStepper } from './review/LineStepper'
import { evalBeforeMove, shownEvalOf } from './review/shownEval'
import { moverIsViewerOf } from '../panels/facts/factLines'
import { useBoardInteraction } from './review/useBoardInteraction'
import { useBoardScene } from './review/useBoardScene'
import { useEngineView, type EngineView, type ScoreAt } from './review/useEngineView'
import { useGameLoader } from './review/useGameLoader'
import { useNodeFactSheet, type PushedSheet } from './review/useNodeFactSheet'
import { useNodeScoped, useNoticeLifetime } from './review/useNodeScoped'
import { restorePlyFromUrl } from './review/usePlyInUrl'

type NarrowTab = 'facts' | 'moves' | 'chat'

/** Tab title: "vs Opponent · date" for my game, else "White vs Black · date". */
function reviewTitle(game: GameDetail | undefined): string {
  if (!game) return m.review.page.docTitle
  const date = formatDate(game.end_time)
  const tail = date === '—' ? '' : ` · ${date}`
  const white = game.white.name || m.format.color.white
  const black = game.black.name || m.format.color.black
  if (game.my_color === 'white') return `vs ${black}${tail}`
  if (game.my_color === 'black') return `vs ${white}${tail}`
  return `${white} vs ${black}${tail}`
}

export default function ReviewPage(): ReactNode {
  const { gameId } = useParams<{ gameId: string }>()

  const gameQuery = useGame(gameId)
  const judgementsQuery = useJudgements(gameId)
  /** False for a non-standard game (Chess960): the backend rejects fact sheets, chat and jobs (`not_analyzable`), and live analysis is not run. */
  const analyzable = gameQuery.data?.analyzable !== false
  useDocumentTitle(gameQuery.isError ? m.review.page.loadFailed : reviewTitle(gameQuery.data))

  const detail = useGameStore(selectDetail)
  const currentId = useGameStore(selectCurrentId)
  const currentFen = useGameStore(selectCurrentFen)
  /** Position just before the current move (fact sheet and chat reference); the board draws `currentFen`. */
  const beforeFen = useGameStore(selectBeforeFen)
  const currentPly = useGameStore(selectCurrentPly)
  const onMainline = useGameStore(selectOnMainline)
  /** 0 unless the game started from a `[FEN]`. */
  const plyOffset = useGameStore(selectPlyOffset)
  /** Point-of-view colour for scores and material; White if it is not my game. */
  const myColor = useGameStore(selectMyColor)
  const myColorKnown = useGameStore(selectMyColorKnown)
  const lastMoveUci = useGameStore(selectLastMoveUci)
  const currentNodeSan = useGameStore((s) => s.nodes[s.currentId]?.san ?? '')
  const goToPly = useGameStore((s) => s.goToPly)
  const goPrev = useGameStore((s) => s.prev)
  const goNext = useGameStore((s) => s.next)
  const goToMistake = useGameStore((s) => s.goToMistake)
  const hasPrevMistake = useGameStore((s) => selectPrevMistakePly(s) !== null)
  const hasNextMistake = useGameStore((s) => selectNextMistakePly(s) !== null)
  const atStart = useGameStore((s) => s.currentId === s.rootId)
  const startFen = useGameStore((s) => s.nodes[s.rootId]?.fen)
  const atEnd = useGameStore((s) => (s.nodes[s.currentId]?.children.length ?? 0) === 0)
  const goFirst = useGameStore((s) => s.first)
  const goLast = useGameStore((s) => s.last)
  const returnToGame = useGameStore((s) => s.returnToGame)
  /** In a variation, the mainline move it replaced; undefined on the mainline. */
  const gameMoveNode = useGameStore((s): MoveNode | undefined => {
    const id = gameMoveOf(s.nodes, s.currentId)
    return id === null ? undefined : s.nodes[id]
  })

  const orientation = useUiStore(selectOrientation)
  const showGhosts = useUiStore(selectShowGhosts)
  const selectedSquare = useUiStore(selectSelectedSquare)
  const pendingPromotion = useUiStore(selectPendingPromotion)
  const toggleGhosts = useUiStore((s) => s.toggleGhosts)
  const flipBoard = useUiStore((s) => s.flipBoard)
  const clearSelection = useUiStore((s) => s.clearSelection)
  const beginPromotion = useUiStore((s) => s.beginPromotion)
  const cancelPromotion = useUiStore((s) => s.cancelPromotion)

  const lineKey = useGameStore((s) => s.lineKey(s.currentId))

  /** The ply of the nearest mainline ancestor. */
  const targetPly = useGameStore((s) => s.factTarget(s.currentId).ply)

  const [engine, setEngine] = useState<EngineView | null>(null)
  /** Bumped by "Analyse again"; the analysis effect reruns on it. */
  const [analysisRetry, setAnalysisRetry] = useState(0)
  const [scoreByPly, setScoreByPly] = useState<Map<number, ScoreAt>>(new Map())
  const scoped = useNodeScoped(currentId)
  const { setPreview, setBoardView, setWalk, notice, setNotice } = scoped
  const { previewNow, viewNow, walkNow, noticeNow, factHoverNow, moveHoverNow } = scoped
  // Three columns open on the column list; narrower screens keep the strip.
  const [moveMode, setMoveMode] = useState<MoveListMode>(() => (matchesMedia(THREE_COLUMNS) ? 'list' : 'strip'))
  const [narrowTab, setNarrowTab] = useState<NarrowTab>('facts')
  /** Fact sheet pushed by the chat SSE; for the same spot it wins over the query. */
  const [pushedSheet, setPushedSheet] = useState<PushedSheet | null>(null)

  const narrow = useMediaQuery(NARROW_SCREEN)
  const threeColumns = useMediaQuery(THREE_COLUMNS)

  useEffect(() => {
    const data = gameQuery.data
    if (!data) return
    // Reload only when the game changes: a finished job refetches the detail, and rebuilding the tree would lose the
    // current spot and variations. Structural sharing keeps `plies` the same reference when the moves are the same.
    const loaded = useGameStore.getState().detail
    if (loaded && loaded.id === data.id && loaded.plies === data.plies) return
    useGameStore.getState().loadGame(data)
    // Must run right after loading, before the URL sync (`usePlyInUrl`) clears `?ply=` with the root state.
    restorePlyFromUrl()
    useUiStore.getState().applyAutoOrient(data.my_color)
    setScoreByPly(new Map())
    setEngine(null)
    setPushedSheet(null)
    setPreview(null)
    setBoardView(null)
    setWalk(null)
    setNotice(null)
  }, [gameQuery.data, setPreview, setBoardView, setWalk, setNotice])

  // Runs after loading.
  const mainlineEvalsQuery = useGameLoader({ gameId, gameQuery, analyzable, detail })

  // The finished spot comes from the server's game facts, not the FEN (a claimed draw is unfinished by FEN alone); no
  // stream is opened there.
  const facts = detail && detail.id === gameId ? detail.facts : null
  const finalFact = useMemo(() => finalResult(facts, myColor), [facts, myColor])
  const fixedPlies = useMemo(() => factPlies(facts), [facts])
  /** The result (my point of view) if the current node is the mainline spot where the game ended. */
  const resultNow = onMainline && finalFact && currentPly === finalFact.ply ? finalFact : null

  // Called after game loading and unmount cleanup to keep the effect order. Engine values are keyed by `nodeId` and
  // compared during render, so a ply change never shows the previous move's values (an effect would be a frame late).
  const engineView = useEngineView({
    gameId,
    currentId,
    currentFen,
    myColor,
    analyzable,
    gameOver: resultNow !== null,
    analysisRetry,
    engine,
    setEngine,
    setScoreByPly,
  })

  const placeNotice = useNoticeLifetime(notice, setNotice)

  const { factsheet, sheetErrorKo } = useNodeFactSheet({
    gameId,
    analyzable,
    targetPly,
    lineKey,
    pushedSheet,
  })

  const judgements = useMemo(() => judgementsQuery.data ?? [], [judgementsQuery.data])
  const judgementByPly = useMemo(() => judgementsByPly(judgements), [judgements])
  // Judgements belong to mainline moves; a variation node only shares the ply number and must not inherit "??".
  const currentJudgement = onMainline ? judgementByPly.get(currentPly) : undefined

  // In the store so the buttons and the n/p keys share one list.
  useEffect(() => {
    useGameStore.getState().setMistakePlies(mistakePliesOf(judgements, myColor, plyOffset))
  }, [judgements, myColor, plyOffset])
  const moveCounts = useMemo(() => moveCountsOf(judgements, myColor, plyOffset), [judgements, myColor, plyOffset])
  const owners = sideWords(myColorKnown, myColor)
  const analysisState: string = gameQuery.data?.analysis?.state ?? 'none'
  const analysed = judgements.length > 0 || analysisState === 'done'
  // Opening a game starts its missing full analysis, on fresh detail only (a cached one may predate a finished pass).
  // A live job is followed instead, and a game another engine judged waits for the re-judge choice.
  const gameData = gameQuery.data
  const liveJob = isLiveState(analysisState) && (gameData?.analysis?.job_id ?? null) !== null
  const autoStart =
    gameData !== undefined &&
    !gameQuery.isFetching &&
    analysisState !== 'done' &&
    !liveJob &&
    !(gameData.judge_engine?.differs ?? false)

  // Graph points layer judgements → prewarmed cache → this session's measurements (`mergeEvalPoints`). The cache is
  // used only for the current colour and game, so a previous game's response never mixes in.
  const mainlineEvals = mainlineEvalsQuery.data
  const cachedEvals =
    mainlineEvals && mainlineEvals.game_id === gameId && mainlineEvals.color === myColor ? mainlineEvals.points : null
  const evalPoints: EvalPoint[] = useMemo(
    () => mergeEvalPoints({ judgements, cached: cachedEvals, live: scoreByPly, myColor, plyOffset, fixed: fixedPlies }),
    [judgements, cachedEvals, scoreByPly, myColor, plyOffset, fixedPlies],
  )

  const material = useMemo(
    () => settledMaterialDiff(currentFen, beforeFen, lastMoveUci ?? null, myColor),
    [currentFen, beforeFen, lastMoveUci, myColor],
  )
  // The clock records the mainline move; a variation must not show it.
  const plyRecord = onMainline ? detail?.plies?.[currentPly - 1] : undefined

  // The live stream's `recommended`: the bar and "my evaluation" show it, as do the graph and judgements.
  const best = engineView?.recommended ?? null
  const engineFinal = engineView?.final ?? false
  const { capChip, shownEval } = shownEvalOf({
    resultNow,
    facts,
    onMainline,
    currentPly,
    cachedEvals,
    myColor,
    myColorKnown,
    best,
  })

  const { baseScene, scene, announceViz, steps } = useBoardScene({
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
  })

  const hasParent = Boolean(lastMoveUci)
  const {
    setView,
    setStep,
    handlePlaySan,
    handleSquareClick,
    handleBoardMove,
    handleIllegalMove,
    handleReturnToGame,
    handleStuckPiece,
    handlePlayLine,
    stepPrev,
    stepNext,
    handleMoveHover,
    handleFactHover,
    handlePushedSheet,
  } = useBoardInteraction({
    currentId,
    viewNow,
    steps,
    lineKeyNow: baseScene.lineKey,
    sceneView: scene.view,
    sceneFen: scene.fen,
    hasParent,
    scoped,
    setPushedSheet,
    returnToGame,
    clearSelection,
  })

  const totalPlies = detail?.plies?.length ?? 0
  // The last move ended the game: server game facts when present (claimed draws included), else no legal moves.
  const lastFen = totalPlies > 0 ? detail?.plies?.[totalPlies - 1]?.fen_after : undefined
  const lastPlyTerminal = useMemo(() => {
    if (facts) return facts.final !== null && facts.final.ply === totalPlies
    return lastFen ? legalMoves(lastFen).length === 0 : false
  }, [facts, totalPlies, lastFen])
  /** The graph covers the whole game (same rule as "Evaluated the whole game"). */
  const graphFilled = useMemo(
    () => evalCoverage(evalPoints, totalPlies, lastPlyTerminal).complete,
    [evalPoints, totalPlies, lastPlyTerminal],
  )

  const positionStrip = (
    <PositionStrip
      material={material}
      myColor={myColor}
      myColorKnown={myColorKnown}
      currentPly={currentPly}
      plyOffset={plyOffset}
      san={currentNodeSan}
      judgement={currentJudgement}
      fen={currentFen}
      analyzable={analyzable}
      plyRecord={plyRecord}
    />
  )

  // Board body and controls are separate so narrow screens pin only the body; pinning more would fill a phone screen.
  /**
   * Game move and mistake buttons in one row with the board settings gear at its end: under the board on wide screens,
   * under the pinned board on narrow ones.
   */
  const gameNav = (
    <div className="board-toolbar">
      <div className="board-toolbar-row">
        <GameNav
          atStart={atStart}
          atEnd={atEnd}
          onFirst={goFirst}
          onLast={goLast}
          onPrev={stepPrev}
          onNext={stepNext}
          mistakes={
            analyzable && analysed
              ? { hasPrev: hasPrevMistake, hasNext: hasNextMistake, atStart, owner: owners.mine, onGo: goToMistake }
              : null
          }
        />
        <BoardSettings
          legend={scene.viz.legend}
          showGhosts={showGhosts}
          onToggleGhosts={toggleGhosts}
          onFlip={flipBoard}
          view={scene.beforeAvailable ? viewNow : null}
          onView={setView}
          myColorKnown={myColorKnown}
        />
      </div>
    </div>
  )

  // The Before board shows the position before the move, so the bar shows the eval there (the card's "before").
  const beforeEval =
    scene.view === 'before' && scene.mode === 'base'
      ? evalBeforeMove(factsheet?.engine?.judgement, moverIsViewerOf(factsheet))
      : null
  const barEval = beforeEval ?? shownEval

  const boardMain = (
    <>
      <div className="board-row">
        {/* Over the board column only, so it lines up with the board, not the eval bar. */}
        <div className="board-row-strip">{positionStrip}</div>
        <EvalBar
          score={barEval?.score ?? null}
          mate={barEval?.mate ?? null}
          // score and mate are from my point of view; the bar converts them to White/Black shares.
          myColor={myColor}
          myColorKnown={myColorKnown}
          orientation={orientation}
          depth={resultNow || beforeEval ? null : (engineView?.depth ?? null)}
          final={resultNow !== null || beforeEval !== null || (engineView?.final ?? false)}
        />
        <div className="board-notice-anchor" style={{ flex: '1 1 auto', minWidth: 0 }}>
          <Board
            fen={scene.fen}
            orientation={orientation}
            viz={scene.viz}
            interactive={scene.interactive}
            lastMove={scene.lastMove}
            selectedSquare={scene.interactive ? selectedSquare : null}
            onSquareClick={handleSquareClick}
            onMove={handleBoardMove}
            onPromotionNeeded={beginPromotion}
            // Only the after-move board branches one move back; the before-move board already is.
            branchFen={scene.view === 'after' && hasParent ? beforeFen : null}
            onIllegalMove={handleIllegalMove}
            onStuckPiece={handleStuckPiece}
            onPrev={goPrev}
            onNext={goNext}
          >
            {pendingPromotion ? (
              <PromotionDialog
                from={pendingPromotion.from}
                to={pendingPromotion.to}
                flip={orientation === 'black'}
                onSelect={(_piece, uci) => {
                  cancelPromotion()
                  handleBoardMove(uci)
                }}
                onCancel={() => cancelPromotion()}
              />
            ) : null}
          </Board>
          {/* Always mounted so screen readers read text changes; below the board so it blocks no clicks. */}
          <div className="board-notice" role="status" aria-live="polite">
            {noticeNow ? (
              <span key={noticeNow.seq} ref={placeNotice} className="board-notice-text">
                {noticeNow.text}
              </span>
            ) : null}
          </div>
        </div>
        {narrow ? null : <div className="board-row-nav">{gameNav}</div>}
      </div>

      {/* The board picture as text; only a settled one is read (`announceViz`), not every depth event. */}
      <p className="visually-hidden" aria-live="polite">
        {announceViz ? sceneSummary(baseScene) : ''}
      </p>
    </>
  )

  const variationNote = !onMainline ? (
    <>
      <span className="chip">{m.review.page.variation}</span>
      {gameMoveNode && gameMoveNode.id !== currentId ? (
        <span>
          {m.review.page.inGame}{' '}
          <span className="san">
            {gameMoveNode.ply > 0 ? moveLabel(gameMoveNode.ply + plyOffset, gameMoveNode.san) : m.review.page.startPosition}
          </span>
        </span>
      ) : null}
      <Button onClick={handleReturnToGame}>
        {m.review.page.backToGame}
      </Button>
    </>
  ) : null

  const graphPane = (
    <section className="stage-graph" aria-labelledby="eval-graph-title">
      <div className="stage-graph-head">
        <h2 className="stage-graph-title" id="eval-graph-title">
          {m.review.page.graphTitle}
        </h2>
        <span className="stage-graph-hint">{m.review.page.graphHint}</span>
      </div>
      {/* Keyed per game: the same route reuses the component when the game changes, and the automatic start is once
          per open. */}
      {gameId && analyzable && totalPlies > 0 ? (
        <AnalysisProgress
          key={gameId}
          gameId={gameId}
          analysis={gameQuery.data?.analysis}
          autoStart={autoStart}
          offerStart={!rejudgeOffered(gameQuery.data?.judge_engine)}
          graphFilled={graphFilled}
        />
      ) : null}
      <EvalGraph
        totalPlies={totalPlies}
        points={evalPoints}
        lastPlyTerminal={lastPlyTerminal}
        judgements={judgements}
        currentPly={currentPly}
        plyOffset={plyOffset}
        mineColor={myColor}
        mineKnown={myColorKnown}
        onSelectPly={(ply) => goToPly(ply)}
        // The preview board uses the mainline FENs received on open: no server round trip.
        plies={detail?.plies}
        startFen={startFen}
        orientation={orientation}
      />
    </section>
  )

  const factsPane = (part: FactPanelPart) => (
    <FactPanel
      part={part}
      factsheet={factsheet}
      myColorKnown={myColorKnown}
      bookShown={currentJudgement ? Boolean(currentJudgement.book) : undefined}
      pending={analyzable && !factsheet && sheetErrorKo === null}
      error={sheetErrorKo}
      beforeFen={beforeFen}
      onHover={handleFactHover}
      onPlayLine={handlePlayLine}
      lineStepper={<LineStepper caption={baseScene.caption} step={scene.step} steps={steps} onStep={setStep} />}
    />
  )

  // Under the board only notes for the spot: the variation bar, the draw-cap chip, an engine error. View settings and
  // help are in the gear's popover.
  const boardControls = (
    <>
      {variationNote ? <div className="variation-bar">{variationNote}</div> : null}

      {capChip ? (
        <p className="board-note">
          <span className="chip chip-reason">{capChip}</span>
        </p>
      ) : null}

      {engineView?.errorKo ? (
        <ErrorBanner
          style={{ marginTop: 'var(--sp-2)' }}
          onRetry={() => setAnalysisRetry((n) => n + 1)}
          retryLabel={m.review.page.retryAnalysis}
        >
          <span>{engineView.errorKo}</span>
        </ErrorBanner>
      ) : null}
    </>
  )

  const boardPane = (
    <div className="review-stage">
      {boardMain}
      {boardControls}
    </div>
  )

  // Under the header in every layout. Keyed per game: a decline made on one game must not hide another's offer.
  const rejudgeBanner =
    gameId && gameQuery.data ? (
      <RejudgeBanner
        key={gameId}
        gameId={gameId}
        engine={gameQuery.data.judge_engine}
        analysis={gameQuery.data.analysis}
        judgedPlies={judgements.length}
      />
    ) : null

  const infoPane = (
    <div className="review-info-stack">
      <MyMoves counts={moveCounts} owner={owners.mine} />
    </div>
  )

  // The eval graph sits right above the move list in every layout.
  const movesPane = (
    <div className="review-stack">
      {graphPane}

      <MoveList
        mode={moveMode}
        onModeChange={setMoveMode}
        judgements={judgements}
        factsheet={factsheet}
        onHoverMove={handleMoveHover}
      />

      <VariationTree onReturnToGame={handleReturnToGame} />
    </div>
  )

  const chatPane = !analyzable ? (
    // The coach needs a fact sheet, so a game that cannot get one has no input.
    <NotAnalyzablePanel title={m.review.page.coach} />
  ) : gameId ? (
    <ChatPanel
      gameId={gameId}
      ply={targetPly}
      line={lineKey}
      fen={beforeFen}
      onFactSheet={handlePushedSheet}
      onPlaySan={handlePlaySan}
    />
  ) : null

  if (gameQuery.isError) {
    return (
      <div className="error-page" role="alert">
        <h1>{m.review.page.loadFailed}</h1>
        <p className="error-detail">{gameQuery.error?.messageKo}</p>
      </div>
    )
  }

  if (gameQuery.isPending || !detail) {
    return (
      <div className="page-skeleton defer-indicator" aria-busy="true">
        <span className="visually-hidden">{m.review.page.loading}</span>
        <div className="skeleton skeleton-title" />
        <div className="skeleton skeleton-board" style={{ maxWidth: 'var(--board-max)' }} />
      </div>
    )
  }

  if (narrow) {
    return (
      <div>
        {gameQuery.data ? <GameHeader game={gameQuery.data} /> : null}
        {rejudgeBanner}
        <div className="review-sticky-board">
          {/* The pinned background spans the full width so panels do not show through; the square board is capped at 58vh. */}
          <div style={{ maxWidth: 'min(100%, 58vh)', marginInline: 'auto' }}>{boardMain}</div>
        </div>

        <div className="review-stage">
          {gameNav}
          {boardControls}
        </div>

        <div className="review-narrow-summary">{factsPane('card')}</div>

        <Segmented
          as="nav"
          label={m.review.page.tabsLabel}
          className="review-tabbar"
          value={narrowTab}
          onChange={setNarrowTab}
          options={[
            { value: 'facts', label: m.review.page.tabs.facts },
            { value: 'moves', label: m.review.page.tabs.moves },
            { value: 'chat', label: m.review.page.tabs.chat },
          ]}
        />

        {/* Tabs are hidden, not unmounted, so a running coach answer or job stream survives a tab switch. */}
        <div className="review-narrow-panels">
          <div hidden={narrowTab !== 'facts'}>{factsPane('details')}</div>
          <div hidden={narrowTab !== 'moves'}>
            {infoPane}
            {movesPane}
          </div>
          <div hidden={narrowTab !== 'chat'}>{chatPane}</div>
        </div>
      </div>
    )
  }

  return (
    <>
      {/* The title row spans every column. */}
      {gameQuery.data ? <GameHeader game={gameQuery.data} /> : null}
      {rejudgeBanner}
      <div className="review-layout">
        {/* Document order is the Tab order, so it follows the visual order. The side columns are always mounted (below
            three columns they are `display: contents`) and keyed, so moves and coach never remount. */}
        {(threeColumns ? (['left', 'board', 'right'] as const) : (['board', 'facts', 'right', 'left'] as const)).map(
          (area) =>
            area === 'board' ? (
              <div key={area} className="review-board">
                {boardPane}
              </div>
            ) : area === 'facts' ? (
              <div key={area} className="review-facts">
                {factsPane('all')}
              </div>
            ) : area === 'left' ? (
              <div key={area} className="review-col review-col-left">
                {threeColumns ? <div className="review-facts">{factsPane('all')}</div> : null}
                <div className="review-chat">{chatPane}</div>
              </div>
            ) : (
              <div key={area} className="review-col review-col-right">
                <div className="review-info">{infoPane}</div>
                <div className="review-moves">{movesPane}</div>
              </div>
            ),
        )}
      </div>
    </>
  )
}

const THREE_COLUMNS = '(min-width: 1200px)'

/** One line in place of a panel whose content cannot exist for a non-standard game. */
function NotAnalyzablePanel({ title, actions }: { title: string; actions?: ReactNode }): ReactNode {
  return (
    <Panel title={title} actions={actions}>
      <EmptyState>{m.review.instant.notAnalyzable}</EmptyState>
    </Panel>
  )
}

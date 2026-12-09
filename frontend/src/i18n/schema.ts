/**
 * The message shape. The English pack fills all of it (`satisfies Messages`); another pack fills any part of it
 * (`satisfies Translation`) and the rest is English (`i18n/fallback.ts`). Either way an extra key or a message function
 * with the wrong parameters fails `tsc`, and English missing a key fails it too. Plurals and grammar live inside the
 * pack's functions; keys name what the text is for.
 */

import type { ArrowKind, ArrowRole, SquareKind } from '../lib/palette'
import type { JudgementLabel, ProviderId, StyleExampleKind, StyleMetricKey, StyleSubtype } from '../types'

type Text = string
type Color = 'white' | 'black'
type Headline = { title: Text; sentence: Text }
/** A side named from the viewer's seat: `me`/`opponent` in my game, the colour otherwise. */
type Who = 'me' | 'opponent' | Color

/**
 * One metric's copy. A pack gives it whole or not at all (`Translation`, `WHOLE` in `fallback.ts`): its optional titles
 * fall back to its other fields in the same language, never to another pack's.
 */
export type MetricText = {
  /** Chart and row title. */
  name: Text
  /** What was counted, one sentence. */
  what: Text
  /** Comparison words when the gap is small and has no verdict. */
  more: Text
  less: Text
  strength?: Headline
  weakness?: Headline
  /** Period comparison titles. */
  improved?: Text
  worsened?: Text
  /** `watch` titles; without one, `periods.watchOf(improved|worsened)` is used. */
  improvedWatch?: Text
  worsenedWatch?: Text
}

export type HabitKey = 'kingside_pawn_push_after_castle' | 'uncastled_open_center'
export type LeakKind = 'timeout' | 'mated' | 'resign' | 'abandon' | 'draw' | 'other'
export type ThemePref = 'system' | 'light' | 'dark'
export type PieceKind = 'p' | 'n' | 'b' | 'r' | 'q' | 'k'
export type MaterialPiece = Exclude<PieceKind, 'k'>
export type PromotionKind = 'q' | 'r' | 'b' | 'n'
/** A judgement label, the `ok` theory move (`book`) and a move left unjudged in a decided game. */
export type JudgementName = JudgementLabel | 'book' | 'unjudged'
export type StyleSectionKey =
  | 'highlights'
  | 'time'
  | 'tactics'
  | 'deep'
  | 'puzzles'
  | 'conversion'
  | 'habits'
  | 'openings'
  | 'periods'

export type Messages = {
  app: {
    title: Text
    loading: Text
    mainMenu: Text
    navGames: Text
    navStyle: Text
    navDev: Text
    navSettings: Text
    errorTitle: Text
    notFoundTitle: Text
    notFoundDocTitle: Text
    serverError: (status: number) => Text
    backToList: Text
  }

  theme: {
    label: Record<ThemePref, Text>
    button: (label: Text) => Text
  }

  /** `compact` shortens n ≥ 10,000 (node counts). */
  num: {
    count: (n: number) => Text
    compact: (n: number) => Text
  }

  format: {
    timeClass: Record<'bullet' | 'blitz' | 'rapid' | 'classical' | 'daily', Text>
    result: Record<'win' | 'loss' | 'draw', Text>
    termination: Record<string, Text>
    /** The stored termination is the loser's. */
    opponentTermination: Record<'resign' | 'timeout' | 'abandon', Text>
    /** Someone else's game (stored from White's side). */
    whiteResult: Record<'win' | 'loss' | 'draw', Text>
    color: Record<Color, Text>
    /** Fallback when the server sent no `message` (status 0 = no connection). */
    httpFallback: (status: number) => Text
  }

  api: {
    network: Text
    /** A stream response without a body. */
    emptyStream: Text
  }

  sync: {
    checking: Text
    failed: Text
    justNow: Text
    minutesAgo: (minutes: number) => Text
    hoursAgo: (hours: number) => Text
    newGames: (n: number) => Text
    noNewGames: Text
    justNowWith: (result: Text) => Text
  }

  settings: {
    docTitle: Text
    title: Text
    accountsTitle: Text
    accountsLead: Text
    noAccounts: Text
    addAccounts: Text
    platform: Record<'lichess' | 'chesscom', Text>
    games: (n: number) => Text
    lastSync: (when: Text) => Text
    neverSynced: Text
    syncNow: Text
    syncing: Text
    syncStarted: (n: number) => Text
    syncFailed: Text
    autoSync: Text
    autoSyncHint: Text
    aiTitle: Text
    aiLead: Text
    provider: Record<ProviderId, { name: Text; hint: Text }>
    inUse: Text
    useThis: Text
    fromEnv: (provider: Text) => Text
    claudeCodeRemoved: Text
    useEnv: Text
    keyLabel: (provider: Text) => Text
    keyPlaceholder: Text
    keySet: (hint: Text) => Text
    keyFromEnv: (hint: Text) => Text
    saveKey: Text
    removeKey: Text
    test: Text
    testing: Text
    modelLabel: Text
    modelPlaceholder: Text
    modelsFound: (n: number) => Text
    saveModel: Text
    saved: Text
    engine: {
      title: Text
      lead: Text
      inUse: Text
      /** `name` is the engine's UCI `id name` when it sent one. */
      bundled: (name: Text | null) => Text
      customUnnamed: Text
      none: Text
      fallback: Text
      restartNote: Text
      pathLabel: Text
      pathPlaceholder: Text
      save: Text
      reset: Text
    }
    appearance: {
      title: Text
      lead: Text
      presets: Text
      background: Text
      board: Text
      accent: Text
      darkNote: Text
      reset: Text
      saveFailed: Text
      preset: Record<'signal' | 'classic' | 'paper' | 'garden' | 'harbor' | 'night', Text>
      bg: Record<'white' | 'paper' | 'mist' | 'sage' | 'slate' | 'night', Text>
      boards: Record<'grey' | 'wood' | 'green' | 'blue' | 'sand' | 'dusk', Text>
      accents: Record<'orange' | 'red' | 'blue' | 'green' | 'violet' | 'gold', Text>
    }
  }

  gameList: {
    docTitle: Text
    title: Text
    count: (shown: number, total: number) => Text
    unknownOpening: Text
    analysisFilter: Record<'done' | 'partial' | 'none', Text>
    status: {
      notAnalyzable: Text
      done: Text
      /** Accuracy percentages come rounded and formatted ("87%", or "—" for a side without counted moves). */
      accuracyMine: (mine: Text) => Text
      accuracyOpponent: (theirs: Text) => Text
      accuracyWhite: (white: Text) => Text
      accuracyBlack: (black: Text) => Text
      /** The card's link name and the row's spoken text: `mine` false = White/Black for someone else's game. */
      accuracySpoken: (mine: boolean, first: Text, second: Text) => Text
      /** Hover text of the accuracy: what the number is. */
      accuracyTitle: Text
      stalled: Text
      resume: Text
      stalledSpoken: (progress: Text) => Text
      running: Text
      runningSpoken: (progress: Text) => Text
      failed: Text
      failedSpoken: Text
      none: Text
    }
    opponent: Text
    moves: (n: number) => Text
    myColor: (color: Text) => Text
    all: Text
    searchLabel: Text
    searchPlaceholder: Text
    filterResult: Text
    filterAnalysis: Text
    filterColor: Text
    filterTimeClass: Text
    filterOpening: Text
    facetsLoading: Text
    filterPeriod: Text
    since: Text
    until: Text
    resetFilters: Text
    listFailed: Text
    listLoading: Text
    emptyDb: Text
    emptyDbAction: Text
    welcome: {
      title: Text
      lead: Text
      stepsLabel: Text
      step1: Text
      pgn: Text
      step2: Text
      optional: Text
      step2Body: Text
      step2Link: Text
      step3: Text
      step3Body: Text
    }
    emptyFiltered: Text
    clearFilters: Text
    listLabel: Text
    tableCaption: Text
    columns: Record<'result' | 'opponent' | 'rating' | 'opening' | 'moves' | 'time' | 'date' | 'analysis', Text>
    nextFailed: Text
    retry: Text
    end: Text
    pgnTitle: Text
    pgnHint: Text
    filters: Text
    activeFilters: (n: number) => Text
    importTitle: Text
    importHint: Text
    importing: Text
  }

  importAccounts: {
    title: Text
    usernameHint: Record<'lichess' | 'chesscom', Text>
    usernameLabel: (platform: Text) => Text
    lost: Text
    neverFetched: Text
    today: Text
    /** `from` is a UTC month or null, `until` a date or `today`. */
    covered: (from: Text | null, until: Text) => Text
    counts: (inserted: number, skipped: number, failed: number) => Text
    state: Record<'queued' | 'running' | 'done' | 'cancelled' | 'failed', Text>
    doneFull: Text
    done: Text
    doneNothing: (done: Text, skipped: number) => Text
    doneCounts: (done: Text, counts: Text) => Text
    cancelledWith: (inserted: number) => Text
    cancelled: Text
    stoppedWith: (inserted: number) => Text
    notImported: Text
    announceRunning: (platform: Text) => Text
    announceFailed: (platform: Text) => Text
    announceSummary: (platform: Text, summary: Text) => Text
    connLost: Text
    connGaveUp: Text
    cancelFailed: Text
    waitingTurn: Text
    importing: Text
    failed: Text
    progressLabel: (platform: Text) => Text
    cancelling: Text
    cancel: Text
    reconnect: Text
    close: Text
    startFailed: Text
    needUsername: Text
    /** One sentence with a bold part: lead + strong + tail. */
    finishedOnlyLead: Text
    finishedOnly: Text
    finishedOnlyTail: Text
    submit: Text
    manage: Text
    saved: Text
    lastImport: Text
    never: Text
    games: (n: number) => Text
    refetchConfirm: Text
    refetchGo: Text
    keep: Text
    removeConfirm: Text
    removing: Text
    removeGo: Text
    newOnly: Text
    refetch: Text
    remove: Text
    removeFailed: Text
    accountsFailed: Text
  }

  importPgn: {
    title: Text
    intro: Text
    inputLabel: Text
    lastPosition: Text
    /** `firstOnly`: several games were pasted; the preview shows the first. */
    readMoves: (moves: number, firstOnly: boolean) => Text
    failed: Text
    imported: (moves: number) => Text
    submit: Text
    sending: Text
    manyGames: (games: number) => Text
  }

  review: {
    /** The offer to judge a game again with the running engine (`judge_engine.differs`). */
    rejudge: {
      label: Text
      /** `engine`: the other engine's name, null when unknown; `partial`: only some shown moves are its. */
      question: (engine: string | null, partial: boolean) => Text
      /** Hover text with both engine ids. */
      engineIds: (judgedBy: string, running: string) => Text
      accept: Text
      decline: Text
      starting: Text
      running: Text
      startFailed: Text
      declineFailed: Text
    }
    /** The analysis line under the eval-graph title (base pass job): progress, errors and a start button. */
    analysis: {
      states: { queued: Text; running: Text }
      progressLabel: Text
      /** Unit of the done/total line. */
      unit: Text
      streamLost: Text
      streamLostRepeatedly: Text
      startFailed: Text
      /** Both durations come formatted. */
      slowPosition: (waited: string, typical: string) => Text
      devTypicalGap: (gap: string, samples: number) => Text
      devBudget: (seconds: number) => Text
      failed: Text
      /** Why no pass runs; `fills` follows it. */
      lead: Record<'stalled' | 'cancelled' | 'none', Text>
      /** `graphFilled`: the graph already covers the game, so only the marks are missing. */
      fills: (graphFilled: boolean) => Text
      start: Text
      resume: Text
      retry: Text
    }

    /** Review-screen formats (`lib/format.ts`); numbers come formatted. */
    format: {
      seconds: (value: Text) => Text
      minutes: (minutes: number, seconds: number) => Text
      etaAboutSeconds: (s: number) => Text
      etaSecondsRange: (lo: number, hi: number) => Text
      etaWithinMinutes: (min: number) => Text
      etaAboutMinutes: (min: number) => Text
      etaMinutesRange: (lo: number, hi: number) => Text
      /** Said as a change, never as an eval: `pawns` is unsigned. */
      drop: (pawns: Text) => Text
      noDrop: Text
      materialEven: Text
      /** Default unit of `formatProgress`. */
      moves: Text
    }

    /** The material row and its spoken sentence (`materialTrade`). */
    material: {
      title: Text
      /** Whose extra pieces follow. */
      who: Record<Who, Text>
      /**
       * The tooltip: whose view, and whether it is the board after the move or after the recaptures still due
       * on that move's square (`settled`).
       */
      basis: (afterMove: boolean, mine: boolean, settled: boolean) => Text
      pieces: (piece: MaterialPiece, n: number) => Text
      list: (items: Text[]) => Text
      /**
       * The balance on the board, never a trade: `who` is `me` for my game, else the viewer colour; `mine`/`theirs` list
       * the extra pieces of each side, empty when there are none.
       */
      trade: (who: 'me' | Color, mine: Text, theirs: Text) => Text
    }

    /** Owner words before a move: "my", "opponent's", "White's". */
    owner: Record<'me' | 'opponent' | Color, Text>
    /** One move of that owner ("my move"); `ownerMoves` is the heading for all of them ("my moves"). */
    theirMove: (owner: Text) => Text
    ownerMoves: (owner: Text) => Text
    /** Who can claim the draw on the draw-cap position. */
    drawCap: (who: 'me' | 'opponent' | Color, rule: 'fifty' | 'repetition') => Text

    eta: {
      finishing: Text
      measuring: Text
      /** The server range expired: show the count, not a number of seconds. */
      calculating: (remaining: number) => Text
      underOneSecond: Text
      left: (eta: Text) => Text
    }

    page: {
      docTitle: Text
      loadFailed: Text
      loading: Text
      variation: Text
      inGame: Text
      startPosition: Text
      backToGame: Text
      graphTitle: Text
      graphHint: Text
      scoreScale: Text
      scoreSign: (myColorKnown: boolean) => Text
      flip: Text
      retryAnalysis: Text
      coach: Text
      tabsLabel: Text
      tabs: Record<'facts' | 'moves' | 'chat', Text>
      analysisLost: Text
    }

    stepper: {
      lineEnd: Text
      viewLabel: Text
      view: Record<'before' | 'after', Text>
      stepsLabel: Text
      line: Text
      back: Text
      forward: Text
      viewNote: Record<'before' | 'after', Text>
    }

    /** The gear popover next to the game navigation row. */
    settings: { title: Text; arrows: Text; evals: Text }

    evalStatus: {
      eval: (myColorKnown: boolean) => Text
      notYet: Text
      notAnalyzable: Text
    }

    instant: {
      /** One line in place of the engine and coach for a game that cannot be analysed (Chess960 etc.). */
      notAnalyzable: Text
      /** Name of the strip above the board that holds these facts. */
      label: Text
      lastMove: Text
      check: Text
      mate: Text
      clock: Text
      /** The time spent on the move, in full (tooltip, screen readers) and as the strip shows it. */
      spent: (time: Text) => Text
      spentShort: (time: Text) => Text
    }

    /** Board notes for a move that failed or was tried one move back. */
    feedback: {
      gameOver: Text
      ruleInCheck: Text
      rule: Text
      turn: (side: Color) => Text
      otherOnAfter: (other: Color) => Text
      notBeforeEither: Text
      tryBefore: Text
      stuckCheck: Text
      stuckPin: Text
      /** `played` and `game` are move labels; no particle may follow them. */
      branched: (played: Text, game: Text | null) => Text
    }

    legend: {
      showGhosts: Text
      ghostNote: Text
    }

    /** The title row above the board columns. */
    header: {
      /** Shown when the opponent has no name. */
      opponent: Text
      myColor: (color: Text) => Text
    }

    /** The stepping buttons under the board. */
    nav: { group: Text; first: Text; prev: Text; next: Text; last: Text; hint: Text }

    /** Jumping between mistakes; `owner` is an `owner` word. */
    mistakes: {
      prevTitle: (owner: Text) => Text
      nextTitle: (owner: Text) => Text
      prev: Text
      next: Text
      first: Text
    }

    myMoves: {
      judged: (n: number) => Text
    }

    evalBar: {
      /** `who` can mate in `n`. */
      mate: (who: Who, n: number) => Text
      score: (pov: 'me' | Color) => Text
      /** The bar's spoken text around the eval sentence. */
      spoken: (sentence: Text) => Text
      notAnalysed: Text
      /** Label at one end; `mine` is null when my colour is unknown. */
      end: (side: Color, mine: boolean | null) => Text
      share: (side: Color) => Text
    }

    graph: {
      ahead: Record<Who, Text>
      noEval: Text
      allEvaluated: Text
      someEvaluated: (covered: number, total: number) => Text
      slider: Text
      /** `coverage` is one of the lines above; `mine`/`theirs` are owner words. */
      description: (coverage: Text, mine: Text, mineCount: number, theirs: Text, theirsCount: number) => Text
      moveTitle: (moveNo: number, side: Color) => Text
      score: (owner: Text, score: Text) => Text
      notEvaluated: Text
    }

    /** The move list (strip of boards or table). */
    moves: {
      title: Text
      viewLabel: Text
      view: Record<'strip' | 'list', Text>
      empty: Text
      /** Caption of the start-position thumbnail. */
      start: Text
      best: (san: Text) => Text
      range: (lo: number, hi: number, total: number) => Text
      /** A game starting from a `[FEN]`. */
      fromMove: (from: number, total: number) => Text
      myColor: (color: Text) => Text
      notMine: Text
      piece: (side: Color, piece: PieceKind) => Text
      caption: Text
    }

    /** Variations tried on the board; `at` is the main-line move label, null at the start position. */
    variations: {
      title: Text
      empty: Text
      at: (at: Text | null) => Text
      /** The variation's name in button names. */
      name: (at: Text | null, san: Text) => Text
      chip: Text
      drop: Text
      dropName: (name: Text) => Text
      dropTitle: Text
      confirmLabel: (name: Text) => Text
      confirmText: Text
      keep: Text
      move: (label: Text) => Text
      more: (n: number, shown: number) => Text
    }

    /** The fact panel and its summary card. */
    facts: {
      summaryTitle: Text
      pending: Text
      /** The fact panel's name for screen readers; it has no visible title. */
      title: Text
      devBudget: (budget: string) => Text
      /** The phone's details tab when this spot has no more lines than the card shows. */
      nothingMore: Text
      details: Text
      lines: (n: number) => Text
      /** Dev only: sections not computed in this budget. */
      notComputedTitle: Text
      notComputedNote: { lead: Text; strong: Text; rest: Text }
      notComputed: Record<string, Text>
      /** Line kind -> tag; a kind without one shows no tag. */
      kind: Record<string, Text>
      hoverNote: Text
      positionalHoverNote: Text
      evidence: Text
      motifs: Text
      positional: Text
      noteRef: (n: number) => Text
      notJudged: Text
      engineBest: Text
      sameAsBest: Text
      /** The drop of a move the viewer did not play; `who` is its side ('opponent', or the colour when the game's
       * owner is unknown). */
      theirDrop: (drop: Text, who: Who) => Text
      scoreBefore: (scoreName: Text) => Text
      scoreAfter: Text
      scoreTrail: (scoreName: Text) => Text
      /** `who`: the side that plays the line ('me', 'opponent', or the colour when the game's owner is unknown). */
      bestLine: (kind: 'top' | 'instead' | 'best', who: Who) => Text
      bestLabel: (top: boolean, who: Who) => Text
      /** Lines drawn when the server sent no `fact_lines`; `mine`: the viewer played the move. */
      fallback: {
        judged: (mine: boolean, san: Text, label: Text, score: Text) => Text
        unjudged: (mine: boolean, san: Text) => Text
        best: (mine: boolean, san: Text, score: Text) => Text
        threat: (mine: boolean, moves: Text) => Text
        hanging: (square: Text) => Text
      }
    }

    /** The coach chat. */
    chat: {
      hint: Text
      status: Record<'answering' | 'thinking' | 'asking', Text>
      empty: Text
      emptyNote: Text
      log: Text
      summary: Text
      summaryNote: Text
      devFirstToken: (time: Text) => Text
      devTotal: (time: Text) => Text
      retry: Text
      lost: Text
      openFailed: Text
      /** `error` is a whole sentence. */
      kept: (error: Text) => Text
      otherMove: Text
      /** Sent as typed, so they are questions in the UI language. */
      questions: Record<'why' | 'best' | 'threat', Text>
      questionsLabel: Text
      inputLabel: Text
      placeholder: Text
      send: Text
      wait: {
        thinking: Text
        asking: Text
        /** Shown past the expected time; answer times vary widely, so it is a range. */
        usual: Text
        overdue: (seconds: number) => Text
        devChars: (n: number) => Text
        devChunks: (n: number) => Text
        devExpected: (time: Text) => Text
        devLast: (time: Text) => Text
      }
      check: {
        ok: Text
        issues: (n: number) => Text
        issuesHeading: Text
      }
      playSan: (san: Text) => Text
      playPending: Text
    }
  }

  /** Judgement names, the one source for badges, cards, lists, the graph and the play-style rates. */
  judgement: {
    name: Record<JudgementName, Text>
    /** Board badge text of a book move; the other badges are the palette's symbol glyphs. */
    bookBadge: Text
  }

  /** Names of the board marks of `shared/viz_palette.json`, by its keys. */
  palette: {
    arrow: Record<ArrowKind, Text>
    square: Record<SquareKind, Text>
    /** Arrow legend of the three review-board roles. */
    legend: Record<ArrowRole, Text>
  }

  /** Board pictures: arrow labels, the text summary, line strips and promotion. */
  board: {
    piece: Record<PieceKind, Text>
    /** A move from one square to another, spoken. */
    fromTo: (from: Text, to: Text) => Text
    label: {
      played: (mine: boolean) => Text
      best: (mine: boolean) => Text
      bestIsPlayed: (best: Text) => Text
      equal: (mine: boolean) => Text
      next: (mine: boolean) => Text
      nextPlayed: (mine: boolean) => Text
      alt: Text
      similar: Text
      counterfactual: Text
      threat: (mine: boolean) => Text
      plan: (mine: boolean) => Text
      motif: (name: Text, mine: boolean) => Text
      openFile: Text
      hoveredSquare: Text
    }
    summary: {
      arrow: (ghost: boolean, label: Text, fromTo: Text, san: Text | null) => Text
      path: (label: Text, squares: Text) => Text
      lastMove: (squares: Text) => Text
      badge: (square: Text, label: Text) => Text
      dropped: (n: number) => Text
      empty: Text
      playback: Text
      positional: Text
      hoveredBefore: Text
      hovered: Text
      step: (step: number, total: number, fromBefore: boolean) => Text
      before: Text
    }
    line: {
      label: Text
      none: (label: Text) => Text
      empty: Text
      more: (n: number) => Text
      play: Text
      stop: Text
      playing: (step: number, total: number) => Text
      playOn: (n: number) => Text
    }
    mini: {
      arrowScene: (fromTo: Text) => Text
      board: Text
    }
    promotion: {
      dialog: (fromTo: Text) => Text
      cancel: Text
      to: (piece: PromotionKind) => Text
    }
  }

  style: {
    num: {
      /** A non-zero value that rounds to 0 is `underOne`. */
      share: (value: number) => Text
      underOne: Text
      percent: (p: number) => Text
      per100: (value: number) => Text
      seconds: (value: number) => Text
      games: (n: number) => Text
      ratingApprox: (rating: number) => Text
      duration: (seconds: number) => Text
      month: (date: Date) => Text
      /** For narrow places. */
      monthShort: (date: Date) => Text
      range: (lo: Text, hi: Text) => Text
    }
    sections: Record<StyleSectionKey, Text>
    metrics: Record<StyleMetricKey, MetricText>
    tone: Record<'strength' | 'weakness' | 'slight' | 'same', Text>
    /** A gap without a verdict. */
    slight: (word: Text) => Text
    same: Text

    highlight: {
      weaknessTitle: Text
      strengthTitle: Text
      noWeakness: Text
      noStrength: Text
      nothing: Text
      intro: Text
      linkTo: (sectionTitle: Text) => Text
      improvedTitle: Text
      improvedTitleOld: Text
      improvedNote: Text
      scorePrefix: Text
      me: Text
      peers: Text
    }

    page: {
      title: Text
      intro: Text
      classLabel: Text
      comparedWith: Text
      loading: Text
      retry: Text
      errorFallback: Text
      /** The word before the latest window; `last` when the last game is old. */
      recent: Text
      last: Text
      latestScope: (games: number) => Text
      latestScopeOld: (from: Text, to: Text, games: number) => Text
      overviewGames: (games: number) => Text
      overviewRating: (recent: Text, rating: Text) => Text
      indexingAria: Text
      liveQuarter: (quarter: number) => Text
      liveStart: Text
    }

    indexing: {
      title: Text
      progress: (done: number, total: number) => Text
      first: Text
      partialNote: Text
      newGames: (n: number) => Text
      waiting: Text
      rereading: (timeClass: Text) => Text
      done: Text
    }

    empty: {
      noGames: Text
      noGamesAction: Text
      unavailable: (timeClass: Text, games: number, min: number) => Text
      noneAvailable: (min: number) => Text
      hiddenClasses: (names: Text[], min: number) => Text
    }

    time: {
      ttShare: (mine: Text, opp: Text) => Text
      ttSame: (score: number) => Text
      ttChange: (other: number, inTt: number) => Text
      ttScoreTitle: Text
      ttScoreRows: Record<'other' | 'inTt' | 'notBehind', Text>
      withOpp: (mine: Text, opp: Text) => Text
      ttScoreNote: Text
      clockTitle: Text
      phaseLead: Text
      phases: Record<'opening' | 'middlegame' | 'endgame', Text>
      phaseNote: Text
      openingShare: (mine: Text, opp: Text) => Text
      me: Text
      opp: Text
    }

    tactics: {
      noDiff: Text
      weakLead: (names: Text[]) => Text
      strongLead: (names: Text[]) => Text
      mateDenominator: (k: number, n: number) => Text
      showExamples: Text
      hideExamples: Text
      toPuzzles: Text
      trendLabel: Text
      trendText: (first: Text, last: Text, recent: Text) => Text
      examplesTitle: (name: Text) => Text
      examplesEmpty: Text
      examplesLoading: Text
      examplesNewest: Text
      legendPlayed: Text
      legendBetter: Text
      legendLost: Text
      legendAttacker: Text
      lostSpoken: (lost: Text, attacker: Text | null) => Text
      exampleWhy: Record<StyleExampleKind, Text>
      moveWhere: (move: number, color: Color) => Text
      gameAt: (date: Text, where: Text) => Text
      playedSpoken: (san: Text) => Text
      betterSpoken: (san: Text) => Text
      openReview: Text
      capPlayed: Text
      capBetter: Text
      retry: Text
    }

    subtype: {
      label: Record<StyleSubtype, Text>
      tip: Record<'moved_into_attack' | 'ignored_threat', Text>
      what: Record<'moved_into_attack' | 'ignored_threat', Text>
      splitLabel: (name: Text, n: number) => Text
      otherWhat: Text
      tipsTitle: Text
      tipsLead: (share: number | null) => Text
      tipLabel: Text
      row: (label: Text, pct: Text) => Text
      spoken: (label: Text, k: number, pct: Text, ci: [number, number] | null) => Text
    }

    puzzle: {
      lead: Text
      toMove: (color: Color | null) => Text
      legendPlayed: Text
      legendAnswer: Text
      reveal: Text
      hide: Text
      answer: Text
      played: Text
      openGame: Text
      more: (n: number) => Text
      empty: Text
      cap: (n: number) => Text
      loading: Text
      boardLabel: (index: number, color: Color | null, revealed: boolean) => Text
    }

    conversion: {
      leak: Record<LeakKind, { label: Text; noun: Text }>
      lead: (n: number, won: number, rate: Text, opp: Text) => Text
      leaksTitle: (n: number) => Text
      leakRow: (n: number, pct: Text) => Text
      leaksTop: (kind: LeakKind, noun: Text, pct: Text) => Text
      comebackLine: (mine: Text, opp: Text) => Text
    }

    /** The "biggest loss cause" card. */
    loss: {
      timeoutTop: Text
      timeoutShare: (pct: Text) => Text
      sentence: (losses: number, k: number, pct: Text) => Text
      oppContext: (pct: Text) => Text
      leakContext: (total: number, pct: Text) => Text
      qualifierTop: Text
      qualifierOther: Text
    }

    habits: {
      castleAll: Text
      castleTenths: (tenths: number) => Text
      castleStrength: (base: Text) => Text
      castleWeakness: (base: Text) => Text
      castleOther: (base: Text, sentence: Text) => Text
      medianMove: (move: number) => Text
      kingside: (share: number) => Text
      measured: Record<HabitKey, (n: number, k: number) => Text>
      tendency: Record<HabitKey, Text>
      notHere: Text
      contextTitle: Text
      pushFew: (n: number) => Text
      /** `tail` is `diffTail`. */
      pushOwn: (flagged: number, unflagged: number, tail: Text) => Text
      centerFew: (n: number) => Text
      centerOwn: (flagged: number, other: number, tail: Text) => Text
      diffTail: (diff: number, ci: [number, number]) => Text
      oppLine: (habit: HabitKey, diff: number, ci: [number, number]) => Text
    }

    openings: {
      word: Record<'few' | 'noDiff' | 'noExpected' | 'up' | 'down' | 'even', Text>
      lead: Text
      white: Text
      black: Text
      empty: Text
      legendScore: Text
      legendExpected: Text
      legendRange: Text
      row: (n: number, score: number, expected: number | null) => Text
      rangeSpoken: (lo: number, hi: number) => Text
      names: Text
    }

    periods: {
      how: (scope: Text, timeClass: Text) => Text
      partial: Text
      tooFew: (games: number, need: number) => Text
      fixedTitle: Text
      newBadTitle: Text
      noNewBad: Text
      noFixed: Text
      watchTitle: Text
      chartsTitle: Text
      chartsNote: Text
      windowsTitle: Text
      windowRow: (from: Text, to: Text, rating: number | null, n: number) => Text
      ratingMoved: (first: number, last: number) => Text
      moreCharts: Text
      lowerBetter: Text
      higherBetter: Text
      beforeAfter: (before: Text, after: Text, recent: Text) => Text
      per100After: (value: number) => Text
      changeTitle: (scope: Text, title: Text) => Text
      watchOf: (title: Text) => Text
      gapLabel: Text
      gapSame: Text
      gapPer100: (abs: number, more: boolean) => Text
      /** `countLike`: counts events ("more/fewer"), else a rate ("higher/lower"). */
      gapPts: (pts: number, higher: boolean, countLike: boolean) => Text
      context: Record<
        'biggerBetter' | 'biggerWorse' | 'slightBetter' | 'slightWorse' | 'oppBetter' | 'oppWorse' | 'similar',
        Text
      >
      trendRow: (from: Text, to: Text, n: number, rating: number | null) => Text
      per100Title: (name: Text) => Text
    }

    charts: {
      empty: Text
      caption: (title: Text) => Text
      period: Text
      value: Text
      range: Text
      me: Text
      opp: Text
    }

    deep: {
      leadEmpty: Text
      leadData: Text
      chooseLabel: Text
      choice: (n: number) => Text
      choiceFewer: (games: number) => Text
      /** Said instead of a duration under 15 s. */
      quick: Text
      costDone: Text
      costPending: Text
      costReclassify: (quick: Text) => Text
      costFew: (searches: number, quick: Text) => Text
      costMany: (searches: number, quick: Text) => Text
      startDone: Text
      startAll: (requested: number) => Text
      startMore: (requested: number, todo: number) => Text
      startNote: Text
      reclassifyNote: Text
      fewSearchesNote: Text
      pendingNote: Text
      noEngine: Text
      startFailed: Text
      running: (timeClass: Text, n: number) => Text
      otherRunning: (timeClass: Text) => Text
      preparing: Text
      progress: (done: number, total: number, skipped: number) => Text
      etaSoon: Text
      etaLeft: (left: Text) => Text
      progressAria: Text
      cancel: Text
      cancelled: (games: number) => Text
      failed: Text
      gamesFailed: (n: number) => Text
      spoken: (quarter: number) => Text
      spokenDone: Text
      scope: (games: number, from: Text, to: Text) => Text
      loadFailed: Text
      retry: Text
      movesJudged: (moves: number) => Text
      ratesTitle: Text
      rate: Record<'inaccuracy' | 'mistake' | 'blunder', { name: Text }>
      rateCount: (k: number) => Text
      phaseTitle: Text
      noMoves: Text
      clockTitle: Text
      clockLow: Text
      clockOk: Text
      clockLine: (lowMoves: number, low: Text, ok: Text) => Text
      clockSame: Text
      clockMore: Text
      clockFewer: Text
      clockFew: (lowMoves: number) => Text
      clockNone: Text
      sufferedTitle: Text
      sufferedLead: (n: number) => Text
      missedTitle: Text
      missedLead: (n: number) => Text
      noNamed: Text
      motifCount: (k: number, pct: Text) => Text
      rare: (k: number, kinds: number) => Text
      subtypesLabel: Text
      subtypeOther: (n: number) => Text
      subtypeCount: (name: Text, k: number) => Text
      examplesLabel: (name: Text) => Text
      example: (moveLabel: Text, san: Text | null, label: Text) => Text
      quietTitle: Text
      quietLine: (k: number, n: number, rate: Text) => Text
      quietNote: Text
      subtypes: Record<string, Text>
    }
  }
}

/**
 * Any part of `T`: every section and key may be left out, down to single messages. Functions and arrays are messages,
 * so they are given whole with the same parameters, and so is a `MetricText`.
 */
export type DeepPartial<T> = T extends (...args: never[]) => unknown
  ? T
  : T extends readonly unknown[]
    ? T
    : [T] extends [MetricText]
      ? T
      : T extends object
        ? { [K in keyof T]?: DeepPartial<T[K]> }
        : T

/** What a pack other than English fills: any part of `Messages`. A message it leaves out is the English one. */
export type Translation = DeepPartial<Messages>

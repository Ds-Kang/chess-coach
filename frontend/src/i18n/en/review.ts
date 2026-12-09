/** English for the review page parts that read the packs. */

import type { Messages } from '../schema'
import { board } from './board'
import { format } from './common'
import { capital, count, counted, join } from './grammar'
import { chat, evalBar, facts, graph, header, mistakes, moves, myMoves, nav, variations } from './panels'

export const review = {
  rejudge: {
    label: 'Judgements from another engine',
    question: (engine, partial) => {
      const which = engine ? `another engine (${engine})` : 'another engine'
      const subject = partial ? 'Some moves of this game were' : 'This game was'
      return `${subject} judged with ${which}. Judge it again with the current engine?`
    },
    engineIds: (judgedBy, running) => `Judged by ${judgedBy} · current engine ${running}`,
    accept: 'Judge again',
    decline: 'Keep as is',
    starting: 'Starting…',
    running: 'Judging again with the current engine. Progress is shown above the eval graph.',
    startFailed: 'Could not start judging again. Try again in a moment.',
    declineFailed: 'Could not save your choice. You may be asked again next time you open this game.',
  },
  analysis: {
    states: { queued: 'Waiting to analyse the game…', running: 'Analysing the game…' },
    progressLabel: 'Analysis progress',
    unit: 'positions',
    streamLost: 'Lost the progress connection. Reconnecting.',
    streamLostRepeatedly: 'The progress connection dropped several times. Reload the page to reconnect.',
    startFailed: 'Could not start the analysis.',
    slowPosition: (waited, typical) =>
      `The last position finished ${waited} ago and the next one is still being calculated ` +
      `(usually one finishes every ${typical}). This position takes long. Nothing is stuck.`,
    devTypicalGap: (gap, samples) => `One position usually finishes every ${gap} (${samples} measured, dev only)`,
    devBudget: (seconds) => `Target ${seconds} s per game · 4 engines (dev only)`,
    failed: 'The analysis failed.',
    lead: {
      stalled: 'The analysis stopped partway.',
      cancelled: 'The analysis was stopped.',
      none: 'This game has not been analysed yet.',
    },
    fills: (graphFilled) =>
      `Analysing fills in ${graphFilled ? 'the mistake marks' : 'the eval graph and the mistake marks'}.`,
    start: 'Analyse',
    resume: 'Continue analysis',
    retry: 'Start again',
  },
  format: {
    seconds: (value) => `${value} s`,
    minutes: (minutes, seconds) => (seconds === 0 ? `${minutes} min` : `${minutes} min ${seconds} s`),
    etaAboutSeconds: (s) => `about ${s} s`,
    etaSecondsRange: (lo, hi) => `${lo}–${hi} s`,
    etaWithinMinutes: (min) => `under ${min} min`,
    etaAboutMinutes: (min) => `about ${min} min`,
    etaMinutesRange: (lo, hi) => `about ${lo}–${hi} min`,
    // As the backend's en pack (`locales/en/core`).
    drop: (pawns) => `${pawns}-point drop`,
    noDrop: 'no drop',
    materialEven: 'even',
    moves: 'moves',
  },
  material: {
    title: 'Material',
    who: { me: 'You', opponent: 'Opp.', white: 'White', black: 'Black' },
    basis: (afterMove, mine, settled) =>
      `(${settled ? 'after the exchange · ' : afterMove ? 'after the move · ' : ''}${mine ? 'your view' : "White's view"})`,
    pieces: (piece, n) => counted(n, board.piece[piece]),
    list: (items) => join(items),
    trade: (who, mine, theirs) => {
      if (who === 'me') {
        if (mine && theirs) return `You are up ${mine} and your opponent is up ${theirs}`
        if (mine) return `You are up ${mine}`
        if (theirs) return `Your opponent is up ${theirs}`
        return 'Material is even'
      }
      const me = format.color[who]
      const them = format.color[who === 'white' ? 'black' : 'white']
      if (mine && theirs) return `${me} is up ${mine} and ${them} is up ${theirs}`
      if (mine) return `${me} is up ${mine}`
      if (theirs) return `${them} is up ${theirs}`
      return 'Material is even'
    },
  },
  owner: { me: 'your', opponent: "opponent's", white: "White's", black: "Black's" },
  theirMove: (owner) => `${capital(owner)} move`,
  ownerMoves: (owner) => `${capital(owner)} moves`,
  drawCap: (who, rule) => {
    const subject = { me: 'You', opponent: 'Your opponent', white: 'White', black: 'Black' }[who]
    const how = rule === 'fifty' ? 'by the 50-move rule' : 'by repetition'
    return `${subject} can claim a draw here ${how}`
  },
  eta: {
    finishing: 'Finishing…',
    measuring: 'Estimating time left…',
    calculating: (remaining) => `${count(remaining)} left · calculating`,
    underOneSecond: 'Under 1 s left',
    left: (eta) => `${capital(eta)} left`,
  },
  page: {
    docTitle: 'Review',
    loadFailed: 'Could not open the game',
    loading: 'Loading the game…',
    variation: 'Variation',
    inGame: 'In the game:',
    startPosition: 'Starting position',
    backToGame: 'Back to the game',
    graphTitle: 'Eval graph',
    graphHint: 'Tap or drag to go to a move',
    scoreScale: 'Evals are in pawns: pawn 1 · knight, bishop 3 · rook 5 · queen 9.',
    scoreSign: (myColorKnown) =>
      myColorKnown ? '+ means you are ahead, − your opponent.' : '+ means White is ahead, − Black.',
    flip: 'Flip board (f)',
    retryAnalysis: 'Retry analysis',
    coach: 'Coach',
    tabsLabel: 'Panels',
    tabs: { facts: 'Details', moves: 'Moves', chat: 'Coach' },
    analysisLost: 'Lost the analysis connection.',
  },
  stepper: {
    lineEnd: 'End of the line',
    viewLabel: 'Board view',
    view: { before: 'Before', after: 'After' },
    stepsLabel: 'Steps of the explained line',
    line: 'Line',
    back: 'Line: one step back',
    forward: 'Line: one step forward',
    viewNote: {
      before: 'The position before this move. Shows the move to play instead next to the move played.',
      after: 'The position after this move.',
    },
  },
  settings: {
    title: 'Board settings',
    arrows: 'Arrows',
    evals: 'Eval numbers',
  },
  evalStatus: {
    eval: (myColorKnown) => (myColorKnown ? 'Your eval' : "Eval (White's view)"),
    notYet: 'Not analysed',
    notAnalyzable: 'Cannot analyse',
  },
  instant: {
    notAnalyzable:
      'This game is not standard chess (Chess960 or similar), so engine analysis, judgements and the coach are not ' +
      'available. You can still view the moves.',
    label: 'This position',
    lastMove: 'Last move',
    check: 'Check',
    mate: 'Checkmate',
    clock: 'Clock',
    spent: (time) => `(${time} on this move)`,
    spentShort: (time) => `(${time})`,
  },
  feedback: {
    gameOver: 'The game is over in this position, so no more moves can be played.',
    ruleInCheck: 'That move is not allowed: the king is in check and must be protected first.',
    rule: 'That move is against the rules.',
    turn: (side) => `It's ${format.color[side]}'s turn.`,
    otherOnAfter: (other) => `Try ${format.color[other]}'s moves on the [After] board.`,
    notBeforeEither: 'That move is not legal in the position before this move either.',
    tryBefore: 'Press [Before] to try it in the position before this move.',
    stuckCheck: 'The king is in check, so this piece has nowhere to go. Play a move that protects the king first.',
    stuckPin: 'This piece cannot move without exposing its king.',
    branched: (played, game) => {
      const base = `Tried in the position before this move: ${played}`
      return game ? `${base} (the game had ${game})` : base
    },
  },
  legend: {
    showGhosts: 'Show faint arrows',
    ghostNote:
      'Faint arrows show threats that may come next and other good moves. In the Before view, the move played ' +
      '(grey) is always shown.',
  },
  header,
  nav,
  mistakes,
  myMoves,
  evalBar,
  graph,
  moves,
  variations,
  facts,
  chat,
} satisfies Messages['review']

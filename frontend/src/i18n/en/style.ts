/**
 * English for the playstyle page. Which sentence is said when is `lib/styleCopy.ts`'s job; this file only
 * words it.
 *
 * Voice
 * - Plain words and short sentences for a club player around 1200.
 * - "Your opponents" are the players you met in the same games: matchmaking pairs you with similar ratings, so they
 *   are the fair yardstick (the Korean pack calls them peers).
 * - "Strength" and "weakness" only when the server gave a verdict. A visible gap without one is called small.
 * - No win probability. The score is the real result: a win counts 1, a draw 0.5.
 * - Results only: never how a count or a verdict was made (rules, thresholds, chance).
 */

import type { Messages } from '../schema'
import {
  capital,
  count,
  counted,
  duration,
  join,
  month,
  monthShort,
  per100,
  plural,
  pts,
  ptsRange,
  range,
  share,
} from './grammar'
import { judgement } from './palette'

/** Score minus rating expectation -> '2 percentage points below what the ratings predict' / 'about what …'. */
function vsExpected(mean: number): string {
  const p = Math.abs(Math.round(mean * 100))
  if (p === 0) return 'about what the ratings predict'
  return `${p} percentage ${p === 1 ? 'point' : 'points'} ${mean < 0 ? 'below' : 'above'} what the ratings predict`
}

const side = (color: 'white' | 'black' | null) => (color === 'black' ? 'Black' : 'White')

const TONE = { strength: 'Doing well', weakness: 'To work on', slight: 'Small gap', same: 'Like your opponents' }

const SUBTYPE_LABEL = {
  moved_into_attack: 'Moved onto an attacked square',
  ignored_threat: "Missed the opponent's threat",
  other: 'Other cases',
}

export const style = {
  num: {
    share,
    underOne: 'under 1%',
    percent: (p) => `${p}%`,
    per100,
    seconds: (v) => `${v.toFixed(1)} s`,
    games: (n) => counted(n, 'game'),
    ratingApprox: (r) => `about ${Math.round(r)}`,
    duration,
    month,
    monthShort,
    range,
  },

  sections: {
    highlights: 'At a glance',
    time: 'Time management',
    tactics: 'Tactical mistakes',
    deep: 'A deeper look with the engine',
    puzzles: 'Mate in 1 from your games',
    conversion: 'Finishing games',
    habits: 'Habits',
    openings: 'Openings',
    periods: 'Changes over time',
  },

  metrics: {
    timeout_loss: {
      name: 'Losses on time',
      what: 'The share of all your games that you lost because your clock ran out.',
      more: 'more often',
      less: 'less often',
      weakness: { title: 'You lose on time a lot', sentence: 'You lose on time more often than your opponents.' },
      strength: { title: 'You rarely lose on time', sentence: 'You lose on time less often than your opponents.' },
      improved: 'fewer losses on time',
      worsened: 'more losses on time',
      improvedWatch: 'maybe fewer losses on time',
      worsenedWatch: 'maybe more losses on time',
    },
    time_trouble: {
      name: 'Games in time trouble',
      what: 'The share of games where your clock fell below 10% of the starting time.',
      more: 'more often',
      less: 'less often',
      weakness: {
        title: 'You often get into time trouble',
        sentence: "Your clock runs nearly out more often than your opponents'.",
      },
      strength: { title: 'You keep time in hand', sentence: 'You get into time trouble less often than your opponents.' },
      improved: 'fewer games in time trouble',
      worsened: 'more games in time trouble',
      improvedWatch: 'maybe fewer games in time trouble',
      worsenedWatch: 'maybe more games in time trouble',
    },
    score_in_tt: {
      name: 'Score in time trouble',
      what: 'Your score in games where you got into time trouble (win = 1, draw = 0.5).',
      more: 'higher',
      less: 'lower',
      strength: {
        title: 'You hold up in time trouble',
        sentence: 'In time trouble you score more than your opponents do in the same spot.',
      },
      weakness: {
        title: 'Time trouble costs you points',
        sentence: 'In time trouble you score less than your opponents do in the same spot.',
      },
    },
    score_in_tt_not_behind: {
      name: 'Score in time trouble while level',
      what: 'Your score in games where time trouble started while you were not behind in material.',
      more: 'higher',
      less: 'lower',
      strength: {
        title: 'You keep level games under time pressure',
        sentence: 'When time trouble starts and you are not behind, you score more than your opponents in the same spot.',
      },
      weakness: {
        title: 'You let level games slip on the clock',
        sentence: 'When time trouble starts and you are not behind, you score less than your opponents in the same spot.',
      },
    },
    opening_clock_share: {
      name: 'Time spent on the first 10 moves',
      what: 'How much of your starting time your first 10 moves take (the median over your games).',
      more: 'spend more',
      less: 'spend less',
    },
    seconds_by_phase: {
      name: 'Time per move',
      what: 'The median time you spend on one move, by phase of the game.',
      more: 'spend more',
      less: 'spend less',
    },
    hang_episodes: {
      name: 'Hanging pieces',
      what: 'Moves that leave a piece where your opponent can take it and win material.',
      more: 'more often',
      less: 'less often',
      weakness: {
        title: 'You often leave pieces hanging',
        sentence: 'You leave pieces where they can be taken for free more often than your opponents.',
      },
      strength: {
        title: 'You keep your pieces safe',
        sentence: 'You leave pieces where they can be taken for free less often than your opponents.',
      },
      improved: 'fewer hanging pieces',
      worsened: 'more hanging pieces',
      improvedWatch: 'maybe fewer hanging pieces',
      worsenedWatch: 'maybe more hanging pieces',
    },
    material_loss: {
      name: 'Material actually lost',
      what: 'Moves after which you really lost material before your next move.',
      more: 'more often',
      less: 'less often',
      weakness: { title: 'You often lose material', sentence: 'You lose material more often than your opponents.' },
      strength: { title: 'You rarely lose material', sentence: 'You lose material less often than your opponents.' },
      improved: 'less material lost',
      worsened: 'more material lost',
      improvedWatch: 'maybe less material lost',
      worsenedWatch: 'maybe more material lost',
    },
    missed_capture: {
      name: 'Free pieces missed',
      what: 'You could simply win material with a capture, but played something else.',
      more: 'more often',
      less: 'less often',
      weakness: {
        title: 'You often miss free pieces',
        sentence: 'You pass up pieces you could simply take more often than your opponents.',
      },
      strength: {
        title: 'You grab free pieces',
        sentence: 'You pass up pieces you could simply take less often than your opponents.',
      },
      improved: 'fewer free pieces missed',
      worsened: 'more free pieces missed',
      improvedWatch: 'maybe fewer free pieces missed',
      worsenedWatch: 'maybe more free pieces missed',
    },
    missed_mate1: {
      name: 'Mates in 1 missed',
      what: 'The share of positions with a mate in 1 where you played something else.',
      more: 'higher',
      less: 'lower',
      weakness: {
        title: 'You often miss mate in 1',
        sentence: 'When you had a mate in 1, you missed it more often than your opponents.',
      },
      strength: {
        title: 'You find mate in 1',
        sentence: 'When you had a mate in 1, you missed it less often than your opponents.',
      },
      improved: 'fewer mates in 1 missed',
      worsened: 'more mates in 1 missed',
      improvedWatch: 'maybe fewer mates in 1 missed',
      worsenedWatch: 'maybe more mates in 1 missed',
    },
    allowed_mate1: {
      name: 'Mates in 1 allowed',
      what: 'Your move let your opponent mate in 1 although another move would have stopped it.',
      more: 'more often',
      less: 'less often',
      weakness: {
        title: 'You often allow mate in 1',
        sentence: 'You allow a mate in 1 more often than your opponents.',
      },
      strength: {
        title: 'You stop mate threats',
        sentence: 'You allow a mate in 1 less often than your opponents.',
      },
      improved: 'fewer mates in 1 allowed',
      worsened: 'more mates in 1 allowed',
      improvedWatch: 'maybe fewer mates in 1 allowed',
      worsenedWatch: 'maybe more mates in 1 allowed',
    },
    conversion: {
      name: 'Winning when ahead',
      what: 'Of the games where you stayed well ahead in material, the share you won.',
      more: 'higher',
      less: 'lower',
      strength: {
        title: 'You win the games you lead',
        sentence: 'When you are well ahead in material, you win more often than your opponents.',
      },
      weakness: {
        title: 'You often let won games slip',
        sentence: 'When you are well ahead in material, you win less often than your opponents.',
      },
      improved: 'more won games converted',
      worsened: 'more won games let slip',
      improvedWatch: 'maybe more won games converted',
      worsenedWatch: 'maybe more won games let slip',
    },
    comeback: {
      name: 'Holding worse games',
      what: "Of the games where you stayed well behind in material, the share you didn't lose (won or drew).",
      more: 'higher',
      less: 'lower',
      strength: {
        title: 'You fight back well',
        sentence: 'When you are well behind in material, you avoid losing more often than your opponents.',
      },
      weakness: {
        title: 'You collapse when behind',
        sentence: 'When you are well behind in material, you avoid losing less often than your opponents.',
      },
    },
    conversion_leaks: {
      name: 'How leading games ended without a win',
      what: "How the games ended where you were well ahead in material but didn't win.",
      more: 'more often',
      less: 'less often',
    },
    castled: {
      name: 'Castling',
      what: 'Of the games longer than 30 half-moves (15 moves), the share where you castled.',
      more: 'more often',
      less: 'less often',
      strength: { title: 'You castle well', sentence: 'You castle to keep your king safe more often than your opponents.' },
      weakness: { title: 'You often delay castling', sentence: 'You castle less often than your opponents.' },
      improved: 'castled more often',
      worsened: 'castled less often',
      improvedWatch: 'maybe castling more often',
      worsenedWatch: 'maybe castling less often',
    },
    kingside_pawn_push_after_castle: {
      name: 'Pushing pawns in front of the castled king',
      what: 'Of the games where you castled kingside, the share where you soon pushed the f- or g-pawn in front of your king.',
      more: 'more often',
      less: 'less often',
      weakness: {
        title: 'You often push the pawns in front of your castled king',
        sentence: 'After castling, you push the f- or g-pawn early more often than your opponents.',
      },
      strength: {
        title: "You keep your castled king's pawns in place",
        sentence: 'After castling, you push the f- or g-pawn early less often than your opponents.',
      },
    },
    uncastled_open_center: {
      name: 'King left in an open center',
      what: "The share of games where, after your 12th move, your king hadn't castled and stood on the c- to f-file, one of the d- or e-files had none of your pawns, and your opponent still had a queen.",
      more: 'more often',
      less: 'less often',
      weakness: {
        title: 'You often leave your king in an open center',
        sentence: 'With the center open, you are still uncastled after move 12 more often than your opponents.',
      },
      strength: {
        title: "You don't leave your king in an open center",
        sentence: 'With the center open, you are still uncastled after move 12 less often than your opponents.',
      },
    },
  },

  tone: TONE,
  slight: (word) => `A little ${word} than your opponents.`,
  same: 'About the same as your opponents.',

  highlight: {
    weaknessTitle: 'To work on',
    strengthTitle: 'Doing well',
    noWeakness: 'Nothing where you are clearly behind your opponents.',
    noStrength: 'Nothing where you are clearly ahead of your opponents yet.',
    nothing: 'Nothing clearly different from your opponents yet. You can see the numbers for each topic below.',
    intro:
      'The cards (! · ✓) compare you with the opponents you met in the same games (players near your rating).',
    linkTo: (section) => `More in ${section}`,
    improvedTitle: 'Better lately',
    improvedTitleOld: 'Better over time',
    improvedNote: "This isn't a strength against your opponents. It is better than your own earlier games.",
    scorePrefix: 'Score: ',
    me: 'You',
    peers: 'Your opponents',
  },

  page: {
    title: 'Playstyle',
    intro: 'Common mistakes, good habits and changes over time, from all your games.',
    classLabel: 'Time control',
    comparedWith:
      'You are compared with the opponents you met in the same games. Matchmaking pairs you with similar ratings, so they are a fair yardstick.',
    loading: 'Loading the playstyle report…',
    retry: 'Try again',
    errorFallback: "Couldn't load the report.",
    recent: 'recent',
    last: 'last',
    latestScope: (n) => `In your last ${counted(n, 'game')}`,
    latestScopeOld: (from, to, n) => `In your ${counted(n, 'game')} from ${from} to ${to}`,
    overviewGames: (n) => counted(n, 'rated game'),
    overviewRating: (recent, rating) => `${capital(recent)} rating ${rating}`,
    indexingAria: 'Reading your games',
    liveQuarter: (quarter) => `About ${quarter}% of your games read.`,
    liveStart: 'Started reading your games.',
  },

  indexing: {
    title: 'Reading your games',
    progress: (done, total) => `Read ${count(done)} of ${counted(total, 'game')}`,
    first: 'Only the first time takes 2–3 minutes.',
    partialNote:
      'Still reading your games, so the numbers may change a little. The comparison over time comes once everything is read.',
    newGames: (n) => `Reading ${counted(n, 'newly imported game')}.`,
    waiting: 'The report shows up as soon as enough games are read.',
    rereading: (tc) => `Reading your ${tc} games. The report shows up as soon as they are done.`,
    done: 'Finished reading your games.',
  },

  empty: {
    noGames: 'No games yet. Import them by username on the games page, and your habits will show up here.',
    noGamesAction: 'Back to your games',
    unavailable: (tc, games, min) =>
      `You have ${counted(games, 'rated game')} in ${tc}, so there is no report yet. It starts at ${count(min)} games.`,
    noneAvailable: (min) =>
      `No time control has more than ${counted(min, 'rated game')} yet. Your habits will show up here once you play more.`,
    hiddenClasses: (names, min) =>
      `${join(names)} ${names.length === 1 ? 'is' : 'are'} left out: fewer than ${counted(min, 'rated game')}.`,
  },

  time: {
    ttShare: (mine, opp) => `You got into time trouble in ${mine} of your games (your opponents: ${opp}).`,
    ttSame: (score) => `Your score is ${share(score)} with or without time trouble.`,
    ttChange: (other, inTt) =>
      `In time trouble your score ${inTt < other ? 'drops' : 'actually rises'} from ${share(other)} to ${share(inTt)}.`,
    ttScoreTitle: 'What time trouble does to your score',
    ttScoreRows: {
      other: 'Without time trouble',
      inTt: 'In time trouble',
      notBehind: 'In time trouble, not behind in material',
    },
    withOpp: (mine, opp) => `${mine} (opponents: ${opp})`,
    ttScoreNote:
      'Score: a win counts 1, a draw 0.5, averaged. In brackets: your opponents in the same situation.',
    clockTitle: 'Where your clock goes',
    phaseLead: 'Time per move in each phase (median).',
    phases: { opening: 'Opening', middlegame: 'Middlegame', endgame: 'Endgame' },
    phaseNote:
      'The opening is the first 20 half-moves (10 moves). The endgame starts when 6 or fewer queens, rooks and minor pieces are left.',
    openingShare: (mine, opp) => `Your first 10 moves use ${mine} of your starting time. Your opponents use ${opp}.`,
    me: 'You',
    opp: 'Opponent',
  },

  tactics: {
    noDiff: 'All five are close to your opponents. Look at how each one changed over time instead.',
    weakLead: (names) => `More often than your opponents: ${join(names)}.`,
    strongLead: (names) => `Less often than your opponents: ${join(names)}.`,
    mateDenominator: (k, n) => `You missed ${count(k)} of ${counted(n, 'mate in 1', 'mates in 1')}.`,
    showExamples: 'Show examples',
    hideExamples: 'Hide examples',
    toPuzzles: 'Try them as puzzles',
    trendLabel: 'Over time',
    trendText: (first, last, recent) => `first ${first} → ${recent} ${last}`,
    examplesTitle: (name) => `${name}: examples`,
    examplesEmpty: 'No examples to show.',
    examplesLoading: 'Loading examples…',
    examplesNewest: 'Newest games first. Select a board to review that moment.',
    legendPlayed: 'Your move',
    legendBetter: 'Better move',
    legendLost: 'Piece to be lost',
    legendAttacker: 'Opponent piece aiming at it',
    lostSpoken: (lost, attacker) =>
      attacker ? `piece to be lost on ${lost}, attacked from ${attacker}` : `piece to be lost on ${lost}`,
    exampleWhy: {
      hang: 'After this move your opponent could take a piece and come out ahead.',
      material_loss: 'Between this move and your next one you lost material.',
      missed_capture: 'You could simply take a piece, as the blue arrow shows.',
      missed_mate1: 'The blue arrow was mate in 1.',
      allowed_mate1: 'After this move your opponent had a mate in 1.',
      moved_into_attack: 'The piece you moved landed where your opponent could simply take it.',
      ignored_threat: 'Your opponent was already attacking a piece, and you played something else.',
      kingside_pawn_push: 'You castled kingside, then pushed the f- or g-pawn in front of your king.',
      uncastled_open_center:
        'Your 12th move. After it your king was still uncastled on the c- to f-file, one of the d- or e-files had none of your pawns, and your opponent still had a queen.',
    },
    moveWhere: (move, color) => `move ${move} · ${side(color)}`,
    gameAt: (date, where) => `Game on ${date}, ${where}`,
    playedSpoken: (san) => `your move ${san}`,
    betterSpoken: (san) => `better move ${san}`,
    openReview: 'open in review',
    capPlayed: 'Played',
    capBetter: 'better',
    retry: 'Try again',
  },

  subtype: {
    label: SUBTYPE_LABEL,
    tip: {
      moved_into_attack: 'Before you move, check whether an enemy piece attacks the square you are moving to',
      ignored_threat: "First check what your opponent's last move is aiming at",
    },
    what: {
      moved_into_attack: 'The piece lost (or almost lost) was the one you had just moved.',
      ignored_threat: 'The piece lost could already be taken for free before your move.',
    },
    splitLabel: (name, n) => `${name}: ${counted(n, 'case')}, broken down`,
    otherWhat: 'Other cases: a defending piece moved away, or your move opened a new line for your opponent.',
    tipsTitle: 'Two habits to keep your pieces',
    tipsLead: (two) => {
      if (two === null) return 'Most hanging or lost pieces come from the two cases below.'
      return `${capital(share(two))} of your hanging pieces come from the two cases below.`
    },
    tipLabel: 'Practice',
    row: (label, pct) => `${label} ${pct}`,
    spoken: (label, k, pct, ci) =>
      `${label}: ${counted(k, 'case')}, ${pct}${ci ? ` (range ${share(ci[0])} to ${share(ci[1])})` : ''}`,
  },

  puzzle: {
    lead: 'Positions from your games where you had a mate in 1 and missed it. Look at the board and find the mate.',
    toMove: (color) => `${side(color)} mates in 1`,
    legendPlayed: 'Move you played',
    legendAnswer: 'Mate (answer)',
    reveal: 'Show answer',
    hide: 'Hide answer',
    answer: 'Answer',
    played: 'You played',
    openGame: 'Open this game',
    more: (n) => `Show ${count(n)} more`,
    empty: 'No missed mates in 1 in this time control.',
    cap: (n) => `Showing the latest ${count(n)}.`,
    loading: 'Loading puzzles…',
    boardLabel: (i, color, revealed) =>
      `Puzzle ${i}. ${side(color)} to move, mate in 1. ${revealed ? 'The answer is showing.' : 'Select to show the answer.'}`,
  },

  conversion: {
    leak: {
      timeout: { label: 'Lost on time', noun: 'time losses' },
      mated: { label: 'Got checkmated', noun: 'checkmates' },
      resign: { label: 'Resigned', noun: 'resignations' },
      abandon: { label: 'Left the game', noun: 'abandoned games' },
      draw: { label: 'Drew', noun: 'draws' },
      other: { label: 'Other reasons', noun: 'other reasons' },
    },
    lead: (n, won, rate, opp) =>
      `You were well ahead in material in ${counted(n, 'game')} and won ${count(won)} (${rate}). Your opponents win ${opp} from the same spot.`,
    leaksTitle: (n) => `How ${counted(n, 'game')} ended where you led but didn't win`,
    leakRow: (n, pct) => `${counted(n, 'game')} (${pct})`,
    leaksTop: (kind, noun, pct) =>
      kind === 'timeout'
        ? `Most were time losses (${pct}): the clock cost you games you were winning.`
        : `Most were ${noun} (${pct}).`,
    comebackLine: (mine, opp) =>
      `The other way round: when well behind in material, you still drew or won ${mine} of the time. Your opponents: ${opp}.`,
  },

  loss: {
    timeoutTop: 'Most of your losses are on time',
    timeoutShare: (pct) => `${capital(pct)} of your losses are on time`,
    sentence: (losses, k, pct) => `${count(k)} of your ${counted(losses, 'loss', 'losses')} (${pct}) were on time.`,
    oppContext: (pct) => `For your opponents, ${pct} of their losses were on time.`,
    leakContext: (total, pct) => `Of the ${counted(total, 'game')} you led in material but didn't win, ${pct} also ended on time.`,
    qualifierTop: 'Not a weakness against your opponents, but the most common way you lose.',
    qualifierOther: 'Not a weakness against your opponents, but the clock is something you can practice.',
  },

  habits: {
    castleAll: 'You castle in almost every game.',
    castleTenths: (tenths) => `You castle in about ${tenths} out of 10 games.`,
    castleStrength: (base) => `${base} You keep your king safe by castling more often than your opponents.`,
    castleWeakness: (base) =>
      `${base} That is less often than your opponents. A king left in the center is easier to attack.`,
    castleOther: (base, sentence) => `${base} ${sentence}`,
    medianMove: (move) => `usually on move ${Math.round(move)}`,
    kingside: (rate) => `kingside ${share(rate)}`,
    measured: {
      kingside_pawn_push_after_castle: (n, k) =>
        `${count(k)} of ${counted(n, 'game')} where you castled kingside`,
      uncastled_open_center: (n, k) => `${count(k)} of ${counted(n, 'game')} that reached move 13`,
    },
    tendency: {
      kingside_pawn_push_after_castle:
        'Across all games, those where the f- or g-pawn was pushed early after castling score below what the ratings predict.',
      uncastled_open_center:
        'Across all games, a king still uncastled in an open center goes with losing material soon after more often.',
    },
    notHere: "Your own games in this time control don't clearly show it yet.",
    contextTitle: 'What goes with it',
    pushFew: (n) =>
      `Too few games with the push (${count(n)}) or without it to compare your own games yet.`,
    pushOwn: (flagged, unflagged, tail) =>
      `In your games, you scored ${vsExpected(flagged)} when you pushed, and ${vsExpected(unflagged)} when you didn't. ${tail}`,
    centerFew: (n) => `Too few such games (${count(n)}) or other games to compare your own games yet.`,
    centerOwn: (flagged, other, tail) =>
      `In your games, you lost material soon after in ${share(flagged)} of such games and ${share(other)} of the others. ${tail}`,
    diffTail: (diff, ci) => {
      const spread = `range ${ptsRange(ci)}`
      if (Math.round(diff * 100) === 0) return `The two groups barely differ (${spread}).`
      const p = pts(diff)
      return `The gap is ${p} (${spread}).`
    },
    oppLine: (habit, diff, ci) => {
      const what =
        habit === 'kingside_pawn_push_after_castle' ? 'score gap (against the rating prediction)' : 'gap in losses'
      const value = Math.round(diff * 100) === 0 ? 'almost none' : pts(diff)
      return `Your opponents' ${what}: ${value} (range ${ptsRange(ci)}).`
    },
  },

  openings: {
    word: {
      few: 'Too few games yet',
      noDiff: 'No clear difference yet',
      noExpected: 'Expected score unknown',
      up: 'Works better than expected',
      down: 'Struggling here',
      even: 'As expected',
    },
    lead: 'Openings you played more than 30 times. Your score is compared with what your ratings predict.',
    white: 'As White',
    black: 'As Black',
    empty: 'No opening played more than 30 times yet.',
    legendScore: 'Your score',
    legendExpected: 'Expected from ratings',
    legendRange: 'Range from the number of games',
    row: (n, score, expected) =>
      `${counted(n, 'game')} · score ${share(score)}${expected !== null ? ` · expected ${share(expected)}` : ''}`,
    rangeSpoken: (lo, hi) => `, range ${share(lo)} to ${share(hi)}`,
    names: 'Opening names are the Lichess classification.',
  },

  periods: {
    how: (scope, tc) =>
      `${scope}, compared with all your earlier rated games (${tc} only). The gap to your opponents is shown too, to tell real progress apart from opponents who changed along with you.`,
    partial: 'The comparison over time shows up once all games are read.',
    tooFew: (games, need) =>
      `More games are needed to compare. You have ${counted(games, 'game')}; it starts at ${count(need)}.`,
    fixedTitle: 'Habits you fixed',
    newBadTitle: 'New bad habits',
    noNewBad: 'No new bad habits.',
    noFixed: 'Nothing has clearly improved yet.',
    watchTitle: 'Worth watching',
    chartsTitle: 'Each topic over time',
    chartsNote:
      'Each dot is the numbered period below (mostly the same number of games; the oldest can have a few more). The light band and its edges show the range from the number of games.',
    windowsTitle: 'Periods',
    windowRow: (from, to, rating, n) =>
      `${from}–${to} · ${rating !== null ? `rating about ${Math.round(rating)}` : 'rating —'} · ${counted(n, 'game')}`,
    ratingMoved: (first, last) =>
      `Your rating moved from about ${Math.round(first)} to ${Math.round(last)} over this time, so your opponents changed too.`,
    moreCharts: 'Show more topics',
    lowerBetter: 'lower is better',
    higherBetter: 'higher is better',
    beforeAfter: (before, after, recent) => `before ${before} → ${recent} ${after}`,
    per100After: (v) => v.toFixed(1),
    changeTitle: (scope, title) => `${scope}: ${title}`,
    watchOf: (title) => `maybe ${title}`,
    gapLabel: 'Gap to your opponents: ',
    gapSame: 'same as opponents',
    gapPer100: (abs, more) => `${abs.toFixed(1)} per 100 moves ${more ? 'more' : 'fewer'} than opponents`,
    gapPts: (p, higher, countLike) =>
      `${p} percentage ${p === 1 ? 'point' : 'points'} ${higher ? (countLike ? 'more' : 'higher') : countLike ? 'fewer' : 'lower'} than opponents`,
    context: {
      biggerBetter: 'You improved more than your opponents.',
      biggerWorse: 'You got worse by more than your opponents.',
      slightBetter: 'Your opponents improved too, but you improved a little more.',
      slightWorse: 'Your opponents got worse too, but you got a little worse still.',
      oppBetter:
        'Your opponents improved more than you. The better numbers seem to come mostly from meeting different opponents.',
      oppWorse:
        'Your opponents got worse by more than you. The worse numbers seem to come mostly from meeting different opponents.',
      similar: 'Your opponents changed about as much. It may come from meeting different opponents.',
    },
    trendRow: (from, to, n, rating) =>
      `${from} to ${to}, ${counted(n, 'game')}, rating about ${rating !== null ? Math.round(rating) : '—'}`,
    per100Title: (name) => `${name} (per 100 moves)`,
  },

  charts: {
    empty: 'Nothing to draw yet.',
    caption: (title) => `${title}, by period`,
    period: 'Period',
    value: 'Value',
    range: 'Range',
    me: 'You',
    opp: 'Your opponents',
  },

  deep: {
    leadEmpty:
      'Check your recent games move by move with the engine to see how often you make mistakes, in which phase, and which tactics you miss or run into.',
    leadData: 'Your moves, checked one by one with the engine. The grades are the same as in the review.',
    chooseLabel: 'Games to check',
    choice: (n) => `Last ${count(n)}`,
    choiceFewer: (games) => `only ${count(games)}`,
    quick: 'a few seconds',
    costDone: 'already checked',
    costPending: 'estimating the time',
    costReclassify: (quick) => `regrade without the engine (${quick})`,
    costFew: (searches, quick) => `only ${counted(searches, 'new position')}, then regrade (${quick})`,
    costMany: (searches, quick) => `${counted(searches, 'new position')}, then regrade (${quick})`,
    startDone: 'Already checked',
    startAll: (requested) => `Check the last ${counted(requested, 'game')}`,
    startMore: (requested, todo) => `Check up to the last ${count(requested)} (${count(todo)} more)`,
    startNote:
      'The engine uses a fair amount of your computer. Other pages keep working, and games already checked are kept if you stop.',
    reclassifyNote:
      "These positions were already checked, so the engine isn't needed. Only the grades and tactic names are updated.",
    fewSearchesNote:
      'Most positions were already checked, so the engine runs only briefly. The grades and tactic names are updated.',
    pendingNote: 'Checking games looked at before. The time estimate shows up shortly. You can start now.',
    noEngine: "The engine isn't ready, so this can't start now. Earlier results are still shown.",
    startFailed: "Couldn't start.",
    running: (tc, n) => `Checking your last ${counted(n, `${tc} game`)} with the engine.`,
    otherRunning: (tc) => `A ${tc} deep analysis is running. You can start this one when it finishes or is stopped.`,
    preparing: 'Preparing the selected games.',
    progress: (done, total, skipped) =>
      skipped > 0
        ? `Checked ${count(done)} of ${counted(total, 'new game')} · skipping ${count(skipped)} already checked`
        : `Checked ${count(done)} of ${counted(total, 'game')}`,
    etaSoon: 'almost done',
    etaLeft: (left) => `${left} left`,
    progressAria: 'Deep analysis progress',
    cancel: 'Stop',
    cancelled: (games) =>
      `Stopped. ${counted(games, 'game')} already checked ${plural(games, 'is', 'are')} saved, so starting again only does the rest.`,
    failed: 'The deep analysis stopped partway. Starting again continues with the rest.',
    gamesFailed: (n) => `${counted(n, 'game')} couldn't be read and will be tried next time.`,
    spoken: (quarter) => (quarter > 0 ? `Deep analysis about ${quarter}% done.` : 'Deep analysis started.'),
    spokenDone: 'Deep analysis finished.',
    scope: (games, from, to) => `${counted(games, 'game')} · ${from} to ${to}`,
    loadFailed: "Couldn't load the deep analysis.",
    retry: 'Try again',
    movesJudged: (moves) => `${counted(moves, 'move')} of yours graded`,
    ratesTitle: 'How often you make mistakes',
    rate: {
      inaccuracy: { name: judgement.name.inaccuracy },
      mistake: { name: judgement.name.mistake },
      blunder: { name: judgement.name.blunder },
    },
    rateCount: (k) => `${count(k)}×`,
    phaseTitle: 'Mistakes by phase',
    noMoves: 'no moves',
    clockTitle: 'In time trouble',
    clockLow: 'Low on time',
    clockOk: 'Enough time',
    clockLine: (lowMoves, low, ok) =>
      `With under 10% of your time left, you made mistakes ${low} (over ${counted(lowMoves, 'move')}); with enough time, ${ok}.`,
    clockSame: 'No clear difference in these games.',
    clockMore: 'You made more mistakes when low on time.',
    clockFewer: 'You actually made fewer mistakes when low on time.',
    clockFew: (lowMoves) => `Only ${counted(lowMoves, 'move')} with under 10% of your time left, so no comparison.`,
    clockNone: 'These games have no clock data, so no comparison.',
    sufferedTitle: 'Tactics used against you',
    sufferedLead: (n) => `In ${counted(n, 'move')} graded inaccuracy or worse: what your opponent's best reply aimed at.`,
    missedTitle: 'Tactics you missed',
    missedLead: (n) => `In the same ${counted(n, 'move')}: what the engine's better move aimed at.`,
    noNamed: 'No tactic came up often.',
    motifCount: (k, pct) => `${pct} · ${count(k)}×`,
    rare: (k, kinds) => `Other tactics ${count(k)}× (${counted(kinds, 'kind')})`,
    subtypesLabel: 'Broken down',
    subtypeOther: (n) => `other cases ${count(n)}×`,
    subtypeCount: (name, k) => `${name} ${count(k)}×`,
    examplesLabel: (name) => `${name}: examples`,
    example: (moveLabel, san, label) => `${moveLabel} ${san ?? ''} · ${label}`,
    quietTitle: 'Mistakes without material changing hands',
    quietLine: (k, n, rate) =>
      `Of ${counted(n, 'move')} graded inaccuracy or worse, ${count(k)} (${rate}) were mistakes without a visible tactic or material loss.`,
    quietNote: 'Open an example in the review.',
    subtypes: {
      moved_into_attack: 'Moved onto an attacked square',
      ignored_threat: 'Left an already attacked piece',
      defender_moved_away: 'A defender moved away',
      line_opened: 'Your move opened a line for your opponent',
    },
  },
} satisfies Messages['style']

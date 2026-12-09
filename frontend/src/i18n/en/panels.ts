/** English for the review panels: header, stepping, mistakes, eval bar and graph, moves, variations, facts, chat. */

import type { Messages } from '../schema'
import { board } from './board'
import { format } from './common'
import { capital, count, counted } from './grammar'

type Review = Messages['review']

const SUBJECT = { me: 'You', opponent: 'Your opponent', white: 'White', black: 'Black' } as const

const WHOSE = { me: 'Your', opponent: "Opponent's", white: "White's", black: "Black's" } as const

export const header = {
  opponent: 'Opponent',
  myColor: (color) => `as ${color}`,
} satisfies Review['header']

export const nav = {
  group: 'Step through the game',
  first: 'To the starting position',
  prev: 'Previous move',
  next: 'Next move',
  last: 'To the last move',
  hint: 'Hold to keep stepping. The left and right arrow keys, Home and End work too.',
} satisfies Review['nav']

export const mistakes = {
  prevTitle: (owner) => `Go to ${owner} previous mistake (p)`,
  nextTitle: (owner) => `Go to ${owner} next mistake (n)`,
  prev: 'Previous mistake',
  next: 'Next mistake',
  first: 'First mistake',
} satisfies Review['mistakes']

export const myMoves = {
  judged: (n) => counted(n, 'move'),
} satisfies Review['myMoves']

export const evalBar = {
  mate: (who, n) => `${SUBJECT[who]} can mate in ${n}`,
  score: (pov) => (pov === 'me' ? 'Your eval' : `Eval (${format.color[pov]}'s view)`),
  spoken: (sentence) => `${sentence}. A pawn counts as 1.`,
  notAnalysed: 'Position not analysed yet',
  end: (side, mine) => (mine === null ? format.color[side] : `${mine ? 'You' : 'Opp.'} · ${format.color[side]}`),
  share: (side) => `${format.color[side]}'s share`,
} satisfies Review['evalBar']

export const graph = {
  ahead: { me: 'Better for you', opponent: 'Better for opponent', white: 'Better for White', black: 'Better for Black' },
  noEval: 'No evals yet',
  allEvaluated: 'Every move evaluated',
  someEvaluated: (covered, total) =>
    `${count(covered)} of ${counted(total, 'move')} evaluated · grey dashes are not evaluated yet`,
  slider: 'Pick a move on the eval graph',
  description: (coverage, mine, mineCount, theirs, theirsCount) =>
    `${coverage}. ${counted(mineCount, 'judgement')} on ${mine} moves are filled circles, ` +
    `${counted(theirsCount, 'judgement')} on ${theirs} moves are hollow rings. ` +
    'Click or drag across to go to a move. The left and right arrow keys step one move, Home and End go to the ' +
    'start and the end.',
  moveTitle: (moveNo, side) => `Move ${moveNo}, ${format.color[side]}`,
  score: (owner, score) => `${capital(owner)} eval ${score}`,
  notEvaluated: 'Not evaluated yet',
} satisfies Review['graph']

export const moves = {
  title: 'Moves',
  viewLabel: 'Move list view',
  view: { strip: 'Boards', list: 'List' },
  empty: 'No moves yet.',
  start: 'Start',
  best: (san) => `Best ${san}`,
  range: (lo, hi, total) => `Moves ${lo}–${hi} of ${total}`,
  fromMove: (from, total) => `From move ${from} · ${counted(total, 'move')}`,
  myColor: (color) => `You: ${color}`,
  notMine: "Not your game · White's view",
  piece: (side, piece) => `${format.color[side]} ${board.piece[piece]}`,
  caption: 'Move list. Press a move to go there; pointing at the next move shows an arrow on the board.',
} satisfies Review['moves']

export const variations = {
  title: 'Variations',
  empty: 'Try another move on the board and its line collects here. The game record does not change.',
  at: (at) => (at ? `After ${at}` : 'From the start'),
  name: (at, san) => (at ? `${san} after ${at}` : `${san} from the start`),
  chip: 'Instead',
  drop: 'Delete',
  dropName: (name) => `Delete ${name}`,
  dropTitle: 'Delete this variation',
  confirmLabel: (name) => `Confirm deleting ${name}`,
  confirmText: 'Delete this variation?',
  keep: 'Keep',
  move: (label) => `Variation move ${label}`,
  more: (n, shown) => `${counted(n, 'variation')} here. Showing ${shown}.`,
} satisfies Review['variations']

export const facts = {
  summaryTitle: 'This move in brief',
  pending: 'Working out the facts…',
  title: 'Facts',
  devBudget: (budget) => `Budget ${budget}`,
  nothingMore: 'Nothing more to show here.',
  details: 'Details',
  lines: (n) => counted(n, 'line'),
  notComputedTitle: 'Not computed yet (dev only)',
  notComputedNote: { lead: 'The items below ', strong: 'are not absent.', rest: ' They were only not computed in this budget.' },
  notComputed: {
    principles: 'Principle judgement',
    notes: 'Concept notes',
    'context.structure_types': 'Pawn structure type',
    'context.opening.wikibooks_key': 'Opening book key',
    'tactics.pins': 'Pins',
    'tactics.forks_available': 'Available forks',
    'tactics.mate_threats': 'Mate threats',
    'tactics.refutation': 'Refuting tactic',
    'tactics.missed': 'Missed tactic',
    'depth_width.detected_at_depth': 'How many moves ahead it shows',
    'features.after_best_line.advanced': 'Advanced features after the best line',
    'features.after_played_line.advanced': 'Advanced features after the played line',
    'features.after_best_line': 'Position after the best line',
    'features.after_played_line': 'Position after the played line',
    'features.delta': 'Best vs played difference',
    'engine.judgement': 'Judgement',
    'threats.before_my_move': 'Threats before the move',
    'threats.after_best': 'Threats after the best move',
    'threats.after_played': 'Threats after the move played',
  },
  kind: {
    judgement: 'Judgement',
    best: 'Best',
    alternatives: 'Alternatives',
    threat: 'Threat',
    threat_prevented: 'Threat stopped',
    threat_allowed: 'Threat allowed',
    threat_after: 'Threat next',
    threat_defused: 'Threat defused',
    hanging: 'Hanging piece',
    pin: 'Pin',
    mate_threat: 'Mate',
    // Feature lines describe the position before the move (`features.now`); the tag tells them from after-move facts.
    feature: 'Before',
    delta: 'Difference',
    plan: 'Plan',
    width: 'Choices',
  },
  hoverNote:
    'Pointing at this shows its squares and moves on the board. For a move before this one, the board briefly ' +
    'switches to the position before the move.',
  positionalHoverNote: 'Pointing at this marks the weakness or key square on the board.',
  evidence: 'Evidence',
  motifs: 'Tactics',
  positional: 'Weaknesses and key squares',
  noteRef: (n) => `Note ${n}`,
  notJudged: 'Not judged yet',
  engineBest: "Engine's best move",
  sameAsBest: 'As good as the best move',
  theirDrop: (drop, who) => `${WHOSE[who]} ${drop}`,
  scoreBefore: (scoreName) => `${scoreName} before the move`,
  scoreAfter: 'after the move',
  scoreTrail: (scoreName) => `${scoreName} · before → after`,
  bestLine: (kind, who) => {
    if (kind === 'top') return who === 'me' ? "Engine's top line" : `${WHOSE[who]} top engine line`
    if (kind === 'instead') return 'Best line to play instead'
    return who === 'me' ? 'Best line' : `${WHOSE[who]} best line`
  },
  bestLabel: (top, who) =>
    top ? (who === 'me' ? 'Engine top' : `${WHOSE[who]} engine top`) : who === 'me' ? 'Best' : `${WHOSE[who]} best`,
  fallback: {
    judged: (mine, san, label, score) =>
      `${mine ? 'You' : 'Your opponent'} played ${san} — ${label}. ${mine ? 'Your' : "Opponent's"} eval ${score}.`,
    unjudged: (mine, san) => `${mine ? 'You' : 'Your opponent'} played ${san}. No judgement yet.`,
    best: (mine, san, score) => `Best is ${san}. ${mine ? 'Your' : "Opponent's"} eval ${score}.`,
    threat: (mine, moves) => `${mine ? 'Your opponent threatens' : 'You threaten'}: ${moves}.`,
    hanging: (square) => `The piece on ${square} is attacked and not defended.`,
  },
} satisfies Review['facts']

export const chat = {
  hint: 'Answers only when you ask',
  status: { answering: 'The coach is answering…', thinking: 'The coach is thinking…', asking: 'Asking the coach…' },
  empty: 'Ask about this move. Press a question below or type your own.',
  emptyNote: 'The coach answers only after you send. Judgements and facts are all shown without it.',
  log: 'Conversation with the coach',
  summary: 'Summary',
  summaryNote: 'Made right away from the engine analysis',
  devFirstToken: (time) => `First token ${time}`,
  devTotal: (time) => `Total ${time}`,
  retry: 'Send again',
  lost: 'The connection dropped.',
  openFailed: 'Could not open the conversation.',
  kept: (error) => `${error} The answer so far is kept.`,
  otherMove: 'Getting an answer about another move. You can ask here when it is done.',
  questions: { why: 'Why was it bad?', best: 'What should I have played?', threat: "What is my opponent's idea?" },
  questionsLabel: 'Common questions',
  inputLabel: 'Your question for the coach',
  placeholder: 'Ask about this move',
  send: 'Send',
  wait: {
    thinking: 'The coach is thinking',
    asking: 'Asking the coach',
    usual: 'Usually takes 10–60 s',
    overdue: (seconds) => `${seconds} s so far`,
    devChars: (n) => `${count(n)} chars`,
    devChunks: (n) => counted(n, 'chunk'),
    devExpected: (time) => `expected ${time}`,
    devLast: (time) => `last ${time}`,
  },
  check: {
    ok: '✓ Checked',
    issues: (n) => `! ${counted(n, 'point')} to check`,
    issuesHeading: 'These parts need checking',
  },
  playSan: (san) => `Play ${san} on the board`,
  playPending: 'You can play it on the board once the answer is checked',
} satisfies Review['chat']

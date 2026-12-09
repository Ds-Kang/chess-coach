/** English for board pictures: arrow labels, the screen-reader summary, line strips and promotion. */

import type { Messages } from '../schema'
import { capital, counted } from './grammar'

const piece = {
  p: 'pawn',
  n: 'knight',
  b: 'bishop',
  r: 'rook',
  q: 'queen',
  k: 'king',
} satisfies Messages['board']['piece']

export const board = {
  piece,
  fromTo: (from, to) => `${from} to ${to}`,
  label: {
    played: (mine) => (mine ? 'Your move' : "Opponent's move"),
    best: (mine) => (mine ? 'Best' : "Opponent's best"),
    bestIsPlayed: (best) => `${best} = move played`,
    equal: (mine) => (mine ? 'As good as best' : "As good as the opponent's best"),
    next: (mine) => (mine ? 'Your next move' : "Opponent's next move"),
    nextPlayed: (mine) => (mine ? 'Your next move in the game' : "Opponent's next move in the game"),
    alt: 'Another good move',
    similar: 'Close to best',
    counterfactual: 'If played instead',
    threat: (mine) => (mine ? 'Your threat' : "Opponent's threat"),
    plan: (mine) => (mine ? 'Plan' : "Opponent's plan"),
    // `name` is the server's motif name, written for sentences ("fork"); a label starts with a capital.
    motif: (name, mine) => `${capital(name)} · ${mine ? 'your move' : "opponent's move"}`,
    openFile: 'Line to the king',
    hoveredSquare: 'Highlighted square',
  },
  summary: {
    arrow: (ghost, label, fromTo, san) => `${ghost ? 'Faint arrow' : 'Arrow'} ${label}: ${fromTo}${san ? ` (${san})` : ''}`,
    path: (label, squares) => `${label} path ${squares}`,
    lastMove: (squares) => `Last move ${squares}`,
    badge: (square, label) => `Judgement on ${square}: ${label}`,
    dropped: (n) => `${counted(n, 'arrow')} not shown`,
    empty: 'Nothing marked on the board.',
    playback: 'Playing the line.',
    positional: 'Highlighted weakness or key square.',
    hoveredBefore: 'Highlighted move — position before the move.',
    hovered: 'Highlighted move.',
    step: (step, total, fromBefore) =>
      `Line step ${step}/${total}${fromBefore ? ' (from the position before the move)' : ''}.`,
    before: 'Position before the move.',
  },
  line: {
    label: 'Line',
    none: (label) => `${label}: none`,
    empty: 'No line to show.',
    more: (n) => counted(n, 'more step'),
    play: 'Play',
    stop: 'Stop',
    playing: (step, total) => `Playing on the main board ${step}/${total}`,
    playOn: (n) => `Play ${counted(n, 'step')} on the main board`,
  },
  mini: {
    arrowScene: (fromTo) => `Move from ${fromTo}`,
    board: 'Chess board',
  },
  promotion: {
    dialog: (fromTo) => `Choose a promotion piece for ${fromTo}`,
    cancel: 'Cancel promotion',
    to: (p) => `Promote to ${piece[p] ?? p}`,
  },
} satisfies Messages['board']

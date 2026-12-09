/**
 * English judgement names and board-mark names (the keys of `shared/viz_palette.json`). The judgement words are the
 * backend's `locales/en/core.LABEL_EN` and `BOOK_LABEL_EN`, capitalised (`tests/test_shared_parity.py`).
 */

import type { Messages } from '../schema'

export const judgement = {
  name: {
    best: 'Best',
    ok: 'Decent move',
    book: 'Book move',
    inaccuracy: 'Inaccuracy',
    mistake: 'Mistake',
    blunder: 'Blunder',
    unjudged: 'Not judged',
  },
  bookBadge: 'Bk',
} satisfies Messages['judgement']

export const palette = {
  arrow: {
    best: judgement.name.best,
    played: 'Move played',
    alt: judgement.name.ok,
    threat: 'Threat',
    plan: 'Plan',
    break: 'Pawn break',
    pin: 'Pin',
    counterfactual: 'Instead',
  },
  square: {
    last_move: 'Last move',
    worst_piece: 'Worst piece',
    hanging: 'Hanging piece',
    open_file: 'Open file',
    selected: 'Selected square',
    legal_target: 'Legal move',
    motif_piece: 'Attacking piece',
    motif_target: 'Targeted piece',
    weak_point: 'Weakness',
    key_square: 'Key square',
    passed_path: 'Passed pawn path',
  },
  legend: {
    mine: 'Good moves for you',
    opponent: "Opponent's moves · threats",
    played: 'Move played',
  },
} satisfies Messages['palette']

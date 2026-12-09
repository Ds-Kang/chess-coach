/** Korean for board pictures: arrow labels, the screen-reader summary, line strips and promotion. */

import type { DeepPartial, Messages } from '../schema'
import { withRo } from './grammar'

const piece = { p: '폰', n: '나이트', b: '비숍', r: '룩', q: '퀸', k: '킹' } satisfies DeepPartial<Messages['board']['piece']>

export const board = {
  piece,
  fromTo: (from, to) => `${from}에서 ${withRo(to)}`,
  label: {
    played: (mine) => (mine ? '내 수' : '상대 수'),
    best: (mine) => (mine ? '최선' : '상대 최선'),
    bestIsPlayed: (best) => `${best} = 둔 수`,
    equal: (mine) => (mine ? '최선과 차이 없는 수' : '상대 최선과 차이 없는 수'),
    next: (mine) => (mine ? '내 다음 수' : '상대 다음 수'),
    nextPlayed: (mine) => (mine ? '내가 다음에 둔 수' : '상대가 다음에 둔 수'),
    alt: '괜찮은 다른 수',
    similar: '최선과 비슷한 수',
    counterfactual: '대신 둔다면',
    threat: (mine) => (mine ? '내 위협' : '상대 위협'),
    plan: (mine) => (mine ? '계획' : '상대 계획'),
    // The side goes on the move, not the name ("opponent's pinned piece" reads the wrong way round).
    motif: (name, mine) => `${name} · ${mine ? '내 수' : '상대 수'}`,
    openFile: '킹으로 가는 줄',
    hoveredSquare: '가리킨 칸',
  },
  summary: {
    arrow: (ghost, label, fromTo, san) => `${ghost ? '흐린 화살표' : '화살표'} ${label}: ${fromTo}${san ? ` (${san})` : ''}`,
    path: (label, squares) => `${label} 경로 ${squares}`,
    lastMove: (squares) => `직전 수 ${squares}`,
    badge: (square, label) => `${square} 판정 ${label}`,
    dropped: (n) => `화살표 ${n}개 생략`,
    empty: '표시할 것이 없는 보드.',
    playback: '수순 재생 중.',
    positional: '가리킨 약점·요충지.',
    hoveredBefore: '가리킨 수 — 두기 전 포지션.',
    hovered: '가리킨 수.',
    step: (step, total, fromBefore) => `수순 ${step}/${total}단계${fromBefore ? ' (두기 전에서 시작)' : ''}.`,
    before: '두기 전 포지션.',
  },
  line: {
    label: '수순',
    none: (label) => `${label} 없음`,
    empty: '보여 줄 수순이 없어요.',
    more: (n) => `이후 ${n}단계 더`,
    play: '재생',
    stop: '정지',
    playing: (step, total) => `메인 보드에서 재생 중 ${step}/${total}`,
    playOn: (n) => `메인 보드에서 ${n}단계 재생`,
  },
  mini: {
    arrowScene: (fromTo) => `${fromTo} 두는 장면`,
    board: '체스 보드',
  },
  promotion: {
    dialog: (fromTo) => `${fromTo} 승격할 기물 고르기`,
    cancel: '승격 취소',
    to: (p) => `${withRo(piece[p] ?? p)} 승격`,
  },
} satisfies DeepPartial<Messages['board']>

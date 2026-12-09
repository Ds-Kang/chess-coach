/** Korean for the review panels: header, stepping, mistakes, eval bar and graph, moves, variations, facts, chat. */

import type { DeepPartial, Messages } from '../schema'
import { board } from './board'
import { format } from './common'
import { count } from './grammar'

type Review = Messages['review']

// 백 and 흑 end in a consonant, so they take the subject particle "이".
const SUBJECT = { me: '내가', opponent: '상대가', white: '백이', black: '흑이' } as const

const WHOSE = { me: '내', opponent: '상대의', white: '백의', black: '흑의' } as const

export const header = {
  opponent: '상대',
  myColor: (color) => `내 색 ${color}`,
} satisfies DeepPartial<Review['header']>

export const nav = {
  group: '게임 수 넘기기',
  first: '처음 포지션으로',
  prev: '이전 수',
  next: '다음 수',
  last: '마지막 수로',
  hint: '누르고 있으면 계속 넘어가요. 키보드 왼쪽·오른쪽 화살표, Home·End 로도 넘겨요.',
} satisfies DeepPartial<Review['nav']>

export const mistakes = {
  prevTitle: (owner) => `이전 ${owner} 실수로 가요 (p)`,
  nextTitle: (owner) => `다음 ${owner} 실수로 가요 (n)`,
  prev: '이전 실수',
  next: '다음 실수',
  first: '첫 실수로',
} satisfies DeepPartial<Review['mistakes']>

export const myMoves = {
  judged: (n) => `${n}수`,
} satisfies DeepPartial<Review['myMoves']>

export const evalBar = {
  mate: (who, n) => `${SUBJECT[who]} ${n}수 안에 메이트할 수 있어요`,
  score: (pov) => (pov === 'me' ? '내 평가' : `${format.color[pov]} 기준 평가`),
  spoken: (sentence) => `${sentence}. 폰 하나를 1로 센 점수예요.`,
  notAnalysed: '아직 분석하지 않은 포지션',
  end: (side, mine) => (mine === null ? format.color[side] : `${mine ? '나' : '상대'}·${format.color[side]}`),
  share: (side) => `${format.color[side]} 몫`,
} satisfies DeepPartial<Review['evalBar']>

export const graph = {
  ahead: { me: '내가 유리', opponent: '상대가 유리', white: '백이 유리', black: '흑이 유리' },
  noEval: '아직 평가가 없어요',
  allEvaluated: '전 구간 평가했어요',
  someEvaluated: (covered, total) =>
    `${total}수 중 ${covered}수를 평가했어요 · 회색 점선은 아직 평가하지 않은 구간이에요`,
  slider: '평가 그래프에서 수 고르기',
  description: (coverage, mine, mineCount, theirs, theirsCount) =>
    `${coverage}. ${mine} 수 판정 ${mineCount}개는 채운 원, ${theirs} 수 판정 ${theirsCount}개는 속 빈 고리예요. ` +
    '누르거나 가로로 끌면 그 수로 가요. 왼쪽·오른쪽 화살표로 한 수씩, Home·End 로 처음과 끝으로 가요.',
  moveTitle: (moveNo, side) => `${moveNo}수 ${format.color[side]}`,
  score: (owner, score) => `${owner} 평가 ${score}`,
  notEvaluated: '아직 평가 전',
} satisfies DeepPartial<Review['graph']>

export const moves = {
  title: '기보',
  viewLabel: '기보 보기',
  view: { strip: '그림', list: '목록' },
  empty: '아직 둔 수가 없어요.',
  start: '시작',
  best: (san) => `최선 ${san}`,
  range: (lo, hi, total) => `${lo}~${hi}수 / 전체 ${total}수`,
  fromMove: (from, total) => `${from}수부터 · 전체 ${total}수`,
  myColor: (color) => `내 색: ${color}`,
  notMine: '내 게임 아님 · 백 기준',
  piece: (side, piece) => `${format.color[side]} ${board.piece[piece]}`,
  caption: '수 목록. 수를 누르면 그 자리로 가고, 바로 다음 수를 가리키면 보드에 화살표가 떠요.',
} satisfies DeepPartial<Review['moves']>

export const variations = {
  title: '대신 둔 수',
  empty: '보드에서 다른 수를 둬 보면 여기에 변화 수순이 쌓여요. 게임 기보는 바뀌지 않아요.',
  at: (at) => `${at ?? '시작'} 자리에서`,
  name: (at, san) => `${at ?? '시작'} 자리의 대신 ${san}`,
  chip: '대신',
  drop: '지우기',
  dropName: (name) => `${name} 지우기`,
  dropTitle: '이 변화를 지워요',
  confirmLabel: (name) => `${name} 지우기 확인`,
  confirmText: '이 변화를 지울까요?',
  keep: '그만두기',
  move: (label) => `대신 둔 수 ${label}`,
  more: (n, shown) => `이 자리에 변화가 ${n}개 있어요. ${shown}개만 보여 줘요.`,
} satisfies DeepPartial<Review['variations']>

export const facts = {
  summaryTitle: '이 수 요약',
  pending: '사실을 계산하는 중…',
  title: '사실',
  devBudget: (budget) => `예산 ${budget}`,
  nothingMore: '여기서 더 볼 내용은 없어요.',
  details: '자세히',
  lines: (n) => `${n}줄`,
  notComputedTitle: '아직 계산하지 않음 (개발용)',
  notComputedNote: { lead: '아래 항목은 ', strong: '없다는 뜻이 아니에요.', rest: ' 이번 범위에서 계산하지 않았을 뿐이에요.' },
  notComputed: {
    principles: '기본기 원칙 판정',
    notes: '개념 노트',
    'context.structure_types': '폰 구조 분류',
    'context.opening.wikibooks_key': '오프닝 교과서 키',
    'tactics.pins': '핀',
    'tactics.forks_available': '가능한 포크',
    'tactics.mate_threats': '메이트 위협',
    'tactics.refutation': '반박 전술',
    'tactics.missed': '놓친 전술',
    'depth_width.detected_at_depth': '몇 수 앞에서 보이는지',
    'features.after_best_line.advanced': '최선 수순 뒤 고급 지표',
    'features.after_played_line.advanced': '둔 수 수순 뒤 고급 지표',
    'features.after_best_line': '최선 수순 뒤 포지션',
    'features.after_played_line': '둔 수 수순 뒤 포지션',
    'features.delta': '최선/둔 수 차이',
    'engine.judgement': '판정',
    'threats.before_my_move': '두기 전 위협',
    'threats.after_best': '최선수 뒤 위협',
    'threats.after_played': '둔 수 뒤 위협',
  },
  kind: {
    judgement: '판정',
    best: '최선',
    alternatives: '대안',
    threat: '위협',
    threat_prevented: '막은 위협',
    threat_allowed: '허용한 위협',
    threat_after: '이후 위협',
    threat_defused: '힘 빠진 위협',
    hanging: '걸린 기물',
    pin: '핀',
    mate_threat: '메이트',
    // Feature lines describe the position before the move (`features.now`); the tag tells them from after-move facts.
    feature: '두기 전',
    delta: '차이',
    plan: '계획',
    width: '선택지',
  },
  hoverNote:
    '가리키면 보드에 이 줄의 칸과 수를 보여 줘요. 이 수를 두기 전의 수라면 보드가 잠깐 두기 전 포지션으로 바뀌어요.',
  positionalHoverNote: '가리키면 보드에 이 약점·요충지를 표시해요.',
  evidence: '근거',
  motifs: '전술',
  positional: '약점·요충지',
  noteRef: (n) => `주석 ${n}`,
  notJudged: '판정 전',
  engineBest: '엔진 최선수',
  sameAsBest: '최선수와 차이 없음',
  theirDrop: (drop, who) => `${who === 'opponent' ? '상대' : who === 'me' ? '내' : format.color[who]} ${drop}`,
  scoreBefore: (scoreName) => `${scoreName} 두기 전`,
  scoreAfter: '둔 뒤',
  scoreTrail: (scoreName) => `${scoreName} · 두기 전 → 둔 뒤`,
  bestLine: (kind, who) => {
    if (kind === 'top') return who === 'me' ? '엔진 1순위 수순' : `${WHOSE[who]} 엔진 1순위 수순`
    if (kind === 'instead') return '대신 둘 최선 수순'
    return who === 'me' ? '최선 수순' : `${WHOSE[who]} 최선 수순`
  },
  bestLabel: (top, who) =>
    top ? (who === 'me' ? '엔진 1순위' : `${WHOSE[who]} 엔진 1순위`) : who === 'me' ? '최선' : `${WHOSE[who]} 최선`,
  fallback: {
    judged: (mine, san, label, score) =>
      `${mine ? '내가' : '상대가'} 둔 수 ${san} — ${label}. ${mine ? '내' : '상대'} 평가 ${score}.`,
    unjudged: (mine, san) => `${mine ? '내가' : '상대가'} 둔 수: ${san}. 판정은 아직 없어요.`,
    best: (mine, san, score) => `최선은 ${san}. ${mine ? '내' : '상대'} 평가 ${score}.`,
    threat: (mine, moves) => `${mine ? '상대가' : '내가'} 노리는 수: ${moves}.`,
    hanging: (square) => `${square}의 기물이 지켜 주는 기물 없이 공격받고 있어요.`,
  },
} satisfies DeepPartial<Review['facts']>

export const chat = {
  hint: '질문할 때만 답해요',
  status: { answering: '코치가 답하는 중…', thinking: '코치가 생각하는 중…', asking: '코치에게 물어보는 중…' },
  empty: '이 수에 대해 물어보세요. 아래 질문을 누르거나 직접 적어도 돼요.',
  emptyNote: '보내기 전에는 코치가 답하지 않아요. 판정과 사실은 코치 없이도 다 보여요.',
  log: '코치와의 대화',
  summary: '요약',
  summaryNote: '엔진 분석만으로 바로 만든 답이에요',
  devFirstToken: (time) => `첫 토큰 ${time}`,
  devTotal: (time) => `전체 ${time}`,
  retry: '다시 보내기',
  lost: '연결이 끊겼어요.',
  openFailed: '대화를 열지 못했어요.',
  kept: (error) => `${error} 여기까지 온 답은 그대로 남겨 뒀어요.`,
  otherMove: '다른 수에 대한 답을 받는 중이에요. 끝나면 여기서도 물어볼 수 있어요.',
  questions: { why: '왜 나빴어요?', best: '뭘 뒀어야 했어요?', threat: '상대 노림수는?' },
  questionsLabel: '자주 묻는 질문',
  inputLabel: '코치에게 물어볼 말',
  placeholder: '이 수에 대해 물어보세요',
  send: '보내기',
  wait: {
    thinking: '코치가 생각하는 중이에요',
    asking: '코치에게 물어보는 중이에요',
    usual: '보통 10–60초 걸려요',
    overdue: (seconds) => `${seconds}초째`,
    devChars: (n) => `${count(n)}자`,
    devChunks: (n) => `조각 ${n}개`,
    devExpected: (time) => `예상 ${time}`,
    devLast: (time) => `직전 ${time}`,
  },
  check: {
    ok: '✓ 확인했어요',
    issues: (n) => `! 검증 ${n}건`,
    issuesHeading: '확인이 필요한 부분이에요',
  },
  playSan: (san) => `보드에서 ${san} 둬 보기`,
  playPending: '답 확인이 끝나면 보드에서 둬 볼 수 있어요',
} satisfies DeepPartial<Review['chat']>

/** Korean for the review page parts that read the packs. */

import type { DeepPartial, Messages } from '../schema'
import { board } from './board'
import { format } from './common'
import { chat, evalBar, facts, graph, header, mistakes, moves, myMoves, nav, variations } from './panels'

export const review = {
  rejudge: {
    label: '다른 엔진의 판정',
    question: (engine, partial) => {
      const which = engine ? `다른 엔진(${engine})` : '다른 엔진'
      const subject = partial ? '이 게임의 일부 수는' : '이 게임은'
      return `${subject} ${which}으로 판정했어요. 지금 엔진으로 다시 판정할까요?`
    },
    engineIds: (judgedBy, running) => `판정한 엔진 ${judgedBy} · 지금 엔진 ${running}`,
    accept: '다시 판정',
    decline: '그대로 보기',
    starting: '시작하는 중…',
    running: '지금 엔진으로 다시 판정하고 있어요. 진행률은 평가 그래프 위에서 볼 수 있어요.',
    startFailed: '다시 판정을 시작하지 못했어요. 잠시 뒤에 다시 눌러 주세요.',
    declineFailed: '선택을 저장하지 못했어요. 다음에 이 게임을 열면 다시 물어볼 수 있어요.',
  },
  analysis: {
    states: { queued: '분석을 기다리고 있어요…', running: '이 판을 분석하고 있어요…' },
    progressLabel: '분석 진행률',
    unit: '포지션',
    streamLost: '진행률 연결이 끊겼어요. 다시 연결하는 중이에요.',
    streamLostRepeatedly: '진행률 연결이 여러 번 끊겼어요. 새로 고치면 다시 연결돼요.',
    startFailed: '분석을 시작하지 못했어요.',
    slowPosition: (waited, typical) =>
      `마지막 포지션이 끝나고 ${waited}째 다음 포지션을 계산하고 있어요 ` +
      `(보통 ${typical}마다 하나씩 끝나요). 계산이 오래 걸리는 포지션이에요. 멈춘 게 아니에요.`,
    devTypicalGap: (gap, samples) => `포지션 하나가 보통 ${gap}마다 끝나요 (실측 ${samples}개, 개발용)`,
    devBudget: (seconds) => `한 판 목표 ${seconds}초 · 엔진 4개 (개발용)`,
    failed: '분석이 실패했어요.',
    lead: {
      stalled: '분석이 중간에 멈췄어요.',
      cancelled: '분석이 멈췄어요.',
      none: '아직 이 판을 분석하지 않았어요.',
    },
    fills: (graphFilled) => `분석하면 ${graphFilled ? '실수 표시가' : '평가 그래프와 실수 표시가'} 채워져요.`,
    start: '분석하기',
    resume: '이어서 분석하기',
    retry: '다시 시작',
  },
  format: {
    seconds: (value) => `${value}초`,
    minutes: (minutes, seconds) => (seconds === 0 ? `${minutes}분` : `${minutes}분 ${seconds}초`),
    etaAboutSeconds: (s) => `약 ${s}초`,
    etaSecondsRange: (lo, hi) => `${lo}~${hi}초`,
    etaWithinMinutes: (min) => `${min}분 안에`,
    etaAboutMinutes: (min) => `약 ${min}분`,
    etaMinutesRange: (lo, hi) => `약 ${lo}~${hi}분`,
    // As the backend's ko pack (`locales/ko/core`).
    drop: (pawns) => `${pawns}점 하락`,
    noDrop: '하락 없음',
    materialEven: '같음',
    moves: '수',
  },
  material: {
    title: '물량',
    who: { me: '나', opponent: '상대', white: '백', black: '흑' },
    basis: (afterMove, mine, settled) =>
      `(${settled ? '주고받은 뒤 · ' : afterMove ? '둔 뒤 · ' : ''}${mine ? '내' : '백'} 기준)`,
    pieces: (piece, n) => `${board.piece[piece]} ${n}개`,
    list: (items) => items.join(', '),
    trade: (who, mine, theirs) => {
      // 백 and 흑 take "이"; phrases end in "개", so the object particle is always "를".
      const me = who === 'me' ? '내가' : who === 'white' ? '백이' : '흑이'
      const them = who === 'me' ? '상대가' : who === 'white' ? '흑이' : '백이'
      if (mine && theirs) return `${me} ${mine}를 더 가졌고 ${them} ${theirs}를 더 가졌어요`
      if (mine) return `${me} ${mine}를 더 가졌어요`
      if (theirs) return `${them} ${theirs}를 더 가졌어요`
      return '기물이 서로 같아요'
    },
  },
  owner: { me: '내', opponent: '상대', white: '백의', black: '흑의' },
  theirMove: (owner) => `${owner} 수`,
  ownerMoves: (owner) => `${owner} 수`,
  drawCap: (who, rule) => {
    const subject = { me: '내가', opponent: '상대가', white: '백이', black: '흑이' }[who]
    const how = rule === 'fifty' ? '50수 규칙으로' : '반복으로'
    return `${subject} ${how} 비길 수 있는 자리예요`
  },
  eta: {
    finishing: '마무리 중…',
    measuring: '남은 시간 재는 중…',
    calculating: (remaining) => `${remaining}개 남았어요 · 계산 중이에요`,
    underOneSecond: '남은 시간 1초 안에',
    left: (eta) => `남은 시간 ${eta}`,
  },
  page: {
    docTitle: '복기',
    loadFailed: '게임을 열지 못했어요',
    loading: '게임을 불러오는 중…',
    variation: '대신 둔 수',
    inGame: '게임에서는',
    startPosition: '시작 포지션',
    backToGame: '게임으로 돌아가기',
    graphTitle: '평가 그래프',
    graphHint: '누르거나 끌면 그 수로',
    scoreScale: '평가는 폰 1 · 나이트·비숍 3 · 룩 5 · 퀸 9 기준 점수예요.',
    scoreSign: (myColorKnown) => (myColorKnown ? '+면 내가, −면 상대가 앞서요.' : '+면 백이, −면 흑이 앞서요.'),
    flip: '보드 뒤집기 (f)',
    retryAnalysis: '다시 분석',
    coach: '코치',
    tabsLabel: '패널 선택',
    tabs: { facts: '자세히', moves: '기보', chat: '코치' },
    analysisLost: '분석 연결이 끊겼어요.',
  },
  stepper: {
    lineEnd: '수순 끝이에요',
    viewLabel: '보드 보기',
    view: { before: '두기 전', after: '둔 뒤' },
    stepsLabel: '설명하는 수순 단계',
    line: '수순',
    back: '수순 한 단계 뒤로',
    forward: '수순 한 단계 앞으로',
    viewNote: {
      before: '이 수를 두기 전 포지션이에요. 대신 둘 수와 실제로 둔 수를 같이 봐요.',
      after: '이 수를 둔 뒤 포지션이에요.',
    },
  },
  settings: {
    title: '보드 설정',
    arrows: '화살표',
    evals: '평가 숫자',
  },
  evalStatus: {
    eval: (myColorKnown) => (myColorKnown ? '내 평가' : '백 기준 평가'),
    notYet: '분석 전',
    notAnalyzable: '분석 불가',
  },
  instant: {
    notAnalyzable: '표준 체스가 아닌 게임(체스960 등)이라 엔진 분석·판정·코치를 쓸 수 없어요. 기보만 볼 수 있어요.',
    label: '이 포지션',
    lastMove: '직전 수',
    check: '체크',
    mate: '체크메이트',
    clock: '남은 시간',
    spent: (time) => `(이 수에 ${time})`,
    spentShort: (time) => `(${time})`,
  },
  feedback: {
    gameOver: '게임이 끝난 포지션이라 더 둘 수 없어요.',
    ruleInCheck: '그 수는 둘 수 없어요. 지금 체크라 킹부터 지켜야 해요.',
    rule: '그 수는 규칙상 둘 수 없어요.',
    turn: (side) => `지금은 ${format.color[side]} 차례예요.`,
    otherOnAfter: (other) => `${format.color[other]} 수는 [둔 뒤] 보드에서 둬 보세요.`,
    notBeforeEither: '그 수는 이 수를 두기 전 포지션에서도 둘 수 없어요.',
    tryBefore: '[두기 전]을 눌러 이 수를 두기 전 포지션에서 둬 보세요.',
    stuckCheck: '지금 체크라 이 기물은 둘 곳이 없어요. 킹을 지키는 수부터 둬야 해요.',
    stuckPin: '이 기물은 움직이면 킹이 공격받아서 둘 곳이 없어요.',
    branched: (played, game) => {
      const base = `이 수를 두기 전 포지션에서 둬 봤어요: ${played}`
      return game ? `${base} (게임에서는 ${game})` : base
    },
  },
  legend: {
    showGhosts: '흐린 화살표 보기',
    ghostNote: '흐린 화살표는 다음에 올 수 있는 위협과 괜찮은 다른 수예요. 두기 전 보기에서 실제로 둔 수(회색)는 늘 보여요.',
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
} satisfies DeepPartial<Messages['review']>

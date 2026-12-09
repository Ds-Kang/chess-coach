/**
 * Korean for the playstyle page. Which sentence is said when (verdicts, thresholds, order) is `lib/styleCopy.ts`'s
 * job; this file only words it.
 *
 * Voice
 * - 해요체 and plain words, for an amateur player who reads game records poorly.
 * - The yardstick is the opponents in the same games (matchmaking pairs similar ratings), called "또래 상대" (peers).
 * - "Strength" and "weakness" only when the server gave a verdict (`verdict`). A visible gap without one is called
 *   small, honestly (|z| >= 1.96 but under the 25% threshold).
 * - No win probability. The score is the real result: a win counts 1, a draw 0.5.
 * - Results only: never how a count or a verdict was made (rules, thresholds, chance).
 */

import type { DeepPartial, Messages } from '../schema'
import {
  copula,
  count,
  duration,
  month,
  monthShort,
  per100,
  pts,
  ptsRange,
  range,
  share,
  subjectParticle,
  topicParticle,
  withRo,
} from './grammar'
import { judgement } from './palette'

/** 0.02 -> '2%p' (unsigned). */
function absPts(value: number): string {
  return `${Math.abs(Math.round(value * 100))}%p`
}

/** Score minus rating expectation -> '레이팅 기대보다 2%p 낮았' / '레이팅 기대와 거의 같았' (callers append '고' or '어요'). */
function vsExpected(mean: number): string {
  if (Math.round(mean * 100) === 0) return '레이팅 기대와 거의 같았'
  return `레이팅 기대보다 ${absPts(mean)} ${mean < 0 ? '낮았' : '높았'}`
}

const side = (color: 'white' | 'black' | null) => (color === 'black' ? '흑' : '백')

const TONE = { strength: '잘하고 있어요', weakness: '다듬을 점', slight: '차이가 작아요', same: '또래와 비슷해요' }

const SUBTYPE_LABEL = {
  moved_into_attack: '옮긴 칸이 공격받던 경우',
  ignored_threat: '상대 위협을 놓친 경우',
  other: '그 밖의 경우',
}

export const style = {
  num: {
    share,
    underOne: '1% 미만',
    percent: (p) => `${p}%`,
    per100,
    seconds: (v) => `${v.toFixed(1)}초`,
    games: (n) => `${count(n)}판`,
    ratingApprox: (r) => `약 ${Math.round(r)}`,
    duration,
    month,
    monthShort,
    range,
  },

  sections: {
    highlights: '한눈에',
    time: '시간 관리',
    tactics: '전술 실수',
    deep: '엔진으로 더 깊게 보기',
    puzzles: '내 게임 속 1수 메이트',
    conversion: '마무리',
    habits: '습관',
    openings: '오프닝',
    periods: '기간별 변화',
  },

  metrics: {
    timeout_loss: {
      name: '시간패',
      what: '전체 판 중 시간이 다 돼서 진 판의 비율이에요.',
      more: '많아요',
      less: '적어요',
      weakness: { title: '시간패가 많아요', sentence: '시간이 다 돼서 지는 판이 또래 상대보다 많아요.' },
      strength: { title: '시간패가 적어요', sentence: '시간이 다 돼서 지는 판이 또래 상대보다 적어요.' },
      improved: '시간패가 줄었어요',
      worsened: '시간패가 늘었어요',
    },
    time_trouble: {
      name: '시간에 쫓긴 판',
      what: '남은 시간이 처음 주어진 시간의 10% 아래로 떨어진 판의 비율이에요.',
      more: '자주 쫓겨요',
      less: '덜 쫓겨요',
      weakness: {
        title: '시간에 자주 쫓겨요',
        sentence: '시계가 거의 다 떨어지는 판이 또래 상대보다 자주 나와요.',
      },
      strength: { title: '시간 여유를 잘 남겨요', sentence: '시간에 쫓기는 판이 또래 상대보다 적어요.' },
      improved: '시간에 쫓기는 판이 줄었어요',
      worsened: '시간에 쫓기는 판이 늘었어요',
    },
    score_in_tt: {
      name: '쫓긴 판의 득점률',
      what: '시간에 쫓긴 판에서 낸 점수예요(이기면 1점, 비기면 0.5점).',
      more: '높아요',
      less: '낮아요',
      // Not a contradiction with the time_trouble weakness ("often short on time"): this is about play after being
      // squeezed.
      strength: {
        title: '시간에 쫓겨도 잘 버텨요',
        sentence: '시간에 쫓긴 판에서, 같은 처지가 된 또래 상대보다 점수를 더 내요.',
      },
      weakness: {
        title: '시간에 쫓기면 점수를 잃어요',
        sentence: '시간에 쫓긴 판에서, 같은 처지가 된 또래 상대보다 점수를 덜 내요.',
      },
    },
    score_in_tt_not_behind: {
      name: '밀리지 않은 채 쫓긴 판의 득점률',
      what: '시간에 쫓기기 시작할 때 기물이 밀리지 않았던 판에서 낸 점수예요.',
      more: '높아요',
      less: '낮아요',
      strength: {
        title: '쫓겨도 비등한 판을 잘 지켜요',
        sentence: '기물이 밀리지 않은 채 시간에 쫓긴 판에서, 같은 처지의 또래 상대보다 점수를 더 내요.',
      },
      weakness: {
        title: '비등한 판을 시간에 놓쳐요',
        sentence: '기물이 밀리지 않았는데 시간에 쫓긴 판에서, 같은 처지의 또래 상대보다 점수를 덜 내요.',
      },
    },
    opening_clock_share: {
      name: '첫 10수에 쓴 시간',
      what: '내 첫 10수에 쓴 시간이 처음 주어진 시간의 몇 %인지예요(판마다 잰 값의 중앙값).',
      more: '더 써요',
      less: '덜 써요',
    },
    seconds_by_phase: {
      name: '한 수에 쓴 시간',
      what: '국면마다 한 수에 쓴 시간의 중앙값이에요.',
      more: '더 써요',
      less: '덜 써요',
    },
    hang_episodes: {
      name: '기물 걸어 두기',
      what: '상대가 잡으면 내가 기물을 손해 보는 자리에 기물을 둔 수예요.',
      more: '많아요',
      less: '적어요',
      weakness: {
        title: '기물을 자주 걸어 둬요',
        sentence: '상대가 공짜로 잡을 수 있게 기물을 두는 일이 또래 상대보다 많아요.',
      },
      strength: {
        title: '기물을 잘 지켜요',
        sentence: '상대가 공짜로 잡을 수 있게 기물을 두는 일이 또래 상대보다 적어요.',
      },
      improved: '기물을 걸어 두는 일이 줄었어요',
      worsened: '기물을 걸어 두는 일이 늘었어요',
    },
    material_loss: {
      name: '실제로 잃은 기물',
      what: '내 수부터 내 다음 수까지 사이에 기물을 실제로 잃은 수예요.',
      more: '많아요',
      less: '적어요',
      weakness: { title: '기물을 자주 잃어요', sentence: '기물을 실제로 잃는 일이 또래 상대보다 많아요.' },
      strength: { title: '기물을 잘 안 잃어요', sentence: '기물을 실제로 잃는 일이 또래 상대보다 적어요.' },
      improved: '기물을 잃는 일이 줄었어요',
      worsened: '기물을 잃는 일이 늘었어요',
    },
    missed_capture: {
      name: '놓친 공짜 기물',
      what: '기물을 그냥 얻을 수 있는 잡기가 있었는데 다른 수를 둔 경우예요.',
      more: '많아요',
      less: '적어요',
      weakness: {
        title: '공짜 기물을 자주 놓쳐요',
        sentence: '그냥 잡을 수 있던 기물을 두고 넘어가는 일이 또래 상대보다 많아요.',
      },
      strength: {
        title: '공짜 기물을 잘 챙겨요',
        sentence: '그냥 잡을 수 있던 기물을 두고 넘어가는 일이 또래 상대보다 적어요.',
      },
      improved: '공짜 기물을 놓치는 일이 줄었어요',
      worsened: '공짜 기물을 놓치는 일이 늘었어요',
    },
    missed_mate1: {
      name: '놓친 1수 메이트',
      what: '한 수에 메이트할 수 있던 자리 중에서 메이트를 두지 않은 비율이에요.',
      more: '높아요',
      less: '낮아요',
      weakness: {
        title: '1수 메이트를 자주 놓쳐요',
        sentence: '한 수에 메이트할 수 있던 자리에서 놓친 비율이 또래 상대보다 높아요.',
      },
      strength: {
        title: '1수 메이트를 잘 찾아요',
        sentence: '한 수에 메이트할 수 있던 자리에서 놓친 비율이 또래 상대보다 낮아요.',
      },
      improved: '1수 메이트를 놓치는 일이 줄었어요',
      worsened: '1수 메이트를 놓치는 일이 늘었어요',
    },
    allowed_mate1: {
      name: '내준 1수 메이트',
      what: '다른 수로 막을 수 있었는데, 내 수 뒤에 상대가 한 수에 메이트할 수 있게 된 경우예요.',
      more: '많아요',
      less: '적어요',
      weakness: {
        title: '1수 메이트를 자주 내줘요',
        sentence: '상대에게 한 수 메이트를 내주는 일이 또래 상대보다 많아요.',
      },
      strength: {
        title: '메이트 위협을 잘 막아요',
        sentence: '상대에게 한 수 메이트를 내주는 일이 또래 상대보다 적어요.',
      },
      improved: '1수 메이트를 내주는 일이 줄었어요',
      worsened: '1수 메이트를 내주는 일이 늘었어요',
    },
    conversion: {
      name: '앞선 판 이기기',
      what: '기물에서 크게 앞선 상태가 이어졌던 판 중에서 이긴 비율이에요.',
      more: '높아요',
      less: '낮아요',
      strength: {
        title: '앞선 판을 잘 이겨요',
        sentence: '기물에서 크게 앞섰던 판을 이기는 비율이 또래 상대보다 높아요.',
      },
      weakness: {
        title: '앞선 판을 자주 놓쳐요',
        sentence: '기물에서 크게 앞섰던 판을 이기는 비율이 또래 상대보다 낮아요.',
      },
      improved: '앞선 판을 더 자주 이겼어요',
      worsened: '앞선 판을 더 자주 놓쳤어요',
      improvedWatch: '앞선 판을 더 자주 이기는 기미가 있어요',
      worsenedWatch: '앞선 판을 더 자주 놓치는 기미가 있어요',
    },
    comeback: {
      name: '밀린 판 버티기',
      what: '기물에서 크게 밀린 상태가 이어졌던 판 중에서 지지 않은(이기거나 비긴) 비율이에요.',
      more: '높아요',
      less: '낮아요',
      strength: {
        title: '밀려도 잘 버텨요',
        sentence: '기물에서 크게 밀렸던 판에서 지지 않는 비율이 또래 상대보다 높아요.',
      },
      weakness: {
        title: '밀리면 쉽게 무너져요',
        sentence: '기물에서 크게 밀렸던 판에서 지지 않는 비율이 또래 상대보다 낮아요.',
      },
    },
    conversion_leaks: {
      name: '앞섰는데 못 이긴 판이 끝난 방식',
      what: '기물에서 크게 앞섰는데 이기지 못한 판이 어떻게 끝났는지예요.',
      more: '많아요',
      less: '적어요',
    },
    castled: {
      name: '캐슬링',
      what: '30반수(15수) 넘게 이어진 판 중에서 캐슬링을 한 판의 비율이에요.',
      more: '더 자주 해요',
      less: '덜 해요',
      strength: { title: '캐슬링을 잘해요', sentence: '캐슬링으로 킹을 지키는 판이 또래 상대보다 많아요.' },
      weakness: { title: '캐슬링을 자주 미뤄요', sentence: '캐슬링을 하는 판이 또래 상대보다 적어요.' },
      improved: '캐슬링을 더 자주 했어요',
      worsened: '캐슬링을 덜 했어요',
      improvedWatch: '캐슬링을 더 자주 하는 기미가 있어요',
      worsenedWatch: '캐슬링을 덜 하는 기미가 있어요',
    },
    // Two habits. The verdict always compares with the peers' rate; the link to results is an aside and never says
    // "because".
    kingside_pawn_push_after_castle: {
      name: '캐슬링 뒤 킹 앞 폰 밀기',
      what: '킹 쪽으로 캐슬링한 판 중, 그 뒤 곧 킹 앞 f·g 폰을 민 판의 비율이에요.',
      more: '자주 밀어요',
      less: '덜 밀어요',
      weakness: {
        title: '캐슬링한 킹 앞 폰을 자주 밀어요',
        sentence: '캐슬링한 뒤 킹 앞 f·g 폰을 일찍 미는 판이 또래 상대보다 많아요.',
      },
      strength: {
        title: '캐슬링한 킹 앞을 잘 지켜요',
        sentence: '캐슬링한 뒤 킹 앞 f·g 폰을 일찍 미는 판이 또래 상대보다 적어요.',
      },
    },
    uncastled_open_center: {
      name: '열린 가운데에 남은 킹',
      what: '내 12번째 수까지 캐슬링하지 않은 킹이 아직 c~f 줄에 있는데, d·e 줄 중 한 줄에 내 폰이 없고 상대 퀸이 남아 있던 판의 비율이에요.',
      more: '자주 그래요',
      less: '드물어요',
      weakness: {
        title: '열린 가운데에 킹을 자주 둬요',
        sentence: '가운데가 열렸는데 12수가 지나도록 캐슬링하지 않은 판이 또래 상대보다 많아요.',
      },
      strength: {
        title: '킹을 열린 가운데에 오래 두지 않아요',
        sentence: '가운데가 열렸는데 12수가 지나도록 캐슬링하지 않은 판이 또래 상대보다 적어요.',
      },
    },
  },

  tone: TONE,
  /** Why a visible gap has no verdict; says which side fell short. */
  slight: (word) => `또래 상대보다 조금 ${word}.`,
  same: '또래 상대와 비슷해요.',

  highlight: {
    weaknessTitle: '다듬을 점',
    strengthTitle: '잘하고 있어요',
    noWeakness: '또래 상대보다 뚜렷하게 처지는 점은 없어요.',
    noStrength: '또래 상대보다 뚜렷하게 앞서는 점은 아직 없어요.',
    nothing: '또래 상대와 비교해 뚜렷하게 다른 점은 아직 없어요. 아래에서 항목마다 숫자를 볼 수 있어요.',
    intro:
      '판정 카드(! · ✓)는 같은 판에서 만난 상대(레이팅이 비슷한 또래)와 견준 결과예요.',
    linkTo: (section) => `${section}에서 자세히`,
    improvedTitle: '최근 좋아졌어요',
    improvedTitleOld: '기간 비교에서 좋아졌어요',
    improvedNote: '또래와 비교한 강점은 아니에요. 내 예전 판과 견줘 좋아진 거예요.',
    scorePrefix: '득점률 ',
    me: '나',
    peers: '또래 상대',
  },

  page: {
    title: '플레이스타일',
    intro: '내 게임 기록 전체에서 자주 나오는 실수, 좋은 습관, 시간에 따른 변화를 모았어요.',
    classLabel: '시간 구분',
    comparedWith: '비교 대상은 같은 판에서 만난 상대예요. 매칭이 레이팅을 맞춰 주니 “또래”의 기준이 돼요.',
    loading: '플레이스타일 보고서를 불러오는 중…',
    retry: '다시 불러오기',
    errorFallback: '보고서를 불러오지 못했어요.',
    recent: '최근',
    last: '마지막',
    latestScope: (n) => `최근 ${count(n)}판`,
    latestScopeOld: (from, to, n) => `${from}~${to}의 ${count(n)}판`,
    overviewGames: (n) => `레이팅 경기 ${count(n)}판`,
    overviewRating: (recent, rating) => `${recent} 레이팅 ${rating}`,
    indexingAria: '기록 살펴보기 진행률',
    liveQuarter: (quarter) => `기록을 ${quarter}%쯤 살펴봤어요.`,
    liveStart: '기록을 살펴보기 시작했어요.',
  },

  indexing: {
    title: '기록 살펴보는 중',
    progress: (done, total) => `기록 ${count(total)}판 중 ${count(done)}판 살펴봤어요`,
    first: '처음 한 번만 2~3분쯤 걸려요.',
    partialNote: '아직 기록을 읽는 중이라 숫자가 조금씩 바뀔 수 있어요. 기간별 비교는 다 읽은 뒤에 보여 드려요.',
    newGames: (n) => `새로 가져온 게임 ${count(n)}판을 살펴보는 중이에요.`,
    waiting: '보고서를 만들 만큼 판을 읽으면 바로 보여 드려요.',
    rereading: (tc) => `${tc} 기록을 읽고 있어요. 다 읽는 대로 보고서를 보여 드려요.`,
    done: '기록을 다 살펴봤어요.',
  },

  empty: {
    noGames: '아직 가져온 게임이 없어요. 게임 목록에서 아이디로 불러오면 여기서 버릇을 살펴봐 드려요.',
    noGamesAction: '게임 목록으로',
    unavailable: (tc, games, min) =>
      `${tc} 레이팅 경기가 ${count(games)}판이라 아직 보고서를 만들지 않았어요. ${count(min)}판부터 보여 드려요.`,
    noneAvailable: (min) =>
      `레이팅 경기가 ${count(min)}판 넘는 시간 구분이 아직 없어요. 판이 쌓이면 여기서 버릇을 보여 드려요.`,
    hiddenClasses: (names, min) => {
      const joined = names.join('·')
      return `${joined}${topicParticle(joined)} 레이팅 경기가 ${count(min)}판보다 적어서 뺐어요.`
    },
  },

  time: {
    ttShare: (mine, opp) => `${mine}의 판에서 시간에 쫓겼어요(또래 상대 ${opp}).`,
    ttSame: (score) => `쫓긴 판과 쫓기지 않은 판의 득점률이 ${share(score)}로 같아요.`,
    ttChange: (other, inTt) =>
      `쫓기면 득점률이 ${share(other)}에서 ${share(inTt)}로 ${inTt < other ? '떨어져요' : '오히려 올라가요'}.`,
    ttScoreTitle: '시간에 쫓기면 점수가 어떻게 되나',
    ttScoreRows: {
      other: '쫓기지 않은 판',
      inTt: '쫓긴 판',
      notBehind: '쫓겼지만 기물은 밀리지 않던 판',
    },
    withOpp: (mine, opp) => `${mine} (상대 ${opp})`,
    ttScoreNote: '득점률: 이기면 1점, 비기면 0.5점으로 센 평균이에요. 막대 옆 괄호는 같은 처지가 된 또래 상대예요.',
    clockTitle: '시계를 어디에 쓰나',
    phaseLead: '국면마다 한 수에 쓴 시간(중앙값)이에요.',
    phases: { opening: '오프닝', middlegame: '중반', endgame: '엔드게임' },
    phaseNote: '20반수(10수) 전은 오프닝, 퀸·룩·마이너 기물이 6개 이하로 남으면 엔드게임이에요.',
    openingShare: (mine, opp) => `첫 10수에 주어진 시간의 ${mine}를 써요. 또래 상대는 ${opp}예요.`,
    me: '나',
    opp: '상대',
  },

  tactics: {
    noDiff: '다섯 가지 모두 또래 상대와 큰 차이가 없어요. 대신 줄마다 시간이 지나며 어떻게 바뀌었는지 같이 보세요.',
    weakLead: (names) => {
      const joined = names.join('·')
      return `${joined}${topicParticle(joined)} 또래 상대보다 잦아요.`
    },
    strongLead: (names) => {
      const joined = names.join('·')
      return `${joined}${topicParticle(joined)} 또래 상대보다 드물어요.`
    },
    mateDenominator: (k, n) => `1수 메이트가 있던 ${count(n)}번 중 ${count(k)}번 놓쳤어요.`,
    showExamples: '예시 보기',
    hideExamples: '예시 접기',
    toPuzzles: '퍼즐로 풀어 보기',
    trendLabel: '시간에 따라',
    trendText: (first, last, recent) => `처음 ${first} → ${recent} ${last}`,
    examplesTitle: (name) => `${name} 예시`,
    examplesEmpty: '보여 드릴 예시가 없어요.',
    examplesLoading: '예시를 불러오는 중…',
    examplesNewest: '최근 게임부터 보여 드려요. 보드를 누르면 그 장면의 복기 화면이 열려요.',
    legendPlayed: '내가 둔 수',
    legendBetter: '더 나은 수',
    legendLost: '잡힐 기물',
    legendAttacker: '노리던 상대 기물',
    lostSpoken: (lost, attacker) =>
      attacker ? `잡힐 기물은 ${lost}, 노리던 상대 기물은 ${attacker}` : `잡힐 기물은 ${lost}`,
    exampleWhy: {
      hang: '이 수 뒤에 상대가 기물을 잡아 이득을 볼 수 있었어요.',
      material_loss: '이 수부터 다음 내 수까지 기물을 잃었어요.',
      missed_capture: '파란 화살표처럼 기물을 그냥 잡을 수 있었어요.',
      missed_mate1: '파란 화살표가 한 수 메이트였어요.',
      allowed_mate1: '이 수 뒤에 상대가 한 수에 메이트할 수 있었어요.',
      moved_into_attack: '이 수로 옮긴 기물이 상대에게 그냥 잡힐 수 있는 칸에 섰어요.',
      ignored_threat: '상대가 이미 노리던 기물을 그대로 두고 다른 수를 뒀어요.',
      kingside_pawn_push: '킹 쪽으로 캐슬링한 뒤 킹 앞 f·g 폰을 민 수예요.',
      uncastled_open_center:
        '내 12번째 수예요. 이 수 뒤에도 킹은 캐슬링 전에 c~f 줄에 있고, d·e 줄 중 한 줄에 내 폰이 없고, 상대 퀸이 남아 있었어요.',
    },
    moveWhere: (move, color) => `${move}번째 수 · ${side(color)}`,
    gameAt: (date, where) => `${date} 게임, ${where}`,
    playedSpoken: (san) => `내가 둔 수 ${san}`,
    betterSpoken: (san) => `더 나은 수 ${san}`,
    openReview: '복기 화면에서 열기',
    capPlayed: '둔 수',
    capBetter: '나은 수',
    retry: '다시 불러오기',
  },

  subtype: {
    label: SUBTYPE_LABEL,
    /** Practice tips, in checklist form. */
    tip: {
      moved_into_attack: '수를 두기 전에 옮길 칸을 상대 기물이 노리는지 한 번 보기',
      ignored_threat: '상대가 방금 둔 수가 무엇을 노리는지 먼저 보기',
    },
    what: {
      moved_into_attack: '잃은(잃을 뻔한) 기물이 바로 그 수로 옮긴 기물이었어요.',
      ignored_threat: '잃은 기물이 그 수를 두기 전부터 이미 공짜로 잡힐 자리에 있었어요.',
    },
    splitLabel: (name, n) => `${name} ${count(n)}번을 나눠 보면`,
    otherWhat: '그 밖의 경우: 지키던 기물이 자리를 떠났거나, 내 수가 상대에게 새 길을 열어 준 경우예요.',
    tipsTitle: '기물을 지키는 연습 두 가지',
    tipsLead: (two) => {
      if (two === null) return '기물을 걸어 두거나 잃은 장면은 대부분 아래 두 경우예요.'
      const pct = share(two)
      return `기물을 걸어 둔 장면의 ${pct}${subjectParticle(pct)} 아래 두 경우예요.`
    },
    tipLabel: '연습',
    row: (label, pct) => `${label} ${pct}`,
    spoken: (label, k, pct, ci) => `${label} ${count(k)}번, ${pct}${ci ? `(흔들림 범위 ${share(ci[0])}~${share(ci[1])})` : ''}`,
  },

  puzzle: {
    lead: '내 게임에서 한 수에 메이트할 수 있었는데 놓친 자리예요. 보드를 보고 메이트 수를 찾아보세요.',
    toMove: (color) => `${side(color)} 차례 · 1수 메이트`,
    legendPlayed: '그때 둔 수',
    legendAnswer: '메이트 수(정답)',
    reveal: '정답 보기',
    hide: '정답 숨기기',
    answer: '정답',
    played: '그때 둔 수',
    openGame: '이 판 보기',
    more: (n) => `${count(n)}개 더 보기`,
    empty: '이 시간 구분에서는 놓친 1수 메이트가 없어요.',
    cap: (n) => `최근 ${count(n)}개까지 보여 드려요.`,
    loading: '퍼즐을 불러오는 중…',
    boardLabel: (i, color, revealed) =>
      `퍼즐 ${i}. ${side(color)} 차례, 한 수에 메이트. ${revealed ? '정답이 보이는 중이에요.' : '눌러서 정답 보기.'}`,
  },

  conversion: {
    /** Bar label (a sentence) and the noun used inside the summary sentence. */
    leak: {
      timeout: { label: '시간이 다 돼서 졌어요', noun: '시간패' },
      mated: { label: '메이트를 당했어요', noun: '메이트를 당한 판' },
      resign: { label: '기권했어요', noun: '기권한 판' },
      abandon: { label: '판을 나갔어요', noun: '나간 판' },
      draw: { label: '비겼어요', noun: '비긴 판' },
      other: { label: '그 밖의 이유', noun: '그 밖의 이유' },
    },
    lead: (n, won, rate, opp) =>
      `기물에서 크게 앞섰던 ${count(n)}판 중 ${count(won)}판(${rate})을 이겼어요. 또래 상대는 같은 처지에서 ${opp}를 이겨요.`,
    leaksTitle: (n) => `앞섰는데 못 이긴 ${count(n)}판은 이렇게 끝났어요`,
    leakRow: (n, pct) => `${n}판 (${pct})`,
    leaksTop: (kind, noun, pct) =>
      kind === 'timeout'
        ? `가장 많은 건 시간패(${pct})예요. 앞선 판을 시계 때문에 놓친 셈이에요.`
        : `가장 많은 건 ${noun}(${pct})${copula(noun)}.`,
    comebackLine: (mine, opp) =>
      `거꾸로 기물에서 크게 밀렸던 판 중 ${mine}는 지지 않았어요(이기거나 비김). 또래 상대는 ${opp}예요.`,
  },

  loss: {
    /** Timeout card. Not a peer comparison: it is the biggest share of how my lost games ended. */
    timeoutTop: '시간패로 지는 판이 가장 많아요',
    timeoutShare: (pct) => `시간패가 진 판의 ${pct}예요`,
    sentence: (losses, k, pct) => `진 판 ${count(losses)}판 중 ${count(k)}판(${pct})이 시간패예요.`,
    oppContext: (pct) => `같은 판 상대가 진 판에서는 ${pct}가 시간패예요.`,
    leakContext: (total, pct) => `기물에서 크게 앞섰는데 못 이긴 ${count(total)}판 중에서도 ${pct}가 ${withRo('시간패')} 끝났어요.`,
    qualifierTop: '또래와 비교한 약점은 아니에요. 그래도 진 판 중 가장 많은 이유예요.',
    qualifierOther: '또래와 비교한 약점은 아니에요. 그래도 시계는 연습으로 다룰 수 있어요.',
  },

  habits: {
    castleAll: '거의 모든 판에서 캐슬링을 해요.',
    castleTenths: (tenths) => `열 판 중 ${tenths}판쯤 캐슬링을 해요.`,
    castleStrength: (base) => `${base} 또래 상대보다 캐슬링으로 킹을 더 자주 지켜요.`,
    castleWeakness: (base) => `${base} 또래 상대보다 적어요. 킹이 가운데 오래 남으면 공격받기 쉬워요.`,
    castleOther: (base, sentence) => `${base} ${sentence}`,
    medianMove: (move) => `보통 ${Math.round(move)}번째 수에 해요`,
    kingside: (rate) => `킹 쪽 캐슬링 ${share(rate)}`,
    measured: {
      kingside_pawn_push_after_castle: (n, k) => `킹 쪽으로 캐슬링한 ${count(n)}판 중 ${count(k)}판`,
      uncastled_open_center: (n, k) => `13수까지 이어진 ${count(n)}판 중 ${count(k)}판`,
    },
    /**
     * Co-occurring tendencies. The basis is a study over both sides' games pooled, so it opens with "전체 기록에서는" and
     * never says "because".
     */
    tendency: {
      kingside_pawn_push_after_castle:
        '전체 기록에서는 캐슬링한 뒤 킹 앞 f·g 폰을 일찍 민 판의 득점률이 레이팅 기대보다 낮게 나와요.',
      uncastled_open_center:
        '전체 기록에서는 가운데가 열렸는데 킹이 캐슬링 전이면, 그 뒤 곧 기물을 잃는 일이 더 잦아요.',
    },
    notHere: '이 시간 구분의 내 판만 보면 아직 뚜렷하지 않아요.',
    contextTitle: '함께 나타나는 것',
    pushFew: (n) => `민 판(${count(n)}판)이나 안 민 판이 아직 적어서 내 판은 견주지 않았어요.`,
    pushOwn: (flagged, unflagged, tail) =>
      `내 판에서는 민 판의 득점률이 ${vsExpected(flagged)}고, 안 민 판은 ${vsExpected(unflagged)}어요. ${tail}`,
    centerFew: (n) => `그런 판(${count(n)}판)이나 아닌 판이 아직 적어서 내 판은 견주지 않았어요.`,
    centerOwn: (flagged, other, tail) => {
      const a = share(flagged)
      const b = share(other)
      return `내 판에서는 그런 판의 ${a}, 아닌 판의 ${b}${subjectParticle(b)} 그 뒤 곧 기물을 잃었어요. ${tail}`
    },
    /** Tail of a gap sentence: "거의 없어요" when it rounds to 0, else the gap, both with the range. */
    diffTail: (diff, ci) => {
      const range = `흔들림 범위 ${ptsRange(ci)}`
      if (Math.round(diff * 100) === 0) return `두 묶음의 차이는 거의 없어요(${range}).`
      const p = pts(diff)
      return `차이는 ${p}예요(${range}).`
    },
    oppLine: (habit, diff, ci) => {
      const what = habit === 'kingside_pawn_push_after_castle' ? '득점률 차이(레이팅 기대 대비)' : '잃은 비율 차이'
      const value = Math.round(diff * 100) === 0 ? '거의 없음' : pts(diff)
      return `같은 판 상대 쪽 ${what}: ${value}(흔들림 범위 ${ptsRange(ci)}).`
    },
  },

  openings: {
    word: {
      few: '아직 판수가 적어요',
      noDiff: '아직 뚜렷한 차이는 없어요',
      noExpected: '기대 점수를 몰라요',
      up: '기대보다 잘 통해요',
      down: '기대보다 고전해요',
      even: '기대만큼 해요',
    },
    lead: '30판 넘게 둔 오프닝만 모았어요. 득점률을 레이팅으로 본 기대치와 견줘요.',
    white: '백일 때',
    black: '흑일 때',
    empty: '30판 넘게 둔 오프닝이 아직 없어요.',
    legendScore: '내 득점률',
    legendExpected: '레이팅으로 본 기대치',
    legendRange: '판수가 적어 생기는 흔들림 범위',
    row: (n, score, expected) =>
      `${count(n)}판 · 득점률 ${share(score)}${expected !== null ? ` · 기대 ${share(expected)}` : ''}`,
    rangeSpoken: (lo, hi) => `, 흔들림 범위 ${share(lo)}에서 ${share(hi)}`,
    names: '오프닝 이름은 영어 이름 그대로예요(lichess 분류).',
  },

  periods: {
    how: (scope, tc) =>
      `${scope}을 그 전의 레이팅 경기 전부와 견줬어요(${tc}만). 같은 판 상대와의 차이도 같이 봐요 — 상대가 함께 강해져서 숫자가 좋아 보이는 것과 내 실력이 는 것을 가르려고요.`,
    partial: '모든 판을 다 읽으면 기간별 비교를 보여 드려요.',
    tooFew: (games, need) =>
      `비교하려면 판이 더 필요해요. 지금 ${count(games)}판이고, ${count(need)}판부터 앞뒤를 견줄 수 있어요.`,
    fixedTitle: '고친 습관',
    newBadTitle: '새로 생긴 나쁜 습관',
    noNewBad: '새로 생긴 나쁜 습관은 없어요.',
    noFixed: '확실하게 좋아졌다고 말할 만한 것은 아직 없어요.',
    watchTitle: '지켜볼 것',
    chartsTitle: '항목마다 시간에 따라',
    chartsNote:
      '점마다 아래 번호의 기간이에요(대부분 같은 판수, 가장 오래된 기간은 조금 더 많을 수 있어요). 옅은 띠와 그 테두리는 판수가 적어 생기는 흔들림 범위예요.',
    windowsTitle: '기간',
    windowRow: (from, to, rating, n) =>
      `${from}–${to} · ${rating !== null ? `레이팅 약 ${Math.round(rating)}` : '레이팅 —'} · ${count(n)}판`,
    ratingMoved: (first, last) =>
      `이 사이 레이팅이 약 ${Math.round(first)}에서 ${withRo(String(Math.round(last)))} 바뀌었어요. 상대도 함께 바뀌었다는 뜻이에요.`,
    moreCharts: '다른 항목도 보기',
    lowerBetter: '낮을수록 좋아요',
    higherBetter: '높을수록 좋아요',
    beforeAfter: (before, after, recent) => `그 전 ${before} → ${recent} ${after}`,
    per100After: (v) => `${v.toFixed(1)}번`,
    /** Change title, always "최근 N판에서는 …": it reports the recent window's number, not a permanent change of habit. */
    changeTitle: (scope, title) => `${scope}에서는 ${title}`,
    /** For `watch` without a metric-specific title, turns "줄었어요/늘었어요" into "…기미가 있어요". */
    watchOf: (title) => title.replace(/줄었어요$/, '줄어드는 기미가 있어요').replace(/늘었어요$/, '늘어나는 기미가 있어요'),
    gapLabel: '같은 판 상대와의 차이: ',
    gapSame: '상대와 같음',
    gapPer100: (abs, more) => `상대보다 ${abs.toFixed(1)}번 ${more ? '많음' : '적음'}`,
    gapPts: (p, higher, countLike) =>
      `상대보다 ${p}%p ${higher ? (countLike ? '많음' : '높음') : countLike ? '적음' : '낮음'}`,
    context: {
      biggerBetter: '같은 판 상대보다 더 크게 좋아졌어요.',
      biggerWorse: '같은 판 상대보다 더 크게 나빠졌어요.',
      slightBetter: '같은 판 상대도 좋아졌지만, 나는 그보다 조금 더 좋아졌어요.',
      slightWorse: '같은 판 상대도 나빠졌지만, 나는 그보다 조금 더 나빠졌어요.',
      oppBetter: '같은 판 상대가 나보다 더 크게 좋아졌어요. 숫자가 좋아진 데는 만나는 상대가 달라진 영향이 커 보여요.',
      oppWorse: '같은 판 상대가 나보다 더 크게 나빠졌어요. 숫자가 나빠진 데는 만나는 상대가 달라진 영향이 커 보여요.',
      similar: '같은 판 상대도 비슷하게 바뀌었어요. 만나는 상대가 달라진 영향일 수도 있어요.',
    },
    trendRow: (from, to, n, rating) =>
      `${from} ~ ${to}, ${n}판, 레이팅 약 ${rating !== null ? Math.round(rating) : '—'}`,
    per100Title: (name) => `${name} (100수당)`,
  },

  charts: {
    empty: '아직 그릴 값이 없어요.',
    caption: (title) => `${title}, 기간마다`,
    period: '기간',
    value: '값',
    range: '흔들림 범위',
    me: '나',
    opp: '같은 판 상대',
  },

  deep: {
    leadEmpty:
      '최근 판을 엔진으로 한 수씩 다시 보면 실수가 얼마나 잦은지, 어느 국면에서 나오는지, 어떤 전술을 놓치거나 당하는지 볼 수 있어요.',
    leadData: '엔진으로 내 수를 하나씩 다시 본 결과예요. 판정은 복기 화면과 같아요.',
    chooseLabel: '다시 볼 판 수',
    choice: (n) => `최근 ${count(n)}판`,
    choiceFewer: (games) => `${count(games)}판뿐이에요`,
    quick: '몇 초',
    costDone: '이미 다 봤어요',
    costPending: '걸릴 시간을 세는 중이에요',
    costReclassify: (quick) => `엔진 검색 없이 다시 분류해요 (${quick})`,
    costFew: (searches, quick) => `포지션 ${count(searches)}개만 새로 재고 다시 분류해요 (${quick})`,
    costMany: (searches, quick) => `포지션 ${count(searches)}개를 새로 재고 다시 분류해요 (${quick})`,
    startDone: '이미 다 봤어요',
    startAll: (requested) => `최근 ${count(requested)}판 보기`,
    startMore: (requested, todo) => `최근 ${count(requested)}판까지 보기 (${count(todo)}판 더)`,
    startNote: '엔진이 컴퓨터를 꽤 써요. 다른 화면은 그대로 쓸 수 있고, 도중에 멈춰도 이미 본 판은 남아요.',
    reclassifyNote: '이미 엔진으로 본 포지션이라 엔진은 쓰지 않아요. 판정과 전술 이름만 지금 기준으로 다시 매겨요.',
    fewSearchesNote: '이미 엔진으로 본 포지션이 대부분이라 엔진은 잠깐만 써요. 판정과 전술 이름을 지금 기준으로 다시 매겨요.',
    pendingNote: '예전에 본 판을 확인하는 중이에요. 잠시 뒤 걸릴 시간이 나와요. 지금 시작해도 돼요.',
    noEngine: '엔진이 준비되지 않아 지금은 시작할 수 없어요. 이미 본 결과는 그대로 볼 수 있어요.',
    startFailed: '시작하지 못했어요.',
    running: (tc, n) => `${tc} 최근 ${count(n)}판을 엔진으로 보는 중이에요.`,
    otherRunning: (tc) => `${tc} 정밀 분석이 도는 중이에요. 끝나거나 멈춘 뒤에 이 구분을 시작할 수 있어요.`,
    preparing: '고른 판을 준비하는 중이에요.',
    progress: (done, total, skipped) =>
      skipped > 0
        ? `새로 볼 ${count(total)}판 중 ${count(done)}판을 봤어요 · 이미 본 ${count(skipped)}판은 건너뛰어요`
        : `${count(total)}판 중 ${count(done)}판을 봤어요`,
    etaSoon: '곧 끝나요',
    etaLeft: (left) => `${left} 남았어요`,
    progressAria: '정밀 분석 진행률',
    cancel: '멈추기',
    cancelled: (games) => `멈췄어요. 이미 본 ${count(games)}판은 저장돼 있어서, 다시 시작하면 남은 판만 봐요.`,
    failed: '정밀 분석이 중간에 멈췄어요. 다시 시작하면 남은 판부터 봐요.',
    gamesFailed: (n) => `${count(n)}판은 읽지 못해서 다음에 다시 봐요.`,
    spoken: (quarter) => (quarter > 0 ? `정밀 분석을 ${quarter}%쯤 했어요.` : '정밀 분석을 시작했어요.'),
    spokenDone: '정밀 분석을 마쳤어요.',
    scope: (games, from, to) => `${count(games)}판 · ${from} ~ ${to}`,
    loadFailed: '정밀 분석 정보를 불러오지 못했어요.',
    retry: '다시 시도',
    movesJudged: (moves) => `판정한 내 수 ${count(moves)}수`,
    ratesTitle: '실수 빈도',
    rate: {
      inaccuracy: { name: judgement.name.inaccuracy },
      mistake: { name: judgement.name.mistake },
      blunder: { name: judgement.name.blunder },
    },
    rateCount: (k) => `${count(k)}번`,
    phaseTitle: '국면별 실수',
    noMoves: '수가 없어요',
    clockTitle: '시간에 쫓길 때',
    clockLow: '쫓길 때',
    clockOk: '여유 있을 때',
    clockLine: (lowMoves, low, ok) =>
      `남은 시간이 10% 아래일 때 둔 ${count(lowMoves)}수에서는 ${low}, 여유 있을 때는 ${ok} 실수했어요.`,
    clockSame: '이 판들에서는 뚜렷한 차이가 없어요.',
    clockMore: '쫓길 때 실수가 더 잦았어요.',
    clockFewer: '쫓길 때 실수가 오히려 드물었어요.',
    clockFew: (lowMoves) => `남은 시간이 10% 아래일 때 둔 수가 ${count(lowMoves)}수뿐이라 비교하지 않았어요.`,
    clockNone: '시계 기록이 없는 판이라 비교하지 않았어요.',
    sufferedTitle: '내가 당한 전술',
    sufferedLead: (n) => `부정확 이상 ${count(n)}수에서, 상대의 가장 좋은 응수가 노린 것이에요.`,
    missedTitle: '내가 놓친 전술',
    missedLead: (n) => `같은 ${count(n)}수에서, 엔진이 고른 더 좋은 수가 노린 것이에요.`,
    noNamed: '자주 나온 전술이 없어요.',
    motifCount: (k, pct) => `${pct} · ${count(k)}번`,
    rare: (k, kinds) => `그 밖의 전술 ${count(k)}번(${count(kinds)}가지)`,
    subtypesLabel: '나눠 보면',
    subtypeOther: (n) => `그 밖의 경우 ${count(n)}번`,
    subtypeCount: (name, k) => `${name} ${count(k)}번`,
    examplesLabel: (name) => `${name} 예시`,
    example: (moveLabel, san, label) => `${moveLabel} ${san ?? ''} · ${label}`,
    quietTitle: '물량이 오가지 않은 실수',
    quietLine: (k, n, rate) =>
      `부정확 이상 ${count(n)}수 중 ${count(k)}수(${rate})는 눈에 띄는 전술이나 기물 손해 없이 나온 실수였어요.`,
    quietNote: '예시를 복기 화면에서 열어 보세요.',
    /**
     * Kinds of the pinned piece (the server names a kind only from 10 occurrences); same meaning as the review card's
     * kinds.
     */
    subtypes: {
      moved_into_attack: '옮긴 칸이 공격받던 경우',
      ignored_threat: '이미 노리던 기물을 그대로 둔 경우',
      defender_moved_away: '지키던 기물이 자리를 떠난 경우',
      line_opened: '내 수가 상대에게 길을 열어 준 경우',
    },
  },
} satisfies DeepPartial<Messages['style']>

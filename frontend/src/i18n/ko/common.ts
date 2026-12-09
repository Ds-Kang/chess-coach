/** Korean for the app chrome, the theme switch, shared formats, API errors and the automatic account check. */

import type { DeepPartial, Messages } from '../schema'
import { count } from './grammar'
import { META } from './meta'

export const app = {
  title: META.appTitle,
  loading: '불러오는 중…',
  mainMenu: '주 메뉴',
  navGames: '게임 목록',
  navStyle: '플레이스타일',
  navDev: '개발',
  navSettings: '설정',
  errorTitle: '문제가 생겼어요',
  notFoundTitle: '없는 주소예요',
  notFoundDocTitle: '없는 주소',
  serverError: (status) => `서버에서 오류가 났어요 (${status})`,
  backToList: '게임 목록으로',
} satisfies DeepPartial<Messages['app']>

export const theme = {
  label: { system: '자동', light: '밝게', dark: '어둡게' },
  button: (label) => `테마: ${label}`,
} satisfies DeepPartial<Messages['theme']>

export const num = {
  count,
  /** Node counts in 만/억 units (only values of 10,000 or more come in): 800000 -> '80만', 1430000 -> '143만'. */
  // The cut is where 만 would round up to 10,000만.
  compact: (n) => (n < 99_995_000 ? `${count(Math.round(n / 10_000))}만` : `${(n / 100_000_000).toFixed(1)}억`),
} satisfies DeepPartial<Messages['num']>

export const format = {
  timeClass: {
    bullet: '불릿',
    blitz: '블리츠',
    rapid: '래피드',
    // Lichess only (Chess.com has no such class); the import carries speed=classical through.
    classical: '클래식',
    daily: '데일리',
  },
  result: { win: '승', loss: '패', draw: '무' },
  /**
   * Keys are what the backend import stores (`importers/model.py` `_TERMINATION_PATTERNS`: resign, abandon, draw_*),
   * plus the long names.
   */
  termination: {
    checkmate: '체크메이트',
    resign: '기권',
    abandon: '이탈',
    draw_agreed: '합의 무승부',
    draw_repetition: '동형 반복',
    draw_stalemate: '스테일메이트',
    draw_insufficient: '기물 부족',
    draw_50move: '50수 규칙',
    resignation: '기권',
    timeout: '시간패',
    abandoned: '기권(이탈)',
    agreed: '합의 무승부',
    stalemate: '스테일메이트',
    repetition: '동형 반복',
    insufficient: '기물 부족',
    fifty_move: '50수 규칙',
    timevsinsufficient: '시간 + 기물 부족',
  },
  opponentTermination: { resign: '상대 기권', timeout: '상대 시간패', abandon: '상대 이탈' },
  whiteResult: { win: '백 승', loss: '흑 승', draw: '무승부' },
  color: { white: '백', black: '흑' },
  /**
   * Fallback when the server sends no `message`. A bare status number tells the user nothing, so each code names the
   * next action.
   */
  httpFallback: (status) => {
    if (status === 0) return '서버에 연결하지 못했어요. 네트워크를 확인해 주세요.'
    if (status === 404) return '그 주소에는 아무것도 없어요.'
    if (status === 429) return '요청이 너무 잦아요. 잠시 뒤에 다시 해 주세요.'
    if (status === 502 || status === 503 || status === 504) {
      return '서버에 연결하지 못했어요. 앱이 켜져 있는지 확인해 주세요.'
    }
    if (status >= 500) return `서버 안에서 오류가 났어요 (${status}). 잠시 뒤 다시 해 주세요.`
    return `요청이 거부됐어요 (${status}).`
  },
} satisfies DeepPartial<Messages['format']>

export const api = {
  network: '서버에 연결하지 못했어요. 앱이 켜져 있는지 확인해 주세요.',
  emptyStream: '서버 응답이 비어 있어요. 다시 해 주세요.',
} satisfies DeepPartial<Messages['api']>

export const sync = {
  checking: '새 게임 확인 중…',
  failed: '확인하지 못했어요',
  justNow: '방금 확인했어요',
  minutesAgo: (minutes) => `${minutes}분 전에 확인했어요`,
  hoursAgo: (hours) => `${hours}시간 전에 확인했어요`,
  newGames: (n) => `새 게임 ${count(n)}판`,
  noNewGames: '새 게임이 없어요',
  justNowWith: (result) => `방금 확인했어요 · ${result}`,
} satisfies DeepPartial<Messages['sync']>

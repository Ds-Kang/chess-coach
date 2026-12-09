/**
 * Korean judgement names and board-mark names (the keys of `shared/viz_palette.json`). The judgement words equal the
 * backend's `locales/ko/core.LABEL_KO` and `BOOK_LABEL_KO` (`tests/test_shared_parity.py`).
 */

import type { DeepPartial, Messages } from '../schema'

export const judgement = {
  name: {
    best: '최선',
    ok: '괜찮은 수',
    book: '이론 수',
    inaccuracy: '부정확',
    mistake: '실수',
    blunder: '큰 실수',
    unjudged: '판정 보류',
  },
  bookBadge: '이론',
} satisfies DeepPartial<Messages['judgement']>

export const palette = {
  arrow: {
    best: judgement.name.best,
    played: '둔 수',
    alt: judgement.name.ok,
    threat: '위협',
    plan: '계획',
    break: '폰 브레이크',
    pin: '핀',
    counterfactual: '대신',
  },
  square: {
    last_move: '직전 수',
    worst_piece: '가장 답답한 기물',
    hanging: '걸린 기물',
    open_file: '오픈 파일',
    selected: '선택한 칸',
    legal_target: '둘 수 있는 칸',
    motif_piece: '전술을 거는 기물',
    motif_target: '전술이 노리는 기물',
    weak_point: '약점',
    key_square: '요충지',
    passed_path: '통과한 폰의 길',
  },
  legend: {
    mine: '내 쪽 좋은 수',
    opponent: '상대 쪽 수·위협',
    played: '실제로 둔 수',
  },
} satisfies DeepPartial<Messages['palette']>

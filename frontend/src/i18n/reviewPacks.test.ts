/**
 * The review and board messages in both packs: Korean must read as the screens always did, English as short UI
 * English. The helpers in `lib/` pass these the same arguments (`lib/format.test.ts` covers the Korean through them).
 * Korean is read as screens read it, over English (`withFallback`).
 */

import { describe, expect, it } from 'vitest'

import en from './en/index'
import { withFallback } from './fallback'
import koPack from './ko/index'
import type { Messages } from './schema'

const ko = withFallback(en, koPack)

describe('review messages', () => {
  it('material sentences', () => {
    const pieces = (pack: Messages, n: number) => pack.review.material.pieces('p', n)
    expect(pieces(ko, 2)).toBe('폰 2개')
    expect(pieces(en, 1)).toBe('1 pawn')
    expect(pieces(en, 2)).toBe('2 pawns')
    expect(en.review.material.list(['1 knight', '2 pawns', '1 rook'])).toBe('1 knight, 2 pawns and 1 rook')
    expect(en.review.material.trade('me', '2 pawns', '1 knight')).toBe('You are up 2 pawns and your opponent is up 1 knight')
    expect(en.review.material.trade('black', '1 knight', '1 pawn')).toBe('Black is up 1 knight and White is up 1 pawn')
    expect(en.review.material.trade('black', '', '1 queen')).toBe('White is up 1 queen')
    expect(en.review.material.trade('white', '1 rook', '')).toBe('White is up 1 rook')
    expect(en.review.material.trade('me', '', '')).toBe('Material is even')
    expect(ko.review.material.trade('black', '', '퀸 1개')).toBe('백이 퀸 1개를 더 가졌어요')
  })

  it('owners, draw claims and time left', () => {
    expect(en.review.theirMove(en.review.owner.opponent)).toBe("Opponent's move")
    expect(en.review.theirMove(en.review.owner.black)).toBe("Black's move")
    expect(ko.review.theirMove(ko.review.owner.black)).toBe('흑의 수')
    expect(en.review.drawCap('opponent', 'fifty')).toBe('Your opponent can claim a draw here by the 50-move rule')
    expect(ko.review.drawCap('white', 'repetition')).toBe('백이 반복으로 비길 수 있는 자리예요')
    expect(en.review.eta.left(en.review.format.etaMinutesRange(3, 7))).toBe('About 3–7 min left')
    expect(ko.review.eta.left(ko.review.format.etaMinutesRange(3, 7))).toBe('남은 시간 약 3~7분')
    expect(en.review.format.minutes(1, 35)).toBe('1 min 35 s')
    expect(en.review.format.drop('1.5')).toBe('1.5-point drop')
  })

  it('board notes', () => {
    expect(ko.review.feedback.turn('white')).toBe('지금은 백 차례예요.')
    expect(en.review.feedback.turn('white')).toBe("It's White's turn.")
    expect(en.review.feedback.branched('3. Nf3', null)).toBe('Tried in the position before this move: 3. Nf3')
  })
})

describe('review panel messages', () => {
  it('header, mistakes and own moves', () => {
    expect(en.review.mistakes.prevTitle(en.review.owner.me)).toBe('Go to your previous mistake (p)')
    expect(ko.review.ownerMoves(ko.review.owner.me)).toBe('내 수')
    expect(en.review.ownerMoves(en.review.owner.opponent)).toBe("Opponent's moves")
  })

  it('eval bar, graph and material row', () => {
    expect(ko.review.evalBar.mate('white', 3)).toBe('백이 3수 안에 메이트할 수 있어요')
    expect(ko.review.evalBar.mate('opponent', 2)).toBe('상대가 2수 안에 메이트할 수 있어요')
    expect(en.review.evalBar.mate('me', 3)).toBe('You can mate in 3')
    expect(ko.review.evalBar.score('black')).toBe('흑 기준 평가')
    expect(en.review.evalBar.score('white')).toBe("Eval (White's view)")
    expect(ko.review.evalBar.end('white', true)).toBe('나·백')
    expect(ko.review.evalBar.end('black', null)).toBe('흑')
    expect(ko.review.graph.ahead.black).toBe('흑이 유리')
    expect(ko.review.graph.moveTitle(18, 'black')).toBe('18수 흑')
    expect(en.review.graph.moveTitle(18, 'black')).toBe('Move 18, Black')
    expect(en.review.graph.score(en.review.owner.white, '+0.3')).toBe("White's eval +0.3")
    expect(en.review.graph.someEvaluated(30, 40)).toBe('30 of 40 moves evaluated · grey dashes are not evaluated yet')
    expect(ko.review.material.basis(true, true, false)).toBe('(둔 뒤 · 내 기준)')
    expect(ko.review.material.basis(false, false, false)).toBe('(백 기준)')
    expect(en.review.material.basis(true, false, false)).toBe("(after the move · White's view)")
    expect(en.review.material.basis(true, true, true)).toBe('(after the exchange · your view)')
    expect(ko.review.material.basis(true, true, true)).toBe('(주고받은 뒤 · 내 기준)')
  })

  it('moves, variations, facts and chat', () => {
    expect(ko.review.moves.piece('white', 'n')).toBe('백 나이트')
    expect(en.review.moves.piece('black', 'q')).toBe('Black queen')
    expect(en.review.moves.range(1, 13, 40)).toBe('Moves 1–13 of 40')
    expect(ko.review.variations.name(null, 'e4')).toBe('시작 자리의 대신 e4')
    expect(ko.review.variations.at('12. Nf3')).toBe('12. Nf3 자리에서')
    expect(en.review.variations.name('12. Nf3', 'Nc6')).toBe('Nc6 after 12. Nf3')
    expect(en.review.variations.more(5, 4)).toBe('5 variations here. Showing 4.')
    expect(ko.review.facts.bestLine('best', 'opponent')).toBe('상대의 최선 수순')
    expect(en.review.facts.bestLine('top', 'opponent')).toBe("Opponent's top engine line")
    // A game whose owner is unknown names the side by colour, as the fact lines do.
    expect(en.review.facts.bestLine('best', 'black')).toBe("Black's best line")
    expect(en.review.facts.theirDrop('1.4-point drop', 'black')).toBe("Black's 1.4-point drop")
    expect(ko.review.facts.bestLabel(false, 'white')).toBe('백의 최선')
    expect(ko.review.facts.theirDrop('1.4점 하락', 'black')).toBe('흑 1.4점 하락')
    expect(en.review.facts.fallback.judged(false, 'Nf3', 'Mistake', '−1.2')).toBe(
      "Your opponent played Nf3 — Mistake. Opponent's eval −1.2.",
    )
    expect(en.review.facts.lines(1)).toBe('1 line')
    expect(en.review.chat.check.issues(2)).toBe('! 2 points to check')
    expect(en.review.chat.kept(en.review.chat.lost)).toBe('The connection dropped. The answer so far is kept.')
    expect(ko.review.chat.kept(ko.review.chat.lost)).toBe('연결이 끊겼어요. 여기까지 온 답은 그대로 남겨 뒀어요.')
  })
})

describe('board messages', () => {
  it('moves from one square to another', () => {
    expect(ko.board.fromTo('e2', 'e4')).toBe('e2에서 e4로')
    expect(ko.board.fromTo('g1', 'f3')).toBe('g1에서 f3으로')
    expect(en.board.fromTo('g1', 'f3')).toBe('g1 to f3')
    expect(ko.board.promotion.to('n')).toBe('나이트로 승격')
    expect(ko.board.promotion.to('q')).toBe('퀸으로 승격')
    expect(en.board.promotion.to('q')).toBe('Promote to queen')
  })

  it('summary parts', () => {
    expect(en.board.summary.arrow(true, 'Best', 'e2 to e4', 'e4')).toBe('Faint arrow Best: e2 to e4 (e4)')
    expect(en.board.summary.dropped(1)).toBe('1 arrow not shown')
    expect(en.board.summary.step(2, 5, true)).toBe('Line step 2/5 (from the position before the move).')
    expect(ko.board.summary.step(2, 5, true)).toBe('수순 2/5단계 (두기 전에서 시작).')
    expect(en.board.line.more(1)).toBe('1 more step')
    expect(en.board.line.playOn(4)).toBe('Play 4 steps on the main board')
  })

  it('a tactic arrow label starts with a capital, whatever case the server name has', () => {
    expect(en.board.label.motif('fork', true)).toBe('Fork · your move')
    expect(en.board.label.motif('hanging piece', false)).toBe("Hanging piece · opponent's move")
    expect(ko.board.label.motif('포크', true)).toBe('포크 · 내 수')
  })
})

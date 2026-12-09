/** One game of the list: the phone card and the table row, and the pieces they share. */

import type { MouseEvent, ReactNode } from 'react'
import { Link } from 'react-router'

import { m } from '../../i18n'
import { isLiveState } from '../../lib/api'
import { formatColor, formatDate, formatRating, formatTimeClass, fullMoves } from '../../lib/format'
import { isMyGame, opponentOf, resultOf } from '../../lib/gameFacts'
import { reviewPath } from '../../lib/routes'
import type { GameSummary } from '../../types'
import { UNKNOWN_OPENING } from './useGameFilters'

/**
 * Result pill, told apart by shape, not colour: win = filled · loss = solid outline · draw = dotted outline, plus the
 * word. Games that are not mine (result from White's side, "White wins") get a faint grey background, since the
 * win/loss shapes would read as my own win or loss.
 */
const RESULT_KIND: Record<string, 'win' | 'loss' | 'draw'> = { win: 'win', loss: 'loss', draw: 'draw' }

function ResultPill({ kind, text }: { kind: 'win' | 'loss' | 'draw' | 'neutral'; text: string }): ReactNode {
  return (
    <span className="result-pill" data-result={kind}>
      {text}
    </span>
  )
}

function gameHref(game: GameSummary): string {
  return reviewPath(game.id)
}

type AnalysisStatusKind = 'notAnalyzable' | 'done' | 'stalled' | 'running' | 'failed' | 'none'

/**
 * Which analysis state a list row shows. Progress with no running job (`job_id` explicitly null) = an analysis that
 * stopped partway.
 */
function analysisStatusOf(game: GameSummary): AnalysisStatusKind {
  const state = game.analysis?.state ?? 'none'
  if (game.analyzable === false) return 'notAnalyzable'
  if (state === 'done') return 'done'
  if (isLiveState(state)) return game.analysis?.job_id === null ? 'stalled' : 'running'
  if (state === 'failed') return 'failed'
  return 'none'
}

/** "done/total" of a running or stopped analysis. */
function progressOf(game: GameSummary): string {
  const { done, total } = game.analysis ?? { done: 0, total: 0 }
  return `${done}/${total || '?'}`
}

/** A rounded accuracy, or "—" for a side without counted moves (never 0). */
function percentOf(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${Math.round(value)}%` : '—'
}

/** The two accuracies in display order: mine then the opponent's in my game, White then Black otherwise. */
function accuracyOf(game: GameSummary): { mine: boolean; first: string; second: string } | null {
  const accuracy = game.analysis?.accuracy
  if (!accuracy) return null
  if (!isMyGame(game)) return { mine: false, first: percentOf(accuracy.white), second: percentOf(accuracy.black) }
  const black = game.my_color === 'black'
  return {
    mine: true,
    first: percentOf(black ? accuracy.black : accuracy.white),
    second: percentOf(black ? accuracy.white : accuracy.black),
  }
}

/** The analysis state as one sentence (used in the card's link name). */
function analysisStatusKo(game: GameSummary): string {
  const t = m.gameList.status
  const accuracy = accuracyOf(game)
  switch (analysisStatusOf(game)) {
    case 'notAnalyzable':
      return t.notAnalyzable
    case 'done':
      return accuracy ? t.accuracySpoken(accuracy.mine, accuracy.first, accuracy.second) : t.done
    case 'stalled':
      return t.stalledSpoken(progressOf(game))
    case 'running':
      return t.runningSpoken(progressOf(game))
    case 'failed':
      return t.failedSpoken
    default:
      return t.none
  }
}

/**
 * Analysis state. The three differ in shape so they can be told apart at a glance: analysed = accent chip with my
 * accuracy, the opponent's beside it / not analysed = dim text / stopped = warning colour + "open to continue".
 */
function AnalysisStatus({ game }: { game: GameSummary }): ReactNode {
  const t = m.gameList.status
  const kind = analysisStatusOf(game)
  // Non-standard games such as Chess960: the server refuses to analyse them, so don't raise hopes with "not analysed".
  if (kind === 'notAnalyzable') return <span className="status-faint">{t.notAnalyzable}</span>
  if (kind === 'done') {
    const accuracy = accuracyOf(game)
    if (!accuracy) return <span className="chip chip-accent">{t.done}</span>
    return (
      <span className="status-done" title={t.accuracyTitle}>
        <span className="chip chip-accent num">
          {accuracy.mine ? t.accuracyMine(accuracy.first) : t.accuracyWhite(accuracy.first)}
        </span>
        <span className="status-accuracy-other num">
          {accuracy.mine ? t.accuracyOpponent(accuracy.second) : t.accuracyBlack(accuracy.second)}
        </span>
      </span>
    )
  }
  if (kind === 'stalled') {
    return (
      <span className="status-warn">
        {t.stalled} <span className="num">{progressOf(game)}</span> · {t.resume}
      </span>
    )
  }
  if (kind === 'running') {
    return (
      <span className="chip">
        {t.running} <span className="num">{progressOf(game)}</span>
      </span>
    )
  }
  if (kind === 'failed') return <span className="badge badge-mistake">{t.failed}</span>
  return <span className="status-faint">{t.none}</span>
}

/** Result word + reason. "Win · opponent resigned" for my games, "White wins · resignation" for others. */
function resultParts(game: GameSummary): {
  kind: 'win' | 'loss' | 'draw' | 'neutral'
  text: string
  why: string
} {
  const { mine, text, why } = resultOf(game)
  return { kind: mine ? (RESULT_KIND[game.result] ?? 'draw') : 'neutral', text, why }
}

/** Opponent's name (my games) or "White vs Black" (other games). */
function whoKo(game: GameSummary): { name: string; rating: string } {
  if (isMyGame(game)) {
    const opponent = opponentOf(game)
    return { name: opponent?.name || m.gameList.opponent, rating: formatRating(opponent?.rating) }
  }
  const white = game.white?.name || formatColor('white')
  const black = game.black?.name || formatColor('black')
  return { name: `${white} vs ${black}`, rating: '—' }
}

/** Phone: the whole card is one link. Line 1 = result·opponent·opening, line 2 = date·time control·moves·reason·analysis. */
export function GameCard({ game }: { game: GameSummary }): ReactNode {
  const { kind, text, why } = resultParts(game)
  const who = whoKo(game)
  const moves = fullMoves(game.plies)
  const timeClass = formatTimeClass(game.time_class)
  const meta = [formatDate(game.end_time), timeClass, moves ? m.gameList.moves(moves) : '', why].filter(
    (part) => part && part !== '—',
  )
  // The link name is set separately: the inner cells are split by flex and aria-hidden separators, so the raw content
  // would be read run together ("2026-09-19Bullet41 moves").
  const name = [
    text,
    who.rating !== '—' ? `${who.name} (${who.rating})` : who.name,
    game.opening_family || UNKNOWN_OPENING,
    ...meta,
    analysisStatusKo(game),
  ].join(', ')
  return (
    <li>
      <Link className="game-card" to={gameHref(game)} aria-label={name}>
        <span className="game-card-line">
          <span className="game-card-result">
            <ResultPill kind={kind} text={text} />
          </span>
          <strong className="game-card-who">
            {who.name}
            {who.rating !== '—' ? <span className="game-card-rating num"> ({who.rating})</span> : null}
          </strong>
          <span className="game-card-opening">{game.opening_family || UNKNOWN_OPENING}</span>
        </span>
        <span className="game-card-line game-card-meta">
          <span className="game-card-meta-text">
            {meta.map((part, i) => (
              <span key={part + i}>
                {i > 0 ? <span aria-hidden="true"> · </span> : null}
                {part}
              </span>
            ))}
          </span>
          <AnalysisStatus game={game} />
        </span>
      </Link>
    </li>
  )
}

/**
 * Wide screens: one table row. The opponent's name is the link (the keyboard / screen reader path), and clicking
 * anywhere on the row opens the game.
 */
export function GameRow({ game, onOpen }: { game: GameSummary; onOpen: (game: GameSummary) => void }): ReactNode {
  const mine = isMyGame(game)
  const me = game.my_color === 'white' ? game.white : game.black
  const opponent = opponentOf(game)
  const { kind, text, why } = resultParts(game)
  const who = whoKo(game)
  const opening = game.opening_family || UNKNOWN_OPENING

  const onClick = (event: MouseEvent<HTMLTableRowElement>) => {
    // Links handle themselves (middle click and new tab included). Don't open while text is being drag-selected.
    if ((event.target as HTMLElement).closest('a')) return
    if (window.getSelection()?.toString()) return
    onOpen(game)
  }

  return (
    <tr className="game-row" onClick={onClick}>
      <td style={{ whiteSpace: 'nowrap' }}>
        <ResultPill kind={kind} text={text} />
        {why ? <span className="game-row-sub game-row-why">{why}</span> : null}
      </td>
      <td className="cell-name">
        {/* My colour as a small square before the opponent: filled = Black, hollow = White. The words stay for screen
            readers and as the square's tooltip. */}
        {mine ? (
          <span
            className={`color-square color-square-${game.my_color}`}
            title={m.gameList.myColor(formatColor(game.my_color))}
            aria-hidden="true"
          />
        ) : null}
        <Link className="game-link" to={gameHref(game)}>
          {who.name}
        </Link>
        {mine ? <span className="visually-hidden"> · {m.gameList.myColor(formatColor(game.my_color))}</span> : null}
      </td>
      <td className="num" style={{ whiteSpace: 'nowrap' }}>
        {mine ? `${formatRating(me?.rating)} / ${formatRating(opponent?.rating)}` : '—'}
      </td>
      <td className="cell-opening" title={game.opening_name ?? undefined}>
        {opening}
      </td>
      <td className="num">{fullMoves(game.plies) ?? '—'}</td>
      <td style={{ whiteSpace: 'nowrap' }}>{formatTimeClass(game.time_class)}</td>
      <td className="num" style={{ whiteSpace: 'nowrap' }}>
        {formatDate(game.end_time)}
      </td>
      <td>
        <AnalysisStatus game={game} />
      </td>
    </tr>
  )
}

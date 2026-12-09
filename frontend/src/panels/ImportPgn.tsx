/**
 * Import by pasting a PGN.
 *
 * - Finished games only. The server refuses with a sentence in the active language (`pgn_invalid`, message keys
 *   `error.pgn_invalid.*`); it is shown as is, not translated again.
 * - Before sending, the moves are counted in the browser and the final position is shown as a mini board, because
 *   users cannot confirm from score text what they pasted.
 * - As on the server, text before the score is stripped. With several games the first is previewed, with an "only the
 *   first game is imported" note (`lib/pgnPaste.ts`).
 */

import { useMemo, useState, type ReactNode } from 'react'

import { MiniBoard } from '@/board/MiniBoard'

import { m } from '../i18n'
import { useImportPgn } from '../lib/api'
import { pgnPastePreview } from '../lib/pgnPaste'
import { Button } from '../ui/Button'
import { ErrorBanner } from '../ui/Feedback'
import { Panel } from '../ui/Panel'

type ImportPgnProps = {
  /** When the import finishes, go to that game. */
  onImported?: (gameId: string) => void
}

export function ImportPgn({ onImported }: ImportPgnProps): ReactNode {
  const [text, setText] = useState('')
  const mutation = useImportPgn()

  // The preview is a pure calculation; it does not call the server.
  const preview = useMemo(() => {
    if (text.trim().length < 8) return null
    try {
      return pgnPastePreview(text)
    } catch {
      return null
    }
  }, [text])
  const board = preview?.fen ? { count: preview.plies, fen: preview.fen } : null
  const manyGames = preview && preview.games > 1 ? preview.games : 0

  const submit = () => {
    const trimmed = text.trim()
    if (!trimmed) return
    mutation.mutate(trimmed, {
      onSuccess: (result) => {
        setText('')
        onImported?.(result.game_id)
      },
    })
  }

  return (
    <Panel title={m.importPgn.title}>
      <div className="panel-body">
        <p className="text-sm text-muted" style={{ margin: '0 0 var(--sp-2)' }}>
          {m.importPgn.intro}
        </p>

        <label className="visually-hidden" htmlFor="pgn-input">
          {m.importPgn.inputLabel}
        </label>
        <textarea
          id="pgn-input"
          className="text-field text-field-mono"
          rows={6}
          value={text}
          placeholder={'[Event "..."]\n...\n1. e4 e5 2. Nf3 ... 1-0'}
          onChange={(event) => {
            setText(event.target.value)
            // The refusal text answers the text that was sent; editing clears it, or it reads as if the edited text were
            // wrong too.
            if (mutation.isError) mutation.reset()
          }}
          // A PGN is not words: spell-check underlines, auto-capitalisation and autocorrect wreck the moves.
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          autoComplete="off"
        />

        {board ? (
          <div
            style={{
              display: 'flex',
              gap: 'var(--sp-3)',
              alignItems: 'center',
              marginTop: 'var(--sp-3)',
            }}
          >
            {/* Width is set by `.mini-board` (132px on wide screens); pinning it to 108px made the board cover the text. */}
            <div style={{ flex: '0 0 auto' }}>
              <MiniBoard fen={board.fen} caption={m.importPgn.lastPosition} />
            </div>
            <p style={{ margin: 0, fontSize: 'var(--fs-sm)' }}>
              {m.importPgn.readMoves(Math.ceil(board.count / 2), manyGames > 0)}
              {manyGames ? (
                <>
                  <br />
                  <ManyGamesHint games={manyGames} />
                </>
              ) : null}
            </p>
          </div>
        ) : manyGames ? (
          // Even if the first game cannot be read (the server says why), say that there are several games.
          <p style={{ margin: 'var(--sp-3) 0 0', fontSize: 'var(--fs-sm)' }}>
            <ManyGamesHint games={manyGames} />
          </p>
        ) : null}

        {mutation.isError ? (
          <ErrorBanner style={{ marginTop: 'var(--sp-3)' }}>{mutation.error?.messageKo ?? m.importPgn.failed}</ErrorBanner>
        ) : null}

        {mutation.isSuccess ? (
          <p style={{ marginTop: 'var(--sp-3)', color: 'var(--sem-good)', fontSize: 'var(--fs-sm)' }}>
            {m.importPgn.imported(Math.ceil(mutation.data.plies / 2))}
          </p>
        ) : null}

        <div style={{ marginTop: 'var(--sp-3)', display: 'flex', gap: 'var(--sp-2)' }}>
          <Button
            variant="primary"
            disabled={mutation.isPending || text.trim() === ''}
            onClick={submit}
          >
            {m.importPgn.submit}
          </Button>
          {mutation.isPending ? (
            // Under 250ms nothing shows; past that a skeleton appears. No spinner.
            <span className="defer-indicator chip" aria-live="polite">
              {m.importPgn.sending}
            </span>
          ) : null}
        </div>
      </div>
    </Panel>
  )
}

/** Hint shown when several games were pasted. The server also takes only the first game. */
function ManyGamesHint({ games }: { games: number }): ReactNode {
  return (
    <span className="text-muted text-sm">{m.importPgn.manyGames(games)}</span>
  )
}

export default ImportPgn

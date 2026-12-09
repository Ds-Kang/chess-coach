/**
 * Board shortcuts on the whole window. Stepping moves makes zero server round trips; the handler only calls the game
 * store.
 */

import { useEffect } from 'react'

import { useGameStore } from '../store/gameStore'
import { useUiStore } from '../store/uiStore'

/** Physical keys of the letter shortcuts. With the Korean IME on, pressing the same key still does the same thing. */
const LETTER_BY_CODE: Record<string, string> = { KeyF: 'f', KeyN: 'n', KeyP: 'p' }

/** While typing, board shortcuts are not intercepted. */
function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.isContentEditable) return true
  const tag = target.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT'
}

/**
 * Board shortcuts. Stepping makes no server round trips, so key repeat can be taken as is.
 *   ← previous move   → next move   ↑ variation above   ↓ variation below
 *   Home start   End end      Esc clear selection / cancel promotion
 *   f flip board
 *   n my next mistake   p my previous mistake
 * `isTypingTarget` filters first, so none of these fire in inputs.
 */
export function useBoardKeys(): void {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return
      if (event.ctrlKey || event.metaKey || event.altKey) return
      if (isTypingTarget(event.target)) return

      const game = useGameStore.getState()
      const ui = useUiStore.getState()

      // Esc is handled even without a game (cancels the promotion dialog).
      if (event.key === 'Escape') {
        if (ui.pendingPromotion || ui.selectedSquare) {
          event.preventDefault()
          ui.clearSelection()
        }
        return
      }

      // While the promotion dialog is open, stepping through moves is blocked.
      if (ui.pendingPromotion) return
      if (!game.gameId) return

      // With the Korean IME on, n arrives as 'ㅜ' and p as 'ㅔ' (or 'Process'). If the letter key is not a Latin letter,
      // read the physical key (`event.code`). For Latin letters use key as is (respects layouts like Dvorak).
      const key = /^[a-zA-Z]$/.test(event.key) ? event.key : (LETTER_BY_CODE[event.code] ?? event.key)

      switch (key) {
        case 'ArrowLeft':
          event.preventDefault()
          game.prev()
          break
        case 'ArrowRight':
          event.preventDefault()
          game.next()
          break
        case 'ArrowUp':
        case 'ArrowDown': {
          // Without sibling variations the key is not swallowed — page scrolling must keep working.
          const node = game.nodes[game.currentId]
          const siblings = node?.parent ? (game.nodes[node.parent]?.children ?? []) : []
          if (siblings.length < 2) break
          event.preventDefault()
          if (event.key === 'ArrowUp') game.upSibling()
          else game.downSibling()
          break
        }
        case 'Home':
          event.preventDefault()
          game.first()
          break
        case 'End':
          event.preventDefault()
          game.last()
          break
        case 'f':
        case 'F':
          event.preventDefault()
          ui.flipBoard()
          break
        case 'n':
        case 'N':
          // Swallow the key even at the end — n/p have no browser default action.
          event.preventDefault()
          game.goToMistake(1)
          break
        case 'p':
        case 'P':
          event.preventDefault()
          game.goToMistake(-1)
          break
        default:
          break
      }
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])
}

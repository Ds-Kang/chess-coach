/** Keeps the chat end in view while answers stream in, only while the reader is near the bottom. */

import { useEffect, useRef, type RefObject } from 'react'

/** `turns`, `elapsed` and `thinking` follow the end when sticking; a new `sessionKey` jumps to the end. */
export function useStickToBottom({
  sessionKey,
  turns,
  elapsed,
  thinking,
}: {
  sessionKey: string
  turns: unknown
  elapsed: number
  thinking: unknown
}): {
  scrollRef: RefObject<HTMLDivElement | null>
  onScroll: () => void
  /** Back to following the end (a new question was sent). */
  stick: () => void
} {
  const scrollRef = useRef<HTMLDivElement | null>(null)
  // Follow only when near the bottom, so the 0.1 s tick does not drag a reader who scrolled up.
  const stickRef = useRef(true)
  const onScroll = () => {
    const el = scrollRef.current
    if (!el || pageScrolls(el)) return
    stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48
  }
  // Phones (below 600px) have no chat height limit, so the page scrolls: measure "near the bottom" on the window.
  useEffect(() => {
    let lastY = window.scrollY
    const onWindowScroll = () => {
      const y = window.scrollY
      // The page shrinking away from the bottom is not the user scrolling up.
      const atBottom = y >= document.documentElement.scrollHeight - window.innerHeight - 2
      const up = y < lastY - 2 && !atBottom
      lastY = y
      const el = scrollRef.current
      if (!el || !pageScrolls(el) || el.getClientRects().length === 0) return
      stickRef.current = !up && el.getBoundingClientRect().bottom <= visibleBottom() + 48
    }
    window.addEventListener('scroll', onWindowScroll, { passive: true })
    return () => window.removeEventListener('scroll', onWindowScroll)
  }, [])
  useEffect(() => {
    const el = scrollRef.current
    if (el && stickRef.current) keepEndInView(el)
  }, [turns, elapsed, thinking])
  // Inside the box only, so stepping through moves on phones does not drag the window down.
  useEffect(() => {
    stickRef.current = true
    const el = scrollRef.current
    if (el && !pageScrolls(el)) el.scrollTop = el.scrollHeight
  }, [sessionKey])

  return {
    scrollRef,
    onScroll,
    stick: () => {
      stickRef.current = true
    },
  }
}

/** True when the chat box does not scroll itself, so the page does (phone). */
function pageScrolls(el: HTMLElement): boolean {
  return getComputedStyle(el).overflowY === 'visible'
}

/** Visible bottom (y) of the window; nothing is fixed at the screen bottom. */
function visibleBottom(): number {
  return window.innerHeight
}

/** Scrolls the box to its bottom, or the window only downward; does nothing in a hidden tab. */
function keepEndInView(el: HTMLElement): void {
  if (!pageScrolls(el)) {
    el.scrollTop = el.scrollHeight
    return
  }
  if (el.getClientRects().length === 0) return
  const overflow = el.getBoundingClientRect().bottom - (visibleBottom() - 8)
  if (overflow > 0) window.scrollBy(0, overflow)
}

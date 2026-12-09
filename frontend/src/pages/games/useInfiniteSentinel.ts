import { useEffect, useRef, type RefObject } from 'react'

/** The parts of an infinite query the sentinel needs. */
type NextPages = {
  hasNextPage: boolean
  isFetchingNextPage: boolean
  isFetchNextPageError: boolean
  fetchNextPage: () => Promise<unknown>
}

/** Ref for an element at the end of the list; when it comes near the screen, the next page is fetched. */
export function useInfiniteSentinel({
  hasNextPage,
  isFetchingNextPage,
  isFetchNextPageError,
  fetchNextPage,
}: NextPages): RefObject<HTMLDivElement | null> {
  // When the bottom sentinel is visible, fetch the next cursor. The observer is recreated only when the primitives
  // change, because a new observer fires its callback once as soon as it is attached; depending on the query object
  // would refetch forever after a failed page. After a page arrives and the sentinel is still visible, the next page
  // follows. On failure it stops and the page offers a "Reload" button.
  const sentinelRef = useRef<HTMLDivElement | null>(null)
  const fetchNextRef = useRef(fetchNextPage)
  useEffect(() => {
    fetchNextRef.current = fetchNextPage
  }, [fetchNextPage])
  useEffect(() => {
    const node = sentinelRef.current
    if (!node || !hasNextPage || isFetchingNextPage || isFetchNextPageError) return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          observer.disconnect()
          void fetchNextRef.current()
        }
      },
      { rootMargin: '400px 0px' },
    )
    observer.observe(node)
    return () => observer.disconnect()
  }, [hasNextPage, isFetchingNextPage, isFetchNextPageError])

  return sentinelRef
}

/**
 * The fact sheet for the current node: one debounced request keyed by (main-line ancestor ply, variation key); a sheet
 * pushed by the chat SSE for the same spot wins. Results are returned only for the current spot, so stepping nulls them
 * in the same frame.
 */

import { useEffect, useState } from 'react'

import { useFactSheet } from '../../lib/api'
import { UX_BUDGET } from '../../lib/format'
import type { FactSheet } from '../../types'

export type PushedSheet = {
  ply: number
  line: string
  sheet: FactSheet
}

type NodeFactSheetInput = {
  gameId: string | undefined
  /** False for a non-standard game: no request. */
  analyzable: boolean
  /** Ply of the nearest main-line ancestor. */
  targetPly: number
  lineKey: string
  pushedSheet: PushedSheet | null
}

type NodeFactSheet = {
  factsheet: FactSheet | null
  sheetErrorKo: string | null
}

export function useNodeFactSheet({
  gameId,
  analyzable,
  targetPly,
  lineKey,
  pushedSheet,
}: NodeFactSheetInput): NodeFactSheet {
  const [factReq, setFactReq] = useState<{ ply: number; line: string } | null>(null)
  useEffect(() => {
    const timer = window.setTimeout(
      () => setFactReq({ ply: targetPly, line: lineKey }),
      UX_BUDGET.debounce_analysis_ms,
    )
    return () => window.clearTimeout(timer)
  }, [targetPly, lineKey])

  // An undefined ply turns the query off.
  const factSheetQuery = useFactSheet(gameId, analyzable ? factReq?.ply : undefined, factReq?.line ?? '')
  const sheetMatches = factReq !== null && factReq.ply === targetPly && factReq.line === lineKey
  // Errors only for the current spot, or the previous move's error flashes during the debounce.
  const sheetErrorKo =
    sheetMatches && factSheetQuery.isError ? (factSheetQuery.error?.messageKo ?? null) : null
  const pushedMatches =
    pushedSheet !== null && pushedSheet.ply === targetPly && pushedSheet.line === lineKey
  const factsheet: FactSheet | null = pushedMatches
    ? pushedSheet.sheet
    : sheetMatches
      ? (factSheetQuery.data ?? null)
      : null

  return { factsheet, sheetErrorKo }
}

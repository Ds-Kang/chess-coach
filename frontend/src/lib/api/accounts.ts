/** Import by username (Lichess · Chess.com) and the saved-username list. */

import { useMutation, useQuery, useQueryClient, type UseMutationResult, type UseQueryResult } from '@tanstack/react-query'

import type { AccountList, AccountSyncResult, ImportCreated, ImportPlatform, ImportSnapshot } from '../../types'
import { del, get, post, type ApiError } from './http'
import { qk, STALE_LIST } from './keys'

function fetchAccounts(signal?: AbortSignal): Promise<AccountList> {
  return get<AccountList>('/accounts', signal)
}

/**
 * Automatic check: the server starts a new-games-only import for each saved username. The same username is not
 * checked twice within 5 minutes (`reason: 'cooldown'`). If one is already running, its id is returned.
 */
export function syncAccounts(force = false): Promise<AccountSyncResult> {
  return post<AccountSyncResult>('/accounts/sync', force ? { force: true } : undefined)
}

/**
 * Start an import. If an import for the same (platform, username) is running, the server returns **that same id**.
 * A malformed username gives 400 `bad_username` (`ApiError.messageKo`).
 * By default only new games after the already-fetched period are fetched. With `full` everything is fetched again
 * ("Fetch everything again").
 */
export function createImport(
  platform: ImportPlatform,
  username: string,
  full = false,
): Promise<ImportCreated> {
  return post<ImportCreated>('/imports', full ? { platform, username, full: true } : { platform, username })
}

export function fetchImport(importId: string, signal?: AbortSignal): Promise<ImportSnapshot> {
  return get<ImportSnapshot>(`/imports/${encodeURIComponent(importId)}`, signal)
}

export function cancelImport(importId: string): Promise<{ state: string }> {
  return post<{ state: string }>(`/imports/${encodeURIComponent(importId)}/cancel`)
}

/** Removes it from the list. Games already imported stay. */
function deleteAccount(platform: string, username: string): Promise<{ removed: boolean }> {
  return del<{ removed: boolean }>(
    `/accounts/${encodeURIComponent(platform)}/${encodeURIComponent(username)}`,
  )
}

export function useAccounts(): UseQueryResult<AccountList, ApiError> {
  return useQuery({
    queryKey: qk.accounts(),
    queryFn: ({ signal }) => fetchAccounts(signal),
    staleTime: STALE_LIST,
  })
}

export function useDeleteAccount(): UseMutationResult<
  { removed: boolean },
  ApiError,
  { platform: string; username: string }
> {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ platform, username }: { platform: string; username: string }) =>
      deleteAccount(platform, username),
    onSuccess: (_data, vars) => {
      // Drop the row from the cache at once, then refetch the server value.
      qc.setQueryData<AccountList>(qk.accounts(), (prev) =>
        prev
          ? {
              ...prev,
              accounts: prev.accounts.filter(
                (a) =>
                  !(
                    a.platform === vars.platform &&
                    a.username.toLowerCase() === vars.username.toLowerCase()
                  ),
              ),
            }
          : prev,
      )
      void qc.invalidateQueries({ queryKey: qk.accounts() })
    },
  })
}

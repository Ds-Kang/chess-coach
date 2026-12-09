/** App settings: providers and keys, the engine, auto-sync. */

import { useMutation, useQuery, useQueryClient, type UseMutationResult, type UseQueryResult } from '@tanstack/react-query'

import type { AppSettings, EngineTest, ProviderId, ProviderTest, SettingsPatch } from '../../types'
import { get, post, type ApiError } from './http'
import { qk } from './keys'

export function fetchSettings(signal?: AbortSignal): Promise<AppSettings> {
  return get<AppSettings>('/settings', signal)
}

export function updateSettings(patch: SettingsPatch): Promise<AppSettings> {
  return post<AppSettings>('/settings', patch)
}

/** Saves the key. An empty string deletes it. The server never sends the key back. */
export function setProviderKey(provider: ProviderId, key: string): Promise<AppSettings> {
  return post<AppSettings>(`/settings/keys/${encodeURIComponent(provider)}`, { key })
}

/** Connection check. Fetches only the model list (spends no tokens). */
export function testProvider(provider: ProviderId): Promise<ProviderTest> {
  return post<ProviderTest>(`/settings/test/${encodeURIComponent(provider)}`)
}

/** Engine check: starts the file, does the UCI handshake and quits it. Saves nothing. */
export function testEngine(path: string): Promise<EngineTest> {
  return post<EngineTest>('/settings/engine/test', { path })
}

export function useSettings(): UseQueryResult<AppSettings, ApiError> {
  return useQuery({ queryKey: qk.settings(), queryFn: ({ signal }) => fetchSettings(signal), staleTime: 60_000 })
}

/** Requests that change settings. On success the cache is replaced with the new settings from the server. */
export function useSettingsMutation<V>(
  fn: (vars: V) => Promise<AppSettings>,
): UseMutationResult<AppSettings, ApiError, V> {
  const qc = useQueryClient()
  return useMutation({ mutationFn: fn, onSuccess: (data) => qc.setQueryData(qk.settings(), data) })
}

/** Saves a settings patch (`POST /api/settings`). */
export function useUpdateSettings(): UseMutationResult<AppSettings, ApiError, SettingsPatch> {
  return useSettingsMutation(updateSettings)
}

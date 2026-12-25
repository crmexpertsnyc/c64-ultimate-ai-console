import { get, patch, post, request } from './api'

export interface Version { id: number; gameId: number | null; title: string; kind: 'state' | 'disk'; size: number; format: string; device: string | null
  made: string; label: string | null; current: boolean; conflict: boolean; at: string; thumb: string | null; fits?: boolean | null }
export interface GameVault { versions: Version[]; kinds: { kind: string; name: string; kept: boolean; text: string }[]
  disks: { id: number; path: string; volume: string; available: boolean }[]; bytes: number; keepAuto: number }
export interface Preview { version: Version; same: boolean; currentAt: string | null; fits: boolean | null; text: string
  files?: { name: string; blocks: number; type: string }[]; back?: string[]; gone?: string[] }
export interface SyncResult { on: boolean; sent: number; received: number; conflicts: number; otherGames?: number; waiting: number; message?: string; problems?: string[] }
export interface VaultOverview { games: { gameId: number | null; title: string; versions: number; bytes: number }[]; bytes: number; free: number
  former: { id: number; name: string; versions: number }[]
  sync: { folder: string | null; waiting: number; conflicts: Version[]; there: boolean; last: unknown } }

export const vaultApi = {
  game: (id: number) => get<GameVault>(`/api/games/${id}/vault`),
  keepDisk: (id: number, loc: number) => post<Version>(`/api/games/${id}/vault/disks/${loc}`),
  workingCopy: (id: number, mediaId: number, volumeId: number, folder: string) =>
    post<{ path: string; volume: string }>(`/api/games/${id}/vault/working-copy`, { mediaId, volumeId, folder }),
  preview: (v: number) => get<Preview>(`/api/vault/versions/${v}/preview`),
  restore: (v: number) => post<{ kind: string; undo?: number | null; path?: string }>(`/api/vault/versions/${v}/restore`),
  rename: (v: number, label: string | null) => patch<Version>(`/api/vault/versions/${v}`, { label }),
  remove: (v: number) => request<{ ok: boolean }>('DELETE', `/api/vault/versions/${v}`),
  overview: () => get<VaultOverview>('/api/vault'),
  setFolder: (folder: string | null) => request<SyncResult>('PUT', '/api/vault/sync', { folder }),
  sync: () => post<SyncResult>('/api/vault/sync'),
  takeOver: (id: number) => post<{ versions: number }>(`/api/vault/former/${id}`),
}

/** One line about what a comparison with the synced folder did. */
export function syncText(r: SyncResult): string {
  if (!r.on) return 'No folder is chosen. Your saves stay on this computer.'
  if (r.message) return r.message
  const parts = [r.sent && `${r.sent} saved to the folder`, r.received && `${r.received} new from the folder`,
    r.conflicts && `${r.conflicts} kept beside yours, because both were played`, r.waiting > 0 && `${r.waiting} waiting`].filter(Boolean)
  return [parts.length ? `${parts.join(', ')}.` : 'Everything is the same in both places.', ...(r.problems ?? [])].join(' ')
}

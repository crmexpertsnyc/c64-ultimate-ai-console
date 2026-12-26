import { get, patch, post, request } from './api'

export interface SyncPeer {
  id: number; name: string; url: string | null; auto: boolean; lastAt: string | null
  last: { ok: boolean; text: string; problems: string[]; at: string } | null
}
export interface SyncStatus {
  name: string; running: boolean; peers: SyncPeer[]; timetable: boolean; connected?: number
  progress: { peer: number; done: number; total: number; title: string | null } | null
}
export interface SyncPart { count: number; bytes: number; titles: string[] }
export interface SyncPreview { get: SyncPart; put: SyncPart; goneHere: SyncPart; goneThere: SyncPart; both: number }
export interface Nearby { url: string; name: string; connected?: boolean; tooOld?: boolean }

const at = '/api/sync'
export const sync = {
  status: () => get<SyncStatus>(at),
  nearby: () => get<{ items: Nearby[] }>(`${at}/nearby`).then((r) => r.items),
  code: () => post<{ code: string; minutes: number }>(`${at}/code`),
  connect: (url: string, code = '') => post<SyncStatus>(`${at}/connect`, { url, code }),
  preview: (id: number) => get<SyncPreview>(`${at}/peers/${id}/preview`),
  run: (id: number) => post<SyncStatus>(`${at}/peers/${id}/run`),
  change: (id: number, b: { auto?: boolean; bringBack?: boolean }) => patch<SyncStatus>(`${at}/peers/${id}`, b),
  remove: (id: number) => request<SyncStatus>('DELETE', `${at}/peers/${id}`),
}

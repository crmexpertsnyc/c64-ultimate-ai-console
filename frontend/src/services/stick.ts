import { get, post, qs, request } from './api'

export type Match = 'same' | 'likely' | 'version' | 'new'
export interface StickList {
  at: string; files: number; music: number; other: number; unread: number; unreadFolders: string[]
  titles: Record<Match, number>; toCompare: { files: number; bytes: number }
}
export interface StickStatus {
  volumes: { id: number; label: string; name: string; connected: boolean; list: StickList | null }[]
  job: { running: boolean; kind: 'list' | 'compare' | null; volumeId: number | null; done: number; total: number; files: number; error: string | null }
  inUse: string | null
}
export interface StickTitle {
  id: number; title: string; format: string; size: number; missing: string | null; match: Match; gameId: number | null; inApp: boolean
  volumeId: number; volume: string; connected: boolean; files: string[]
}

export const stick = {
  status: () => get<StickStatus>('/api/stick'),
  read: (volumeId: number) => post<StickStatus>('/api/stick/read', { volumeId }),
  name: (volumeId: number, name: string) => request<StickStatus>('PUT', `/api/stick/${volumeId}/name`, { name }),
  compare: (volumeId: number) => post<StickStatus>('/api/stick/compare', { volumeId }),
  cancel: () => post('/api/stick/cancel'),
  titles: (q: { volumeId?: number; gameId?: number; show?: string; q?: string; offset?: number }) =>
    get<{ total: number; items: StickTitle[] }>(`/api/stick/titles${qs({ limit: 50, ...q })}`),
  add: (id: number) => post<{ gameId: number }>(`/api/stick/titles/${id}/add`),
}

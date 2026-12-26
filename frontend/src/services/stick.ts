import { get, post, qs, request } from './api'
import type { SortOrder } from './api'
import type { PlaceName } from './places'

export type Match = 'same' | 'likely' | 'version' | 'new'
export interface StickList {
  at: string; files: number; music: number; other: number; unread: number; unreadFolders: string[]
  titles: Record<Match, number>; toCompare: { files: number; bytes: number }
}
export interface StickStatus {
  volumes: { id: number; place: PlaceName; label: string; name: string; connected: boolean; list: StickList | null
    /** The app copied files to it since; the list is read again by itself when the C64 is free. */
    outdated: boolean }[]
  job: { running: boolean; kind: 'list' | 'compare' | null; volumeId: number | null; done: number; total: number; files: number; error: string | null }
  inUse: string | null
  /** The address of the TeensyROM app is set, and what went wrong with it at the last look. */
  teensyrom: boolean; problem: string | null
}
export interface StickTitle {
  id: number; title: string; year: number | null; format: string; size: number; missing: string | null; match: Match; gameId: number | null; inApp: boolean
  volumeId: number; volume: string; place: PlaceName; connected: boolean; files: string[]
  /** The C64 can start it from its own stick. */
  canPlay: boolean
}

export const stick = {
  status: () => get<StickStatus>('/api/stick'),
  /** `allowInterrupt`: the person agreed that reading a TeensyROM can reset the C64. */
  read: (volumeId: number, allowInterrupt = false) => post<StickStatus>('/api/stick/read', { volumeId, allowInterrupt }),
  name: (volumeId: number, name: string) => request<StickStatus>('PUT', `/api/stick/${volumeId}/name`, { name }),
  compare: (volumeId: number, allowInterrupt = false) => post<StickStatus>('/api/stick/compare', { volumeId, allowInterrupt }),
  cancel: () => post('/api/stick/cancel'),
  titles: (q: { volumeId?: number; gameId?: number; show?: string; q?: string; offset?: number; sort?: SortOrder }) =>
    get<{ total: number; items: StickTitle[] }>(`/api/stick/titles${qs({ limit: 50, ...q })}`),
  play: (id: number) => post(`/api/stick/titles/${id}/play`),
  add: (id: number, allowInterrupt = false) => post<{ gameId: number }>(`/api/stick/titles/${id}/add`, { allowInterrupt }),
}

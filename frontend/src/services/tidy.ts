import { get, post, qs } from './api'
import type { SortOrder } from './api'

export type Show = 'all' | 'versions' | 'maybe' | 'questions' | 'unreadable'
export interface TidyVersion {
  files: string[]; format: string; disks: number; region: string | null; note: string | null; ok: boolean; copies: string[][]
}
export interface TidyGame {
  id: number; title: string; year: number | null; publisher: string | null; state: 'ready' | 'maybe'; why: string; versions: TidyVersion[]
}
export interface TidyQuestion { kind: string; text: string; titles: string[]; files: string[] }
export interface TidyUnreadable { path: string; why: string }
export interface TidyReport {
  at: string; folders: string[]; region: 'PAL' | 'NTSC' | null; files: number; games: number; ready: number; questions: number
  counts: { picked: number; copies: number; versions: number; maybe: number; unreadable: number }
  notes: Record<string, number>; pickedBytes: number
}
export interface TidyStatus {
  scan: { running: boolean; phase: 'finding' | 'reading' | 'matching' | null; done: number; total: number; error: string | null }
  report: TidyReport | null
}

export const tidy = {
  status: () => get<TidyStatus>('/api/tidy'),
  scan: (folders: string[], region: string | null) => post<TidyStatus>('/api/tidy/scan', { folders, region }),
  cancel: () => post('/api/tidy/cancel'),
  rows: <T>(show: Show, q: string, offset: number, sort: SortOrder = 'title') =>
    get<{ total: number; items: T[] }>(`/api/tidy/games${qs({ show, q, offset, limit: 50, sort })}`),
}

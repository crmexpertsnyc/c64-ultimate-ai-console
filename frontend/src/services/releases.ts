import { get, post } from './api'
import type { Game } from '../shared/types'

export interface Version {
  gameId: number; title: string; file: string; format: string; year: number | null; publisher: string | null
  relation: string; label: string; region: string | null; version: string | null; confidence: number; reason: string
  disks: number; playCount: number; missing: boolean
}
export interface Versions {
  gameId: number; members: Version[]; preferred: number; preferredBy: 'you' | 'auto'
  mixed: { mediaId: number; file: string; disk: number; version: string }[]
  undo: { kind: string; at: string } | null
}
export interface Found {
  items: (Game & { why?: string })[]; total: number; filters: Record<string, unknown> | null; text: string | null
  duplicates?: { id: number; title: string }[][]
}
export interface ArchiveState { running: boolean; waiting: number; done: number; added: number; problems: { file: string; why: string }[] }

export const releases = {
  versions: (id: number) => get<Versions>(`/api/games/${id}/versions`),
  prefer: (id: number) => post<Versions>(`/api/games/${id}/prefer`),
  split: (gameId: number) => post<Versions>('/api/versions/split', { gameId }),
  merge: (gameIds: number[]) => post<Versions>('/api/versions/merge', { gameIds }),
  splitFiles: (gameId: number, mediaIds: number[]) => post<{ gameId: number; title: string }>('/api/versions/split-files', { gameId, mediaIds }),
  ignore: (gameIds: number[]) => post<{ ok: boolean }>('/api/versions/ignore', { gameIds }),
  undo: () => post<{ undone: string }>('/api/versions/undo'),
  similar: (id: number) => get<Found>(`/api/games/${id}/similar`),
  ask: (q: string) => get<Found>(`/api/library/ask?q=${encodeURIComponent(q)}`),
  archives: () => get<ArchiveState>('/api/library/archives'),
  addArchives: () => post<ArchiveState>('/api/library/archives'),
}

/** Worth asking the server whether this is a sentence ("two player games from 1986") and not a title. */
export const looksLikeSentence = (q: string) => q.trim().split(/\s+/).length > 1 || /^(favou?rites|unplayed|duplicates)$/i.test(q.trim())

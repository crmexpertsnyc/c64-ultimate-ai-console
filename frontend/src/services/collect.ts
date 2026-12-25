import { get, post, qs, request } from './api'

export type Source = 'csdb' | 'catalog' | 'folder'
export interface WishOption { key: string; name: string; group: string | null; year: number | null; source: string }
export interface Wish { id: number; title: string; state: 'looking' | 'ask' | 'queued' | 'have'; note: string | null; options: WishOption[]; gameId: number | null }
export interface Rule { id: number; category: 'game' | 'demo' | 'music'; words: string }
export type ItemState = 'waiting' | 'done' | 'owned' | 'refused' | 'failed' | 'skipped'
export interface CollectItem {
  id: number; title: string; source: Source; why: string; url: string | null; state: ItemState; note: string | null
  size: number; gameId: number | null; at: number
  c64: { state: CopyState; note: string | null } | null
}
export type CopyState = 'waiting' | 'copied' | 'conflict' | 'failed' | 'skipped'
/** Copies of new downloads on the C64's stick. `asks`: downloads that need an answer. */
export interface AutoCopy {
  enabled: boolean; volumeId: number | null; folder: string; label: string | null
  waiting: number; asks: number; copying: boolean; why: string | null
}
export interface CopyPlaces { places: { volumeId: number; label: string; folder: string }[]; why: string | null }
export interface Collect {
  enabled: boolean; sources: Record<Source, boolean>; folder: string
  perDay: number; mbPerDay: number; mbTotal: number; hourFrom: number; hourTo: number
  running: boolean; last: { at: number; text: string; errors: string[] } | null
  usage: { today: number; bytesToday: number; bytesTotal: number }
  wishes: Wish[]; rules: Rule[]; states: Partial<Record<ItemState, number>>; timetable: boolean; catalogReady: boolean; c64: AutoCopy
}
export type Changes = Partial<Pick<Collect, 'enabled' | 'folder' | 'perDay' | 'mbPerDay' | 'mbTotal' | 'hourFrom' | 'hourTo'>> & { sources?: Partial<Record<Source, boolean>> }

const at = '/api/collect'
export const collect = {
  status: () => get<Collect>(at),
  change: (c: Changes) => request<Collect>('PATCH', at, c),
  run: () => post<Collect>(`${at}/run`),
  wish: (title: string) => post<Collect>(`${at}/wishes`, { title }),
  dropWish: (id: number) => request<Collect>('DELETE', `${at}/wishes/${id}`),
  choose: (id: number, key: string | null) => post<Collect>(`${at}/wishes/${id}/choose`, { key }),
  rule: (category: string, words: string) => post<Collect>(`${at}/rules`, { category, words }),
  dropRule: (id: number) => request<Collect>('DELETE', `${at}/rules/${id}`),
  activity: (offset = 0) => get<{ total: number; items: CollectItem[] }>(`${at}/activity${qs({ offset, limit: 30 })}`),
  retry: (id: number) => post<Collect>(`${at}/activity/${id}/retry`),
  skip: (id: number) => post<Collect>(`${at}/activity/${id}/skip`),
  places: () => get<CopyPlaces>(`${at}/c64`),
  copyTo: (c: { enabled: boolean; volumeId?: number; folder?: string }) => request<Collect>('PUT', `${at}/c64`, c),
  copyAnswer: (id: number, what: 'retry' | 'rename' | 'skip') => post<Collect>(`${at}/activity/${id}/copy`, { do: what }),
}

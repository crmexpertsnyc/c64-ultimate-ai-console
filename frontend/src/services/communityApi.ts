import { get, post, qs, request } from './api'

export interface SharedLine { id: string; sha256: string; title: string; worked: boolean; kind: 'hardware' | 'simulator'; month: string
  product?: string | null; firmware?: string | null; needs?: string[]; note?: string | null }
export interface SharedFile { format: string; version: number; results: SharedLine[] }
export interface Batch { id: number; name: string; via: 'file' | 'point'; state: 'waiting' | 'used' | 'refused' | 'undone'; count: number
  leftOut: Record<string, number>; at: string; results: SharedLine[]; already?: boolean }
export interface Tally { worked: number; of: number; files: number }
export interface Numbers { here: Tally; simulator: Tally; others: Tally; text: string }
export interface Reviews { items: { mine: boolean; name: string; emoji: string; text: string; thumb: number; at: string }[]; up: number; down: number }
export interface Challenge { id: number; gameId: number | null; game: string; title: string; metric: 'score' | 'level'; endsAt: string; over: boolean
  mine: boolean; winner: string | null; board: { name: string; emoji: string; value: number; source: string; at: string; me: boolean }[] }

export const communityApi = {
  share: (notes: boolean) => get<SharedFile>(`/api/community/share${qs({ notes })}`),
  shared: () => get<{ items: Batch[]; pointOn: boolean }>('/api/community/shared'),
  bringIn: (doc: unknown, name: string) => post<Batch>(`/api/community/shared${qs({ name })}`, doc),
  answer: (id: number, use: boolean) => post<Batch>(`/api/community/shared/${id}`, { use }),
  undo: (id: number) => request<Batch>('DELETE', `/api/community/shared/${id}`),
  numbers: (gameId: number) => get<Numbers>(`/api/games/${gameId}/numbers`),
  reviews: (gameId: number) => get<Reviews>(`/api/games/${gameId}/reviews`),
  review: (gameId: number, text: string) => request<Reviews>('PUT', `/api/games/${gameId}/reviews`, { text }),
  challenges: (gameId?: number) => get<{ items: Challenge[] }>(`/api/challenges${qs({ gameId })}`),
  startChallenge: (gameId: number, metric: string, days: number) => post<Challenge>('/api/challenges', { gameId, metric, days }),
  endChallenge: (id: number, remove: boolean) => request('DELETE', `/api/challenges/${id}${qs({ remove })}`),
}

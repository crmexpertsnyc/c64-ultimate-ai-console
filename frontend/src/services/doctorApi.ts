import { get, post, request } from './api'

export interface Evidence { id: number; kind: 'hardware' | 'simulator' | 'community' | 'guess'; label: string; exact: boolean; worked: boolean | null
  product: string | null; firmware: string | null; method: string | null; note: string | null; source: string; at: string }
export interface Change { category: string; item: string; now: string | number; recommended: string | number; reason: string; risk: string }
type Values = Record<string, Record<string, string | number>>
export interface Compat {
  gameId: number; title: string; sha256: string | null; verdict: 'unknown' | 'worked' | 'failed' | 'mixed'; message: string; evidence: Evidence[]
  recommended: Values; changes: Change[]; refused: { category: string; item: string; reason: string }[]
  disagreement: boolean; needsChoice: boolean; options: { id: number; settings: Values; at: string }[]
  canPlayAsIs: boolean; liveChanges: boolean; otherVersions: number
}
export interface SettingsSession { id: number; gameId: number; title: string; state: string; needsRestore: boolean
  items: { category: string; item: string; before: string; want: string; state: string }[] }
export type CheckState = 'pass' | 'warn' | 'fail' | 'unknown'
export interface Step { id: string; text: string; undo: string }
export interface Preflight { ok: boolean; message: string; checks: { name: string; state: CheckState; text: string; fix: string }[]
  sinceItWorked: { category: string; item: string; then: string; now: string }[]; next: Step | null }
export interface Diagnosis { symptom: string; label: string; confidence: 'high' | 'medium' | 'low'; escalate: string; left: number; next: Step | null
  facts: { text: string; observed: boolean; state: CheckState; about: string }[] }

export const doctorApi = {
  compat: (id: number, use?: number) => get<Compat>(`/api/games/${id}/compat${use ? `?use=${use}` : ''}`),
  result: (id: number, worked: boolean, note?: string) => post<Compat>(`/api/games/${id}/compat/result`, { worked, note }),
  withdraw: (entry: number) => request<{ ok: boolean }>('DELETE', `/api/compat/results/${entry}`),
  apply: (id: number, use?: number) => post<{ state: string }>(`/api/games/${id}/compat/apply`, { confirm: true, use }),
  cfg: (id: number, existing: string, use?: number) =>
    post<{ name: string; text: string; diff: string[]; note: string }>(`/api/games/${id}/compat/cfg`, { existing, use }),
  session: () => get<{ session: SettingsSession | null }>('/api/compat/session'),
  restore: () => post<{ state: string; items: string[]; kept: { item: string; reason: string }[] }>('/api/compat/session/restore'),
  preflight: (id: number) => get<Preflight>(`/api/games/${id}/preflight`),
  symptoms: () => get<{ id: string; label: string }[]>('/api/doctor/symptoms'),
  diagnose: (symptom: string, gameId: number | null, tried: string[]) => post<Diagnosis>('/api/doctor', { symptom, gameId, tried }),
  tests: () => get<{ tests: { id: string; label: string; state: CheckState; text: string; how: string }[] }>('/api/doctor/tests'),
  report: (gameId: number | null) => get<Record<string, unknown>>(`/api/doctor/report${gameId ? `?gameId=${gameId}` : ''}`),
}

export const STATE_WORD: Record<CheckState, string> = { pass: 'OK', warn: 'Look at this', fail: 'Problem', unknown: "Can't tell" }
export const STATE_BADGE: Record<CheckState, string> = { pass: 'supported', warn: 'unverified', fail: 'unsupported', unknown: 'unknown' }

export function saveText(name: string, text: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }))
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}

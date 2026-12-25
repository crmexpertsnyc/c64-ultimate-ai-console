import { get, post, request } from './api'
import { currentProfile } from './profile'

export interface Kind { kind: 'logical' | 'raw' | 'flux'; name: string; about: string; use: string }
export interface BadSector { track: number; sector: number; why: string }
export interface DiskNote { id: number; sha256: string; name: string; format: string; size: number; label: string | null; dated: string | null; note: string | null
  photo: boolean; status: 'complete' | 'partial' | 'raw' | null; tool: string | null; bad: BadSector[]; kind: Kind | null; kept: boolean; here?: boolean
  reads: { name: string; size: number; sha256: string; bad: number | null; missing: number | null }[] }
export interface DiskLook { mediaId: number; name: string; format: string; sha256: string; kind: Kind | null; note: DiskNote | null
  files: { index: number; name: string; type: string; blocks: number; basic: boolean; damaged: boolean }[]
  damage: { sectors: number; hasMap: boolean; missing: number; bad: BadSector[]; odd: boolean } | null }
export interface Guide { tool: string; name: string; drives: string[]; problems: string[]; steps: string[]; limits: string; tools: { id: string; name: string }[] }
export interface Listing { name: string; source: string; exact: boolean; machineCode: number }

async function raw<T>(url: string, body: BodyInit): Promise<T> {
  const res = await fetch(url, { method: 'POST', body, headers: { 'X-C64-Source': 'ui', 'X-C64-Profile': currentProfile() } })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'The files could not be sent.')
  return data
}

export const preserveApi = {
  guide: (tool: string, source: number, target: number, others: string) => {
    const q = new URLSearchParams({ tool, source: String(source), target: String(target) })
    others.split(/[ ,]+/).filter((x) => /^\d+$/.test(x)).forEach((x) => q.append('others', x))
    return get<Guide>(`/api/preserve/guide?${q}`)
  },
  look: (mediaId: number) => get<DiskLook>(`/api/media/${mediaId}/look`),
  listing: (mediaId: number, index: number) => get<Listing>(`/api/media/${mediaId}/listing?index=${index}`),
  list: () => get<{ items: DiskNote[] }>('/api/archive'),
  note: (b: { mediaId?: number; noteId?: number; label: string; dated: string; note: string }) => request<DiskNote>('PUT', '/api/archive/note', b),
  photo: (id: number, f: File) => raw<{ ok: boolean }>(`/api/archive/${id}/photo`, f),
  bringIn: (files: File[], title: string, tool: string) => {
    const q = new URLSearchParams({ title, tool })
    files.forEach((f) => { q.append('name', f.name); q.append('size', String(f.size)) })
    return raw<DiskNote & { gameId: number | null }>(`/api/archive/import?${q}`, new Blob(files))
  },
  verify: (doc: unknown) => post<{ same: string[]; changed: string[]; missing: string[]; ok: boolean }>('/api/archive/verify', doc),
}

export const STATUS = { complete: 'Every sector was read', partial: 'Not complete', raw: 'Kept as it was recorded' }

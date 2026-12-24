import { get, patch, request } from './api'

export interface CardAnswer { text: string; source: 'you' | 'manual' | 'guide' | 'library' | 'files' | 'app'; sure: boolean
  manual?: string; edition?: string; page?: number; url?: string }
export interface CardRow { field: string; name: string; answers: CardAnswer[]; disagree: boolean; yours: string | null }
export interface QuickCardData { gameId: number; title: string; rows: CardRow[]; known: number }
export interface Manual { id: number; gameId: number | null; title: string; edition: string; platform: string; filename: string; size: number
  pages: number; readable: number; shareAi: boolean }
export interface Hit { manualId: number; title: string; edition: string; page: number; snippet: string; sure: boolean; url: string }
export interface Privacy { ai: string | null; search: string | null; rows: { what: string; when: string; sent: string }[]; never: string[] }

export const manualsApi = {
  card: (id: number) => get<QuickCardData>(`/api/games/${id}/card`),
  edit: (id: number, field: string, text: string) => request<QuickCardData>('PUT', `/api/games/${id}/card`, { field, text }),
  list: (game?: number) => get<{ manuals: Manual[] }>(`/api/manuals${game ? `?game=${game}` : ''}`),
  add: async (file: File, game: number | null, edition: string): Promise<Manual> => {
    const q = new URLSearchParams({ filename: file.name, edition, ...(game ? { game: String(game) } : {}) })
    const r = await fetch(`/api/manuals?${q}`, { method: 'POST', body: file, headers: { 'X-C64-Source': 'ui' } })
    const body = await r.json().catch(() => null)
    if (!r.ok) throw new Error(body?.detail ?? `The manual could not be added (${r.status})`)
    return body
  },
  share: (id: number, shareAi: boolean) => patch<Manual>(`/api/manuals/${id}`, { shareAi }),
  remove: (id: number) => request<{ ok: boolean }>('DELETE', `/api/manuals/${id}`),
  search: (q: string, game?: number) => get<{ hits: Hit[] }>(`/api/manuals/search?${new URLSearchParams({ q, ...(game ? { game: String(game) } : {}) })}`),
  privacy: () => get<Privacy>('/api/ai/privacy'),
}

export const SOURCE: Record<CardAnswer['source'], string> = {
  you: 'you wrote this', manual: 'manual', guide: 'AI guide, not checked', library: 'library, not checked', files: 'from the files', app: 'general advice',
}
/** Where a line of the card comes from. */
export const sourceText = (a: CardAnswer) =>
  a.source === 'manual' ? `${a.manual}${a.edition ? `, ${a.edition}` : ''}, page ${a.page}` : SOURCE[a.source]

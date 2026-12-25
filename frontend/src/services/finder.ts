import { get, post } from './api'

export interface FoundFolder {
  path: string; files: number; bytes: number; kinds: Record<string, number>; music: number; cloud: number; zips: number; new: number
  removable: boolean; examples: string[]; added: boolean; hidden: boolean; there: boolean
}
export interface FinderStatus {
  search: { running: boolean; folders: number; files: number; place: string | null; error: string | null }
  at: string | null; found: FoundFolder[]; few: number; closed: number; places: string[]; library: string[]
}

export const finder = {
  status: () => get<FinderStatus>('/api/finder'),
  search: () => post<FinderStatus>('/api/finder/search'),
  cancel: () => post('/api/finder/cancel'),
  hide: (path: string, hidden: boolean) => post<FinderStatus>('/api/finder/hide', { path, hidden }),
  add: (path: string, cloudToo: boolean) => post<FinderStatus>('/api/finder/add', { path, cloudToo }),
}

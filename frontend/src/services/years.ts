import { get, post } from './api'

export interface YearSuggestion {
  key: string; title: string; where: 'app' | 'stick'
  /** What the app shows now; the year of a later version, or not known. */
  year: number | null
  first: number; releases: number
  /** More than one release from that time says so. */
  sure: boolean
}
export interface YearStatus {
  job: { running: boolean; done: number; total: number; current: string | null; error: string | null }
  ready: boolean; titles: number; toLookUp: number; unknown: number; suggestions: YearSuggestion[]
}

export const years = {
  status: () => get<YearStatus>('/api/years'),
  lookUp: () => post<YearStatus>('/api/years/look-up'),
  cancel: () => post<YearStatus>('/api/years/cancel'),
  answer: (keys: string[], accept: boolean) => post<YearStatus & { changed: number }>('/api/years/answer', { keys, accept }),
}

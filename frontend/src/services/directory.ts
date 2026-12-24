export type SiteUse = 'news' | 'loads' | 'store'
export interface Site {
  section: string
  name: string
  url: string
  note: string | null
  news: boolean
  loads: boolean
  store: boolean
  state: 'ok' | 'blocked' | 'down' | 'taken' | null
}

/** Every word of the search must be in the site's name, address or section. */
export function matchesSite(s: Site, q: string, use: SiteUse | '' = ''): boolean {
  if (use && !s[use]) return false
  const text = `${s.name} ${s.url} ${s.section}`.toLowerCase()
  return q.toLowerCase().split(/\s+/).every((w) => text.includes(w))
}

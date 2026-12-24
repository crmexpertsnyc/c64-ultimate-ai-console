export interface StoreItem {
  id: string; shop: string; maker: string; title: string; url: string
  price: number | null; fullPrice: number | null; currency: string | null
  image: string | null; images: string[]; formats: string[]; stock: 'in' | 'preorder' | 'out'
  text: string; released: string | null; seen?: string | null; rank?: number | null
}
export interface StoreData {
  items: StoreItem[]
  shops: { key: string; name: string; country: string; home: string; count: number; checkedAt: string | null; error: string | null }[]
  links: { name: string; country: string; url: string }[]
  loading: boolean
}
export type StoreSort = 'featured' | 'newest' | 'low' | 'high' | 'title'

/** Rough rates to US dollars: only used to put prices in different currencies in order, never shown. */
const USD: Record<string, number> = { USD: 1, EUR: 1.15, GBP: 1.33, CAD: 0.72, AUD: 0.66, PLN: 0.27, CHF: 1.25, SEK: 0.105, NOK: 0.1, DKK: 0.155, JPY: 0.0065 }
export const roughUsd = (i: StoreItem): number | null => i.price === null ? null : i.price * (USD[i.currency ?? 'USD'] ?? 1)

export function matchesFilters(i: StoreItem, f: { q: string; shop: string; format: string; soldOut: boolean; sale: boolean }): boolean {
  const words = f.q.toLowerCase().split(/\s+/).filter(Boolean)
  const text = `${i.title} ${i.maker}`.toLowerCase()
  return words.every((w) => text.includes(w)) && (!f.shop || i.shop === f.shop) && (!f.format || i.formats.includes(f.format))
    && (f.soldOut || i.stock !== 'out') && (!f.sale || i.fullPrice !== null)
}

const when = (i: StoreItem) => i.released ?? i.seen ?? ''

export function sortItems(items: StoreItem[], sort: StoreSort): StoreItem[] {
  const last = (v: number | null) => v ?? Infinity
  const out = [...items]
  if (sort === 'title') return out.sort((a, b) => a.title.localeCompare(b.title))
  if (sort === 'low') return out.sort((a, b) => last(roughUsd(a)) - last(roughUsd(b)))
  if (sort === 'high') return out.sort((a, b) => (roughUsd(b) ?? -1) - (roughUsd(a) ?? -1))
  out.sort((a, b) => when(b).localeCompare(when(a)))
  if (sort === 'newest') return out
  // Only itch.io says what sells best. Alternate its best sellers with the publishers' shops, taking a game from each shop
  // in turn, so one site doesn't fill the first screen.
  const best = out.filter((i) => i.rank).sort((a, b) => a.rank! - b.rank!)
  const shops = new Map<string, StoreItem[]>()
  for (const i of out) if (!i.rank && i.shop !== 'itch') shops.set(i.shop, [...(shops.get(i.shop) ?? []), i])
  const others: StoreItem[] = []
  for (let n = 0; [...shops.values()].some((l) => n < l.length); n++) for (const l of shops.values()) if (l[n]) others.push(l[n])
  const mixed: StoreItem[] = []
  for (let n = 0; n < Math.max(best.length, others.length); n++) { if (best[n]) mixed.push(best[n]); if (others[n]) mixed.push(others[n]) }
  return [...mixed, ...out.filter((i) => !i.rank && i.shop === 'itch')]
}

/** "VAN HELSING (Budget C64 Disk) PRE-ORDER" and "Van Helsing – C64" are the same game. */
export function gameKey(title: string): string {
  const t = title.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
  return t.replace(/[([].*?[)\]]/g, ' ').split(/\s[-–—:]\s/)[0]
    .replace(/\b(c-?64|commodore 64|pre-?order|out now|gold|edition|deluxe|limited|collector'?s?|disk|tape|cartridge|usb)\b/g, ' ')
    .replace(/[^a-z0-9]+/g, ' ').trim()
}

export function offersFor(item: StoreItem, all: StoreItem[]): StoreItem[] {
  const key = gameKey(item.title)
  return key.length < 3 ? [] : all.filter((i) => i.id !== item.id && gameKey(i.title) === key).slice(0, 8)
}

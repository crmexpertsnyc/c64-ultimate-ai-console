import type { GamePlace } from '../shared/types'

/** The same words everywhere for where a game is. */
export const PLACE = {
  app: { label: 'In my app', tip: 'Saved in the library on this PC. Play it in the browser or send it to your C64.' },
  c64: { label: 'On my C64', tip: "On the USB stick or SD card of your C64 Ultimate. Also starts from the C64's own menu, without this app." },
  teensyrom: { label: 'On my TeensyROM', tip: 'On the storage of your TeensyROM cartridge. Starts from the cartridge.' },
  online: { label: 'Online, not saved', tip: 'In an online catalog. It is saved in your app when you add or play it.' },
  nowhere: { label: 'File not found', tip: 'The file is gone from this PC, and no copy is known.' },
} as const
export type PlaceName = keyof typeof PLACE

export const FILTERS = {
  app: 'In my app', c64: 'On my C64', teensyrom: 'On my TeensyROM',
  'only-app': 'Only in my app', 'only-c64': 'Only on my C64', 'only-teensyrom': 'Only on my TeensyROM', nowhere: 'File not found',
} as const
export type PlaceFilter = keyof typeof FILTERS
export const isFilter = (x: string | null): x is PlaceFilter => !!x && Object.hasOwn(FILTERS, x)

export interface PlaceCounts {
  counts: Record<PlaceFilter, number>
  volumes: { id: number; label: string; place: string; connected: boolean; lastSeen: string | null; listedAt: string | null; notInApp: number }[]
}

export const matchText = (place: PlaceName, match: 'likely' | 'version') =>
  PLACE[place].label.replace(/^On/, match === 'likely' ? 'Probably on' : 'Other version on')

/** "On my C64 · 1 of 2 files · not connected": never says more than is known. */
export function placeText(p: GamePlace): string {
  const label = p.match ? matchText(p.place, p.match) : PLACE[p.place].label
  return [label, p.files !== null && p.files < p.of ? `${p.files} of ${p.of} files` : null,
    p.connected ? null : 'not connected'].filter(Boolean).join(' · ')
}

/** Which filters to offer: the three places, the others only when they say something. */
export function shownFilters(c: PlaceCounts['counts'], picked: PlaceFilter | null): PlaceFilter[] {
  const copies = c.c64 + c.teensyrom > 0
  return (Object.keys(FILTERS) as PlaceFilter[]).filter((f) => f === picked || f === 'app' || f === 'c64'
    || (f === 'only-app' ? copies : c[f] > 0))
}

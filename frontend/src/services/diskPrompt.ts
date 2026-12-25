/**
 * "INSERT DISK 2 SIDE B AND PRESS SPACE": which disk does the game ask for?
 *
 * Reads only the words the C64 has on its own text screen. A question becomes a suggestion after it was read several
 * times, in new pictures. Nothing is changed by itself unless the player allowed that for this session, and even then
 * any doubt (a missing disk, a save disk, text that isn't clear, a key press) leaves it to the player.
 */

export interface PromptDisk { number: number; disk: number | null; side: string | null; role?: string | null; label?: string | null }
export interface DiskPrompt {
  kind: 'disk' | 'flip' | 'save' | 'unclear'
  disk: number | null
  side: 'A' | 'B' | null
  /** The key the screen names for going on. */
  key: 'SPACE' | 'RETURN' | 'FIRE' | null
  line: string
}

const NUM: Record<string, number> = { ONE: 1, TWO: 2, THREE: 3, FOUR: 4, FIVE: 5, SIX: 6 }
const VERB = String.raw`(?:INSERT|PUT|PLACE|TURN|FLIP|CHANGE|SWAP|SWITCH|REPLACE|NEED|ENTER|EINLEGEN|LEGE|WENDEN|WECHSELN|BITTE|PLEASE)`
const THING = String.raw`(?:DIS[KC](?:ETTE)?S?|SIDE|SEITE)`
const ASKS = new RegExp(String.raw`\b${VERB}\b[^/]*\b${THING}\b|\b${THING}\b[^/]*\b${VERB}\b`)
const NOT_ASKING = /\b(?:DO NOT|DON'T|NEVER|WITHOUT|NICHT|NOT NEEDED)\b/
const SAVE = /\b(?:SAVE|SAVED|DATA|CHARACTER|PLAYER|SCENARIO|GAME|SPEICHER|SPIELSTAND|BLANK|FORMATTED)\b[- ]*(?:GAME[- ]*)?DIS[KC]/

/** What the text screen asks for, or null when it is about something else. */
export function readDiskPrompt(text: string): DiskPrompt | null {
  const t = text.toUpperCase()
  const m = ASKS.exec(t)
  if (!m) return null
  const at = m.index
  const line = t.slice(Math.max(0, t.lastIndexOf(' / ', at)), at + 160).replace(/^ \/ /, '')
  if (NOT_ASKING.test(line)) return null
  const number = /\bDIS[KC](?:ETTE)?\s*(?:NUMBER|NO\.?|NR\.?|#)?\s*(\d{1,2}|ONE|TWO|THREE|FOUR|FIVE|SIX|[A-D])\b(?!')/.exec(line)
  const side = /\b(?:SIDE|SEITE)\s*(?:#\s*)?([AB12]|ONE|TWO)\b/.exec(line)
  const key = /\b(?:PRESS|HIT|PUSH|DRUCKEN?)?\s*(?:THE\s+)?(SPACE|LEERTASTE|RETURN|ENTER|FIRE|BUTTON|FEUER)\b/.exec(line)
  const disk = number ? NUM[number[1]] ?? (/\d/.test(number[1]) ? Number(number[1]) : number[1].charCodeAt(0) - 64) : null
  const letter = side ? (/^(?:A|1|ONE)$/.test(side[1]) ? 'A' as const : 'B' as const) : null
  const kind = SAVE.test(line) ? 'save' : disk !== null || letter ? 'disk'
    : /\b(?:FLIP|TURN|OTHER SIDE|WENDEN)\b/.test(line) ? 'flip' : 'unclear'
  return { kind, disk, side: letter, line: line.trim().slice(0, 80),
    key: !key ? null : /SPACE|LEER/.test(key[1]) ? 'SPACE' : /RETURN|ENTER/.test(key[1]) ? 'RETURN' : 'FIRE' }
}

export type Answer =
  | { ok: true; number: number }
  | { ok: false; why: 'missing' | 'inserted' | 'unclear' | 'save'; choices?: number[] }

/** Which file that is. Never another disk in place of a missing one. */
export function answerPrompt(p: DiskPrompt, disks: PromptDisk[], current: number | null): Answer {
  const games = disks.filter((d) => d.role !== 'save')
  if (p.kind === 'save') return { ok: false, why: 'save', choices: disks.filter((d) => d.role === 'save').map((d) => d.number) }
  if (p.kind === 'unclear') return { ok: false, why: 'unclear' }
  const now = games.find((d) => d.number === current)
  const sided = games.some((d) => d.side)
  let hit: PromptDisk | undefined
  if (p.kind === 'flip') {
    if (!now) return { ok: false, why: 'unclear' }
    if (sided) hit = games.find((d) => d.disk === now.disk && d.side === (now.side === 'B' ? 'A' : 'B'))
    else if (games.length === 2) hit = games.find((d) => d !== now)
    else return { ok: false, why: 'unclear' }
  } else if (sided) hit = games.find((d) => d.disk === (p.disk ?? now?.disk ?? 1) && d.side === (p.side ?? 'A'))
  else if (p.disk !== null) hit = p.side === 'B' ? undefined : games.find((d) => d.number === p.disk)
  else hit = games.length === 2 ? games.find((d) => d.number === (p.side === 'B' ? 2 : 1)) : undefined
  if (!hit) return { ok: false, why: 'missing' }
  return hit.number === current ? { ok: false, why: 'inserted' } : { ok: true, number: hit.number }
}

export interface Seen { prompt: DiskPrompt; answer: Answer; sure: boolean }

/** Reads must be new pictures of the same question. One question gives one suggestion until it has left the screen. */
export class DiskPromptWatch {
  static readonly READS = 3
  static readonly SPAN = 1500
  static readonly STALE = 5000
  private line = ''
  private first = 0
  private reads = 0
  private lastAt = -1
  private freshAt = 0
  private done = ''

  /** `at`: when the picture was taken (its own clock). `typed`: the player just pressed something. */
  update(sample: { at: number; text: string } | null, disks: PromptDisk[], current: number | null, now: number, typed = false): Seen | null {
    if (!sample) return null
    if (sample.at !== this.lastAt) { this.lastAt = sample.at; this.freshAt = now } else {
      if (now - this.freshAt > DiskPromptWatch.STALE) this.forget()
      return null                                             // the same picture again proves nothing
    }
    const prompt = readDiskPrompt(sample.text)
    if (!prompt) { this.forget(); this.done = ''; return null }
    if (prompt.line !== this.line || typed) { this.line = prompt.line; this.first = now; this.reads = 0 }
    this.reads += 1
    if (this.done === prompt.line) return null
    const answer = answerPrompt(prompt, disks, current)
    return { prompt, answer, sure: this.reads >= DiskPromptWatch.READS && now - this.first >= DiskPromptWatch.SPAN }
  }

  /** The question was answered or dismissed. */
  handled() { this.done = this.line }
  private forget() { this.line = ''; this.reads = 0 }
}

/** Changing by itself: only what the player allowed, for a file known to work, a clear question and a disk that is there. */
export function mayChange(seen: Seen | null, s: { allowed: boolean; tested: boolean; writable: boolean; loading: boolean }): boolean {
  return !!seen && seen.sure && seen.answer.ok && seen.prompt.kind !== 'unclear' && s.allowed && s.tested && !s.writable && !s.loading
}

const DISKS = ['d64', 'd71', 'd81', 'g64', 'g71']
/** The emulator counts only the disks of its bundle; the file list can hold programs too. */
export const bundleIndex = (files: { format: string }[], n: number) =>
  DISKS.includes(files[n]?.format) ? files.slice(0, n).filter((f) => DISKS.includes(f.format)).length : -1
export const fileOfBundle = (files: { format: string }[], d: number) => {
  const hits = files.map((f, n) => [f, n] as const).filter(([f]) => DISKS.includes(f.format))
  return hits[d]?.[1] ?? 0
}

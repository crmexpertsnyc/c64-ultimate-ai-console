/** Coloring and comparing program text. No page code here, so it can be tested on its own. */
export type Part = { text: string; kind: 'word' | 'text' | 'note' | 'number' | 'control' | '' }

const BASIC = ('RESTORE RETURN GOSUB INPUT# INPUT PRINT# PRINT VERIFY RIGHT$ LEFT$ CLOSE NEXT DATA READ GOTO STOP THEN STEP POKE PEEK CHR$ STR$ MID$ '
  + 'WAIT LOAD SAVE CONT LIST TAB( SPC( OPEN DIM LET RUN REM END FOR CLR CMD SYS GET NEW DEF NOT AND SGN INT ABS USR FRE POS SQR RND LOG EXP COS '
  + 'SIN TAN ATN LEN VAL ASC IF ON TO FN OR GO').split(' ')

export function colorBasic(line: string): Part[] {
  const out: Part[] = []
  const add = (text: string, kind: Part['kind']) => {
    const last = out[out.length - 1]
    if (last && last.kind === kind) last.text += text
    else if (text) out.push({ text, kind })
  }
  const lead = /^\s*\d+/.exec(line)?.[0] ?? ''
  add(lead, 'number')
  let i = lead.length, quoted = false, data = false
  while (i < line.length) {
    const ch = line[i]
    const end = ch === '{' ? line.indexOf('}', i) : -1
    if (end > 0) { add(line.slice(i, end + 1), 'control'); i = end + 1; continue }
    if (ch === '"') { quoted = !quoted; add(ch, 'text'); i++; continue }
    if (quoted) { add(ch, 'text'); i++; continue }
    if (ch === ':') data = false
    if (data) { add(ch, 'text'); i++; continue }
    const up = line.slice(i, i + 8).toUpperCase()
    const word = BASIC.find((w) => up.startsWith(w))
    if (word) {
      add(line.slice(i, i + word.length), 'word'); i += word.length
      if (word === 'REM') { add(line.slice(i), 'note'); break }
      data = word === 'DATA'
      continue
    }
    add(ch, /\d/.test(ch) ? 'number' : ''); i++
  }
  return out
}

export function colorAsm(line: string): Part[] {
  const out: Part[] = []
  const re = /(;.*$)|("[^"]*"?|'.'?)|(\$[0-9a-f]+|%[01]+|\b\d+\b)|(^\s*[a-z_]\w*:)|(\.[a-z]+|\b(?:adc|and|asl|b(?:cc|cs|eq|it|mi|ne|pl|rk|vc|vs)|cl[cdiv]|cmp|cp[xy]|de[cxy]|eor|in[cxy]|jmp|jsr|ld[axy]|lsr|nop|ora|p[hl][ap]|ro[lr]|rt[is]|sbc|se[cdi]|st[axy]|ta[xy]|t[sxy][axs])\b)|([^;"'$%\w.]+|\w+|.)/gi
  for (const m of line.matchAll(re)) out.push({ text: m[0], kind: m[1] ? 'note' : m[2] ? 'text' : m[3] ? 'number' : m[4] ? 'control' : m[5] ? 'word' : '' })
  return out
}

export type DiffRow = { kind: 'same' | 'old' | 'new'; text: string }

/** Line by line. Long texts are compared after the equal beginning and end are set aside. */
export function diff(before: string, after: string): DiffRow[] {
  const a = before.replace(/\n$/, '').split('\n'), b = after.replace(/\n$/, '').split('\n')
  let s = 0, e = 0
  while (s < a.length && s < b.length && a[s] === b[s]) s++
  while (e < a.length - s && e < b.length - s && a[a.length - 1 - e] === b[b.length - 1 - e]) e++
  const x = a.slice(s, a.length - e), y = b.slice(s, b.length - e), mid: DiffRow[] = []
  if (x.length * y.length > 4_000_000) mid.push(...x.map((text) => ({ kind: 'old' as const, text })), ...y.map((text) => ({ kind: 'new' as const, text })))
  else {
    const t = Array.from({ length: x.length + 1 }, () => new Uint16Array(y.length + 1))
    for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) t[i][j] = x[i] === y[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1])
    let i = 0, j = 0
    while (i < x.length || j < y.length) {
      if (i < x.length && j < y.length && x[i] === y[j]) { mid.push({ kind: 'same', text: x[i] }); i++; j++ }
      else if (i < x.length && (j === y.length || t[i + 1][j] >= t[i][j + 1])) mid.push({ kind: 'old', text: x[i++] })
      else mid.push({ kind: 'new', text: y[j++] })
    }
  }
  const same = (rows: string[]): DiffRow[] => rows.map((text) => ({ kind: 'same', text }))
  return [...same(a.slice(0, s)), ...mid, ...same(a.slice(a.length - e))]
}

/** The first free line number for something that is added at the end. */
export function nextLine(source: string): number {
  const last = Math.max(0, ...source.split('\n').map((l) => Number(/^\s*(\d+)/.exec(l)?.[1] ?? 0)))
  return Math.ceil((last + 1) / 100) * 100
}

/** What the C64's own messages mean. */
export const C64_ERRORS: [string, string][] = [
  ['SYNTAX', 'The C64 does not understand the line. Look for a missing quotation mark, bracket or colon, or a typing mistake in a command.'],
  ['TYPE MISMATCH', 'Text and a number are mixed. Names of text variables end with $, and text goes in quotation marks.'],
  ['ILLEGAL QUANTITY', 'A number is too large or too small here. POKE takes 0 to 255, and no result of CHR$ or ASC may fall outside that.'],
  ["UNDEF'D STATEMENT", 'GOTO, GOSUB or THEN goes to a line that is not there.'],
  ['NEXT WITHOUT FOR', 'There is a NEXT without its FOR, or two loops cross each other.'],
  ['RETURN WITHOUT GOSUB', 'The program walked into a subroutine. Put END before it.'],
  ['OUT OF DATA', 'READ wants more values than the DATA lines have.'],
  ['BAD SUBSCRIPT', 'A place outside a list. Use DIM to make the list larger.'],
  ["REDIM'D ARRAY", 'The same list is made twice with DIM, or it was used before DIM.'],
  ['DIVISION BY ZERO', 'Something is divided by 0.'],
  ['OUT OF MEMORY', 'The program and its variables do not fit, or too many GOSUBs were left without RETURN.'],
  ['STRING TOO LONG', 'A text can hold at most 255 characters.'],
]
export function explainStop(stopped: string): string {
  if (stopped === 'end' || stopped === 'stopped') return 'The program ended normally.'
  if (stopped === 'still running') return 'The program was still running when the test stopped. That is normal for a game that never ends.'
  if (stopped === 'waiting for input') return 'The program asks for more input. Type the answers below, one per line, and test again.'
  const hit = C64_ERRORS.find(([name]) => stopped.startsWith(`?${name}`))
  return hit ? hit[1] : 'The program could not go on.'
}

import { useRef } from 'react'
import type { Ref } from 'react'
import { useImperativeHandle } from 'react'
import type { Language, Problem } from '../services/platformApi'
import { colorAsm, colorBasic } from '../services/studioText'

export interface EditorHandle { goTo: (row: number) => void }

/** A plain text field with a colored copy under it: typing, undo and screen readers work as in any text field. */
export function CodeEditor({ value, onChange, language, problems, label = 'Program', ref }: {
  value: string; onChange: (v: string) => void; language: Language; problems: Problem[]; label?: string; ref?: Ref<EditorHandle>
}) {
  const area = useRef<HTMLTextAreaElement>(null)
  const back = useRef<HTMLPreElement>(null)
  useImperativeHandle(ref, () => ({
    goTo(row) {
      const el = area.current
      if (!el) return
      const lines = el.value.split('\n')
      const start = lines.slice(0, row - 1).join('\n').length + (row > 1 ? 1 : 0)
      el.focus()
      el.setSelectionRange(start, start + (lines[row - 1]?.length ?? 0))
      el.scrollTop = Math.max(0, (row - 4) * (el.scrollHeight / Math.max(1, lines.length)))
    },
  }))
  const color = language === 'asm6502' ? colorAsm : colorBasic
  const bad = new Map(problems.map((p) => [p.row, p.warning]))
  const rows = value.split('\n')
  return (
    <div className="code-editor">
      <pre ref={back} aria-hidden="true">{rows.map((line, i) => (
        <span key={i} className={bad.has(i + 1) ? (bad.get(i + 1) ? 'row-warn' : 'row-bad') : undefined}>{rows.length < 3000
          ? color(line).map((p, n) => <span key={n} className={p.kind ? `c-${p.kind}` : undefined}>{p.text}</span>) : line}{'\n'}</span>))}</pre>
      <textarea ref={area} aria-label={label} spellCheck={false} autoCapitalize="off" autoComplete="off" wrap="off" value={value}
        onChange={(e) => onChange(e.target.value)}
        onScroll={(e) => { if (back.current) { back.current.scrollTop = e.currentTarget.scrollTop; back.current.scrollLeft = e.currentTarget.scrollLeft } }} />
    </div>
  )
}

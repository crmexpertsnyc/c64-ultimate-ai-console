import { useMemo, useRef, useState } from 'react'
import { errorMessage } from '../services/api'
import { platformApi } from '../services/platformApi'
import type { Block } from '../services/platformApi'
import { Modal } from './common'
import { useToast } from './Toasts'

export const INKS = ['#000000', '#ffffff', '#9f4e44', '#6abfc6', '#a057a3', '#5cab5e', '#50459b', '#c9d487', '#a1683c', '#6d5412', '#cb7e75', '#626262', '#898989', '#9ae29b', '#887ecb', '#adadad']
export const INK_NAMES = ['Black', 'White', 'Red', 'Cyan', 'Purple', 'Green', 'Blue', 'Yellow', 'Orange', 'Brown', 'Light red', 'Dark gray', 'Gray', 'Light green', 'Light blue', 'Light gray']
type Kind = 'sprite' | 'characters' | 'screen'

function Ink({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return <label className="ink"><span className="ink-dot" style={{ background: INKS[value] }} />{label}{' '}
    <select value={value} onChange={(e) => onChange(Number(e.target.value))}>{INK_NAMES.map((n, i) => <option key={n} value={i}>{n}</option>)}</select></label>
}

/** Cells to draw in with the mouse, a finger, or the arrow keys and space. */
function Grid({ w, h, wide = 1, color, onCell, label }: { w: number; h: number; wide?: number; color: (x: number, y: number) => string; onCell: (x: number, y: number, first: boolean) => void; label: string }) {
  const [at, setAt] = useState({ x: 0, y: 0 })
  const box = useRef<SVGSVGElement>(null)
  const cell = (e: React.PointerEvent) => {
    const r = box.current!.getBoundingClientRect()
    return { x: Math.min(w - 1, Math.max(0, Math.floor((e.clientX - r.left) / r.width * w))), y: Math.min(h - 1, Math.max(0, Math.floor((e.clientY - r.top) / r.height * h))) }
  }
  const key = (e: React.KeyboardEvent) => {
    const d = ({ ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] } as Record<string, number[]>)[e.key]
    if (d) { e.preventDefault(); setAt((p) => ({ x: Math.min(w - 1, Math.max(0, p.x + d[0])), y: Math.min(h - 1, Math.max(0, p.y + d[1])) })) }
    if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); onCell(at.x, at.y, true) }
  }
  return (
    <svg ref={box} className="draw-grid" viewBox={`0 0 ${w * wide} ${h}`} tabIndex={0} role="application" aria-label={`${label}. Column ${at.x + 1}, row ${at.y + 1}. Arrow keys move, space draws.`} onKeyDown={key}
      onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); const c = cell(e); setAt(c); onCell(c.x, c.y, true) }}
      onPointerMove={(e) => { if (e.buttons) { const c = cell(e); if (c.x !== at.x || c.y !== at.y) { setAt(c); onCell(c.x, c.y, false) } } }}>
      {Array.from({ length: h }, (_, y) => Array.from({ length: w }, (_, x) => <rect key={`${x},${y}`} x={x * wide} y={y} width={wide} height={1} fill={color(x, y)} />))}
      <rect className="draw-at" x={at.x * wide} y={at.y} width={wide} height={1} />
    </svg>)
}

/** The letter a screen code shows, close enough to draw with. */
export function glyph(code: number): string {
  const c = code & 127
  if (c === 0) return '@'
  if (c < 27) return String.fromCharCode(64 + c)
  if (c < 32) return '[£]↑←'[c - 27]
  if (c < 64) return String.fromCharCode(c)
  return ({ 64: '─', 65: '♠', 66: '│', 73: '╮', 74: '╰', 75: '╯', 81: '●', 83: '♥', 85: '╭', 87: '○', 88: '♣', 90: '♦', 91: '┼', 93: '│', 94: 'π', 96: ' ', 97: '▌', 98: '▄', 99: '▔', 100: '▁', 101: '▎', 102: '▒', 107: '├', 108: '▗', 109: '└', 110: '┐', 112: '┌', 113: '┴', 114: '┬', 115: '┤', 123: '▖', 124: '▝', 125: '┘', 126: '▘', 127: '▚' } as Record<number, string>)[c] ?? '·'
}
const PALETTE = [32, 160, ...Array.from({ length: 26 }, (_, i) => i + 1), ...Array.from({ length: 10 }, (_, i) => i + 48), 46, 33, 63, 45, 42, 64, 66, 91, 107, 115, 113, 114, 112, 110, 109, 125, 85, 73, 74, 75, 81, 87, 65, 83, 88, 90, 97, 98, 99, 100, 102, 108, 123, 124, 126, 127]

/** Draw a sprite, characters or a whole screen, and add it to the program as BASIC lines. */
export function DrawDialog({ line, onAdd, onClose }: { line: number; onAdd: (source: string, block: Block | null) => void; onClose: () => void }) {
  const toast = useToast()
  const [kind, setKind] = useState<Kind>('sprite')
  const [ink, setInk] = useState(1)
  const [sprite, setSprite] = useState<number[]>(() => Array(63).fill(0))
  const [multi, setMulti] = useState(false)
  const [colors, setColors] = useState([1, 2, 7])
  const [chars, setChars] = useState<{ code: number; bytes: number[] }[]>([{ code: 1, bytes: Array(8).fill(0) }])
  const [which, setWhich] = useState(0)
  const [cells, setCells] = useState(() => ({ chars: Array<number>(1000).fill(32), colors: Array<number>(1000).fill(14) }))
  const [brush, setBrush] = useState(81)
  const [reverse, setReverse] = useState(false)
  const [frame, setFrame] = useState([14, 6])
  const setBit = useRef(true)

  const w = multi ? 12 : 24
  const spriteAt = (x: number, y: number) => multi ? (sprite[y * 3 + (x >> 2)] >> (6 - (x & 3) * 2)) & 3 : (sprite[y * 3 + (x >> 3)] >> (7 - (x & 7))) & 1
  const paintSprite = (x: number, y: number, first: boolean) => setSprite((old) => {
    const next = [...old], i = y * 3 + (multi ? x >> 2 : x >> 3)
    if (multi) { const sh = 6 - (x & 3) * 2; if (first) setBit.current = spriteAt(x, y) !== ink; next[i] = (next[i] & ~(3 << sh)) | ((setBit.current ? ink : 0) << sh) }
    else { const bit = 1 << (7 - (x & 7)); if (first) setBit.current = !(next[i] & bit); next[i] = setBit.current ? next[i] | bit : next[i] & ~bit }
    return next
  })
  // 1 = shared color 1, 2 = the sprite's own color, 3 = shared color 2: the order the video chip uses
  const inkOf = (v: number) => v === 0 ? INKS[6] : multi ? INKS[[0, colors[1], colors[0], colors[2]][v]] : INKS[colors[0]]
  const paintChar = (x: number, y: number, first: boolean) => setChars((all) => all.map((c, i) => {
    if (i !== which) return c
    const bit = 1 << (7 - x), bytes = [...c.bytes]
    if (first) setBit.current = !(bytes[y] & bit)
    bytes[y] = setBit.current ? bytes[y] | bit : bytes[y] & ~bit
    return { ...c, bytes }
  }))
  const paintCell = (i: number) => setCells((s) => ({ chars: s.chars.map((v, n) => n === i ? (brush & 127) | (reverse || brush > 127 ? 128 : 0) : v), colors: s.colors.map((v, n) => n === i ? ink : v) }))
  const add = async () => {
    const data = kind === 'sprite' ? { bytes: sprite, colors, multicolor: multi } : kind === 'characters' ? { chars } : { ...cells, frame }
    try { const r = await platformApi.draw(kind, data, line); onAdd(r.source, r.block); onClose() } catch (e) { toast(errorMessage(e), 'error') }
  }
  const screen = useMemo(() => cells.chars.map((c, i) => {
    const rev = c > 127
    return <button key={i} tabIndex={-1} style={{ color: rev ? INKS[frame[1]] : INKS[cells.colors[i]], background: rev ? INKS[cells.colors[i]] : undefined }}
      data-cell={i}>{glyph(c)}</button>
  }), [cells, frame])
  const fromEvent = (t: EventTarget) => (t as HTMLElement).dataset?.cell
  return (
    <Modal open title="Draw" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn btn-primary" onClick={add}>Add to the program</button></>}>
      <div className="seg" role="tablist">{(['sprite', 'characters', 'screen'] as Kind[]).map((k) => <button key={k} role="tab" aria-selected={kind === k} className={`seg-btn ${kind === k ? 'on' : ''}`} onClick={() => setKind(k)}>{{ sprite: 'Sprite', characters: 'Characters', screen: 'Screen' }[k]}</button>)}</div>
      {kind === 'sprite' && <>
        <Grid w={w} h={21} wide={multi ? 2 : 1} label="Sprite, 24 by 21 dots" color={(x, y) => inkOf(spriteAt(x, y))} onCell={paintSprite} />
        <div className="row-actions"><label><input type="checkbox" checked={multi} onChange={(e) => { setMulti(e.target.checked); setInk(2) }} /> Several colors (dots are twice as wide)</label>
          <button className="btn btn-sm" onClick={() => setSprite(Array(63).fill(0))}>Clear</button></div>
        <div className="row-actions"><Ink label="Sprite" value={colors[0]} onChange={(v) => setColors([v, colors[1], colors[2]])} />
          {multi && <><Ink label="Shared 1" value={colors[1]} onChange={(v) => setColors([colors[0], v, colors[2]])} /><Ink label="Shared 2" value={colors[2]} onChange={(v) => setColors([colors[0], colors[1], v])} />
            <label>Draw with <select value={ink} onChange={(e) => setInk(Number(e.target.value))}><option value={2}>Sprite color</option><option value={1}>Shared 1</option><option value={3}>Shared 2</option></select></label></>}</div></>}
      {kind === 'characters' && <>
        <div className="draw-small"><Grid w={8} h={8} label="Character, 8 by 8 dots" color={(x, y) => chars[which].bytes[y] >> (7 - x) & 1 ? INKS[1] : INKS[6]} onCell={paintChar} /></div>
        <div className="row-actions">{chars.map((c, i) => <button key={i} className={`chip ${i === which ? 'on' : ''}`} onClick={() => setWhich(i)}>{glyph(c.code)} ({c.code})</button>)}
          <button className="btn btn-sm" disabled={chars.length >= 64} onClick={() => { const used = new Set(chars.map((c) => c.code)); let code = 1; while (used.has(code)) code++; setChars([...chars, { code, bytes: Array(8).fill(0) }]); setWhich(chars.length) }}>Another character</button></div>
        <label>Replaces screen code <input type="number" min={0} max={255} value={chars[which].code} onChange={(e) => setChars(chars.map((c, i) => i === which ? { ...c, code: Math.min(255, Math.max(0, Number(e.target.value))) } : c))} /> ({glyph(chars[which].code)})</label>
        <p className="muted small">Put these lines at the start of your program: they clear all variables.</p></>}
      {kind === 'screen' && <>
        <div className="draw-screen" style={{ background: INKS[frame[1]], borderColor: INKS[frame[0]] }}
          onPointerDown={(e) => { const i = fromEvent(e.target); if (i) paintCell(Number(i)) }} onPointerOver={(e) => { const i = fromEvent(e.target); if (i && e.buttons) paintCell(Number(i)) }}>{screen}</div>
        <div className="draw-palette" role="group" aria-label="Characters">{PALETTE.map((c) => <button key={c} className={brush === c ? 'on' : ''} aria-label={`Character ${c}`} onClick={() => setBrush(c)}>{c === 160 ? '█' : glyph(c)}</button>)}</div>
        <div className="row-actions"><Ink label="Color" value={ink} onChange={setInk} /><Ink label="Border" value={frame[0]} onChange={(v) => setFrame([v, frame[1]])} /><Ink label="Background" value={frame[1]} onChange={(v) => setFrame([frame[0], v])} />
          <label><input type="checkbox" checked={reverse} onChange={(e) => setReverse(e.target.checked)} /> Reversed</label>
          <button className="btn btn-sm" onClick={() => setCells({ chars: Array(1000).fill(32), colors: Array(1000).fill(14) })}>Clear</button></div></>}
      <p className="muted small">It is added as lines from {line}. Nothing is sent to the C64.</p>
    </Modal>
  )
}

import { useEffect, useState } from 'react'
import { Card } from './common'

type Seen = { index: number; name: string; held: string[]; raw: string }
const NAMES: Record<number, string> = { 12: '↑', 13: '↓', 14: '←', 15: '→', 0: 'FIRE', 1: 'FIRE (B)', 2: 'X', 3: 'Y', 8: 'Select', 9: 'Start' }

function look(): Seen[] {
  const raw = Array.from((navigator as Navigator & { rawGamepads?: () => (Gamepad | null)[] }).rawGamepads?.() ?? [])
  return Array.from(navigator.getGamepads?.() ?? []).filter((p): p is Gamepad => !!p?.connected).map((p) => {
    const held = p.buttons.flatMap((b, i) => (b.pressed ? [NAMES[i] ?? `button ${i}`] : []))
    const [x = 0, y = 0] = p.axes
    if (y < -0.55) held.push('↑'); if (y > 0.55) held.push('↓')
    if (x < -0.55) held.push('←'); if (x > 0.55) held.push('→')
    const r = raw.find((q) => q?.index === p.index)
    return { index: p.index, name: p.id.split('(')[0].trim() || 'Controller', held: [...new Set(held)],
      raw: r ? `buttons ${r.buttons.flatMap((b, i) => (b.pressed ? [i] : [])).join(',') || '–'} · axes ${r.axes.map((a) => +a.toFixed(2)).join(' ')}` : '' }
  })
}

/** 🎮 Shows live what the app gets from each joystick or gamepad plugged into this PC. */
export function PadTester({ port, canPlay }: { port: number; canPlay: boolean }) {
  const [pads, setPads] = useState<Seen[]>([])
  useEffect(() => {
    let raf = 0, last = ''
    const tick = () => {
      const now = look()
      const key = JSON.stringify(now)
      if (key !== last) { last = key; setPads(now) }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [])
  return (
    <Card title="🎮 PC joystick test">
      {pads.length === 0 ? <p className="muted">Plug in a joystick or gamepad and press one of its buttons.</p> : (
        <ul className="pad-list">
          {pads.map((p) => (
            <li key={p.index}>
              <strong>{p.name}</strong> <span className="muted small">#{p.index + 1}</span>{' '}
              {p.held.length ? p.held.map((h) => <span key={h} className="badge badge-ok">{h}</span>) : <span className="muted">nothing pressed</span>}
              {p.raw && <div className="muted small">{p.raw}</div>}
            </li>
          ))}
        </ul>
      )}
      <p className="muted small">Move the stick and press fire: each should light up here.
        {canPlay && ` On this page and on C64 Screen it also moves the joystick in port ${port} of your C64.`}
        {' '}An adapter can show up as two controllers; the app listens to both.</p>
    </Card>
  )
}

import { useEffect, useRef, useState } from 'react'
import { useToast } from '../components/Toasts'
import { canCaptureMouse, useMouseCapture } from '../hooks/useMouseCapture'
import { Remainder, closeMouse, mouse, setMouseErrorHandler } from '../services/mouseSocket'
import type { MouseButtonName } from '../services/mouseSocket'

const TAP_MS = 250
const TAP_DISTANCE = 8
const SCROLL_STEP = 28          // finger travel (px) per wheel click
const SPEED_KEY = 'c64.mouse.speed'

/**
 * Trackpad for the C64's mouse (port 1). Fingers: one moves, a tap clicks, two scroll, a two-finger tap
 * right-clicks. With a real mouse: click the pad to hand the mouse to the C64, Esc gives it back.
 */
export function MousePad() {
  const toast = useToast()
  const padRef = useRef<HTMLDivElement>(null)
  const [speed, setSpeed] = useState(() => {
    try { return Number(localStorage.getItem(SPEED_KEY)) || 0.8 } catch { return 0.8 }
  })
  const [held, setHeld] = useState<MouseButtonName | null>(null)
  const { captured, capture } = useMouseCapture(padRef, () => speed)
  const fingers = useRef(new Map<number, { x: number; y: number }>())
  const gesture = useRef({ start: 0, travel: 0, most: 0 })
  const rest = useRef({ x: new Remainder(), y: new Remainder(), wheel: new Remainder() })

  useEffect(() => {
    setMouseErrorHandler((m) => toast(m, 'error'))
    return closeMouse
  }, [toast])

  const changeSpeed = (v: number) => {
    setSpeed(v)
    try { localStorage.setItem(SPEED_KEY, String(v)) } catch { /* ignored */ }
  }

  const down = (e: React.PointerEvent) => {
    if (captured) return
    if (e.pointerType === 'mouse') {
      if (e.button === 0 && canCaptureMouse) void capture()
      return
    }
    e.currentTarget.setPointerCapture(e.pointerId)
    if (!fingers.current.size) gesture.current = { start: Date.now(), travel: 0, most: 0 }
    fingers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    gesture.current.most = Math.max(gesture.current.most, fingers.current.size)
  }

  const move = (e: React.PointerEvent) => {
    const last = fingers.current.get(e.pointerId)
    if (!last) return
    const dx = e.clientX - last.x, dy = e.clientY - last.y
    fingers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    gesture.current.travel += Math.hypot(dx, dy)
    if (gesture.current.most > 1) {
      mouse.wheel(rest.current.wheel.take(dy / SCROLL_STEP / fingers.current.size))
    } else {
      mouse.move(rest.current.x.take(dx * speed), rest.current.y.take(dy * speed))
    }
  }

  const up = (e: React.PointerEvent, cancelled = false) => {
    if (!fingers.current.delete(e.pointerId) || fingers.current.size) return
    const g = gesture.current
    if (!cancelled && Date.now() - g.start < TAP_MS && g.travel < TAP_DISTANCE * g.most) {
      mouse.button('tap', g.most > 1 ? 'right' : 'left')
    }
  }

  const release = (b: MouseButtonName) => {
    if (held !== b) return
    setHeld(null)
    mouse.button('release', b)
  }

  const button = (b: MouseButtonName, label: string) => (
    <button type="button" className={`joy-btn mouse-btn ${held === b ? 'held' : ''}`} aria-label={`${b} mouse button (hold)`}
      onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); setHeld(b); mouse.button('press', b) }}
      onPointerUp={() => release(b)} onPointerCancel={() => release(b)} onLostPointerCapture={() => release(b)}
      onContextMenu={(e) => e.preventDefault()}>{label}</button>
  )

  return (
    <div className="mousepad">
      <div ref={padRef} className={`mousepad-area ${captured ? 'on' : ''}`} role="application" aria-label="C64 mouse trackpad"
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={(e) => up(e, true)}
        onContextMenu={(e) => e.preventDefault()}>
        {captured ? 'Your mouse is on the C64 · Esc gives it back'
          : canCaptureMouse ? 'Click to use your mouse on the C64, or drag with a finger'
          : 'Drag to move · tap to click · two fingers scroll'}
      </div>
      <div className="mousepad-buttons">{button('left', 'LEFT')}{button('right', 'RIGHT')}</div>
      <label className="mousepad-speed"><span>Speed</span>
        <input type="range" min={0.2} max={2.5} step={0.1} value={speed} onChange={(e) => changeSpeed(Number(e.target.value))} /></label>
      <p className="muted small">The mouse is in joystick port 1, for programs that use a 1351 mouse (GEOS, C64 OS, mouse games).
        To drag, hold LEFT while you move.</p>
    </div>
  )
}

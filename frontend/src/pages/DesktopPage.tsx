import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Spinner } from '../components/common'
import { useToast } from '../components/Toasts'
import { VideoCanvas } from '../components/VideoCanvas'
import { useLive } from '../hooks/useLive'
import { canCaptureMouse, useMouseCapture } from '../hooks/useMouseCapture'
import { api, errorMessage } from '../services/api'
import { C64Keys } from '../services/c64Keys'
import { closeKeyboard, holdKeys, setKeyboardErrorHandler } from '../services/keyboardSocket'
import { closeMouse, setMouseErrorHandler } from '../services/mouseSocket'
import { PcmPlayer, setSoundPreferred, soundPreferred } from '../services/pcmPlayer'

const SPEED_KEY = 'c64.desktop.speed'
/** Some browsers never answer a request for full screen or the mouse: carry on without it. */
const answered = <T,>(request: Promise<T>): Promise<boolean> => Promise.race([
  request.then((r) => r !== false, () => false), new Promise<boolean>((done) => window.setTimeout(done, 1500, false))])
type KeyboardLock = { lock?: (keys?: string[]) => Promise<void>; unlock?: () => void }
const keyboardLock = (navigator as Navigator & { keyboard?: KeyboardLock }).keyboard

/**
 * 🖥 The C64 as this computer's screen: its picture fills the display, and this mouse and keyboard work on it.
 * For GEOS, C64 OS, paint programs and point-and-click games. Nothing is read from the C64 here (AI assist stays
 * on the C64 Screen page), so disks load undisturbed.
 *
 * In full screen, Chrome and Edge can hand over every key, Esc and Ctrl+W included; holding Esc always leaves.
 */
export function DesktopPage() {
  const { status, session } = useLive()
  const navigate = useNavigate()
  const toast = useToast()
  const boxRef = useRef<HTMLDivElement>(null)
  const keys = useRef(new C64Keys())
  const starting = useRef(false)
  const player = useRef<PcmPlayer | null>(null)
  const [active, setActive] = useState(false)
  const [allKeys, setAllKeys] = useState(false)       // the browser hands over Esc too
  const [hint, setHint] = useState(false)
  const [fallback, setFallback] = useState(false)
  const [sound, setSound] = useState(soundPreferred)
  const [speed, setSpeed] = useState(() => {
    try { return Number(localStorage.getItem(SPEED_KEY)) || 1 } catch { return 1 }
  })

  const caps = status?.capabilities
  const simulated = !!status?.simulated
  const connected = !!status?.connected
  const canVideo = connected && (simulated || !!caps?.usable.videoStream)
  const canType = connected && status?.inputMode === 'rest'
  const canMouse = connected && !!status?.input?.mouseSupported && canCaptureMouse
  const canAudio = connected && !simulated && !!caps?.usable.audioStream
  const canMenu = connected && !!caps?.usable.menuButton

  // One C64 pixel per step at speed 1 (the picture is 384 x 272 with its border)
  const { captured, capture } = useMouseCapture(boxRef, () => {
    const box = boxRef.current?.getBoundingClientRect()
    return speed * (box?.width ? 384 / Math.min(box.width, box.height * 384 / 272) : 0.5)
  })

  const pause = useCallback(() => {
    const change = keys.current.clear()
    if (change !== null) holdKeys(change)
    keyboardLock?.unlock?.()
    if (document.pointerLockElement) document.exitPointerLock()
    setActive(false)
  }, [])

  const start = async () => {
    const el = boxRef.current
    if (!el || starting.current) return
    starting.current = true
    try {
      const grabbed = canMouse ? capture() : null       // both need this click, so ask before waiting for anything
      if (!document.fullscreenElement) await answered(el.requestFullscreen({ navigationUI: 'hide' }))
      let locked = false
      if (document.fullscreenElement && keyboardLock?.lock) {
        locked = await answered(keyboardLock.lock())
      }
      setAllKeys(locked)
      if (grabbed && !(await answered(grabbed) && document.pointerLockElement) && !(await answered(capture()))) {
        toast('Click the picture to use your mouse on the C64', 'info')
      }
      el.focus()
      setActive(true)
      setHint(true)
    } finally {
      starting.current = false
    }
  }

  const leave = async () => {
    pause()
    if (document.fullscreenElement) await document.exitFullscreen().catch(() => {})
    navigate('/stream')
  }

  useEffect(() => {
    setKeyboardErrorHandler((m) => toast(m, 'error'))
    setMouseErrorHandler((m) => toast(m, 'error'))
    return () => {
      closeKeyboard()
      closeMouse()
    }
  }, [toast])

  useEffect(() => {
    if (!active) return
    const tracker = keys.current
    const onKey = (e: KeyboardEvent) => {
      const down = e.type === 'keydown'
      if (down && e.key === 'Escape' && (e.shiftKey || !document.fullscreenElement)) {
        e.preventDefault()
        pause()
        return
      }
      if (e.key === 'PageUp') {
        e.preventDefault()
        if (down && !e.repeat) holdKeys('restore')
        return
      }
      const { state, used } = tracker.event(e, down)
      if (used) e.preventDefault()
      if (state !== null) holdKeys(state)
    }
    const hidden = () => { if (document.hidden) pause() }
    const fullscreen = () => { if (!document.fullscreenElement && !starting.current) pause() }
    window.addEventListener('keydown', onKey, true)
    window.addEventListener('keyup', onKey, true)
    window.addEventListener('blur', pause)
    document.addEventListener('visibilitychange', hidden)
    document.addEventListener('fullscreenchange', fullscreen)
    const t = window.setTimeout(() => setHint(false), 5000)
    return () => {
      window.removeEventListener('keydown', onKey, true)
      window.removeEventListener('keyup', onKey, true)
      window.removeEventListener('blur', pause)
      document.removeEventListener('visibilitychange', hidden)
      document.removeEventListener('fullscreenchange', fullscreen)
      window.clearTimeout(t)
    }
  }, [active, pause])

  // Esc without the keyboard lock: the browser takes the mouse back, so stop typing on the C64 as well
  const had = useRef(false)
  useEffect(() => {
    if (had.current && !captured && active && !starting.current) pause()
    had.current = captured
  }, [captured, active, pause])

  useEffect(() => { if (active && !canType) pause() }, [active, canType, pause])

  useEffect(() => {
    if (!sound || !canAudio) return
    const p = new PcmPlayer()
    player.current = p
    p.start()
    return () => {
      p.stop()
      player.current = null
    }
  }, [sound, canAudio])

  const toggleSound = () => {
    setSoundPreferred(!sound)
    setSound(!sound)
  }
  const openMenu = async () => {
    void start()
    try { await api.menu('open') } catch (e) { toast(errorMessage(e), 'error') }
  }
  const shoot = async () => {
    try {
      await api.screenshot(session?.title ?? undefined, session?.gameId ?? undefined)
      toast('Screenshot saved', 'ok')
    } catch (e) { toast(errorMessage(e), 'error') }
  }

  const problem = !status ? null
    : !connected ? 'Your C64 is not connected.'
    : !canVideo ? 'This C64 cannot send its picture over the network.'
    : !canType ? 'Typing on the C64 from here needs C64 Ultimate firmware 1.2.0 or newer.' : null

  return (
    <div ref={boxRef} className={`c64-desktop ${active ? 'is-active' : ''}`} tabIndex={-1}
      onClick={() => { if (active && canMouse && !captured) void capture() }}>
      {canVideo && (fallback
        ? <img className="video" src="/api/streams/video.mjpeg" alt="C64 display" />
        : <VideoCanvas onError={() => setFallback(true)} />)}
      {active && hint && <div className="surface-hint">
        {allKeys ? 'Shift+Esc pauses · hold Esc to leave full screen' : 'Esc pauses'}</div>}
      {!active && (
        <div className="desktop-panel" role="dialog" aria-label="C64 desktop">
          <div className="desktop-card">
            <h1>🖥 C64 desktop</h1>
            {!status ? <Spinner /> : problem ? <p>{problem}</p> : <>
              <p>Your C64 fills the screen, and this computer's {canMouse ? 'mouse and keyboard work' : 'keyboard works'} on it.</p>
              <button className="btn btn-primary desktop-start" onClick={() => void start()} autoFocus>▶ Use my C64</button>
              {!canMouse && <p className="muted small">{canCaptureMouse ? 'The mouse needs firmware 1.2.1 or newer.' : 'This browser cannot hand over the mouse.'}</p>}
              <dl className="desktop-keys">
                <dt>Shift+Esc</dt><dd>Pause and come back here</dd>
                <dt>Ctrl</dt><dd>Commodore key C= (Ctrl+C is copy in GEOS)</dd>
                <dt>Tab</dt><dd>CTRL</dd>
                <dt>End</dt><dd>RUN/STOP{keyboardLock?.lock ? ' (Esc too, in full screen)' : ''}</dd>
                <dt>Page Up</dt><dd>RESTORE</dd>
                <dt>Home</dt><dd>CLR/HOME</dd>
                <dt>` and \</dt><dd>← and £</dd>
              </dl>
              {canMouse && <label className="mousepad-speed"><span>Mouse speed</span>
                <input type="range" min={0.3} max={3} step={0.1} value={speed} onChange={(e) => {
                  setSpeed(Number(e.target.value))
                  try { localStorage.setItem(SPEED_KEY, e.target.value) } catch { /* ignored */ }
                }} /></label>}
            </>}
            <div className="row-actions">
              {canMenu && canType && <button className="btn" onClick={() => void openMenu()}>☰ C64's own menu</button>}
              {canVideo && <button className="btn" onClick={() => void shoot()}>📷 Screenshot</button>}
              {canAudio && <button className="btn" onClick={toggleSound} aria-pressed={sound}>{sound ? '🔊 Sound on' : '🔇 Sound off'}</button>}
              <button className="btn btn-ghost" onClick={() => void leave()}>Leave</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

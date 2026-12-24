import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { canCaptureMouse, useMouseCapture } from '../hooks/useMouseCapture'
import { api, errorMessage } from '../services/api'
import { C64Keys } from '../services/c64Keys'
import { isJoystickKey } from '../services/joystickKeys'
import { closeKeyboard, holdKeys, setKeyboardErrorHandler } from '../services/keyboardSocket'
import { useToast } from './Toasts'
import { VideoCanvas } from './VideoCanvas'
import type { VideoStats } from './VideoCanvas'

/**
 * The C64 picture with "TV mode": double-click or ⛶ for fullscreen; controls fade out after a few
 * seconds without mouse/touch activity. 📷 saves a pixel-perfect PNG (captured on the server from
 * the raw C64 frame).
 *
 * Click the picture and this computer's keyboard types on the C64 until Esc or a click elsewhere. Reached with
 * Tab instead, it stays out of the way: Enter starts typing, S takes a screenshot and F is fullscreen.
 */
export function DisplaySurface({ videoKey, onStats, fallback, onFallback, gameId, title, extraControls, mouse = false, keyboard = false }: {
  videoKey: number
  onStats?: (s: VideoStats) => void
  fallback: boolean
  onFallback: () => void
  gameId?: number | null
  title?: string | null
  extraControls?: ReactNode
  /** The C64 accepts a mouse: offer to use this computer's mouse on it. */
  mouse?: boolean
  /** The C64 accepts key presses: a click on the picture types on it. */
  keyboard?: boolean
}) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const [full, setFull] = useState(false)
  const [idle, setIdle] = useState(false)
  const [flash, setFlash] = useState(false)
  const [busy, setBusy] = useState(false)
  const [wantsKeys, setWantsKeys] = useState(false)
  const typing = wantsKeys && keyboard
  const keys = useRef(new C64Keys())
  const toast = useToast()
  const idleTimer = useRef<number | undefined>(undefined)

  // One C64 pixel per step: the C64's pointer keeps pace with the hand at any picture size (384 = picture width).
  const { captured, capture } = useMouseCapture(wrapRef, () => {
    const box = wrapRef.current?.querySelector('.video')?.getBoundingClientRect()
    return box?.width ? 384 / Math.min(box.width, box.height * 384 / 272) : 0.5
  })
  const letGo = useCallback(() => {
    const change = keys.current.clear()
    if (change !== null) holdKeys(change)
  }, [])
  const startTyping = () => {
    if (!keyboard) return
    wrapRef.current?.focus({ preventScroll: true })
    setWantsKeys(true)
  }
  const stopTyping = () => {
    letGo()
    setWantsKeys(false)
  }
  useEffect(() => {
    setKeyboardErrorHandler((m) => toast(m, 'error'))
    return closeKeyboard          // the server lets go of every key
  }, [toast])
  useEffect(() => { if (!keyboard) letGo() }, [keyboard, letGo])

  const grabMouse = async () => {
    startTyping()
    if (!(await capture())) toast('The browser did not hand over the mouse. Wait a second and try again.', 'error')
  }

  const wake = useCallback(() => {
    setIdle(false)
    window.clearTimeout(idleTimer.current)
    idleTimer.current = window.setTimeout(() => setIdle(true), 2500)
  }, [])

  useEffect(() => {
    const onChange = () => setFull(document.fullscreenElement === wrapRef.current)
    document.addEventListener('fullscreenchange', onChange)
    wake()
    return () => {
      document.removeEventListener('fullscreenchange', onChange)
      window.clearTimeout(idleTimer.current)
    }
  }, [wake])

  const toggleFull = async () => {
    if (document.pointerLockElement === wrapRef.current) return   // a double-click for the C64
    const el = wrapRef.current
    if (!el) return
    try {
      if (document.fullscreenElement) await document.exitFullscreen()
      else await el.requestFullscreen({ navigationUI: 'hide' })
    } catch {
      toast('Fullscreen is not available in this browser', 'error')
    }
  }

  const shoot = async () => {
    if (busy) return
    setBusy(true)
    setFlash(true)
    window.setTimeout(() => setFlash(false), 180)
    try {
      await api.screenshot(title ?? undefined, gameId ?? undefined)
      toast('Screenshot saved', 'ok')
    } catch (e) {
      toast(errorMessage(e), 'error')
    } finally {
      setBusy(false)
    }
  }

  const typeKey = (e: React.KeyboardEvent, down: boolean) => {
    if (isJoystickKey(e.key)) return
    if (e.key === 'Escape') {
      if (down) stopTyping()
      return
    }
    let used = true
    if (e.key === 'PageUp') {
      if (down && !e.repeat) holdKeys('restore')
    } else {
      const r = keys.current.event(e.nativeEvent, down)
      if (r.state !== null) holdKeys(r.state)
      used = r.used
    }
    if (used) {
      e.preventDefault()
      e.stopPropagation()         // "/" is a C64 key here, not the command bar
    }
  }

  const onKey = (e: React.KeyboardEvent) => {
    if (typing) return typeKey(e, true)
    if (e.target !== e.currentTarget || e.ctrlKey || e.metaKey || e.altKey) return
    if (e.key === 'Enter' && keyboard) { e.preventDefault(); startTyping() }
    if (e.key === 's' || e.key === 'S') { e.preventDefault(); shoot() }
    if (e.key === 'f' || e.key === 'F') { e.preventDefault(); toggleFull() }
  }

  return (<>
    <div
      ref={wrapRef}
      className={`display-surface ${full ? 'is-full' : ''} ${idle ? 'is-idle' : ''} ${typing ? 'is-typing' : ''}`}
      onMouseMove={wake}
      onTouchStart={wake}
      onDoubleClick={toggleFull}
      onClick={startTyping}
      onKeyDown={onKey}
      onKeyUp={(e) => { if (typing) typeKey(e, false) }}
      onBlur={() => {
        letGo()
        // Still the active element: only the window lost focus (Alt+Tab), so typing goes on when it returns.
        if (!wrapRef.current?.contains(document.activeElement)) setWantsKeys(false)
      }}
      tabIndex={0}
      aria-label={typing ? 'C64 display. Your keyboard types on the C64. Press Escape to stop.'
        : `C64 display. ${keyboard ? 'Press Enter to type on the C64, ' : 'Press '}S for a screenshot, F for fullscreen.`}
    >
      {fallback
        ? <img className="video" src={`/api/streams/video.mjpeg?t=${videoKey}`} alt="C64 display" />
        : <VideoCanvas key={videoKey} onStats={onStats} onError={onFallback} />}
      {captured && <div className="surface-hint">🖱 Your mouse is on the C64 · Esc gives it back</div>}
      {flash && <div className="shutter" />}
      <div className="surface-controls" onDoubleClick={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}
        onMouseDown={(e) => e.preventDefault() /* the keyboard stays with the picture */}>
        {extraControls}
        {mouse && canCaptureMouse && <button className="surface-btn" onClick={grabMouse} title="Use my mouse on the C64 (Esc gives it back)"
          aria-label="Use my mouse on the C64">🖱</button>}
        <button className="surface-btn" onClick={shoot} disabled={busy} title={typing ? 'Screenshot' : 'Screenshot (S)'} aria-label="Take screenshot">📷</button>
        <button className="surface-btn" onClick={toggleFull} title={full ? 'Exit TV mode (Esc)' : typing ? 'TV mode' : 'TV mode (F)'}
          aria-label={full ? 'Exit fullscreen' : 'Fullscreen'}>{full ? '🗗' : '⛶'}</button>
      </div>
    </div>
    {keyboard && <p className="muted small" role="status">{typing
      ? '⌨ Your keyboard is typing on the C64. Esc stops · End is RUN/STOP · Page Up is RESTORE · Ctrl is the C= key'
      : '⌨ Click the picture to type on your C64 with this keyboard.'}</p>}
  </>)
}

import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { canCaptureMouse, useMouseCapture } from '../hooks/useMouseCapture'
import { api, errorMessage } from '../services/api'
import { useToast } from './Toasts'
import { VideoCanvas } from './VideoCanvas'
import type { VideoStats } from './VideoCanvas'

/**
 * The C64 picture with "TV mode": double-click or ⛶ for fullscreen; controls fade out after a few
 * seconds without mouse/touch activity. 📷 saves a pixel-perfect PNG (captured on the server from
 * the raw C64 frame). Press S for a screenshot and F for fullscreen while the picture has focus.
 */
export function DisplaySurface({ videoKey, onStats, fallback, onFallback, gameId, title, extraControls, mouse = false }: {
  videoKey: number
  onStats?: (s: VideoStats) => void
  fallback: boolean
  onFallback: () => void
  gameId?: number | null
  title?: string | null
  extraControls?: ReactNode
  /** The C64 accepts a mouse: offer to use this computer's mouse on it. */
  mouse?: boolean
}) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const [full, setFull] = useState(false)
  const [idle, setIdle] = useState(false)
  const [flash, setFlash] = useState(false)
  const [busy, setBusy] = useState(false)
  const toast = useToast()
  const idleTimer = useRef<number | undefined>(undefined)

  // One C64 pixel per step: the C64's pointer keeps pace with the hand at any picture size (384 = picture width).
  const { captured, capture } = useMouseCapture(wrapRef, () => {
    const box = wrapRef.current?.querySelector('.video')?.getBoundingClientRect()
    return box?.width ? 384 / Math.min(box.width, box.height * 384 / 272) : 0.5
  })
  const grabMouse = async () => {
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

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 's' || e.key === 'S') { e.preventDefault(); shoot() }
    if (e.key === 'f' || e.key === 'F') { e.preventDefault(); toggleFull() }
  }

  return (
    <div
      ref={wrapRef}
      className={`display-surface ${full ? 'is-full' : ''} ${idle ? 'is-idle' : ''}`}
      onMouseMove={wake}
      onTouchStart={wake}
      onDoubleClick={toggleFull}
      onKeyDown={onKey}
      tabIndex={0}
      aria-label="C64 display. Press S for a screenshot, F for fullscreen."
    >
      {fallback
        ? <img className="video" src={`/api/streams/video.mjpeg?t=${videoKey}`} alt="C64 display" />
        : <VideoCanvas key={videoKey} onStats={onStats} onError={onFallback} />}
      {captured && <div className="surface-hint">🖱 Your mouse is on the C64 · Esc gives it back</div>}
      {flash && <div className="shutter" />}
      <div className="surface-controls" onDoubleClick={(e) => e.stopPropagation()}>
        {extraControls}
        {mouse && canCaptureMouse && <button className="surface-btn" onClick={grabMouse} title="Use my mouse on the C64 (Esc gives it back)"
          aria-label="Use my mouse on the C64">🖱</button>}
        <button className="surface-btn" onClick={shoot} disabled={busy} title="Screenshot (S)" aria-label="Take screenshot">📷</button>
        <button className="surface-btn" onClick={toggleFull} title={full ? 'Exit TV mode (Esc)' : 'TV mode (F)'}
          aria-label={full ? 'Exit fullscreen' : 'Fullscreen'}>{full ? '🗗' : '⛶'}</button>
      </div>
    </div>
  )
}

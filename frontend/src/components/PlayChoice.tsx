import { BROWSER_PLAY } from '../edition'
import { useLive } from '../hooks/useLive'

/** File types the browser emulator can start (mirrors EMULATOR_FORMATS in the backend). */
export const BROWSER_FORMATS = new Set(['d64', 'd71', 'd81', 'g64', 'x64', 't64', 'tap', 'prg', 'p00', 'crt'])

export const canPlayInBrowser = (format?: string | null, category?: string | null) =>
  BROWSER_PLAY && !!format && BROWSER_FORMATS.has(format.toLowerCase()) && category !== 'music'

export const C64_TIP = 'Loads on your real Commodore 64 Ultimate. Watch on your TV, or on the C64 Screen page with sound.'
export const BROWSER_TIP = 'Runs in an emulator on this device — your C64 is not used. Works anywhere, even away from home.'

const NO_FILE = "The app's own file of this game is gone. Its page shows where copies are."

/**
 * The two ways to play, always labelled the same way:
 *   📺 Play on C64      — the real Commodore 64 Ultimate (needs it to be on and connected)
 *   💻 Play in browser  — an emulator on this phone/tablet/computer (works anywhere)
 * Whichever is available becomes the highlighted choice.
 */
export function PlayChoice({ onC64, onBrowser, browserOk = true, busy = false, noFile = false, format, size = 'sm' }: {
  onC64: () => void
  onBrowser: () => void
  browserOk?: boolean
  busy?: boolean
  /** The app has no file of this game, so it can't start it anywhere. */
  noFile?: boolean
  format?: string
  size?: 'sm' | 'lg'
}) {
  const { status } = useLive()
  const noStart = format === 'tap' || format === 'x64'      // the C64 Ultimate has no start command for these
  const c64Ok = !!status?.connected && !noFile && !noStart
  if (noFile) browserOk = false
  const cls = size === 'lg' ? 'btn-lg' : 'btn-sm'
  const c64Primary = c64Ok
  const browserPrimary = !c64Ok && browserOk
  return (
    <div className={`play-choice ${size}`} role="group" aria-label="How to play">
      <button className={`btn ${cls} ${c64Primary ? 'btn-primary' : ''}`} disabled={busy || !c64Ok} onClick={onC64}
        title={noFile ? NO_FILE : noStart ? `This app can't start ${format!.toUpperCase()} files on the C64.` : c64Ok ? C64_TIP : `Your C64 Ultimate is not connected — ${BROWSER_PLAY ? 'use 💻 Play in browser, or ' : ''}turn the C64 on`}>
        📺 {size === 'lg' ? 'Play on my C64' : 'Play on C64'}
      </button>
      {BROWSER_PLAY && <button className={`btn ${cls} ${browserPrimary ? 'btn-primary' : ''}`} disabled={busy || !browserOk} onClick={onBrowser}
        title={noFile ? NO_FILE : browserOk ? BROWSER_TIP : 'This file type cannot run in the browser emulator'}>
        💻 Play in browser
      </button>}
    </div>
  )
}

/** One-line explainer shown above game lists (dismissible). */
export function PlayModesHint() {
  const key = 'c64.hint.playModes'
  let hidden = false
  try { hidden = localStorage.getItem(key) === 'hidden' } catch { /* storage unavailable */ }
  if (hidden || !BROWSER_PLAY) return null
  const hide = (e: React.MouseEvent<HTMLButtonElement>) => {
    try { localStorage.setItem(key, 'hidden') } catch { /* ignore */ }
    e.currentTarget.closest('.play-modes-hint')?.remove()
  }
  return (
    <div className="play-modes-hint">
      <span><strong>📺 Play on C64</strong> plays on your real Commodore 64 Ultimate (TV or the C64 Screen page).</span>
      <span><strong>💻 Play in browser</strong> plays in an emulator right on this device — anywhere, without the C64.</span>
      <button className="link" onClick={hide} aria-label="Hide this tip">Got it</button>
    </div>
  )
}

import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, errorMessage, get, post, request } from '../services/api'
import { PlayChoice } from './PlayChoice'
import { useToast } from './Toasts'

interface Wait {
  id: number; title: string; url: string; state: 'waiting' | 'added' | 'stopped'; note: string | null
  gameId: number | null; folder: string | null; c64: { state: string; note: string | null } | null
}
interface Status { available: boolean; folder: string | null; waits: Wait[]; c64Why: string | null }

let known: Promise<Status> | null = null            // asked once: is this a browser on the app's own PC?
const CHANGED = 'pickup-changed'
/** Sent when a download has reached the library, for lists that show it. */
const PICKED_UP = 'pickup-added'

/** Opens the game's page on itch.io. On the app's own PC it also waits for the download, and adds it by itself. */
export function GetOnItch({ title, url, newsId, label = '⬇ Get it on itch.io ↗', className = 'btn btn-sm' }: {
  title: string; url: string; newsId?: number; label?: string; className?: string
}) {
  const toast = useToast()
  const [here, setHere] = useState(false)
  useEffect(() => { (known ??= get<Status>('/api/pickup')).then((s) => setHere(s.available)).catch(() => { known = null }) }, [])
  const start = () => {
    if (here) post<Status>('/api/pickup', { title, url, newsId }).then((s) => window.dispatchEvent(new CustomEvent(CHANGED, { detail: s }))).catch((e) => toast(errorMessage(e), 'error'))
  }
  return (
    <a className={className} href={url} target="_blank" rel="noopener noreferrer" onClick={start}
      title={here ? 'Opens the page on itch.io. Download the game there, and it is added to your library by itself.' : 'Opens the page on itch.io (new tab). Then add the downloaded file with ⬆ Add game file.'}>{label}</a>
  )
}

const C64: Record<string, string> = { waiting: 'It will be copied to your C64.', copied: 'It is on your C64 too.' }

/** What the app is waiting for, on every page, until the person closes it. */
export function PickupPanel() {
  const navigate = useNavigate()
  const toast = useToast()
  const [st, setSt] = useState<Status | null>(null)
  const load = useCallback(() => get<Status>('/api/pickup').then(setSt).catch(() => undefined), [])
  useEffect(() => {
    void load()
    const on = (e: Event) => setSt((e as CustomEvent<Status>).detail)
    window.addEventListener(CHANGED, on)
    return () => window.removeEventListener(CHANGED, on)
  }, [load])
  const busy = !!st?.waits.some((w) => w.state === 'waiting' || w.c64?.state === 'waiting')
  useEffect(() => {
    if (!busy) return
    const t = window.setInterval(() => void load(), 2000)
    return () => window.clearInterval(t)
  }, [busy, load])
  useEffect(() => {                                 // back from the itch.io tab: show at once what happened there
    const back = () => { if (!document.hidden) void load() }
    document.addEventListener('visibilitychange', back)
    return () => document.removeEventListener('visibilitychange', back)
  }, [load])
  const added = st?.waits.filter((w) => w.state === 'added') ?? []
  const last = added.at(-1)
  useEffect(() => {
    if (!last) return
    window.dispatchEvent(new Event(PICKED_UP))
    if (!document.hidden) return
    const was = document.title                      // the tab says so while the person is still on itch.io
    document.title = `✓ ${last.title} is in your library`
    const restore = () => { document.title = was }
    document.addEventListener('visibilitychange', restore, { once: true })
    return () => { document.removeEventListener('visibilitychange', restore); restore() }
  // eslint-disable-next-line react-hooks/exhaustive-deps -- once for each game that arrives
  }, [last?.id])
  if (!st?.waits.length) return null
  const close = (id: number) => request<Status>('DELETE', `/api/pickup/${id}`).then(setSt).catch((e) => toast(errorMessage(e), 'error'))
  return (
    <section className="pickup" aria-label="Downloads from itch.io">
      {st.waits.map((w) => (
        <div key={w.id} className={`pickup-row pickup-${w.state}`} role="status">
          <div>
            <strong>{w.state === 'added' ? '✓ ' : w.state === 'waiting' ? '⏳ ' : ''}{w.title}</strong>
            {w.state === 'waiting' && <span> Click <b>Download</b> on the itch.io page. The game is added here when it arrives. There is no need to open the file.</span>}
            {w.state === 'added' && <span> is in your library. {w.c64 && (C64[w.c64.state] ?? w.c64.note)}{w.c64?.state === 'waiting' && st.c64Why && ` Waiting: ${st.c64Why}.`}</span>}
            {w.note && <div className="muted small">{w.note}</div>}
            {w.folder && <div className="muted small">Unpacked to {w.folder}</div>}
            {w.state === 'waiting' && <div className="muted small">Looking in {st.folder}</div>}
          </div>
          {w.gameId && <PlayChoice onC64={() => api.play(w.gameId!).then(() => navigate('/stream')).catch((e) => toast(errorMessage(e), 'error'))} onBrowser={() => navigate(`/emulate/${w.gameId}`)} />}
          <button className="btn btn-ghost btn-sm" onClick={() => close(w.id)} aria-label={`${w.state === 'waiting' ? 'Stop waiting for' : 'Close'} ${w.title}`}>{w.state === 'waiting' ? 'Stop' : '✕'}</button>
        </div>))}
    </section>
  )
}

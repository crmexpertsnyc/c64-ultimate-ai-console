import { useCallback, useEffect, useState } from 'react'
import { ApiError, errorMessage, get, post, request } from '../services/api'
import { useVisiblePoll } from '../hooks/useVisiblePoll'
import { Card, Empty, Spinner } from './common'
import { useToast } from './Toasts'

interface Copy { id: number; name: string; games: number; madeAt: string; expiresAt: string; uses: number; lastUsed: string | null; lastResult: string | null; state: 'ok' | 'stopped' | 'expired' }
interface Info { copies: Copy[]; waiting: boolean; secondsLeft: number; connected: boolean; canRead: boolean }
const STATE = { ok: 'May start games', stopped: 'Stopped', expired: 'Expired' }

/** Your list of games on the C64 itself: start the program there, or keep a copy on a disk or USB stick. */
export function C64Program() {
  const toast = useToast()
  const [info, setInfo] = useState<Info | null>(null)
  const [name, setName] = useState('')
  const [days, setDays] = useState(30)
  const [mayStart, setMayStart] = useState(true)
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => get<Info>('/api/c64-program').then(setInfo).catch(() => {}), [])
  useEffect(() => { void load() }, [load])
  useVisiblePoll(load, 5000)
  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    setBusy(true)
    try { await fn(); if (ok) toast(ok, 'ok'); await load() } catch (e) { toast(errorMessage(e), 'error') } finally { setBusy(false) }
  }
  const download = async () => {
    const res = await fetch('/api/c64-program/file', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, days, mayStart }) })
    if (!res.ok) throw new ApiError(res.status, (await res.json().catch(() => ({})))?.detail ?? 'The program could not be made.')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(await res.blob())
    a.download = 'retropilot.prg'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 10_000)
  }
  if (!info) return <Spinner />
  return <>
    <Card title="Your games on the C64 itself">
      <p>A small program for the C64 shows your favorites, what you played last and all your games, up to 250. You choose with the keyboard or
        a joystick in port 2. When you choose Play, this console starts the game.</p>
      <div className="row-actions">
        <button className="btn btn-primary" disabled={busy || !info.connected} onClick={() => act(() => post('/api/c64-program/start', { name, days }), 'It is running on your C64')}>
          {busy ? <Spinner /> : 'Start it on my C64'}</button>
        <button className="btn" disabled={busy} onClick={() => act(download)}>Download the program (.prg)</button>
      </div>
      {!info.connected && <p className="muted small">The C64 is not connected, so only the download works now.</p>}
      {info.connected && !info.canRead && <p className="muted small">This C64 does not let the console read its memory, so Play in the program will get no answer. The lists still work.</p>}
      <details><summary>Options for a copy</summary>
        <div className="row-actions">
          <label className="small">Name <input value={name} maxLength={60} placeholder="Living room" onChange={(e) => setName(e.target.value)} /></label>
          <label className="small">May start games for <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[1, 7, 30, 90, 365].map((d) => <option key={d} value={d}>{d === 1 ? '1 day' : `${d} days`}</option>)}</select></label>
          <label className="small"><input type="checkbox" checked={!mayStart} onChange={(e) => setMayStart(!e.target.checked)} /> Downloaded copy is only for looking</label>
        </div>
      </details>
      <details><summary>When you start a copy from a disk or USB stick</summary>
        <ol className="small">
          <li>Copy retropilot.prg to the stick, start it from the menu of the Ultimate, then press the button below.</li>
          <li>The console then looks every 2 seconds, for at most 2 hours, whether the program asks for a game. It stops by itself when something else starts.</li>
          <li>The list in a copy does not change. Make a new one when you have new games.</li>
        </ol>
        <button className="btn btn-sm" disabled={busy || !info.canRead} onClick={() => act(() => post('/api/c64-program/wait', { on: !info.waiting }))}>
          {info.waiting ? 'Stop waiting' : 'Wait for a request'}</button>
      </details>
      <p role="status" className="small">{info.waiting ? `Waiting for a request from the C64, ${Math.ceil(info.secondsLeft / 60)} more minutes.` : 'Not waiting for a request.'}</p>
    </Card>
    <Card title="Copies">
      {!info.copies.length ? <Empty>No copy has been made that may start games.</Empty> : info.copies.map((x) => (
        <div key={x.id} className="job"><div className="job-head">
          <span className={`badge badge-${x.state === 'ok' ? 'supported' : 'unknown'}`}>{STATE[x.state]}</span>
          <strong>{x.name}</strong>
          <span className="muted small">{x.games} games, made {new Date(x.madeAt).toLocaleDateString()}, until {new Date(x.expiresAt).toLocaleDateString()}. Used {x.uses} times.{x.lastResult ? ` Last: ${x.lastResult}.` : ''}</span>
          {x.state === 'ok' && <button className="btn btn-sm btn-ghost" disabled={busy} onClick={() => act(() => request('DELETE', `/api/c64-program/${x.id}`), `“${x.name}” may no longer start games`)}>Stop</button>}
        </div></div>))}
      <p className="muted small">A copy can only ask for a game in its own list. It has no password and no connection of its own: the console reads a short note from the memory of the C64.</p>
    </Card>
  </>
}

import { useCallback, useEffect, useState } from 'react'
import { Card, Empty, Modal, Spinner, formatBytes } from '../components/common'
import { useToast } from '../components/Toasts'
import { errorMessage, get } from '../services/api'
import { sync } from '../services/sync'
import type { Nearby, SyncPart, SyncPeer, SyncPreview, SyncStatus } from '../services/sync'
import './collect.css'

type Act = (what: () => Promise<SyncStatus>) => Promise<SyncStatus | null>
const games = (n: number) => `${n} game${n === 1 ? '' : 's'}`

/** ⇄ Library sync: two copies of RetroPilot in one home share games, favorites and ratings. No account. */
export function SyncPage() {
  const toast = useToast()
  const [s, setS] = useState<SyncStatus | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => sync.status().then((x) => { setS(x); setError('') }).catch((e) => setError(errorMessage(e))), [])
  useEffect(() => { void load() }, [load])
  const running = !!s?.running
  useEffect(() => {
    const t = window.setInterval(() => void load(), running ? 700 : 5000)
    return () => window.clearInterval(t)
  }, [running, load])
  const act: Act = async (what) => {
    try { const x = await what(); setS(x); return x } catch (e) { toast(errorMessage(e), 'error'); return null }
  }
  const head = <div className="page-head"><h1>Library sync</h1></div>
  if (error && !s) return <div className="page">{head}<Card><p className="error-text">{error}</p></Card></div>
  if (!s) return <Spinner />
  return (
    <div className="page">
      {head}
      <Card title="Your other RetroPilot">
        <p className="muted">Two copies of RetroPilot can share one library: on this computer, or in your home network. Games, favorites
          and ratings go both ways, without an account. Nothing is deleted, sent to the internet or copied to your C64.</p>
        {!s.peers.length && <Empty>Not connected yet.</Empty>}
        {s.peers.map((p) => <Peer key={p.id} p={p} s={s} act={act} />)}
      </Card>
      <Connect act={act} />
      <ShowCode />
    </div>
  )
}

function Peer({ p, s, act }: { p: SyncPeer; s: SyncStatus; act: Act }) {
  const toast = useToast()
  const [plan, setPlan] = useState<SyncPreview | null>(null)
  const [looking, setLooking] = useState(false)
  const [ask, setAsk] = useState(false)
  const mine = s.progress?.peer === p.id ? s.progress : null
  const look = async () => {
    setLooking(true)
    try { setPlan(await sync.preview(p.id)) } catch (e) { toast(errorMessage(e), 'error') } finally { setLooking(false) }
  }
  const run = () => { setPlan(null); void act(() => sync.run(p.id)) }
  return (
    <div>
      <div className="col-row col-act">
        <div>
          <strong>{p.name}</strong>
          {p.url ? <span className="muted small"> · {p.url.replace(/^https?:\/\//, '')}</span>
            : <p className="muted small">That one connected to this one. Start the sync there.{p.lastAt && ` Last sync ${new Date(p.lastAt).toLocaleString()}.`}</p>}
          {mine && <p className="small" role="status">{mine.total ? `Copying ${Math.min(mine.done + 1, mine.total)} of ${mine.total}${mine.title ? `: ${mine.title}` : ''}` : 'Comparing the libraries…'}</p>}
          {!mine && p.last && <p className={`small ${p.last.ok ? '' : 'error-text'}`} role="status">{new Date(p.last.at).toLocaleString()}: {p.last.text}{/[.?]$/.test(p.last.text) ? '' : '.'}</p>}
          {!mine && p.last?.problems.map((x) => <p key={x} className="small error-text">{x}</p>)}
          {p.url && <label className="toggle small"><input type="checkbox" checked={p.auto} onChange={(e) => void act(() => sync.change(p.id, { auto: e.target.checked }))} /> Sync by itself, about once an hour</label>}
          {p.auto && !s.timetable && <p className="banner banner-warn small">Background checks are switched off in Settings, so it only syncs when you press Sync now.</p>}
        </div>
        <div className="btns">
          {p.url && <button className="btn btn-sm" disabled={s.running || looking} onClick={() => void look()}>{looking ? 'Comparing…' : 'What would change?'}</button>}
          {p.url && <button className="btn btn-sm btn-primary" disabled={s.running} onClick={run}>{mine ? 'Syncing…' : 'Sync now'}</button>}
          <button className="btn btn-sm btn-ghost" disabled={!!mine} onClick={() => setAsk(true)}>Disconnect</button>
        </div>
      </div>
      {plan && <div role="status">
        <Part label="Would come here" p={plan.get} />
        <Part label="Would go there" p={plan.put} />
        <p className="small muted">{games(plan.both)} on both sides already.</p>
        <Part label="Removed here, stay only there" p={plan.goneHere} />
        <Part label="Removed there, stay only here" p={plan.goneThere} />
        {plan.goneHere.count + plan.goneThere.count > 0 && <button className="btn btn-sm" onClick={() => void act(() => sync.change(p.id, { bringBack: true })).then((x) => x && look())}>Copy the removed ones again</button>}
      </div>}
      <Modal open={ask} title={`Disconnect ${p.name}?`} onClose={() => setAsk(false)} footer={<>
        <button className="btn" onClick={() => setAsk(false)}>Cancel</button>
        <button className="btn btn-primary" onClick={() => { setAsk(false); void act(() => sync.remove(p.id)) }}>Disconnect</button></>}>
        <p>All games stay on both sides. They no longer sync until you connect them again.</p>
      </Modal>
    </div>
  )
}

function Part({ label, p }: { label: string; p: SyncPart }) {
  if (!p.count) return label.startsWith('Would') ? <p className="small">{label}: nothing.</p> : null
  return <details className="small"><summary>{label}: {games(p.count)}, {formatBytes(p.bytes)}</summary>
    <p className="muted">{p.titles.join(' · ')}{p.count > p.titles.length ? ' …' : ''}</p></details>
}

function Connect({ act }: { act: Act }) {
  const toast = useToast()
  const [near, setNear] = useState<Nearby[] | null>(null)
  const [url, setUrl] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const look = useCallback(() => sync.nearby().then(setNear).catch(() => setNear([])), [])
  useEffect(() => { void look() }, [look])
  const go = async (u: string, c = '') => {
    setBusy(true)
    const done = await act(() => sync.connect(u, c))
    setBusy(false)
    if (done) { toast('Connected. Nothing is copied until you press Sync now.', 'ok'); setUrl(''); setCode(''); void look() }
  }
  return (
    <Card title="Connect another one" actions={<button className="btn btn-sm" onClick={() => { setNear(null); void look() }}>Look again</button>}>
      <h3>On this computer</h3>
      {!near && <p className="muted small">Looking…</p>}
      {near && !near.length && <p className="muted small">No other RetroPilot is running on this computer. Start it, then press Look again.</p>}
      {near?.map((n) => (
        <div className="col-row" key={n.url}>
          <div><strong>{n.name}</strong><span className="muted small"> · {n.url.replace('http://', '')}</span>
            {n.tooOld && <p className="muted small">This version is too old for syncing. Update it first.</p>}</div>
          {n.connected ? <span className="muted small">Connected</span>
            : !n.tooOld && <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => void go(n.url)}>Connect</button>}
        </div>))}
      <h3>On another computer at home</h3>
      <p className="muted small">On the other computer, open Library sync there and press Show a code. Then type its address and the code here.</p>
      <form className="col-add" onSubmit={(e) => { e.preventDefault(); void go(url, code) }}>
        <input value={url} maxLength={300} onChange={(e) => setUrl(e.target.value)} placeholder="192.168.1.20:8064" aria-label="Address of the other RetroPilot" />
        <input value={code} maxLength={12} onChange={(e) => setCode(e.target.value)} placeholder="Code" aria-label="Code" autoComplete="off" />
        <button className="btn" disabled={busy || !url.trim() || !code.trim()}>Connect</button>
      </form>
    </Card>
  )
}

function ShowCode() {
  const toast = useToast()
  const [c, setC] = useState<{ code: string; minutes: number; at: string[]; localOnly: boolean } | null>(null)
  const show = async () => {
    try {
      const code = await sync.code()
      const a = await get<{ urls: { url: string; kind: string }[]; localOnly: boolean }>('/api/access').catch(() => null)
      setC({ ...code, at: (a?.urls ?? []).filter((u) => u.kind === 'lan').map((u) => u.url.replace(/^https?:\/\//, '')), localOnly: !!a?.localOnly })
    } catch (e) { toast(errorMessage(e), 'error') }
  }
  return (
    <Card title="Let another computer connect to this one" actions={<button className="btn btn-sm" onClick={() => void show()}>{c ? 'New code' : 'Show a code'}</button>}>
      {!c && <p className="muted small">Only needed for a RetroPilot on another computer. The code works once.</p>}
      {c && <div role="status">
        <p>Code: <strong className="mono">{c.code}</strong> <span className="muted small">(works once, for {c.minutes} minutes)</span></p>
        {c.at.length > 0 && !c.localOnly && <p className="small">Address of this computer: <strong className="mono">{c.at.join(' or ')}</strong></p>}
        {c.localOnly && <p className="banner banner-warn small">Other computers can't reach this RetroPilot yet. In the small RetroPilot AI window, tick
          “Let phones and TVs on my network connect”, then make a new code.</p>}
      </div>}
    </Card>
  )
}

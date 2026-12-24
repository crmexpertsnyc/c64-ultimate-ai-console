import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, Empty, Spinner, formatBytes } from '../components/common'
import { PlaceLabel } from '../components/Places'
import { useToast } from '../components/Toasts'
import { errorMessage } from '../services/api'
import { stick } from '../services/stick'
import type { Match, StickStatus, StickTitle } from '../services/stick'
import './stick.css'

const n = (v: number) => v.toLocaleString()
const many = (v: number, one: string) => `${n(v)} ${one}${v === 1 ? '' : 's'}`
const SHOW: [Match | 'all', string][] = [['all', 'Everything'], ['new', 'Not in my app'], ['same', 'In my app, identical'], ['likely', 'Probably in my app'], ['version', 'Other version in my app']]
const PAGE = 50

/** What is on the C64's own USB stick or SD card. The C64's storage is only read. */
export function StickPage() {
  const toast = useToast()
  const [st, setSt] = useState<StickStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [picked, setPicked] = useState<number | null>(null)
  const load = useCallback(() => stick.status().then((s) => { setSt(s); setError(null) }).catch((e) => setError(errorMessage(e))), [])
  useEffect(() => { void load() }, [load])
  const running = !!st?.job.running
  useEffect(() => {
    if (!running) return
    const t = window.setInterval(() => void load(), 1000)
    return () => window.clearInterval(t)
  }, [running, load])
  if (!st) return error ? <div className="page"><div className="page-head"><h1>On my C64</h1></div><Card><p className="error-text">{error}</p></Card></div> : <Spinner />

  const go = (fn: Promise<StickStatus>) => fn.then(setSt).catch((e) => { toast(errorMessage(e), 'error'); void load() })
  const job = st.job
  const listed = st.volumes.filter((v) => v.list)
  const vol = listed.find((v) => v.id === picked) ?? listed.find((v) => v.connected) ?? listed[0]
  return (
    <div className="page">
      <div className="page-head"><h1>On my C64</h1></div>
      <Card title="Storage in your C64">
        <p className="muted">See what's on your C64's USB stick or SD card, and which of it is in your app. The stick is only read:
          nothing on it is changed, moved or started. Reading stops if you start a game.</p>
        {!st.volumes.length && <Empty>No USB stick or SD card found. Turn your C64 on and check that FTP File Service is on in its network settings.</Empty>}
        {st.volumes.map((v) => (
          <div key={v.id} className="stick-vol">
            <div><b>{v.label}</b> {!v.connected && <span className="badge badge-unknown">Not connected</span>}{' '}
              <button className="linklike small" onClick={() => {
                const name = window.prompt('A name for this stick, for example “Games”. It is kept in the app, not on the stick.', v.name)
                if (name !== null) go(stick.name(v.id, name))
              }}>{v.name ? 'Rename' : 'Give it a name'}</button>
              <div className="muted small">{v.list ? `Read on ${new Date(v.list.at).toLocaleString()}: ${many(v.list.files, 'game file')}${v.list.music ? `, ${many(v.list.music, 'music file')} not listed` : ''}` : 'Not read yet'}</div>
              {!!v.list?.unread && <div className="small" title={v.list.unreadFolders.join('\n')}>{many(v.list.unread, 'folder')} could not be read: {v.list.unreadFolders.slice(0, 3).join(', ')}{v.list.unread > 3 && '…'}</div>}
            </div>
            <div className="row-actions">
              {v.list && v.list.toCompare.files > 0 && <button className="btn" disabled={running || !v.connected || !!st.inUse}
                title="Reads these files from the C64 and compares them with the ones in your app"
                onClick={() => go(stick.compare(v.id))}>Compare {many(v.list.toCompare.files, 'file')} ({formatBytes(v.list.toCompare.bytes)})</button>}
              <button className={`btn ${v.list ? '' : 'btn-primary'}`} disabled={running || !v.connected || !!st.inUse} onClick={() => go(stick.read(v.id))}>{v.list ? 'Read again' : "Read what's on it"}</button>
            </div>
          </div>))}
        {st.inUse && !running && <p className="muted small">Not possible right now: {st.inUse}. Reset the C64 or wait until it's free.</p>}
        {running && (
          <div className="row-actions" role="status">
            <progress max={job.total || 1} value={job.kind === 'compare' ? job.done : undefined} aria-label="Progress" />
            <span>{job.kind === 'compare' ? `${n(job.done)} of ${many(job.total, 'file')} compared` : `${many(job.done, 'folder')}, ${many(job.files, 'game file')} so far…`}</span>
            <button className="btn btn-sm" onClick={() => stick.cancel().then(load).catch((e) => toast(errorMessage(e), 'error'))}>Stop</button>
          </div>)}
        {job.error && !running && <p className="error-text" role="alert">{job.error}</p>}
      </Card>
      {vol && <Titles key={vol.id} vol={vol} fresh={`${vol.list!.at}${running}`} onChange={load}
        picker={listed.length > 1 && <select aria-label="Storage" value={vol.id} onChange={(e) => setPicked(Number(e.target.value))}>
          {listed.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}</select>} />}
    </div>
  )
}

function Titles({ vol, fresh, picker, onChange }: { vol: StickStatus['volumes'][number]; fresh: string; picker: React.ReactNode; onChange: () => void }) {
  const toast = useToast()
  const [show, setShow] = useState<Match | 'all'>('all')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [rows, setRows] = useState<{ total: number; items: StickTitle[] } | null>(null)
  const [busy, setBusy] = useState<number | null>(null)
  const [stamp, setStamp] = useState(0)
  useEffect(() => {
    let live = true
    const t = window.setTimeout(() => stick.titles({ volumeId: vol.id, show, q, offset }).then((r) => live && setRows(r))
      .catch((e) => live && toast(errorMessage(e), 'error')), q ? 250 : 0)
    return () => { live = false; window.clearTimeout(t) }
  }, [vol.id, fresh, show, q, offset, stamp, toast])
  const counts = vol.list!.titles
  const all = Object.values(counts).reduce((a, b) => a + b, 0)
  const add = async (t: StickTitle) => {
    setBusy(t.id)
    try { await stick.add(t.id); toast(`${t.title} is now in your app`, 'ok'); setStamp((s) => s + 1); onChange() } catch (e) { toast(errorMessage(e), 'error') }
    setBusy(null)
  }
  return (
    <Card title={`${many(all, 'title')} on ${vol.label}`} actions={picker}>
      <div className="place-row">
        {SHOW.map(([k, label]) => (k === 'all' || counts[k] > 0 || show === k) && (
          <button key={k} className={`chip ${show === k ? 'on' : ''}`} aria-pressed={show === k} onClick={() => { setShow(k); setOffset(0) }}>{label}<b>{n(k === 'all' ? all : counts[k])}</b></button>))}
        <input className="search" type="search" placeholder="Search title or folder…" aria-label="Search" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0) }} />
      </div>
      {!rows ? <div className="center"><Spinner /></div> : !rows.items.length ? <Empty>Nothing here.</Empty> : (
        <ul className="stick-list">{rows.items.map((t) => (
          <li key={t.id}>
            <div>
              {t.gameId ? <Link to={`/games/${t.gameId}`}><b>{t.title}</b></Link> : <b>{t.title}</b>} <span className="tag">{t.format.toUpperCase()}</span>
              <div className="muted small stick-path" title={t.files.join('\n')}>{t.files[0]}{t.files.length > 1 && ` and ${t.files.length - 1} more`} · {formatBytes(t.size)}</div>
              {t.missing && <div className="small">{t.missing}</div>}
            </div>
            <div className="places">
              <PlaceLabel place="c64" away={!t.connected} />
              {t.inApp && <PlaceLabel place="app" text={t.match === 'same' ? 'In my app, identical' : t.match === 'likely' ? 'Probably in my app' : 'Other version in my app'} />}
            </div>
            {(t.match === 'new' || t.match === 'version') && <button className="btn btn-sm" disabled={busy !== null || !t.connected} onClick={() => add(t)}
              title="Copies it into your app. The stick is not changed.">{busy === t.id ? 'Adding…' : 'Add to my app'}</button>}
          </li>))}
        </ul>)}
      {rows && rows.total > PAGE && (
        <div className="pager">
          <button className="btn" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Prev</button>
          <span className="muted">{n(offset + 1)}–{n(Math.min(rows.total, offset + PAGE))} of {n(rows.total)}</span>
          <button className="btn" disabled={offset + PAGE >= rows.total} onClick={() => setOffset(offset + PAGE)}>Next →</button>
        </div>)}
    </Card>
  )
}

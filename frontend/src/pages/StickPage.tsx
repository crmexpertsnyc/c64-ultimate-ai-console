import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Card, Empty, SortBy, Spinner, formatBytes } from '../components/common'
import { PlaceLabel } from '../components/Places'
import { useToast } from '../components/Toasts'
import { useLive } from '../hooks/useLive'
import { errorMessage } from '../services/api'
import type { SortOrder } from '../services/api'
import { RESET_OK } from '../services/platformApi'
import { stick } from '../services/stick'
import type { Match, StickStatus, StickTitle } from '../services/stick'
import './stick.css'

const n = (v: number) => v.toLocaleString()
const many = (v: number, one: string) => `${n(v)} ${one}${v === 1 ? '' : 's'}`
const SHOW: [Match | 'all', string][] = [['all', 'Everything'], ['new', 'Not in my app'], ['same', 'In my app, identical'], ['likely', 'Probably in my app'], ['version', 'Other version in my app']]
const PAGE = 50

/** What is on the C64's own USB stick or SD card, and on a TeensyROM. That storage is only read. */
export function StickPage() {
  const toast = useToast()
  const [st, setSt] = useState<StickStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [picked, setPicked] = useState<number | null>(null)
  const [okay, setOkay] = useState(false)       // the person knows that reading a TeensyROM can reset the C64
  const load = useCallback(() => stick.status().then((s) => { setSt(s); setError(null) }).catch((e) => setError(errorMessage(e))), [])
  useEffect(() => { void load() }, [load])
  const running = !!st?.job.running
  const waiting = !!st?.volumes.some((v) => v.outdated)
  useEffect(() => {
    if (!running && !waiting) return
    const t = window.setInterval(() => void load(), running ? 1000 : 2000)
    return () => window.clearInterval(t)
  }, [running, waiting, load])
  if (!st) return error ? <div className="page"><div className="page-head"><h1>On my C64</h1></div><Card><p className="error-text">{error}</p></Card></div> : <Spinner />

  const go = (fn: Promise<StickStatus>) => fn.then(setSt).catch((e) => { toast(errorMessage(e), 'error'); void load() })
  const job = st.job
  const listed = st.volumes.filter((v) => v.list)
  const vol = listed.find((v) => v.id === picked) ?? listed.find((v) => v.connected) ?? listed[0]
  const carts = st.volumes.filter((v) => v.place === 'teensyrom')
  const sticks = st.volumes.filter((v) => v.place !== 'teensyrom')
  const row = (v: StickStatus['volumes'][number]) => {
    const cart = v.place === 'teensyrom'
    const off = running || !v.connected || !!st.inUse || (cart && !okay)
    return (
      <div key={v.id} className="stick-vol">
        <div><b>{v.label}</b> {!v.connected && <span className="badge badge-unknown">Not connected</span>}{' '}
          {!cart && <button className="linklike small" onClick={() => {
            const name = window.prompt('A name for this stick, for example “Games”. It is kept in the app, not on the stick.', v.name)
            if (name !== null) go(stick.name(v.id, name))
          }}>{v.name ? 'Rename' : 'Give it a name'}</button>}
          <div className="muted small">{v.list ? `Read on ${new Date(v.list.at).toLocaleString()}: ${many(v.list.files, 'game file')}${v.list.music ? `, ${many(v.list.music, 'music file')} not listed` : ''}` : 'Not read yet'}</div>
          {v.outdated && <div className="small" role="status">The app put files on it since. This list updates by itself{st.inUse ? ' when the C64 is free' : ' in a moment'}.</div>}
          {!!v.list?.unread && <div className="small" title={v.list.unreadFolders.join('\n')}>{many(v.list.unread, 'folder')} could not be read: {v.list.unreadFolders.slice(0, 3).join(', ')}{v.list.unread > 3 && '…'}</div>}
        </div>
        <div className="row-actions">
          {v.list && v.list.toCompare.files > 0 && <button className="btn" disabled={off}
            title="Reads these files and compares them with the ones in your app"
            onClick={() => go(stick.compare(v.id, cart && okay))}>Compare {many(v.list.toCompare.files, 'file')} ({formatBytes(v.list.toCompare.bytes)})</button>}
          <button className={`btn ${v.list ? '' : 'btn-primary'}`} disabled={off} onClick={() => go(stick.read(v.id, cart && okay))}>{v.list ? 'Read again' : "Read what's on it"}</button>
        </div>
      </div>)
  }
  return (
    <div className="page">
      <div className="page-head"><h1>{st.teensyrom || carts.length ? 'On my C64 and TeensyROM' : 'On my C64'}</h1></div>
      <Card title="Storage in your C64">
        <p className="muted">See what's on your C64's USB stick or SD card, and which of it is in your app. The stick is only read:
          nothing on it is changed, moved or started. Reading stops if you start a game.</p>
        {!sticks.length && <Empty>No USB stick or SD card found. Turn your C64 on and check that FTP File Service is on in its network settings.</Empty>}
        {sticks.map(row)}
      </Card>
      {st.teensyrom || carts.length ? (
        <Card title="Storage on your TeensyROM">
          <p className="muted">See what's on the SD card or USB stick of your TeensyROM. It is only read: nothing on it is changed or started.
            The TeensyROM app remembers folders it has read before. If you changed files on the card since, let that app index it again first,
            and read it again here after you put in another card.</p>
          {!carts.length && <Empty>No TeensyROM found. Check that it is plugged in and that the TeensyROM app is running and connected to it.</Empty>}
          {st.problem && <p className="error-text">{st.problem}</p>}
          {carts.some((v) => v.connected) && <label className="toggle"><input type="checkbox" checked={okay} onChange={(e) => setOkay(e.target.checked)} /> {RESET_OK}</label>}
          {carts.map(row)}
        </Card>
      ) : <p className="muted small">Do you have a TeensyROM? Enter the address of its app under Storage settings on the <Link to="/files">Files page</Link>, then its games can be listed here too.</p>}
      {(st.inUse || running || job.error) && <Card>
        {st.inUse && !running && <p className="muted small">Not possible right now: {st.inUse}. Reset the C64 or wait until it's free.</p>}
        {running && (
          <div className="row-actions" role="status">
            <progress max={job.total || 1} value={job.kind === 'compare' ? job.done : undefined} aria-label="Progress" />
            <span>{job.kind === 'compare' ? `${n(job.done)} of ${many(job.total, 'file')} compared` : `${many(job.done, 'folder')}, ${many(job.files, 'game file')} so far…`}</span>
            <button className="btn btn-sm" onClick={() => stick.cancel().then(load).catch((e) => toast(errorMessage(e), 'error'))}>Stop</button>
          </div>)}
        {job.error && !running && <p className="error-text" role="alert">{job.error}</p>}
      </Card>}
      {vol && <Titles key={vol.id} vol={vol} okay={okay} fresh={`${vol.list!.at}${running}`} onChange={load}
        picker={listed.length > 1 && <select aria-label="Storage" value={vol.id} onChange={(e) => setPicked(Number(e.target.value))}>
          {listed.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}</select>} />}
    </div>
  )
}

function Titles({ vol, okay, fresh, picker, onChange }: { vol: StickStatus['volumes'][number]; okay: boolean; fresh: string; picker: React.ReactNode; onChange: () => void }) {
  const toast = useToast()
  const navigate = useNavigate()
  const { session, status } = useLive()
  const [show, setShow] = useState<Match | 'all'>('all')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [sort, setSort] = useState<SortOrder>('title')
  const [rows, setRows] = useState<{ total: number; items: StickTitle[] } | null>(null)
  const [busy, setBusy] = useState<number | null>(null)
  const [stamp, setStamp] = useState(0)
  useEffect(() => {
    let live = true
    const t = window.setTimeout(() => stick.titles({ volumeId: vol.id, show, q, offset, sort }).then((r) => live && setRows(r))
      .catch((e) => live && toast(errorMessage(e), 'error')), q ? 250 : 0)
    return () => { live = false; window.clearTimeout(t) }
  }, [vol.id, fresh, show, q, offset, sort, stamp, toast])
  const counts = vol.list!.titles
  const cart = vol.place === 'teensyrom'
  const all = Object.values(counts).reduce((a, b) => a + b, 0)
  const play = async (t: StickTitle) => {
    if (session?.title && !window.confirm(`Start ${t.title}? ${session.title} will stop (unsaved progress is lost).`)) return
    setBusy(t.id)
    try { await stick.play(t.id); toast(`📺 Loading ${t.title} on your C64`, 'ok'); navigate('/stream') } catch (e) { toast(errorMessage(e), 'error') }
    setBusy(null)
  }
  const add = async (t: StickTitle) => {
    setBusy(t.id)
    try { await stick.add(t.id, cart && okay); toast(`${t.title} is now in your app`, 'ok'); setStamp((s) => s + 1); onChange() } catch (e) { toast(errorMessage(e), 'error') }
    setBusy(null)
  }
  return (
    <Card title={`${many(all, 'title')} on ${vol.label}`} actions={picker}>
      <div className="place-row">
        {SHOW.map(([k, label]) => (k === 'all' || counts[k] > 0 || show === k) && (
          <button key={k} className={`chip ${show === k ? 'on' : ''}`} aria-pressed={show === k} onClick={() => { setShow(k); setOffset(0) }}>{label}<b>{n(k === 'all' ? all : counts[k])}</b></button>))}
        <input className="search" type="search" placeholder="Search title or folder…" aria-label="Search" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0) }} />
        <Link className="small" to="/years">Look up release years</Link>
        <SortBy value={sort} onChange={(s) => { setSort(s); setOffset(0) }} />
      </div>
      {!rows ? <div className="center"><Spinner /></div> : !rows.items.length ? <Empty>Nothing here.</Empty> : (
        <ul className="stick-list">{rows.items.map((t) => (
          <li key={t.id}>
            <div>
              {t.gameId ? <Link to={`/games/${t.gameId}`}><b>{t.title}</b></Link> : <b>{t.title}</b>} {t.year && <span className="muted">{t.year} </span>}<span className="tag">{t.format.toUpperCase()}</span>
              <div className="muted small stick-path" title={t.files.join('\n')}>{t.files[0]}{t.files.length > 1 && ` and ${t.files.length - 1} more`} · {formatBytes(t.size)}</div>
              {t.missing && <div className="small">{t.missing}</div>}
            </div>
            <div className="places">
              <PlaceLabel place={t.place} away={!t.connected} />
              {t.inApp && <PlaceLabel place="app" text={t.match === 'same' ? 'In my app, identical' : t.match === 'likely' ? 'Probably in my app' : 'Other version in my app'} />}
            </div>
            <div className="stick-do">
            {t.canPlay && <button className="btn btn-sm btn-primary" disabled={busy !== null || !t.connected || !status?.connected} onClick={() => play(t)}
              aria-label={`Play ${t.title} on the C64`} title="Starts it on your C64 from its own stick. Disks go in write-protected, so nothing on the stick changes.">Play</button>}
            {(t.match === 'new' || t.match === 'version') && <button className="btn btn-sm" disabled={busy !== null || !t.connected || (cart && !okay)} onClick={() => add(t)}
              title={cart && !okay ? 'First tick the box above: reading a TeensyROM can reset the C64' : 'Copies it into your app. Nothing changes where it is now.'}>{busy === t.id ? 'Adding…' : 'Add to my app'}</button>}
            </div>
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

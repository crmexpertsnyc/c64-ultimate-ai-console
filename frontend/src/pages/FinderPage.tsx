import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, Empty, Spinner, formatBytes } from '../components/common'
import { useToast } from '../components/Toasts'
import { api, errorMessage } from '../services/api'
import { finder } from '../services/finder'
import type { FinderStatus, FoundFolder } from '../services/finder'
import './finder.css'

const n = (v: number) => v.toLocaleString()
const many = (v: number, one: string) => `${n(v)} ${one}${v === 1 ? '' : 's'}`

/** Folders with C64 files on this PC. Nothing joins the library until someone presses "Add to my library". */
export function FinderPage() {
  const toast = useToast()
  const [st, setSt] = useState<FinderStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState<string | null>(null)
  const load = useCallback(() => finder.status().then((s) => { setSt(s); setError(null) }).catch((e) => setError(errorMessage(e))), [])
  useEffect(() => { void load() }, [load])
  const running = !!st?.search.running
  useEffect(() => {
    if (!running) return
    const t = window.setInterval(() => void load(), 1000)
    return () => window.clearInterval(t)
  }, [running, load])
  // while a folder is read into the library
  useEffect(() => {
    if (!adding) return
    const t = window.setInterval(() => void api.scanStatus().then((s) => {
      if (s.running) return
      const made = (s.results ?? []).reduce((a: number, r: { games_created: number }) => a + r.games_created, 0)
      if (s.error) toast(s.error, 'error')
      else toast(`${many(made, 'title')} added to your library`, 'ok')
      setAdding(null)
      void load()
    }).catch(() => {}), 1000)
    return () => window.clearInterval(t)
  }, [adding, load, toast])

  if (!st) return error ? <div className="page"><div className="page-head"><h1>Games on this PC</h1></div><Card><p className="error-text">{error}</p></Card></div> : <Spinner />

  const fail = (e: unknown) => { toast(errorMessage(e), 'error'); void load() }
  const add = (f: FoundFolder) => {
    if (f.cloud && !window.confirm(`${many(f.cloud, 'file')} in this folder ${f.cloud === 1 ? 'is' : 'are'} only in the cloud. Adding the folder downloads ${f.cloud === 1 ? 'it' : 'them'} to this PC. Add it anyway?`)) return
    finder.add(f.path, f.cloud > 0).then((s) => { setSt(s); setAdding(f.path) }).catch(fail)
  }
  const hide = (f: FoundFolder, hidden: boolean) => finder.hide(f.path, hidden).then(setSt).catch(fail)
  const open = st.found.filter((f) => !f.added && !f.hidden)
  const hidden = st.found.filter((f) => f.hidden && !f.added)
  return (
    <div className="page">
      <div className="page-head"><h1>Games on this PC</h1></div>
      <Card title="Find your C64 folders">
        <p className="muted">Searches the drives in this PC, and USB sticks plugged into it, for folders with C64 games and music. It only looks at names and sizes.
          Network drives, Windows and program folders are left out. Nothing is added until you say so.</p>
        <div className="row-actions">
          {running
            ? <><progress aria-label="Searching" /><span role="status">{n(st.search.folders)} folders searched, {many(st.search.files, 'C64 file')} found{st.search.place && ` · ${st.search.place}`}</span>
              <button className="btn btn-sm" onClick={() => finder.cancel().then(load).catch(fail)}>Stop</button></>
            : <button className={`btn ${st.at ? '' : 'btn-primary'}`} onClick={() => finder.search().then(setSt).catch(fail)}>{st.at ? 'Search again' : 'Search this PC'}</button>}
          {st.at && !running && <span className="muted small found-path">Last searched {new Date(st.at).toLocaleString()}{st.places.length > 0 && `: ${st.places.join(' ')}`}</span>}
        </div>
        {st.search.error && !running && <p className="error-text" role="alert">{st.search.error}</p>}
      </Card>
      {st.at && !running && (
        <Card title={open.length ? `${many(open.length, 'folder')} found` : 'Found folders'}>
          {!open.length && <Empty>{st.found.length ? 'Nothing left to decide.' : 'No other folders with C64 games were found.'}</Empty>}
          <ul className="found">{open.map((f) => <Folder key={f.path} f={f} busy={adding !== null} adding={adding === f.path} onAdd={() => add(f)} onHide={() => hide(f, true)} />)}</ul>
          {st.few > 0 && <p className="muted small">{many(st.few, 'more C64 file')} {st.few === 1 ? 'sits' : 'sit'} among other files, so no folder is suggested for {st.few === 1 ? 'it' : 'them'}. <Link to="/settings#library">Add a folder by hand</Link>.</p>}
          {st.closed > 0 && <p className="muted small">Windows did not let the app look into {many(st.closed, 'folder')}.</p>}
          {hidden.length > 0 && <details><summary>{many(hidden.length, 'folder')} you don't want</summary>
            {hidden.map((f) => <div key={f.path} className="found-hidden"><span>{f.path}</span><button className="btn btn-sm" onClick={() => hide(f, false)}>Show again</button></div>)}</details>}
        </Card>)}
      <Card title="Already in your library">
        {!st.library.length ? <Empty>No folders yet.</Empty> : st.library.map((p) => <p key={p} className="found-path">{p}</p>)}
        <p className="muted small"><Link to="/settings#library">Change these in Settings</Link></p>
      </Card>
    </div>
  )
}

function Folder({ f, busy, adding, onAdd, onHide }: { f: FoundFolder; busy: boolean; adding: boolean; onAdd: () => void; onHide: () => void }) {
  const kinds = Object.entries(f.kinds).slice(0, 5).map(([k, v]) => `${n(v)} ${k.toUpperCase()}`).join(', ')
  return (
    <li>
      <div>
        <b className="found-path">{f.path}</b>
        <div className="small">{f.files > 0 ? `${many(f.files, 'file')} (${kinds}) · ${formatBytes(f.bytes)}` : `${many(f.zips, 'zip file')} in a C64 folder`}</div>
        {f.examples.length > 0 && <div className="muted small found-path">{f.examples.join(', ')}{f.files > f.examples.length && '…'}</div>}
        {f.files > 0 && f.new < f.files && <div className="small">{f.new ? `${n(f.files - f.new)} of them look` : 'All of them look'} like files your library already has.</div>}
        {f.cloud > 0 && <div className="small found-note">{many(f.cloud, 'file')} only in the cloud. Adding the folder downloads {f.cloud === 1 ? 'it' : 'them'}.</div>}
        {f.removable && f.files > 0 && <div className="small found-note">On a removable drive: these games only play here while it's plugged in.</div>}
        {f.files > 0 && f.zips > 0 && <div className="muted small">The {many(f.zips, 'zip file')} here won't be added.</div>}
        {!f.files && <div className="small">The library doesn't read zip files yet. <Link to="/tidy">Tidy my games</Link> can show what's in them.</div>}
        {!f.there && <div className="small found-note">Not there right now.</div>}
      </div>
      <div className="row-actions">
        {f.files > 0 && <button className="btn btn-primary btn-sm" disabled={busy || !f.there} onClick={onAdd} title="The files stay where they are">{adding ? 'Adding…' : 'Add to my library'}</button>}
        <button className="btn btn-sm" disabled={busy} onClick={onHide}>Not this one</button>
      </div>
    </li>
  )
}

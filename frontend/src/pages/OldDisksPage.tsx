import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, Empty, formatBytes } from '../components/common'
import { BadList, DiskNotes } from '../components/DiskNotes'
import { useToast } from '../components/Toasts'
import { errorMessage } from '../services/api'
import { preserveApi, STATUS } from '../services/preserveApi'
import type { DiskNote, Guide } from '../services/preserveApi'
import './platform.css'

/** Reading old disks safely, checked copies of them, and the list that proves they are still the same. */
export function OldDisksPage() {
  const toast = useToast()
  const [q, setQ] = useState({ tool: 'cable', source: 8, target: 9, others: '' })
  const [guide, setGuide] = useState<Guide | null>(null)
  const [items, setItems] = useState<DiskNote[] | null>(null)
  const [files, setFiles] = useState<File[]>([])
  const [title, setTitle] = useState('')
  const [busy, setBusy] = useState(false)
  const [last, setLast] = useState<(DiskNote & { gameId: number | null }) | null>(null)
  const [check, setCheck] = useState<{ same: string[]; changed: string[]; missing: string[]; ok: boolean } | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const load = useCallback(() => { preserveApi.list().then((r) => setItems(r.items)).catch((e) => toast(errorMessage(e), 'error')) }, [toast])
  useEffect(load, [load])
  useEffect(() => { preserveApi.guide(q.tool, q.source, q.target, q.others).then(setGuide).catch(() => {}) }, [q])
  const bringIn = async () => {
    setBusy(true)
    try { setLast(await preserveApi.bringIn(files, title, guide?.name ?? '')); setFiles([]); setTitle(''); load() } catch (e) { toast(errorMessage(e), 'error') } finally { setBusy(false) }
  }
  const verify = async (f: File | undefined) => {
    if (!f) return
    try { setCheck(await preserveApi.verify(JSON.parse(await f.text()))) } catch (e) { toast(e instanceof SyntaxError ? 'This is not an archive list.' : errorMessage(e), 'error') }
  }
  return (
    <div className="page">
      <div className="page-head"><h1>Old disks</h1><Link className="btn btn-ghost" to="/files">Files</Link></div>
      <div className="grid-2">
        <Card title="1. Read the disk">
          <label className="field"><span>What do you read it with?</span><select value={q.tool} onChange={(e) => setQ({ ...q, tool: e.target.value })}>{(guide?.tools ?? []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>
          {q.tool !== 'flux' && <label className="field"><span>Number of the real drive</span><input type="number" min={8} max={11} value={q.source} onChange={(e) => setQ({ ...q, source: Number(e.target.value) })} /></label>}
          {q.tool === 'c64' && <><label className="field"><span>Number of the virtual drive</span><input type="number" min={8} max={11} value={q.target} onChange={(e) => setQ({ ...q, target: Number(e.target.value) })} /></label>
            <label className="field"><span>Other drives that are on (with commas)</span><input value={q.others} onChange={(e) => setQ({ ...q, others: e.target.value })} /></label></>}
          {guide?.problems.map((p) => <div key={p} className="banner banner-warn" role="alert">{p}</div>)}
          {guide && guide.problems.length === 0 && <ol>{guide.steps.map((s) => <li key={s}>{s}</li>)}</ol>}
          {guide && <p className="muted small">{guide.limits}</p>}
        </Card>
        <Card title="2. Bring the copy in">
          <p>Choose all files that were read from the same disk side. They are compared sector by sector. The files stay as they are.</p>
          <label className="btn">Choose files<input type="file" multiple hidden accept=".d64,.d71,.d81,.g64,.g71,.nib,.scp,.kf,.hfe" onChange={(e) => { setFiles([...(e.target.files ?? [])].slice(0, 8)); setLast(null); e.target.value = '' }} /></label>
          {files.length > 0 && <><ul className="file-list">{files.map((f) => <li key={f.name}><span className="path">{f.name}</span><span className="muted small">{formatBytes(f.size)}</span></li>)}</ul>
            <label className="field"><span>Name</span><input value={title} maxLength={120} placeholder={files[0].name.replace(/\.[^.]+$/, '')} onChange={(e) => setTitle(e.target.value)} /></label>
            <button className="btn btn-primary" disabled={busy} onClick={bringIn}>{busy ? 'Comparing' : 'Compare and keep'}</button></>}
          {last && last.status && <div className={`banner ${last.status === 'partial' ? 'banner-warn' : ''}`} role="status">
            <strong>{STATUS[last.status]}.</strong>{' '}
            {last.status === 'partial' ? `${last.bad.length} sectors were not read well in any file, or differ. Clean the drive head, read the disk again and bring all files in together.`
              : last.status === 'complete' ? (last.reads.length > 1 ? `Made from ${last.reads.length} reads.` : 'Read it once more to be sure: two equal reads are better proof than one.') : last.kind?.use}
            {last.gameId && <> <Link to={`/games/${last.gameId}`}>Open it in the library</Link></>}<BadList bad={last.bad} /></div>}
        </Card>
      </div>
      <Card title="3. Your archive" actions={items && items.length > 0 && <><a className="btn btn-sm" href="/api/archive/manifest">Save the list</a>
        <label className="btn btn-sm">Check with a list<input type="file" accept="application/json,.json" hidden onChange={(e) => { verify(e.target.files?.[0]); e.target.value = '' }} /></label></>}>
        <p className="muted small">The list holds a checksum of every disk. Keep it somewhere else, and use it later to see if a file has changed.</p>
        {check && <div className={`banner ${check.ok ? '' : 'banner-warn'}`} role="status">{check.same.length} the same.{check.changed.length > 0 && ` Changed: ${check.changed.join(', ')}.`}{check.missing.length > 0 && ` Not found: ${check.missing.join(', ')}.`}</div>}
        {!items ? null : !items.length ? <Empty>No disks yet. Notes that you write on a game's page show up here too.</Empty> : <ul className="file-list">{items.map((x) => (
          <li key={x.id}><strong>{x.label ?? x.name}</strong><span className="path">{x.name}</span>
            <span className="muted small">{x.format.toUpperCase()}, {formatBytes(x.size)}{x.dated ? `, ${x.dated}` : ''}</span>
            {x.status && <span className={`badge badge-${x.status === 'partial' ? 'warn' : 'ok'}`}>{STATUS[x.status]}</span>}
            {!x.here && <span className="badge badge-warn">File not found or changed</span>}
            <button className="btn btn-sm btn-ghost" aria-expanded={open === x.id} onClick={() => setOpen(open === x.id ? null : x.id)}>Details</button>
            {open === x.id && <div style={{ flexBasis: '100%' }}>
              {x.kind && <p className="small">{x.kind.name}. {x.kind.about}</p>}<BadList bad={x.bad} />
              {x.reads.length > 0 && <ul className="problems small">{x.reads.map((r) => <li key={r.name + r.sha256}>{r.name}{r.bad !== null && `: ${r.bad} bad${r.missing ? `, ${r.missing} missing` : ''}`}</li>)}</ul>}
              <p className="small muted" style={{ overflowWrap: 'anywhere' }}>SHA-256 {x.sha256}</p>
              <DiskNotes note={x} onSaved={load} /></div>}</li>))}</ul>}
      </Card>
    </div>)
}

import { useCallback, useEffect, useState } from 'react'
import { Card, Empty, SortBy, Spinner, formatBytes } from '../components/common'
import { FolderPicker } from '../components/FolderPicker'
import { useToast } from '../components/Toasts'
import { api, errorMessage } from '../services/api'
import type { SortOrder } from '../services/api'
import { tidy } from '../services/tidy'
import type { Show, TidyGame, TidyQuestion, TidyReport, TidyStatus, TidyUnreadable } from '../services/tidy'
import './tidy.css'

const n = (v: number) => v.toLocaleString()
const many = (v: number, one: string, more = one + 's') => `${n(v)} ${v === 1 ? one : more}`

/** 🧹 Tidy my games: read folders full of C64 files and show what is in them. Files are only read. */
export function TidyPage() {
  const toast = useToast()
  const [st, setSt] = useState<TidyStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [folders, setFolders] = useState<string[] | null>(null)
  const [region, setRegion] = useState('')
  const [picking, setPicking] = useState(false)

  const load = useCallback(() => tidy.status().then((s) => {
    setSt(s); setError(null)
    setFolders((f) => {
      if (f) return f
      setRegion(s.report?.region ?? '')
      return s.report?.folders ?? []
    })
  }).catch((e) => setError(errorMessage(e))), [])
  useEffect(() => { void load() }, [load])
  const running = !!st?.scan.running
  useEffect(() => {
    if (!running) return
    const t = window.setInterval(() => void load(), 700)
    return () => window.clearInterval(t)
  }, [running, load])

  // offer the folders the library already uses, so nobody has to find them again
  const [known, setKnown] = useState<string[]>([])
  useEffect(() => { api.stats().then((s) => setKnown(s.roots.map((r) => r.path))).catch(() => {}) }, [])

  if (error) return <div className="page"><div className="page-head"><h1>Tidy my games</h1></div><Card><p className="error-text">{error}</p></Card></div>
  if (!st || !folders) return <Spinner />

  const add = (p: string) => { setFolders(Array.from(new Set([...folders, p]))); setPicking(false) }
  const start = () => tidy.scan(folders, region || null).then(setSt).catch((e) => toast(errorMessage(e), 'error'))
  const s = st.scan

  return (
    <div className="page">
      <div className="page-head"><h1>Tidy my games</h1></div>
      <Card title="Your folders">
        <p className="muted">Add every folder with C64 files, even the messy ones, and see what's really in there. Your files are only read:
          nothing is moved, renamed, deleted or sent anywhere.</p>
        {folders.map((f) => (
          <div className="tidy-folder" key={f}><b>{f}</b>
            <button className="btn btn-sm" disabled={running} onClick={() => setFolders(folders.filter((x) => x !== f))} aria-label={`Remove ${f}`}>Remove</button>
          </div>
        ))}
        {picking ? <FolderPicker onPick={add} /> : (
          <div className="row-actions">
            <button className="btn" disabled={running} onClick={() => setPicking(true)}>Add a folder</button>
            {known.filter((k) => !folders.includes(k)).slice(0, 3).map((k) => (
              <button key={k} className="btn btn-ghost btn-sm" disabled={running} onClick={() => add(k)}>+ {k}</button>
            ))}
          </div>
        )}
        <div className="tidy-start">
          <label className="field">My C64 is
            <select value={region} onChange={(e) => setRegion(e.target.value)} disabled={running}>
              <option value="">Not sure</option><option value="PAL">PAL (Europe, Australia)</option><option value="NTSC">NTSC (North America, Japan)</option>
            </select>
          </label>
          <button className="btn btn-primary" disabled={running || !folders.length} onClick={start}>{st.report ? 'Scan again' : 'Scan my files'}</button>
        </div>
        {running && (
          <div className="tidy-run row-actions">
            <progress max={s.total || 1} value={s.phase === 'reading' ? s.done : s.phase === 'matching' ? s.total : undefined} aria-label="Scan progress" />
            <span role="status">{s.phase === 'finding' ? 'Looking for files…' : s.phase === 'matching' ? 'Matching games…' : `${n(s.done)} of ${n(s.total)} files read`}</span>
            <button className="btn btn-sm" onClick={() => tidy.cancel().then(load).catch((e) => toast(errorMessage(e), 'error'))}>Stop</button>
          </div>
        )}
        {s.error && <p className="error-text" role="alert">{s.error}</p>}
      </Card>
      {st.report && !running && <Report r={st.report} key={st.report.at} />}
    </div>
  )
}

const PARTS = [
  ['picked', 'var(--ok)', 'picked, including every disk of multi-disk games'],
  ['copies', 'var(--accent)', 'exact copies you could leave behind'],
  ['versions', 'var(--info)', 'other versions of the same games'],
  ['maybe', 'var(--warn)', 'may not work: a disk may be missing, or no program that can start was found'],
  ['unreadable', 'var(--bad)', 'could not be read'],
] as const

function Report({ r }: { r: TidyReport }) {
  const left = [
    r.notes.music && many(r.notes.music, 'music file'),
    r.notes.notOpened && many(r.notes.notOpened, 'file') + ' of a kind this scan does not open, such as .rar, .7z or .tap',
    r.notes.badZip && many(r.notes.badZip, 'damaged zip file'),
    r.notes.cloudZip && many(r.notes.cloudZip, 'zip file') + ' that is only in the cloud',
    r.notes.closedFolders && many(r.notes.closedFolders, 'folder') + ' Windows did not let RetroPilot open',
    r.notes.zipLimit && 'part of a very large zip file',
  ].filter(Boolean)
  if (!r.files) return <Card title="Report"><Empty>No C64 game files were found in these folders.{left.length > 0 && ` Left out: ${left.join('; ')}.`}</Empty></Card>
  return (
    <>
      <Card title="Report" actions={<a className="btn btn-sm" href="/api/tidy/report.csv" download>Save as a spreadsheet</a>}>
        <div className="tidy-sum">
          <div><strong>{n(r.files)}</strong><span className="muted">{r.files === 1 ? 'file' : 'files'} you have</span></div>
          <span aria-hidden className="muted">→</span>
          <div><strong className="good">{n(r.games)}</strong><span className="muted">{r.games === 1 ? 'game' : 'different games'}</span></div>
        </div>
        <div className="tidy-bar" aria-hidden>{PARTS.map(([k, color]) => r.counts[k] > 0 && <i key={k} style={{ flex: r.counts[k], background: color }} />)}</div>
        <ul className="tidy-finds">
          {PARTS.map(([k, color, text]) => <li key={k}><i style={{ background: color }} aria-hidden /><b>{n(r.counts[k])}</b><span>{text}</span></li>)}
        </ul>
        <p className="muted small">One good version of each of the {n(r.ready)} ready games takes {formatBytes(r.pickedBytes)}. Scanned {new Date(r.at).toLocaleString()}.
          {left.length > 0 && ` Left out: ${left.join('; ')}.`}</p>
      </Card>
      <Games r={r} />
    </>
  )
}

function Games({ r }: { r: TidyReport }) {
  const [show, setShow] = useState<Show>('all')
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<SortOrder>('title')
  const [rows, setRows] = useState<{ show: Show; total: number; items: unknown[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [more, setMore] = useState(false)
  useEffect(() => {
    let live = true
    const t = window.setTimeout(() => {
      tidy.rows(show, q, 0, sort).then((x) => { if (live) { setRows({ show, ...x }); setError(null) } }).catch((e) => { if (live) setError(errorMessage(e)) })
    }, q ? 250 : 0)
    return () => { live = false; window.clearTimeout(t) }
  }, [show, q, sort])
  const next = () => {
    if (!rows) return
    setMore(true)
    tidy.rows(show, q, rows.items.length, sort).then((x) => setRows((old) => old && old.show === show ? { ...old, items: [...old.items, ...x.items] } : old))
      .catch((e) => setError(errorMessage(e))).finally(() => setMore(false))
  }
  const items = rows?.show === show ? rows.items : null
  return (
    <Card title="Games">
      <div className="tidy-tools">
        <select value={show} onChange={(e) => setShow(e.target.value as Show)} aria-label="Show">
          <option value="all">All games ({n(r.games)})</option>
          <option value="versions">With copies or versions</option>
          <option value="maybe">May not work ({n(r.games - r.ready)})</option>
          <option value="questions">Unsure matches ({n(r.questions)})</option>
          <option value="unreadable">Unreadable files ({n(r.counts.unreadable)})</option>
        </select>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search" aria-label="Search the report" />
        {show !== 'questions' && show !== 'unreadable' && <SortBy value={sort} onChange={setSort} />}
        {rows && items && <span className="muted small" role="status">{n(rows.total)} found</span>}
      </div>
      {error && <p className="error-text">{error}</p>}
      {!items ? <Spinner /> : !items.length ? <Empty>Nothing here.</Empty>
        : show === 'questions' ? (items as TidyQuestion[]).map((x) => (
          <div className="tidy-q" key={x.kind + x.files.join()}><b>{x.titles.join(' / ')}</b><div className="muted">{x.text}</div>
            {x.files.slice(0, 6).map((f) => <code key={f} className="small">{f}</code>)}
            {x.files.length > 6 && <span className="muted small">and {n(x.files.length - 6)} more</span>}</div>))
        : show === 'unreadable' ? (items as TidyUnreadable[]).map((x) => (
          <div className="tidy-q" key={x.path}><code>{x.path}</code><div className="muted">{x.why}</div></div>))
        : (items as TidyGame[]).map((g) => <GameRow g={g} key={g.id} />)}
      {rows && items && items.length < rows.total && <div className="row-actions"><button className="btn" disabled={more} onClick={next}>Show more</button></div>}
    </Card>
  )
}

function GameRow({ g }: { g: TidyGame }) {
  const copies = g.versions.reduce((sum, v) => sum + v.copies.length, 0)
  const extra = [g.versions.length > 1 && many(g.versions.length, 'version'), copies > 0 && many(copies, 'copy', 'copies')].filter(Boolean).join(', ')
  return (
    <details className="tidy-game">
      <summary>
        <span><b>{g.title}</b>{g.year && <span className="muted"> {g.year}</span>}{extra && <span className="muted small"> · {extra}</span>}</span>
        <span className="muted why">{g.why}</span>
        <span className={g.state === 'ready' ? 'tidy-ok' : 'tidy-maybe'}>{g.state === 'ready' ? 'Ready' : 'May not work'}</span>
      </summary>
      <div className="tidy-vers">
        {g.versions.map((v, i) => (
          <div className={`tidy-ver ${i === 0 ? 'pick' : ''}`} key={v.files.join()}>
            <b className="small">{i === 0 ? 'Picked' : 'Other version'}</b>
            <span className="muted small"> · {v.format.toUpperCase()}{v.disks > 1 && `, ${v.disks} disks`}{v.region && `, ${v.region === 'both' ? 'PAL and NTSC' : v.region}`}{v.note && ` · ${v.note}`}</span>
            {v.files.map((f) => <code key={f} className="small">{f}</code>)}
            {v.copies.length > 0 && (
              <details><summary className="muted small">{many(v.copies.length, 'exact copy', 'exact copies')}</summary>
                {v.copies.flat().map((f) => <code key={f} className="small">{f}</code>)}
              </details>
            )}
          </div>
        ))}
      </div>
    </details>
  )
}

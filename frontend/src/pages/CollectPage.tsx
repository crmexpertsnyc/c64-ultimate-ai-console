import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, Empty, Spinner, formatBytes } from '../components/common'
import { FolderPicker } from '../components/FolderPicker'
import { useToast } from '../components/Toasts'
import { errorMessage } from '../services/api'
import { collect } from '../services/collect'
import type { Collect, CollectItem, CopyPlaces, CopyState, Source, Wish } from '../services/collect'
import { PlaceLabel } from '../components/Places'
import './collect.css'

type Act = (what: () => Promise<Collect>) => Promise<boolean>

const SOURCES: { key: Source; name: string; text: string }[] = [
  { key: 'csdb', name: 'New releases on CSDb', text: 'For your rules. New homebrew games, demos and music. Cracked copies of shop games are always left out.' },
  { key: 'catalog', name: 'Assembly64 catalog', text: 'For your wish list. Many games in it are still protected: only wish for games you are allowed to download.' },
  { key: 'folder', name: 'A folder on this PC', text: 'For games you bought or saved yourself. New C64 files in it are copied to the library; the folder itself is only read.' },
]
const KIND = { game: 'New games', demo: 'New demos', music: 'New music' }
const FROM: Record<Source, string> = { csdb: 'CSDb', catalog: 'Assembly64', folder: 'Your folder' }
const STATE = { waiting: 'Waiting', done: 'Added', owned: 'Already owned', refused: 'Refused', failed: 'Failed', skipped: 'Skipped' }
const COPY: Record<CopyState, string> = { waiting: 'Waits to be copied to your C64', copied: 'Copied to your C64', conflict: 'Not copied to your C64 yet', failed: 'Could not be copied to your C64', skipped: 'Not copied to your C64' }

/** ⤓ Automatic downloads: wish list and rules, followed within limits. Files go to the library on this PC and, if switched on, to one folder on the C64's stick. */
export function CollectPage() {
  const toast = useToast()
  const [c, setC] = useState<Collect | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = useCallback(() => collect.status().then((x) => { setC(x); setError(null) }).catch((e) => setError(errorMessage(e))), [])
  useEffect(() => { void load() }, [load])
  const running = !!c?.running
  const busy = running || !!c?.c64.copying
  useEffect(() => {
    const t = window.setInterval(() => void load(), busy ? 1000 : 30000)
    return () => window.clearInterval(t)
  }, [busy, load])
  const act: Act = async (what) => {
    try { setC(await what()); return true } catch (e) { toast(errorMessage(e), 'error'); return false }
  }

  const head = <div className="page-head"><h1>Automatic downloads</h1></div>
  if (error && !c) return <div className="page">{head}<Card><p className="error-text">{error}</p></Card></div>
  if (!c) return <Spinner />
  return (
    <div className="page">
      {head}
      <Card title={c.enabled ? 'On' : 'Off'} actions={<>
        <button className="btn btn-sm" disabled={!c.enabled || running} onClick={() => act(collect.run)}>{running ? 'Checking…' : 'Check now'}</button>
        <button className={`btn btn-sm ${c.enabled ? '' : 'btn-primary'}`} onClick={() => act(() => collect.change({ enabled: !c.enabled }))}>
          {c.enabled ? 'Switch off' : 'Switch on'}</button>
      </>}>
        <p className="muted">RetroPilot looks for the games on your wish list and follows your rules, about once an hour. Everything it gets is
          <b> saved in your app</b>, in the library on this PC. {c.c64.enabled ? 'New ones are then copied to your C64’s stick.' : 'Nothing is copied to your C64.'} Nothing is ever started.</p>
        {c.enabled && !c.timetable && <p className="banner banner-warn">Automatic updates are switched off in Settings, so it only checks when you press Check now.</p>}
        {c.last && <p className="small" role="status">Last check {new Date(c.last.at * 1000).toLocaleString()}: {c.last.text}.
          {c.last.errors.map((e) => <span key={e} className="error-text"> {e}</span>)}</p>}
      </Card>
      <Wishes c={c} act={act} />
      <Rules c={c} act={act} />
      <Sources c={c} act={act} />
      <CopyToC64 c={c} act={act} />
      <Limits c={c} act={act} key={`${c.perDay}-${c.mbPerDay}-${c.mbTotal}`} />
      <Activity c={c} act={act} />
    </div>
  )
}

function Wishes({ c, act }: { c: Collect; act: Act }) {
  const [title, setTitle] = useState('')
  return (
    <Card title="Wish list">
      <form className="col-add" onSubmit={(e) => { e.preventDefault(); void act(() => collect.wish(title)).then((ok) => ok && setTitle('')) }}>
        <input value={title} maxLength={80} onChange={(e) => setTitle(e.target.value)} placeholder="Title of a game" aria-label="Title of a game" />
        <button className="btn" disabled={!title.trim()}>Add</button>
      </form>
      {c.wishes.length > 0 && !c.sources.catalog && <p className="banner banner-info small">Switch on the Assembly64 catalog below to look for these.</p>}
      {!c.wishes.length && <Empty>No wishes yet.</Empty>}
      {c.wishes.map((w) => <WishRow key={w.id} w={w} act={act} />)}
    </Card>
  )
}

function WishRow({ w, act }: { w: Wish; act: Act }) {
  return (
    <div className="col-row">
      <div>
        <b>{w.title}</b>
        <div className="muted small">{w.note ?? 'Looked for at the next check'}</div>
        {w.state === 'ask' && (
          <div className="col-ask">
            {w.options.map((o) => (
              <div key={o.key} className="col-row">
                <span>{o.name} <span className="muted small">{[o.group, o.year, o.source].filter(Boolean).join(', ')}</span></span>
                <button className="btn btn-sm" onClick={() => act(() => collect.choose(w.id, o.key))}>Get this one</button>
              </div>
            ))}
            <button className="btn btn-ghost btn-sm" onClick={() => act(() => collect.choose(w.id, null))}>None of these</button>
          </div>
        )}
      </div>
      <div className="btns">
        {w.gameId && <Link className="btn btn-sm" to={`/games/${w.gameId}`}>Open</Link>}
        <button className="btn btn-ghost btn-sm" aria-label={`Remove ${w.title}`} onClick={() => act(() => collect.dropWish(w.id))}>Remove</button>
      </div>
    </div>
  )
}

function Rules({ c, act }: { c: Collect; act: Act }) {
  const [category, setCategory] = useState('game')
  const [words, setWords] = useState('')
  return (
    <Card title="Rules for new releases">
      <form className="col-add" onSubmit={(e) => { e.preventDefault(); void act(() => collect.rule(category, words)).then((ok) => ok && setWords('')) }}>
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Kind">
          <option value="game">New games</option><option value="demo">New demos</option><option value="music">New music</option>
        </select>
        <input value={words} maxLength={80} onChange={(e) => setWords(e.target.value)} placeholder="Maker or words in the title (empty = all)" aria-label="Maker or words in the title" />
        <button className="btn">Add</button>
      </form>
      {c.rules.length > 0 && !c.sources.csdb && <p className="banner banner-info small">Switch on CSDb below to follow these.</p>}
      {!c.rules.length && <Empty>No rules yet.</Empty>}
      {c.rules.map((r) => (
        <div key={r.id} className="col-row"><span><b>{KIND[r.category]}</b> {r.words ? <>with “{r.words}”</> : 'of any maker'}</span>
          <button className="btn btn-ghost btn-sm" aria-label={`Remove rule ${KIND[r.category]} ${r.words}`} onClick={() => act(() => collect.dropRule(r.id))}>Remove</button></div>
      ))}
    </Card>
  )
}

function Sources({ c, act }: { c: Collect; act: Act }) {
  const [picking, setPicking] = useState(false)
  const flip = (key: Source, on: boolean) => {
    if (key === 'folder' && on && !c.folder) { setPicking(true); return }
    void act(() => collect.change({ sources: { [key]: on } }))
  }
  return (
    <Card title="Where it may look">
      {SOURCES.map((s) => (
        <div key={s.key} className="col-row">
          <label htmlFor={`src-${s.key}`}><b>{s.name}</b><div className="muted small">{s.text}</div>
            {s.key === 'folder' && c.folder && <code className="small">{c.folder}</code>}
            {s.key === 'catalog' && !c.catalogReady && <div className="error-text small">The catalog is not set up in Settings.</div>}</label>
          <div className="btns">
            {s.key === 'folder' && c.folder && <button className="btn btn-sm" onClick={() => setPicking(!picking)}>Change</button>}
            <input id={`src-${s.key}`} type="checkbox" checked={c.sources[s.key]} onChange={(e) => flip(s.key, e.target.checked)} />
          </div>
        </div>
      ))}
      {picking && <>
        <p className="muted small">Choose the folder. Files already in it are left alone; only what arrives from now on is added.</p>
        <FolderPicker onPick={(folder) => void act(() => collect.change({ folder, sources: { folder: true } })).then((ok) => ok && setPicking(false))} />
        <button className="btn btn-ghost btn-sm" onClick={() => setPicking(false)}>Cancel</button>
      </>}
    </Card>
  )
}

function CopyToC64({ c, act }: { c: Collect; act: Act }) {
  const [found, setFound] = useState<CopyPlaces | null>(null)
  const [looking, setLooking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pick, setPick] = useState(0)
  const [sub, setSub] = useState('New')
  const to = c.c64
  const look = () => {
    setLooking(true); setError(null)
    collect.places().then((p) => { setFound(p); setPick(0) }).catch((e) => setError(errorMessage(e))).finally(() => setLooking(false))
  }
  const place = found?.places[pick]
  const inside = sub.trim().replace(/^\/+|\/+$/g, '')
  const folder = place ? [place.folder, inside].filter(Boolean).join('/') : ''
  const use = () => place && void act(() => collect.copyTo({ enabled: true, volumeId: place.volumeId, folder })).then((ok) => ok && setFound(null))
  return (
    <Card title="Copy to your C64" actions={<>
      {to.volumeId && !found && <button className="btn btn-sm" disabled={looking} onClick={look}>{looking ? 'Looking…' : 'Change folder'}</button>}
      {to.enabled ? <button className="btn btn-sm" onClick={() => act(() => collect.copyTo({ enabled: false }))}>Switch off</button>
        : !found && <button className="btn btn-sm btn-primary" disabled={looking} onClick={() => (to.volumeId ? act(() => collect.copyTo({ enabled: true })) : look())}>
          {to.volumeId ? 'Switch on' : looking ? 'Looking…' : 'Choose a folder'}</button>}
    </>}>
      <p className="muted">Also puts each new download on the USB stick or SD card in your C64 Ultimate, in one folder you choose. Files are only added:
        nothing on the stick is replaced, moved or deleted. Downloads from before you switch this on stay in your app only.</p>
      <p className="muted small">It waits while a game you started from here is running. It can't tell when you start a game on the C64 itself or from a
        cartridge, so if you play that way, use the hours below.</p>
      {to.volumeId && <p className="small"><b>{to.enabled ? 'On' : 'Off'}</b>: {to.label ?? 'a stick'}, folder <code>{to.folder}</code></p>}
      {to.copying && <p className="small" role="status">Copying now…</p>}
      {!to.copying && to.waiting > 0 && <p className="banner banner-info small" role="status">{to.waiting} {to.waiting === 1 ? 'download waits' : 'downloads wait'} to
        be copied{to.why ? `: ${to.why}.` : c.timetable ? '. The next look is within 15 minutes, or press Check now.' : '. Press Check now.'}</p>}
      {to.enabled && !c.enabled && <p className="banner banner-info small">Switch on automatic downloads above, or nothing arrives to be copied.</p>}
      {to.asks > 0 && <p className="banner banner-warn small">{to.asks} {to.asks === 1 ? 'download needs' : 'downloads need'} your answer. See Activity below.</p>}
      {error && <p className="error-text" role="alert">{error}</p>}
      {found?.why && <p className="banner banner-warn small">{found.why} <Link to="/files">Open Files</Link></p>}
      {place && found && <form className="col-c64" onSubmit={(e) => { e.preventDefault(); use() }}>
        <label className="field">Approved folder
          <select value={pick} onChange={(e) => setPick(Number(e.target.value))}>
            {found.places.map((p, n) => <option key={`${p.volumeId}/${p.folder}`} value={n}>{p.label}: {p.folder}</option>)}
          </select></label>
        <label className="field">Folder inside it (optional)
          <input value={sub} maxLength={80} onChange={(e) => setSub(e.target.value)} /></label>
        <p className="small col-wide">By switching this on you allow RetroPilot to add new downloads to <code>{folder}</code> on this stick without asking again.</p>
        <div className="btns col-wide"><button className="btn btn-sm btn-primary">Allow and switch on</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setFound(null)}>Cancel</button></div>
      </form>}
      {found && !place && <button className="btn btn-ghost btn-sm" onClick={() => setFound(null)}>Close</button>}
    </Card>
  )
}

function Limits({ c, act }: { c: Collect; act: Act }) {
  const toast = useToast()
  const num = (key: 'perDay' | 'mbPerDay' | 'mbTotal', label: string, min: number, max: number) => (
    <label className="field">{label}
      <input type="number" min={min} max={max} defaultValue={c[key]} onBlur={(e) => {
        const v = Math.round(Number(e.target.value))
        if (!(v >= min && v <= max)) { toast(`${label}: choose ${min} to ${max.toLocaleString()}.`, 'error'); e.target.value = String(c[key]); return }
        if (v !== c[key]) void act(() => collect.change({ [key]: v })).then((ok) => { if (!ok) e.target.value = String(c[key]) })
      }} />
    </label>
  )
  const hour = (key: 'hourFrom' | 'hourTo', label: string) => (
    <select aria-label={label} value={c[key]} onChange={(e) => act(() => collect.change({ [key]: Number(e.target.value) }))}>
      {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, '0')}:00</option>)}
    </select>
  )
  return (
    <Card title="Limits">
      <div className="col-limits">
        {num('perDay', 'Downloads per day', 1, 50)}
        {num('mbPerDay', 'MB per day', 1, 1000)}
        {num('mbTotal', 'MB in total', 10, 100000)}
        <div className="field">Hours<div className="col-hours">{hour('hourFrom', 'From')}<span>to</span>{hour('hourTo', 'To')}</div></div>
      </div>
      <p className="muted small">Today: {c.usage.today} of {c.perDay} downloads, {formatBytes(c.usage.bytesToday)} of {c.mbPerDay} MB.
        In total: {formatBytes(c.usage.bytesTotal)} of {c.mbTotal} MB. {c.hourFrom === c.hourTo ? 'It may check at any hour.' : 'Check now also works outside these hours.'}</p>
    </Card>
  )
}

function Activity({ c, act }: { c: Collect; act: Act }) {
  const [rows, setRows] = useState<{ total: number; items: CollectItem[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const mark = JSON.stringify([c.states, c.last?.at, c.wishes.length, c.c64.waiting, c.c64.asks, c.c64.copying])
  useEffect(() => { collect.activity().then((r) => { setRows(r); setError(null) }).catch((e) => setError(errorMessage(e))) }, [mark])
  const more = () => rows && collect.activity(rows.items.length).then((r) => setRows({ total: r.total, items: [...rows.items, ...r.items] })).catch((e) => setError(errorMessage(e)))
  return (
    <Card title="Activity">
      {error && <p className="error-text">{error}</p>}
      {!rows ? <Spinner /> : !rows.items.length ? <Empty>Nothing yet.</Empty> : rows.items.map((i) => (
        <div key={i.id} className="col-row col-act">
          <div>
            <b>{i.title}</b> <span className={`small col-${i.state}`}>{STATE[i.state]}</span>
            {i.state === 'done' && <PlaceLabel place="app" />}
            <div className="muted small">{i.why}. From {i.url ? <a href={i.url} target="_blank" rel="noreferrer">{FROM[i.source]}</a> : FROM[i.source]}
              {i.size > 0 && `, ${formatBytes(i.size)}`}, {new Date(i.at * 1000).toLocaleString()}</div>
            {i.note && <div className="small">{i.note}</div>}
            {i.c64?.state === 'copied' && <PlaceLabel place="c64" text="Copied to my C64" />}
            {i.c64 && i.c64.state !== 'copied' && <div className="small">{COPY[i.c64.state]}{i.c64.note && `. ${i.c64.note}`}</div>}
          </div>
          <div className="btns">
            {i.gameId && <Link className="btn btn-sm" to={`/games/${i.gameId}`}>Open</Link>}
            {i.state === 'failed' && <button className="btn btn-sm" onClick={() => act(() => collect.retry(i.id))}>Try again</button>}
            {(i.state === 'waiting' || i.state === 'failed') && <button className="btn btn-ghost btn-sm" onClick={() => act(() => collect.skip(i.id))}>Skip</button>}
            {i.c64?.state === 'conflict' && <button className="btn btn-sm" onClick={() => act(() => collect.copyAnswer(i.id, 'rename'))}>Copy with a new name</button>}
            {i.c64?.state === 'failed' && <button className="btn btn-sm" onClick={() => act(() => collect.copyAnswer(i.id, 'retry'))}>Copy again</button>}
            {i.c64 && ['waiting', 'conflict', 'failed'].includes(i.c64.state) && <button className="btn btn-ghost btn-sm" onClick={() => act(() => collect.copyAnswer(i.id, 'skip'))}>Don't copy</button>}
          </div>
        </div>
      ))}
      {rows && rows.items.length < rows.total && <div className="row-actions"><button className="btn" onClick={more}>Show more</button></div>}
    </Card>
  )
}

import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { BlankDisk } from '../components/BlankDisk'
import { Card, Empty, Spinner, formatBytes } from '../components/common'
import { CopyDialog } from '../components/CopyDialog'
import { useToast } from '../components/Toasts'
import { useVisiblePoll } from '../hooks/useVisiblePoll'
import { api, errorMessage, post, request } from '../services/api'
import { platformApi, saveJson } from '../services/platformApi'
import type { AgentRequest, CopyBody, Duplicates, Entry, Machines, NfcCard, SyncBody, SyncRule, Transfer, Volume } from '../services/platformApi'
import type { Game } from '../shared/types'
import './platform.css'

const LIBRARY = 'library'
const TONE: Record<string, string> = { completed: 'supported', skipped: 'supported', failed: 'unsupported', partial: 'unverified', interrupted: 'unverified', canceled: 'unknown', running: 'unverified', queued: 'unknown' }
const WORD: Record<string, string> = { skipped: 'already there', partial: 'some failed', running: 'copying' }
type Sort = 'name' | 'size'

function Pane({ volumes, value, onPick, path, setPath, selected, setSelected, withLibrary, onDrop, stamp, onOpenGame }: {
  volumes: Volume[]; value: string; onPick: (v: string) => void; path: string; setPath: (p: string) => void
  selected: string[]; setSelected: (s: string[]) => void; withLibrary?: boolean; onDrop?: () => void; stamp: number
  onOpenGame: (id: number) => void
}) {
  const toast = useToast()
  const [entries, setEntries] = useState<Entry[] | null>(null)
  const [games, setGames] = useState<Game[] | null>(null)
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<Sort>('name')
  const [problem, setProblem] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const library = value === LIBRARY
  const vol = volumes.find((v) => String(v.id) === value)
  useEffect(() => {
    let live = true
    setProblem(null)
    if (library) {
      const t = window.setTimeout(() => api.library({ q, limit: 100 }).then((r) => live && setGames(r.items)).catch((e) => live && setProblem(errorMessage(e))), 200)
      return () => { live = false; window.clearTimeout(t) }
    }
    if (!value) return
    setEntries(null)
    platformApi.browse(Number(value), path).then((r) => live && setEntries(r.entries)).catch((e) => live && (setProblem(errorMessage(e)), setEntries([])))
    return () => { live = false }
  }, [value, path, library, q, stamp])
  const shown = useMemo(() => (entries ?? []).filter((e) => e.name.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => Number(b.folder) - Number(a.folder) || (sort === 'size' ? b.size - a.size : a.name.localeCompare(b.name))), [entries, q, sort])
  const toggle = (id: string) => setSelected(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id])
  const join = (n: string) => (path ? `${path}/${n}` : n)
  const crumbs = path ? path.split('/') : []
  const addToLibrary = async (n: string) => {
    try { const r = await platformApi.importFile(vol!.id, join(n)); toast('Added to your library', 'ok'); onOpenGame(r.gameId) } catch (e) { toast(errorMessage(e), 'error') }
  }
  const newFolder = async () => {
    const name = window.prompt('Name of the new folder')
    if (!name) return
    try { await platformApi.makeFolder(vol!.id, join(name)); setPath(join(name)) } catch (e) { toast(errorMessage(e), 'error') }
  }
  return (
    <div>
      <div className="pane-top">
        <select value={value} aria-label={withLibrary ? 'Copy from' : 'Copy to'} onChange={(e) => onPick(e.target.value)}>
          {withLibrary && <option value={LIBRARY}>My library</option>}
          {volumes.map((v) => <option key={v.id} value={v.id} disabled={!v.available}>{v.label}{v.available ? '' : ' (not connected)'}</option>)}
        </select>
        <input type="search" placeholder="Search" aria-label="Search" value={q} onChange={(e) => setQ(e.target.value)} />
        {!library && <select value={sort} aria-label="Sort by" onChange={(e) => setSort(e.target.value as Sort)} style={{ flex: 0 }}><option value="name">Name</option><option value="size">Size</option></select>}
      </div>
      {!library && vol && (
        <div className="crumbs">
          <button className="linklike" onClick={() => setPath('')}>{vol.root}</button>
          {crumbs.map((c, i) => <span key={i}>/ <button className="linklike" onClick={() => setPath(crumbs.slice(0, i + 1).join('/'))}>{c}</button></span>)}
          {vol.writable && <button className="linklike" onClick={newFolder}>+ New folder</button>}
        </div>)}
      {problem && <div className="banner banner-warn small">{problem}</div>}
      <ul className={`pane-list ${over ? 'drop' : ''}`} onDragOver={onDrop && ((e) => { e.preventDefault(); setOver(true) })}
        onDragLeave={() => setOver(false)} onDrop={onDrop && ((e) => { e.preventDefault(); setOver(false); onDrop() })}>
        {library ? (games === null ? <li><Spinner /></li> : games.map((g) => (
          <li key={g.id} draggable onDragStart={() => { if (!selected.includes(String(g.id))) setSelected([String(g.id)]) }}>
            <input type="checkbox" aria-label={g.title} checked={selected.includes(String(g.id))} onChange={() => toggle(String(g.id))} />
            <button className="linklike grow" onClick={() => onOpenGame(g.id)}>{g.title}</button><span className="tag">{g.format.toUpperCase()}</span>
          </li>))) : entries === null ? <li><Spinner /></li> : shown.map((e) => (
          <li key={e.name} draggable={!e.folder && withLibrary} onDragStart={() => { if (!selected.includes(join(e.name))) setSelected([join(e.name)]) }}>
            {withLibrary && !e.folder && <input type="checkbox" aria-label={e.name} checked={selected.includes(join(e.name))} onChange={() => toggle(join(e.name))} />}
            {e.folder ? <button className="linklike grow" onClick={() => { setPath(join(e.name)); setSelected([]) }}>📁 {e.name}</button> : <span className="grow" title={e.name}>{e.name}</span>}
            {e.gameId ? <button className="linklike small" onClick={() => onOpenGame(e.gameId!)}>{e.role === 'save' ? 'Save disk' : 'In library'}</button>
              : !e.folder && /\.(prg|crt|d64|d71|d81|g64|t64|p00|sid)$/i.test(e.name) && <button className="linklike small" onClick={() => addToLibrary(e.name)}>Add to library</button>}
            {!e.folder && <span className="muted small">{formatBytes(e.size)}</span>}
          </li>))}
        {((library && games?.length === 0) || (!library && entries && !shown.length)) && <li className="muted">Nothing here.</li>}
      </ul>
    </div>
  )
}

/** Files: copy between this PC, the Ultimate's storage and a cartridge; make blank disks; follow transfers. */
export function FilesPage() {
  const toast = useToast()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const [m, setM] = useState<Machines | null>(null)
  const [from, setFrom] = useState(LIBRARY)
  const [to, setTo] = useState('')
  const [fromPath, setFromPath] = useState('')
  const [toPath, setToPath] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  const [copy, setCopy] = useState<CopyBody | null>(null)
  const [sync, setSync] = useState<SyncBody | null>(null)
  const [disk, setDisk] = useState(false)
  const [diskGame, setDiskGame] = useState<Game | null>(null)
  const [jobs, setJobs] = useState<Transfer[]>([])
  const [asks, setAsks] = useState<{ requests: AgentRequest[]; passwordSet: boolean } | null>(null)
  const [rules, setRules] = useState<SyncRule[]>([])
  const [stamp, setStamp] = useState(0)

  const loadJobs = useCallback(async () => {
    const r = await platformApi.transfers()
    setJobs((old) => {
      const busy = (l: Transfer[]) => l.some((j) => j.state === 'running' || j.state === 'queued')
      if (busy(old) && !busy(r.items)) setStamp((s) => s + 1)
      return r.items
    })
    setAsks(await platformApi.agentRequests())
  }, [])
  const load = useCallback(async (again = false) => {
    try {
      const r = again ? await platformApi.refresh() : await platformApi.machines()
      setM(r)
      setTo((t) => t || String((r.volumes.find((v) => v.available && v.kind !== 'local') ?? r.volumes[0])?.id ?? ''))
      setRules((await platformApi.rules()).rules)
      if (again) setStamp((s) => s + 1)
    } catch (e) { toast(errorMessage(e), 'error') }
  }, [toast])
  useEffect(() => { load(); loadJobs().catch(() => {}) }, [load, loadJobs])
  const active = jobs.some((j) => j.state === 'running' || j.state === 'queued')
  useVisiblePoll(loadJobs, active ? 1500 : 8000)
  const saveFor = params.get('saveDisk')
  useEffect(() => {
    if (!saveFor || !m) return
    api.game(Number(saveFor)).then((g) => { setDiskGame(g); setDisk(true) }).catch((e) => toast(errorMessage(e), 'error'))
    setParams({}, { replace: true })
  }, [saveFor, m, setParams, toast])

  if (!m) return <div className="center"><Spinner /></div>
  const target = m.volumes.find((v) => String(v.id) === to)
  const folder = toPath || target?.folders[0] || ''
  const startCopy = () => {
    if (!target || !selected.length) return
    setCopy(from === LIBRARY ? { volumeId: target.id, folder, gameIds: selected.map(Number) }
      : { volumeId: target.id, folder, files: selected.map((path) => ({ volumeId: Number(from), path })) })
  }
  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    try { await fn(); if (ok) toast(ok, 'ok') } catch (e) { toast(errorMessage(e), 'error') }
    loadJobs().catch(() => {})
  }
  const waiting = asks?.requests.filter((r) => r.state === 'waiting') ?? []
  return (
    <div className="page">
      <div className="page-head"><h1>Files</h1>
        <button className="btn" onClick={() => load(true)}>Look again</button>
        <button className="btn" onClick={() => { setDiskGame(null); setDisk(true) }}>New blank disk</button>
        <button className="btn" onClick={() => navigate('/files/old-disks')}>Old disks</button>
      </div>
      {Object.entries(m.problems).map(([k, v]) => <div key={k} className="banner banner-warn">{v}</div>)}

      {waiting.length > 0 && (
        <Card title="An AI agent asks">
          {!asks!.passwordSet && <div className="banner banner-warn">You can approve these after setting a console password (<a href="/settings">Settings</a>). Without one, an agent on this PC could approve its own request.</div>}
          {waiting.map((r) => (
            <div key={r.id} className="job job-head"><span style={{ flex: 1 }}>{r.summary}</span>
              <button className="btn btn-sm" onClick={() => act(() => platformApi.decline(r.id))}>Decline</button>
              <button className="btn btn-sm btn-primary" disabled={!asks!.passwordSet} onClick={() => act(() => platformApi.approve(r.id), 'Approved')}>Approve</button></div>))}
        </Card>)}

      <Card>
        <div className="two-pane">
          <Pane volumes={m.volumes} value={from} onPick={(v) => { setFrom(v); setFromPath(''); setSelected([]) }} path={fromPath} setPath={setFromPath}
            selected={selected} setSelected={setSelected} withLibrary stamp={stamp} onOpenGame={(id) => navigate(`/games/${id}`)} />
          <Pane volumes={m.volumes} value={to} onPick={(v) => { setTo(v); setToPath('') }} path={toPath} setPath={setToPath}
            selected={[]} setSelected={() => {}} onDrop={startCopy} stamp={stamp} onOpenGame={(id) => navigate(`/games/${id}`)} />
        </div>
        <div className="row-actions">
          <button className="btn btn-primary" disabled={!selected.length || !target?.writable} onClick={startCopy}>
            Copy {selected.length || ''} to {target ? `${target.label}${folder ? `, ${folder}` : ''}` : '…'}</button>
          {target && !target.writable && <span className="muted small">{m.writesOn ? 'The console has no folder to write to there.' : 'Writing to the C64 is off. Turn it on under Storage settings below.'}</span>}
        </div>
      </Card>

      <Card title="Transfers">
        {!jobs.length ? <Empty>Nothing copied yet.</Empty> : jobs.slice(0, 15).map((j) => (
          <details key={j.id} className="job" open={j.state !== 'completed' && j.id === jobs[0].id}>
            <summary className="job-head">
              <span className={`badge badge-${TONE[j.state] ?? 'unknown'}`}>{WORD[j.state] ?? j.state}</span>
              <span>{j.items.length === 1 ? j.items[0].name : `${j.items.length} files`} to {j.volume}</span>
              {j.state === 'running' && <progress max={j.bytes || 1} value={j.bytesDone} />}
              <span className="muted small">{new Date(j.createdAt).toLocaleString()}</span>
            </summary>
            <ul className="file-list">{j.items.map((i) => (
              <li key={i.id}><span className={`badge badge-${TONE[i.state] ?? 'unverified'}`}>{WORD[i.state] ?? i.state}</span>
                <span className="path">{i.path}</span><span className="muted small">{i.verified === 'hash' ? 'compared, identical' : formatBytes(i.size)}</span>
                {i.error && <span className="error-text small">{i.error}</span>}</li>))}
            </ul>
            <div className="row-actions">
              {(j.state === 'queued' || j.state === 'running') && <button className="btn btn-sm" onClick={() => act(() => platformApi.cancel(j.id))}>Stop after this file</button>}
              {['failed', 'partial', 'interrupted', 'canceled'].includes(j.state) && <button className="btn btn-sm" onClick={() => act(() => platformApi.retry(j.id))}>Retry what is missing</button>}
            </div>
          </details>))}
      </Card>

      <div className="grid-2">
        <SyncCard volumes={m.volumes} rules={rules} onPreview={setSync} onChange={() => load()} />
        <StorageSettings writesOn={m.writesOn} onSaved={() => load(true)} />
      </div>
      <DuplicatesCard />
      <NfcCards volumes={m.volumes} />

      <BlankDisk open={disk} onClose={() => setDisk(false)} onDone={() => setStamp((s) => s + 1)} volumes={m.volumes} game={diskGame} />
      {(copy || sync) && <CopyDialog body={copy ?? undefined} sync={sync ?? undefined} onClose={() => { setCopy(null); setSync(null) }}
        onStarted={() => { setSelected([]); loadJobs().catch(() => {}) }} />}
    </div>
  )
}

const WHEN: Record<string, string> = { daily: 'Every day', connect: 'When the storage is connected', import: 'After new games arrive' }

function DuplicatesCard() {
  const [d, setD] = useState<Duplicates | null>(null)
  const toast = useToast()
  const load = useCallback(() => { platformApi.duplicates().then(setD).catch(() => {}) }, [])
  useEffect(load, [load])
  if (!d || (!d.files.length && !d.titles.length && !d.kept)) return null
  const keep = async (key: string, label: string) => {
    try { await post('/api/hidden', { kind: 'copies', key, label }); load() } catch (e) { toast(errorMessage(e), 'error') }
  }
  const again = async () => { try { await request('DELETE', '/api/hidden?kind=copies'); load() } catch (e) { toast(errorMessage(e), 'error') } }
  return (
    <Card title="Double">
      <p className="muted small">Only shown; nothing is removed. The same title can be a different version.</p>
      <ul>{d.files.map((f) => <li key={f.paths[0]}>{f.volume}, {formatBytes(f.size)}: {f.paths.join(' and ')}{' '}
        <button className="btn btn-sm btn-ghost" onClick={() => keep(f.key, f.paths[0])}>Keep both</button></li>)}
        {d.titles.map((t) => <li key={t[0].id}>{t.map((g, i) => <span key={g.id}>{i > 0 && ' and '}<a href={`/games/${g.id}`}>{g.title} ({g.format.toUpperCase()})</a></span>)} in your library{' '}
          <button className="btn btn-sm btn-ghost" onClick={() => keep(`t:${t.map((g) => g.id).join('-')}`, t[0].title)}>Keep both</button></li>)}</ul>
      {d.kept > 0 && <p className="small muted">{d.kept} that you keep are not shown. <button className="linklike" onClick={again}>Show them again</button></p>}
    </Card>)
}

function SyncCard({ volumes, rules, onPreview, onChange }: { volumes: Volume[]; rules: SyncRule[]; onPreview: (b: SyncBody) => void; onChange: () => void }) {
  const toast = useToast()
  const usable = volumes.filter((v) => v.available && v.writable && v.kind !== 'local')
  const [vid, setVid] = useState<number | null>(null)
  const [selection, setSelection] = useState('favorites')
  const [trigger, setTrigger] = useState('daily')
  const vol = usable.find((v) => v.id === vid) ?? usable[0]
  const run = async (fn: () => Promise<unknown>) => { try { await fn(); onChange() } catch (e) { toast(errorMessage(e), 'error') } }
  return (
    <Card title="Keep games on the C64">
      <p className="muted small">Copies what is missing. Games you delete here stay there.</p>
      {!usable.length ? <Empty>No storage to write to.</Empty> : <>
        <div className="pane-top">
          <select aria-label="What" value={selection} onChange={(e) => setSelection(e.target.value)}><option value="favorites">My favorites</option><option value="all">Everything</option></select>
          <select aria-label="Where" value={vol?.id} onChange={(e) => setVid(Number(e.target.value))}>{usable.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}</select>
        </div>
        <div className="row-actions">
          <button className="btn" onClick={() => onPreview({ volumeId: vol!.id, folder: vol!.folders[0], selection })}>Preview</button>
          {!vol?.interrupts && <><select aria-label="When" value={trigger} onChange={(e) => setTrigger(e.target.value)}>
            {Object.entries(WHEN).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
            <button className="btn btn-ghost" onClick={() => run(() => platformApi.addRule({ volumeId: vol!.id, folder: vol!.folders[0], selection, automatic: true, trigger }))}>Do this automatically</button></>}
        </div></>}
      {rules.map((r) => <div key={r.id} className="job job-head"><span style={{ flex: 1 }}>{r.selection === 'all' ? 'Everything' : 'Favorites'} to {volumes.find((v) => v.id === r.volumeId)?.label ?? 'storage'}, {(WHEN[r.trigger] ?? WHEN.daily).toLowerCase()}, while nothing is playing</span>
        <button className="btn btn-sm" onClick={() => run(() => platformApi.removeRule(r.id))}>Remove</button></div>)}
    </Card>
  )
}

function StorageSettings({ writesOn, onSaved }: { writesOn: boolean; onSaved: () => void }) {
  const toast = useToast()
  const [on, setOn] = useState(writesOn)
  const [folders, setFolders] = useState('')
  const [url, setUrl] = useState('')
  useEffect(() => { api.settings().then((s) => { setOn(!!s.HARDWARE_WRITES); setFolders(s.HARDWARE_FOLDERS ?? ''); setUrl(s.TEENSYROM_URL ?? '') }).catch(() => {}) }, [])
  const save = async () => {
    try { await api.saveSettings({ HARDWARE_WRITES: on, HARDWARE_FOLDERS: folders, TEENSYROM_URL: url }); toast('Saved', 'ok'); onSaved() } catch (e) { toast(errorMessage(e), 'error') }
  }
  return (
    <Card title="Storage settings" actions={<button className="btn btn-primary btn-sm" onClick={save}>Save</button>}>
      <label className="toggle"><input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} /> Allow new files on the C64's storage</label>
      <p className="muted small">The console only adds files, in the folders below. It never replaces, moves or deletes one.</p>
      <label className="field"><span>Folders on the C64 (comma separated; /USB/ means any stick)</span><input value={folders} onChange={(e) => setFolders(e.target.value)} placeholder="/USB/C64Console" /></label>
      <label className="field"><span>TeensyROM service (optional)</span><input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="http://localhost:10213" /></label>
    </Card>
  )
}

function NfcCards({ volumes }: { volumes: Volume[] }) {
  const toast = useToast()
  const [cards, setCards] = useState<NfcCard[]>([])
  const load = useCallback(() => { platformApi.cards().then((r) => setCards(r.cards)).catch(() => {}) }, [])
  useEffect(load, [load])
  if (!cards.length && !volumes.some((v) => v.kind === 'teensyrom')) return null
  const pick = async (f: File | undefined) => {
    if (!f) return
    try { const r = await platformApi.importCards(JSON.parse(await f.text())); toast(`${r.added} cards added`, 'ok'); load() } catch (e) { toast(errorMessage(e), 'error') }
  }
  return (
    <Card title="NFC cards for the TeensyROM" actions={<>
      <button className="btn btn-sm" disabled={!cards.length} onClick={() => window.print()}>Print</button>
      <button className="btn btn-sm" disabled={!cards.length} onClick={() => saveJson('c64-nfc-cards.json', cards)}>Export</button>
      <label className="btn btn-sm">Import<input type="file" accept="application/json" hidden onChange={(e) => pick(e.target.files?.[0])} /></label>
    </>}>
      <p className="muted small">Write the text on a card with the TeensyROM's own menu, or with an NFC app on a phone (one text record). Add a card from a game's page after copying it to the cartridge.</p>
      <div className="nfc-print">{cards.map((c) => (
        <div key={c.id} className="nfc-card"><strong>{c.label}</strong><code>{c.text}</code>
          {c.gameId && <img width={72} height={72} alt="QR code to the game's page" title="Opens the game's page. It does not start the game."
            src={`/api/access/qr.svg?url=${encodeURIComponent(`${location.origin}/games/${c.gameId}`)}`} />}
          {!c.fileThere && <span className="badge badge-unverified">File not seen</span>}
          {!c.fitsNtag213 && <span className="muted small">Too long for an NTAG213</span>}
          <button className="btn btn-sm" onClick={async () => { await platformApi.removeCard(c.id); load() }}>Remove</button></div>))}</div>
    </Card>
  )
}

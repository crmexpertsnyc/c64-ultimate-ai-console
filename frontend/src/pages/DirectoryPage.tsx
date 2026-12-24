import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ArchivePlay, ArchiveSearch } from '../components/ArchiveSearch'
import type { ArchiveResult } from '../components/ArchiveSearch'
import { Card, Empty, Spinner } from '../components/common'
import { useToast } from '../components/Toasts'
import { errorMessage, get, post } from '../services/api'
import { matchesSite } from '../services/directory'
import type { Site, SiteUse } from '../services/directory'
import './hobby.css'

interface Listing { entries: Site[]; checkedAt: string | null; checking: boolean }
interface Shelves { shelves: { key: string; label: string; items: ArchiveResult[] }[]; updatedAt: string | null }

const USES: [SiteUse | '', string][] = [['', 'All'], ['loads', '🕹 Loads on the C64'], ['news', "📰 In What's new"], ['store', '🛍 Game shops']]
const STATE: Record<string, string> = {
  down: "Didn't answer at the last check",
  taken: 'This address now shows something else (often a gambling site), so it is not linked',
}

function Cover({ src }: { src?: string }) {
  const [broken, setBroken] = useState(false)
  return src && !broken ? <img src={src} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} /> : <span className="no-art">🕹</span>
}

/** 🧭 C64 and Amiga sites, communities and archives — and titles from the archives to load with one click. */
export function DirectoryPage() {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState<Listing | null>(null)
  const [shelves, setShelves] = useState<Shelves | null>(null)
  const [title, setTitle] = useState('')
  const [asked, setAsked] = useState('')
  const q = params.get('q') ?? ''
  const use = (params.get('use') ?? '') as SiteUse | ''
  const shelf = params.get('shelf') ?? 'games'

  useEffect(() => {
    get<Listing>('/api/directory').then(setData).catch((e) => toast(errorMessage(e), 'error'))
    get<Shelves>('/api/directory/shelves').then(setShelves).catch(() => {})
  }, [toast])
  const set = (k: string, v: string) => setParams((p) => { const n = new URLSearchParams(p); if (v) n.set(k, v); else n.delete(k); return n }, { replace: true })
  const sections = useMemo(() => {
    const out = new Map<string, Site[]>()
    for (const s of data?.entries ?? []) if (matchesSite(s, q, use)) out.set(s.section, [...(out.get(s.section) ?? []), s])
    return [...out]
  }, [data, q, use])
  const refresh = async () => {
    try {
      await post('/api/directory/refresh')
      toast('Checking every site in the background. This takes a few minutes; come back to this page to see the result.', 'ok')
    } catch (e) { toast(errorMessage(e), 'error') }
  }
  const open = shelves?.shelves.find((s) => s.key === shelf) ?? shelves?.shelves[0]
  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>🧭 Web Directory</h1>
          <p className="muted">Commodore 64 and Amiga sites, communities and archives. Titles are updated daily and the sites checked weekly.
            {data?.checkedAt ? ` Last checked ${new Date(data.checkedAt).toLocaleDateString()}.` : ''}</p>
        </div>
        <button className="btn" onClick={refresh}>↻ Check now</button>
      </header>

      <Card title="🕹 Find a title and load it">
        <form className="row-actions" onSubmit={(e) => { e.preventDefault(); setAsked(title.trim()) }}>
          <input type="search" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Game or demo name…" aria-label="Game or demo name" />
          <button className="btn btn-primary" disabled={!title.trim()}>Search the archives</button>
        </form>
        {asked && <ArchiveSearch query={asked} auto />}
        {open && (
          <>
            <div className="chips">
              {shelves!.shelves.map((s) => (
                <button key={s.key} className={`chip ${s.key === open.key ? 'on' : ''}`} onClick={() => set('shelf', s.key)}>{s.label}</button>
              ))}
            </div>
            <div className="store-grid shelf">
              {open.items.map((i) => (
                <div key={`${i.source}:${i.id}`} className="store-card">
                  <span className="store-cover"><Cover src={i.image} /></span>
                  <strong title={i.title}>{i.title}</strong>
                  <span className="muted small">{[i.publisher, i.year].filter(Boolean).join(' · ')}</span>
                  <ArchivePlay source={i.source} id={i.id} title={i.title.replace(/\s*[([].*$/, '') || i.title} />
                  <a className="small" href={i.url} target="_blank" rel="noopener noreferrer">{i.source === 'archive' ? 'Internet Archive' : i.publisher} ↗</a>
                </div>
              ))}
            </div>
            <p className="muted small">Many classic games are still under copyright. Check that you may use a title before downloading it.</p>
          </>
        )}
      </Card>

      <div className="news-bar">
        <div className="chips">
          {USES.map(([id, label]) => <button key={id} className={`chip ${use === id ? 'on' : ''}`} onClick={() => set('use', id)}>{label}</button>)}
        </div>
        <input className="news-search" type="search" value={q} onChange={(e) => set('q', e.target.value)} placeholder="Search sites…" aria-label="Search sites" />
      </div>
      {!data ? <Spinner /> : sections.length === 0 ? <Empty>No site matches.</Empty> : sections.map(([name, sites]) => (
        <details key={name} className="card" open={!!q || !!use || undefined}>
          <summary><strong>{name}</strong> <span className="muted">({sites.length})</span></summary>
          <ul className="site-list">
            {sites.map((s) => (
              <li key={s.url}>
                {s.state === 'taken' ? <span className="muted">{s.name}</span>
                  : <a href={s.url} target="_blank" rel="noopener noreferrer">{s.name} ↗</a>}
                <span className="muted small">
                  {s.loads && <span title="Titles from this site load with one click"> 🕹</span>}
                  {s.news && <span title="Read by What's new"> 📰</span>}
                  {s.store && <span title="Its games are in the Game Store"> 🛍</span>}
                  {s.state && STATE[s.state] && ` ⚠ ${STATE[s.state]}`}
                  {s.note && ` ${s.note}`}
                </span>
              </li>
            ))}
          </ul>
        </details>
      ))}
    </div>
  )
}

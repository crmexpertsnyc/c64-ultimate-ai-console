import { BROWSER_PLAY } from '../edition'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Card, Empty, SortBy, Spinner } from '../components/common'
import { CoverArt } from '../components/CoverArt'
import { Places } from '../components/Places'
import { PlayChoice, PlayModesHint, canPlayInBrowser } from '../components/PlayChoice'
import { importFile } from '../components/Elsewhere'
import { useToast } from '../components/Toasts'
import { useLive } from '../hooks/useLive'
import { api, errorMessage } from '../services/api'
import type { DetailsJob, LibraryQuery } from '../services/api'
import { looksLikeSentence, releases } from '../services/releases'
import type { Found } from '../services/releases'
import { FILTERS, isFilter, shownFilters } from '../services/places'
import type { PlaceCounts } from '../services/places'
import type { Game } from '../shared/types'

const PAGE = 48

type Sort = 'added' | 'title' | 'played' | 'year' | 'year_desc'
/** Newest first, unless something else was picked. Recently played has its own order. */
const sortOf = (p: URLSearchParams): Sort => {
  const v = p.get('sort')
  return v === 'title' || v === 'year' || v === 'year_desc' || v === 'added' ? v : p.get('recent') === '1' ? 'played' : 'added'
}

function added(at: string): string {
  const d = new Date(at), day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const ago = Math.round((day(new Date()) - day(d)) / 86400000)
  return ago <= 0 ? 'Added today' : ago === 1 ? 'Added yesterday' : `Added ${d.toLocaleDateString()}`
}

export function Library() {
  const [params, setParams] = useSearchParams()
  const [items, setItems] = useState<Game[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [facets, setFacets] = useState<{ formats: string[]; publishers: string[]; years: number[]; genres: string[]; categories: string[] } | null>(null)
  const [q, setQ] = useState(params.get('q') ?? '')
  const navigate = useNavigate()
  const toast = useToast()
  const { scan, covers, coverVersion, status } = useLive()
  const [places, setPlaces] = useState<PlaceCounts | null>(null)
  const picked = params.get('place')
  const place = isFilter(picked) ? picked : null
  const listed = places?.volumes.filter((v) => v.listedAt && place?.endsWith(v.place)) ?? []
  const device = place?.endsWith('teensyrom') ? 'TeensyROM' : 'C64'
  const elsewhere = listed.reduce((n, v) => n + v.notInApp, 0)
  // Storage was connected or went away: the labels on the games change with it.
  const storage = places?.volumes.map((v) => `${v.id}${v.connected}`).join() ?? ''

  const [details, setDetails] = useState<DetailsJob | null>(null)
  const sort = sortOf(params)
  const query: LibraryQuery = useMemo(() => ({
    q: params.get('q') ?? undefined,
    favorites: params.get('favorites') === '1',
    recent: params.get('recent') === '1',
    format: params.get('format') ?? undefined,
    publisher: params.get('publisher') ?? undefined,
    year: params.get('year') ? Number(params.get('year')) : undefined,
    genre: params.get('genre') ?? undefined,
    category: params.get('category') ?? undefined,
    multiplayer: params.get('multiplayer') === '1' ? true : undefined,
    unplayed: params.get('unplayed') === '1',
    no_joystick: params.get('keyboard') === '1',
    joystick_port: params.get('port') ? Number(params.get('port')) : undefined,
    fits: params.get('fits') ?? undefined,
    sort: sort === 'played' ? undefined : sort,
    place: isFilter(params.get('place')) ? params.get('place') as keyof typeof FILTERS : undefined,
    offset: Number(params.get('offset') ?? 0),
    limit: PAGE,
  }), [params, sort])

  const [arrived, setArrived] = useState(0)           // a download from itch.io came in while this page is open
  useEffect(() => {
    const on = () => setArrived((n) => n + 1)
    window.addEventListener('pickup-added', on)
    return () => window.removeEventListener('pickup-added', on)
  }, [])
  const [understood, setUnderstood] = useState<Found | null>(null)
  useEffect(() => {
    let cancelled = false
    setLoading(true)
    const ask = async () => {                      // "two player games from 1986" is a question, "bruce lee" a title
      const found = query.q && looksLikeSentence(query.q) ? await releases.ask(query.q).catch(() => null) : null
      const r = found?.filters ? found : await api.library(query)
      return { r, found: found?.filters ? found : null }
    }
    ask()
      .then(({ r, found }) => { if (!cancelled) { setItems(r.items); setTotal(r.total); setUnderstood(found) } })
      .catch((e) => toast(errorMessage(e), 'error'))
      .finally(() => !cancelled && setLoading(false))
    return () => { cancelled = true }
  }, [query, toast, scan?.running, coverVersion, details?.running, storage, arrived])

  useEffect(() => { api.places().then(setPlaces).catch(() => {}) }, [scan?.running, status?.connected, arrived])

  useEffect(() => { api.facets().then(setFacets).catch(() => {}) }, [scan?.running, details?.running, arrived])

  // Debounced search box → URL.
  useEffect(() => {
    const t = window.setTimeout(() => {
      if ((params.get('q') ?? '') !== q) set('q', q || null)
    }, 250)
    return () => window.clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q])

  function set(key: string, value: string | null) {
    const next = new URLSearchParams(params)
    if (value === null || value === '') next.delete(key)
    else next.set(key, value)
    if (key !== 'offset') next.delete('offset')
    setParams(next, { replace: true })
  }
  const toggle = (key: string) => set(key, params.get(key) === '1' ? null : '1')

  const asked = useRef(false)
  useEffect(() => {
    if (!asked.current || !covers || covers.running) return
    asked.current = false
    if (covers.problem === 'unreachable') toast('The online cover collection can\'t be reached right now. Try again later.', 'error')
    else if (covers.problem === 'off') toast('Looking for covers online is turned off for this app (COVER_ART_ONLINE).', 'error')
    else toast(covers.found === covers.total ? `All ${covers.total} titles have a cover` : `${covers.found} of ${covers.total} titles have a cover. No picture was found for the others.`, covers.found ? 'ok' : 'info')
  }, [covers, toast])
  const findCovers = async () => {
    asked.current = true
    try {
      const st = await api.refreshCovers()
      toast(`Looking for cover art for ${st.total} title${st.total === 1 ? '' : 's'}…`, 'info')
    } catch (e) {
      asked.current = false
      toast(errorMessage(e), 'error')
    }
  }

  const favorite = async (g: Game) => {
    try {
      const r = await api.favorite(g.id)
      setItems((list) => list.map((x) => (x.id === g.id ? { ...x, favorite: r.favorite } : x)))
    } catch (e) {
      toast(errorMessage(e), 'error')
    }
  }

  const play = async (g: Game) => {
    try {
      await api.play(g.id)
      toast(`📺 Loading ${g.title} on your C64…`, 'ok')
      navigate('/stream')
    } catch (e) {
      toast(errorMessage(e), 'error')
    }
  }

  const offset = query.offset ?? 0

  // ✨ Fill in details for the whole library (background job; progress polled).
  useEffect(() => {
    if (!details?.running) return
    const t = window.setInterval(() => {
      api.detailsJob().then((j) => {
        setDetails(j)
        if (!j.running) {
          toast(`✨ Details filled in for ${j.filled} game${j.filled === 1 ? '' : 's'}${j.errors ? ` · ${j.errors} not found` : ''}`, j.errors && !j.filled ? 'error' : 'ok')
        }
      }).catch(() => {})
    }, 2000)
    return () => window.clearInterval(t)
  }, [details?.running]) // eslint-disable-line react-hooks/exhaustive-deps
  const fillAll = async () => {
    try {
      const j = await api.fillAllDetails(true)
      if (!j.total) toast('✨ Every game already has details', 'ok')
      setDetails(j)
    } catch (e) {
      toast(errorMessage(e), 'error')
    }
  }

  // ⬆ Add game file: a game downloaded from itch.io, a developer's site, Lemon64… (button or drag & drop).
  const picker = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const addFiles = async (files: FileList | File[] | null | undefined) => {
    for (const f of Array.from(files ?? [])) {
      try {
        const id = await importFile(f)
        toast(`⬆ ${f.name} added — play it 📺 on your C64${BROWSER_PLAY ? ' or 💻 in the browser' : ''}`, 'ok')
        navigate(`/games/${id}`)
      } catch (e) {
        toast(errorMessage(e), 'error')
      }
    }
  }

  return (
    <div className={`page ${dragging ? 'drop-target' : ''}`}
      onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDragging(true) } }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false) }}
      onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files) }}>
      <div className="page-head">
        <h1>Library</h1>
        <button className="btn btn-ghost" onClick={findCovers} disabled={covers?.running}
          title="Box art and title screens for every title (your own cover choices are kept)">
          {covers?.running ? `🖼 Finding art… ${covers.done}/${covers.total}` : '🖼 Find cover art'}
        </button>
        <button className="btn btn-ghost" onClick={fillAll} disabled={details?.running}
          title="✨ Look up genre, players, year, publisher and style tags (co-op, great music, relaxing…) for games that don't have them — web + AI. Your own edits are kept.">
          {details?.running ? `✨ Filling in… ${details.done}/${details.total}` : '✨ Fill in details'}
        </button>
        <button className="btn btn-ghost" onClick={() => navigate('/years')} title="Look up when your games first came out. You see every year before anything changes.">📅 Release years</button>
        <button className="btn" onClick={() => picker.current?.click()}
          title="Add a game you downloaded (itch.io, CSDb, Lemon64, a developer's site…): .prg .d64 .crt .t64 .p00 .g64 .zip — or drop the file on this page">
          ⬆ Add game file</button>
        <input ref={picker} type="file" hidden multiple accept=".prg,.d64,.d71,.d81,.g64,.t64,.tap,.crt,.p00,.x64,.sid,.zip"
          onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
        <button className="btn btn-ghost" onClick={() => navigate('/compatibility')} title="Games that did not work in Browser Play, with diagnostics">🐞 Compatibility log</button>
        <span className="muted">{total} title{total === 1 ? '' : 's'}</span>
        {scan?.running && <span className="badge badge-unverified"><Spinner /> scanning…</span>}
      </div>
      <PlayModesHint />

      <div className="filters">
        <input className="search" placeholder="Search, or ask: two player games from 1986" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
        <button className={`chip ${query.favorites ? 'on' : ''}`} onClick={() => toggle('favorites')}>★ Favorites</button>
        <button className={`chip ${query.recent ? 'on' : ''}`} onClick={() => toggle('recent')}>⟲ Recently played</button>
        <button className={`chip ${query.multiplayer ? 'on' : ''}`} onClick={() => toggle('multiplayer')}>👥 Multiplayer</button>
        <button className={`chip ${query.unplayed ? 'on' : ''}`} onClick={() => toggle('unplayed')}>Never played</button>
        <button className={`chip ${query.no_joystick ? 'on' : ''}`} onClick={() => toggle('keyboard')} title="Games whose details say they work from the keyboard">No joystick needed</button>
        <select value={params.get('format') ?? ''} onChange={(e) => set('format', e.target.value || null)} aria-label="Format">
          <option value="">All formats</option>
          {facets?.formats.map((f) => <option key={f} value={f}>{f.toUpperCase()}</option>)}
        </select>
        <select value={params.get('fits') ?? ''} onChange={(e) => set('fits', e.target.value || null)} aria-label="Runs on">
          <option value="">Runs on anything</option>
          <option value="c64u">Runs on a C64 Ultimate</option>
          <option value="teensyrom">Runs from a TeensyROM</option>
          <option value="browser">Runs in the browser</option>
        </select>
        <select value={params.get('category') ?? ''} onChange={(e) => set('category', e.target.value || null)} aria-label="Category">
          <option value="">All types</option>
          {facets?.categories.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
        <select value={params.get('publisher') ?? ''} onChange={(e) => set('publisher', e.target.value || null)} aria-label="Publisher">
          <option value="">Any publisher</option>
          {facets?.publishers.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
        <select value={params.get('year') ?? ''} onChange={(e) => set('year', e.target.value || null)} aria-label="Year">
          <option value="">Any year</option>
          {facets?.years.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
        {!!facets?.genres.length && (
          <select value={params.get('genre') ?? ''} onChange={(e) => set('genre', e.target.value || null)} aria-label="Genre">
            <option value="">Any genre</option>
            {facets.genres.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
        )}
        <select value={params.get('port') ?? ''} onChange={(e) => set('port', e.target.value || null)} aria-label="Joystick port">
          <option value="">Any port</option>
          <option value="1">Joystick port 1</option>
          <option value="2">Joystick port 2</option>
        </select>
      </div>

      {!understood && (
        <div className="place-row"><SortBy<Sort> value={sort} others={[...(query.recent ? [['played', 'Last played'] as [Sort, string]] : []), ['added', 'Newest added'], ['title', 'Title']]}
          onChange={(s) => set('sort', s === 'played' || (s === 'added' && !query.recent) ? null : s)} /></div>)}
      {places && (
        <div className="place-row" role="group" aria-label="Where the game is">
          <span className="muted small">Where:</span>
          <button className={`chip ${place ? '' : 'on'}`} onClick={() => set('place', null)}>Everywhere</button>
          {shownFilters(places.counts, place).map((f) => (
            <button key={f} className={`chip ${place === f ? 'on' : ''}`} aria-pressed={place === f}
              onClick={() => set('place', place === f ? null : f)}>{FILTERS[f]}<b>{places.counts[f]}</b></button>))}
        </div>)}
      {place && place !== 'app' && place !== 'nowhere' && (
        <p className="muted small place-note">
          {!listed.length ? <>Only copies this app made or added are known. <Link to="/stick">{device === 'TeensyROM' ? "Read what's on your TeensyROM" : "Read what's on your C64's stick"}</Link> to see the rest.</>
              : <>{elsewhere > 0 ? `${elsewhere.toLocaleString()} more ${elsewhere === 1 ? 'title is' : 'titles are'} on your ${device} and not in your app. ` : `Everything found on your ${device} is also in your library. `}
                <Link to="/stick">See the list</Link>, read on {new Date(listed[0].listedAt!).toLocaleDateString()}.</>}
          {places?.volumes.filter((v) => !v.connected && place.endsWith(v.place)).map((v) => (
            <span key={v.id}> {v.label} is not connected{v.lastSeen && `, last seen ${new Date(v.lastSeen).toLocaleDateString()}`}.</span>))}
        </p>)}

      {understood && <p className="small" role="status">{understood.text}</p>}
      {!!understood?.duplicates?.length && (
        <Card title="In your library more than once">
          <p className="muted small">These files have exactly the same contents. Nothing is deleted here. <Link to="/tidy">Tidy my games</Link> makes a clean copy.</p>
          <ul className="file-list">{understood.duplicates.map((d) => (
            <li key={d[0].id}>{d.map((g) => <Link key={g.id} to={`/games/${g.id}`}>{g.title}</Link>)}
              <button className="btn btn-sm btn-ghost" onClick={() => releases.ignore(d.map((g) => g.id))
                .then(() => setUnderstood({ ...understood, duplicates: understood.duplicates!.filter((x) => x !== d) }))
                .catch((e) => toast(errorMessage(e), 'error'))}>Keep both</button></li>))}</ul>
        </Card>)}
      {loading && !items.length ? <div className="center"><Spinner /></div> : items.length === 0 ? (understood ? null :
        <Card>
          <Empty>
            No titles match. {total === 0 && !params.toString() && (
              <>Your library is empty — <button className="link" onClick={() => navigate('/settings#library')}>add a game folder</button>.</>
            )}
          </Empty>
        </Card>
      ) : (
        <div className="game-grid">
          {items.map((g) => (
            <article key={g.id} className="game-card">
              <button className="game-cover" onClick={() => navigate(`/games/${g.id}`)} aria-label={`Open ${g.title}`}>
                <CoverArt game={g} />
              </button>
              <div className="game-meta">
                <button className="game-title" onClick={() => navigate(`/games/${g.id}`)}>{g.title}</button>
                <div className="muted small">
                  {[g.publisher, g.year, g.format.toUpperCase(), g.numDisks > 1 ? `${g.numDisks} disks` : null, g.version, g.releaseYear && g.releaseYear !== g.year ? `this version ${g.releaseYear}` : null].filter(Boolean).join(' · ')}
                </div>
                {sort === 'added' && !understood && g.addedAt && <div className="muted small">{added(g.addedAt)}</div>}
                <Places places={g.places} />
              </div>
              <div className="game-actions">
                <PlayChoice onC64={() => play(g)} onBrowser={() => navigate(`/emulate/${g.id}`)} format={g.format} noFile={!!g.places && !g.places.some((p) => p.place === 'app')}
                  browserOk={canPlayInBrowser(g.format, g.category)} />
                <button className={`btn btn-ghost btn-sm fav ${g.favorite ? 'on' : ''}`} onClick={() => favorite(g)}
                  aria-label={g.favorite ? 'Remove favorite' : 'Add favorite'}>{g.favorite ? '★' : '☆'}</button>
              </div>
            </article>
          ))}
        </div>
      )}

      {total > PAGE && !understood && (
        <div className="pager">
          <button className="btn" disabled={offset === 0} onClick={() => set('offset', String(Math.max(0, offset - PAGE)))}>← Prev</button>
          <span className="muted">{offset + 1}–{Math.min(total, offset + PAGE)} of {total}</span>
          <button className="btn" disabled={offset + PAGE >= total} onClick={() => set('offset', String(offset + PAGE))}>Next →</button>
        </div>
      )}
    </div>
  )
}

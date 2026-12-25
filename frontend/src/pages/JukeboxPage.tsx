import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import type { FormEvent } from 'react'
import { Card, Empty, Spinner } from '../components/common'
import { useToast } from '../components/Toasts'
import { useLive } from '../hooks/useLive'
import { ApiError, errorMessage } from '../services/api'
import { jukeboxApi } from '../services/jukeboxApi'
import type { HistoryPlay, NowPlaying, Station, StationSummary, Tune, TuneFilter, TuneList } from '../services/jukeboxApi'
import './jukebox.css'

type SearchBy = 'title' | 'composer'
const DURATIONS = [60, 120, 180, 240, 300, 600]
const DURATION_KEY = 'c64.jukebox.trackSeconds'

function loadDuration(): number {
  try {
    const v = Number(window.localStorage.getItem(DURATION_KEY))
    return DURATIONS.includes(v) ? v : 180
  } catch {
    return 180
  }
}

const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.max(0, s) % 60).padStart(2, '0')}`

/** A station or a list being played: which track, when the next one starts, and which play that one follows. */
interface Playable { key: string; name: string; tracks: Tune[]; stationId?: number }
interface Queue { list: Playable; index: number; deadline: number; turn: string }
const ofStation = (s: Station): Playable => ({ key: `s${s.id}`, name: s.name, tracks: s.tracks, stationId: s.id })
const ofList = (l: TuneList): Playable => ({ key: `l${l.id}`, name: l.name, tracks: l.tracks })
const same = (a: { id: string; category: number }, b: { id: string; category: number }) => a.id === b.id && a.category === b.category

export function JukeboxPage() {
  const toast = useToast()
  const { status } = useLive()
  const connected = !!status?.connected
  const [sidOk, setSidOk] = useState(true)
  const [catalogOk, setCatalogOk] = useState(true)

  const [query, setQuery] = useState('')
  const [by, setBy] = useState<SearchBy>('title')
  const [tunes, setTunes] = useState<Tune[] | null>(null)
  const [searching, setSearching] = useState(false)

  const [now, setNow] = useState<NowPlaying | null>(null)
  const [busy, setBusy] = useState<string | null>(null)   // key of the tune being started, or 'stop'

  const [stations, setStations] = useState<StationSummary[]>([])
  const [suggestions, setSuggestions] = useState<string[]>([])
  const [prompt, setPrompt] = useState('')
  const [making, setMaking] = useState(false)
  const [open, setOpen] = useState<Station | null>(null)

  const [history, setHistory] = useState<HistoryPlay[]>([])
  const [lists, setLists] = useState<TuneList[]>([])
  const [openList, setOpenList] = useState<number | null>(null)
  const [filter, setFilter] = useState<TuneFilter>({})
  const [queue, setQueue] = useState<Queue | null>(null)
  const [trackSeconds, setTrackSeconds] = useState(loadDuration)
  const [tick, setTick] = useState(() => Date.now())

  const canPlay = connected && sidOk

  const loadHistory = useCallback(() => {
    jukeboxApi.history().then((r) => setHistory(r.plays)).catch(() => {})
  }, [])
  const loadStations = useCallback(() => {
    jukeboxApi.stations().then((r) => { setStations(r.stations); setSuggestions(r.suggestions) })
      .catch((e) => toast(errorMessage(e), 'error'))
  }, [toast])

  useEffect(() => {
    jukeboxApi.status().then((s) => { setSidOk(s.sidPlayback || !s.connected); setCatalogOk(s.catalog); setNow(s.nowPlaying) })
      .catch(() => {})
    loadStations()
    loadHistory()
    jukeboxApi.lists().then((r) => setLists(r.lists)).catch(() => {})
  }, [connected, loadStations, loadHistory])

  const play = useCallback(async (t: { id: string; category: number; title?: string; composer?: string | null },
    opts: { song?: number; stationId?: number; after?: string } = {}): Promise<string | null> => {
    const key = `${t.category}-${t.id}`
    setBusy(key)
    try {
      const r = await jukeboxApi.play({ id: t.id, category: t.category, title: t.title, composer: t.composer,
        song: opts.song, stationId: opts.stationId, after: opts.after })
      setNow(r.track)
      loadHistory()
      return r.track.turn
    } catch (e) {
      toast(errorMessage(e), 'error')
      // something else was started: this list ends here instead of ending what someone else plays
      return opts.after && e instanceof ApiError && e.status === 409 ? 'over' : null
    } finally {
      setBusy(null)
    }
  }, [toast, loadHistory])

  // ------------------------------------------------------------ station playback (driven from here)
  const playQueueAt = useCallback(async (list: Playable, index: number, after?: string) => {
    // Skip tracks that fail (e.g. a missing file), but don't loop forever.
    for (let i = index, tries = 0; i < list.tracks.length && tries < 3; i++, tries++) {
      const t = list.tracks[i]
      const turn = await play(t, { stationId: list.stationId, song: t.song ?? undefined, after })
      if (turn === 'over') break
      if (turn) {
        setQueue({ list, index: i, deadline: Date.now() + trackSeconds * 1000, turn })
        return
      }
    }
    setQueue(null)
  }, [play, trackSeconds])

  const next = useCallback(() => {
    if (!queue) return
    if (queue.index + 1 >= queue.list.tracks.length) {
      setQueue(null)
      toast(`📻 End of “${queue.list.name}”`, 'info')
      return
    }
    void playQueueAt(queue.list, queue.index + 1, queue.turn)
  }, [queue, playQueueAt, toast])

  // Another page, person or program can end the music: follow what the C64 really does.
  useEffect(() => {
    const on = (e: Event) => {
      const playing = (e as CustomEvent<{ nowPlaying: NowPlaying | null }>).detail.nowPlaying
      setNow(playing)
      if (!playing || playing.turn) setQueue((q) => (q && !busy && q.turn !== playing?.turn ? null : q))
    }
    window.addEventListener('jukebox', on)
    return () => window.removeEventListener('jukebox', on)
  }, [busy])

  // ------------------------------------------------------------ favorites, queue and playlists
  const keep = (l: TuneList) => setLists((all) => all.map((x) => (x.id === l.id ? l : x)))
  const act = async (fn: () => Promise<TuneList>, ok?: string) => {
    try { keep(await fn()); if (ok) toast(ok, 'ok') } catch (e) { toast(errorMessage(e), 'error') }
  }
  const favorites = lists.find((l) => l.kind === 'favorites')
  const isFavorite = (t: { id: string; category: number }) => !!favorites?.tracks.some((x) => same(x, t))
  const newList = async () => {
    const name = window.prompt('Name of the new playlist')
    if (!name?.trim()) return
    try { const l = await jukeboxApi.makeList(name); setLists((all) => [...all, l]); setOpenList(l.id) } catch (e) { toast(errorMessage(e), 'error') }
  }
  const dropList = async (l: TuneList) => {
    if (!window.confirm(l.kind === 'list' ? `Remove the playlist “${l.name}”?` : `Empty “${l.name}”?`)) return
    try {
      await jukeboxApi.dropList(l.id)
      setLists((all) => (l.kind === 'list' ? all.filter((x) => x.id !== l.id) : all.map((x) => (x.id === l.id ? { ...x, tracks: [] } : x))))
    } catch (e) { toast(errorMessage(e), 'error') }
  }
  const move = (l: TuneList, from: number, by: number) => {
    const tracks = [...l.tracks]
    const [t] = tracks.splice(from, 1)
    tracks.splice(from + by, 0, t)
    void act(() => jukeboxApi.saveList(l.id, { tracks }))
  }
  /** ☆ and “Add to…”: the same two controls on every tune. */
  const tuneTools = (t: Tune) => (
    <>
      <button className="btn btn-sm btn-ghost" disabled={!favorites} aria-pressed={isFavorite(t)}
        aria-label={isFavorite(t) ? `Remove ${t.title} from favorites` : `Add ${t.title} to favorites`}
        onClick={() => favorites && void act(() => jukeboxApi.putTune(favorites.id, t, !isFavorite(t)))}>{isFavorite(t) ? '★' : '☆'}</button>
      <select className="jb-add" value="" aria-label={`Add ${t.title} to a list`} onChange={(e) => {
        const l = lists.find((x) => x.id === Number(e.target.value))
        if (l) void act(() => jukeboxApi.putTune(l.id, t), `Added to “${l.name}”`)
      }}>
        <option value="">＋</option>
        {lists.filter((l) => l.kind !== 'favorites').map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
      </select>
    </>
  )

  // The auto-advance timer: one tick a second while a station plays.
  const nextRef = useRef(next)
  useEffect(() => { nextRef.current = next }, [next])
  useEffect(() => {
    if (!queue) return
    const h = window.setInterval(() => {
      setTick(Date.now())
      if (Date.now() >= queue.deadline && !busy) nextRef.current()
    }, 1000)
    return () => window.clearInterval(h)
  }, [queue, busy])

  const setDuration = (s: number) => {
    setTrackSeconds(s)
    try { window.localStorage.setItem(DURATION_KEY, String(s)) } catch { /* per-browser convenience only */ }
    setQueue((q) => q && { ...q, deadline: q.deadline + (s - trackSeconds) * 1000 })
  }

  const stop = async () => {
    setBusy('stop')
    try {
      await jukeboxApi.stop()
      setNow(null)
      setQueue(null)
      toast('⏹ Music stopped (the C64 was reset)', 'ok')
    } catch (e) {
      toast(errorMessage(e), 'error')
    } finally {
      setBusy(null)
    }
  }

  const changeSong = (song: number) => {
    if (!now) return
    void play(now, { song, stationId: now.stationId ?? undefined }).then((turn) => {
      if (turn) setQueue((q) => q && { ...q, turn, deadline: Date.now() + trackSeconds * 1000 })
    })
  }

  // ------------------------------------------------------------ search / stations
  const search = async (e?: FormEvent, text?: string) => {
    e?.preventDefault()
    const q = (text ?? query).trim()
    if (!q && !filter.own && !filter.chip && !filter.first && !filter.last) return
    setSearching(true)
    try {
      const r = await jukeboxApi.search(by === 'title' || text ? q : '', by === 'composer' && !text ? q : '', filter)
      setTunes(r.tunes)
    } catch (err) {
      toast(errorMessage(err), 'error')
    } finally {
      setSearching(false)
    }
  }

  const [params] = useSearchParams()
  const linked = params.get('q')
  useEffect(() => {                       // /jukebox?q=Commando (from Home's tune of the day): search it right away
    if (linked) { setQuery(linked); void search(undefined, linked) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [linked])

  const makeStation = async (text?: string) => {
    const p = (text ?? prompt).trim()
    if (p.length < 2) return
    setPrompt(p)
    setMaking(true)
    try {
      const st = await jukeboxApi.makeStation(p)
      setOpen(st)
      loadStations()
      toast(`🤖 “${st.name}”: ${st.tracks.length} tunes${st.dropped ? ` (${st.dropped} not found in HVSC)` : ''}`, 'ok')
    } catch (e) {
      toast(errorMessage(e), 'error')
    } finally {
      setMaking(false)
    }
  }

  const openStation = async (id: number) => {
    if (open?.id === id) { setOpen(null); return }
    try { setOpen(await jukeboxApi.station(id)) } catch (e) { toast(errorMessage(e), 'error') }
  }

  const deleteStation = async (id: number) => {
    if (!window.confirm('Delete this station?')) return
    try {
      await jukeboxApi.deleteStation(id)
      if (open?.id === id) setOpen(null)
      if (queue?.list.stationId === id) setQueue(null)
      loadStations()
    } catch (e) {
      toast(errorMessage(e), 'error')
    }
  }

  const remaining = queue ? Math.max(0, Math.round((queue.deadline - tick) / 1000)) : 0
  const playLabel = (t: { id: string; category: number }) => busy === `${t.category}-${t.id}` ? <Spinner /> : '▶ Play on C64'

  return (
    <div className="page jukebox">
      <div className="page-head">
        <h1>🎵 SID Jukebox</h1>
        <span className={`chip ${canPlay ? 'on' : ''}`}>{canPlay ? '🔊 Real SID ready' : '🔇 C64 not ready'}</span>
      </div>

      {!connected && (
        <div className="jb-banner">🔌 The C64 Ultimate isn't connected — connect it to hear tunes on its real SID chip. You can still search and build stations.</div>
      )}
      {connected && !sidOk && (
        <div className="jb-banner">This Ultimate's firmware doesn't offer SID playback over its network API, so tunes can't be played from here.</div>
      )}
      {!catalogOk && (
        <div className="jb-banner">📚 The Assembly64 catalog isn't set up — add it under Settings → Online catalog to search HVSC.</div>
      )}

      {now && (
        <div className="jb-now" aria-live="polite">
          <div className="jb-now-info">
            <div className="jb-now-title">🎶 {now.title}</div>
            <div className="muted small">
              {[now.composer, now.released].filter(Boolean).join(' · ') || 'Unknown composer'}
              {queue && <> · 📻 {queue.list.name} ({queue.index + 1}/{queue.list.tracks.length})</>}
              {now.chip && <> · made for the {now.chip === 'both' ? '6581 and 8580' : now.chip}</>}
              {now.by && now.mine === false && <> · started by {now.by}</>}
            </div>
            {queue && (
              <div className="jb-progress" title="Time until the next track">
                <div style={{ width: `${100 - (remaining / trackSeconds) * 100}%` }} />
              </div>
            )}
          </div>
          <div className="jb-now-ctrl">
            {now.songs > 1 && (
              <label className="small muted jb-sub">
                Sub-tune
                <select value={now.song} disabled={!canPlay || !!busy} onChange={(e) => changeSong(Number(e.target.value))}>
                  {Array.from({ length: now.songs }, (_, i) => i + 1).map((n) => (
                    <option key={n} value={n}>{n}{n === now.startSong ? ' ★' : ''}</option>
                  ))}
                </select>
              </label>
            )}
            {queue && <span className="small muted jb-timer">⏱ {mmss(remaining)}</span>}
            {queue && <button className="btn btn-sm" onClick={next} disabled={!canPlay || !!busy}>⏭ Next</button>}
            <button className="btn btn-sm" onClick={stop} disabled={!connected || !!busy} title="Stops the music by resetting the C64">
              {busy === 'stop' ? <Spinner /> : '⏹ Stop'}
            </button>
          </div>
        </div>
      )}

      <div className="jb-grid">
        <div className="jb-col">
          <Card title="🔎 Search HVSC">
            <form className="jb-search" onSubmit={search}>
              <div className="seg" role="group" aria-label="Search by">
                <button type="button" className={`seg-btn ${by === 'title' ? 'on' : ''}`} onClick={() => setBy('title')}>Title</button>
                <button type="button" className={`seg-btn ${by === 'composer' ? 'on' : ''}`} onClick={() => setBy('composer')}>Composer</button>
              </div>
              <input value={query} onChange={(e) => setQuery(e.target.value)} maxLength={60}
                placeholder={by === 'title' ? 'e.g. Commando, Wizball, Last Ninja' : 'e.g. Rob Hubbard, Galway, Tel'} aria-label="Search" />
              <button className="btn btn-primary" type="submit" disabled={searching || (!query.trim() && !filter.own && !filter.chip && !filter.first && !filter.last)}>{searching ? <Spinner /> : 'Search'}</button>
            </form>
            <div className="chips jb-filter">
              <button className={`chip ${filter.own ? 'on' : ''}`} aria-pressed={!!filter.own} onClick={() => setFilter({ ...filter, own: !filter.own || undefined })}>📁 Only my files</button>
              <label className="small muted jb-sub">Chip <select value={filter.chip ?? ''} onChange={(e) => setFilter({ ...filter, chip: e.target.value || undefined })}>
                <option value="">any</option><option value="6581">6581 (older)</option><option value="8580">8580 (newer)</option></select></label>
              <label className="small muted jb-sub">Years <input type="number" min={1980} max={2100} value={filter.first ?? ''} aria-label="From year"
                onChange={(e) => setFilter({ ...filter, first: Number(e.target.value) || undefined })} />–<input type="number" min={1980} max={2100} value={filter.last ?? ''}
                aria-label="To year" onChange={(e) => setFilter({ ...filter, last: Number(e.target.value) || undefined })} /></label>
            </div>
            {filter.chip && <p className="muted small">The chip is known for your own files and for tunes you played before. Other tunes are left out.</p>}
            {tunes && tunes.length === 0 && <Empty>No tunes found. Try a shorter title, just the composer's surname, or fewer filters.</Empty>}
            {tunes && tunes.length > 0 && (
              <ul className="jb-list">
                {tunes.map((t) => (
                  <li key={`${t.category}-${t.id}`}>
                    <div className="jb-track">
                      <div className="jb-track-title">{t.title}</div>
                      <div className="muted small">{[t.composer, t.year, t.chip && t.chip !== 'both' && `SID ${t.chip}`, t.songs && t.songs > 1 && `${t.songs} songs`, t.source].filter(Boolean).join(' · ')}</div>
                    </div>
                    {tuneTools(t)}
                    <button className="btn btn-sm" disabled={!canPlay || !!busy} onClick={() => { setQueue(null); void play(t) }}>
                      {playLabel(t)}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card title="🕘 You played" actions={history.length > 0 && (
            <button className="btn btn-sm btn-ghost" onClick={() => {
              if (window.confirm('Forget everything you played? Other people keep theirs.')) {
                jukeboxApi.clearHistory().then(() => setHistory([])).catch((e) => toast(errorMessage(e), 'error'))
              }
            }}>Clear</button>)}>
            {history.length === 0 ? <Empty>Nothing played yet.</Empty> : (
              <ul className="jb-list">
                {history.map((h, i) => (
                  <li key={`${h.playedAt}-${i}`}>
                    <div className="jb-track">
                      <div className="jb-track-title">{h.title}{h.songs && h.songs > 1 ? <span className="muted small"> · song {h.song}</span> : null}</div>
                      <div className="muted small">
                        {[h.composer, h.playedAt && new Date(h.playedAt).toLocaleString()].filter(Boolean).join(' · ')}
                      </div>
                    </div>
                    {tuneTools({ id: h.id, category: h.category, title: h.title, composer: h.composer, source: null, song: h.song })}
                    <a className="btn btn-sm btn-ghost" target="_blank" rel="noopener noreferrer" aria-label={`Look up ${h.title} on CSDb`}
                      title="Look it up on CSDb" href={`https://csdb.dk/search/?seinsel=sids&search=${encodeURIComponent(h.title)}`}>CSDb ↗</a>
                    <button className="btn btn-sm btn-ghost" disabled={!canPlay || !!busy} aria-label={`Play ${h.title}`}
                      onClick={() => { setQueue(null); void play(h, { song: h.song ?? undefined }) }}>▶</button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="jb-col">
          <Card title="⭐ Your lists" actions={<button className="btn btn-sm" onClick={() => void newList()}>New playlist</button>}>
            <ul className="jb-stations">
              {lists.map((l) => (
                <li key={l.id} className={openList === l.id ? 'open' : ''}>
                  <div className="jb-station-head">
                    <button className="jb-station-name" aria-expanded={openList === l.id} onClick={() => setOpenList(openList === l.id ? null : l.id)}>
                      <strong>{l.kind === 'favorites' ? '★ ' : l.kind === 'queue' ? '⏭ ' : ''}{l.name}</strong>
                      <span className="muted small">{l.tracks.length} {l.tracks.length === 1 ? 'tune' : 'tunes'}</span>
                    </button>
                    <button className="btn btn-sm" disabled={!canPlay || !!busy || !l.tracks.length} aria-label={`Play ${l.name}`}
                      onClick={() => void playQueueAt(ofList(l), 0)}>▶</button>
                    {(l.kind === 'list' || l.tracks.length > 0) && <button className="btn btn-sm btn-ghost" onClick={() => void dropList(l)}
                      aria-label={l.kind === 'list' ? `Remove ${l.name}` : `Empty ${l.name}`}>🗑</button>}
                  </div>
                  {openList === l.id && (
                    <div className="jb-station-body">
                      {!l.tracks.length ? <Empty>Empty. Add tunes with ☆ or ＋ next to a tune.</Empty> : (
                        <ol className="jb-list">
                          {l.tracks.map((t, i) => (
                            <li key={`${t.category}-${t.id}`} className={queue?.list.key === `l${l.id}` && now && same(now, t) ? 'current' : ''}>
                              <div className="jb-track"><div className="jb-track-title">{t.title}</div>
                                <div className="muted small">{[t.composer, t.source].filter(Boolean).join(' · ')}</div></div>
                              <button className="btn btn-sm btn-ghost" disabled={i === 0} aria-label={`Move ${t.title} up`} onClick={() => move(l, i, -1)}>↑</button>
                              <button className="btn btn-sm btn-ghost" disabled={i === l.tracks.length - 1} aria-label={`Move ${t.title} down`} onClick={() => move(l, i, 1)}>↓</button>
                              <button className="btn btn-sm btn-ghost" aria-label={`Take ${t.title} out`} onClick={() => void act(() => jukeboxApi.putTune(l.id, t, false))}>✕</button>
                              <button className="btn btn-sm btn-ghost" disabled={!canPlay || !!busy} aria-label={`Play ${t.title}`} onClick={() => void playQueueAt(ofList(l), i)}>▶</button>
                            </li>
                          ))}
                        </ol>
                      )}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </Card>

          <Card title="🤖 Make a station">
            <form className="jb-search" onSubmit={(e) => { e.preventDefault(); void makeStation() }}>
              <input value={prompt} onChange={(e) => setPrompt(e.target.value)} maxLength={200}
                placeholder="e.g. Rob Hubbard classics, chill demo tunes…" aria-label="Station idea" />
              <button className="btn btn-primary" type="submit" disabled={making || prompt.trim().length < 2}>
                {making ? <Spinner /> : 'Make it'}
              </button>
            </form>
            <div className="chips">
              {suggestions.map((s) => (
                <button key={s} className="chip" disabled={making} onClick={() => void makeStation(s)}>{s}</button>
              ))}
            </div>
            {making && <p className="muted small">Picking tunes and finding them in the HVSC catalog…</p>}
          </Card>

          <Card title="📻 Stations" actions={
            <label className="small muted jb-sub">
              Each track
              <select value={trackSeconds} onChange={(e) => setDuration(Number(e.target.value))}>
                {DURATIONS.map((d) => <option key={d} value={d}>{d / 60} min</option>)}
              </select>
            </label>
          }>
            {stations.length === 0 ? <Empty>No stations yet — make one above.</Empty> : (
              <ul className="jb-stations">
                {stations.map((s) => (
                  <li key={s.id} className={open?.id === s.id ? 'open' : ''}>
                    <div className="jb-station-head">
                      <button className="jb-station-name" onClick={() => void openStation(s.id)}>
                        <strong>{s.name}</strong>
                        <span className="muted small">{s.trackCount} tunes · “{s.prompt}”</span>
                      </button>
                      <button className="btn btn-sm btn-ghost" onClick={() => void deleteStation(s.id)} aria-label="Delete station">🗑</button>
                    </div>
                    {open?.id === s.id && (
                      <div className="jb-station-body">
                        {open.description && <p className="muted small">{open.description}</p>}
                        <button className="btn btn-primary btn-sm" disabled={!canPlay || !!busy || open.tracks.length === 0}
                          onClick={() => void playQueueAt(ofStation(open), 0)}>▶ Play station</button>
                        <ol className="jb-list">
                          {open.tracks.map((t, i) => {
                            const current = queue?.list.stationId === open.id && queue.index === i
                            return (
                              <li key={`${t.category}-${t.id}`} className={current ? 'current' : ''}>
                                <div className="jb-track">
                                  <div className="jb-track-title">{current ? '🔊 ' : ''}{t.title}</div>
                                  <div className="muted small">{[t.composer, t.source].filter(Boolean).join(' · ')}</div>
                                </div>
                                {tuneTools(t)}
                                <button className="btn btn-sm btn-ghost" disabled={!canPlay || !!busy} aria-label={`Play ${t.title}`}
                                  onClick={() => void playQueueAt(ofStation(open), i)}>{busy === `${t.category}-${t.id}` ? <Spinner /> : '▶'}</button>
                              </li>
                            )
                          })}
                        </ol>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
      {!now && <p className="muted small">Tunes come from the High Voltage SID Collection via Assembly64 and play on your C64's own SID chip. .sid files in your library are found too. ⏹ Stop resets the C64, and only while music from here plays.</p>}
    </div>
  )
}

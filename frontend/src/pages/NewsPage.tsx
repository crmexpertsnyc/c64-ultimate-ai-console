import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Card, Empty, Spinner } from '../components/common'
import { GetOnItch } from '../components/Pickup'
import { PlayChoice } from '../components/PlayChoice'
import { useToast } from '../components/Toasts'
import { useLive } from '../hooks/useLive'
import { api, errorMessage, get, post, request } from '../services/api'
import { useDialog } from '../hooks/useDialog'

export interface NewsItem {
  id: number
  guid: string
  alsoAt?: { sourceLabel: string; url: string }[]
  kind: 'release' | 'news' | 'video' | 'product' | 'deal'
  source: string
  sourceLabel: string
  category: string | null
  title: string
  url: string
  summary: string | null
  image: string | null
  author: string | null
  releaseType: string | null
  csdbId: string | null
  videoId: string | null
  playable: boolean
  gameId: number | null
  publishedAt: string | null
  stats: { downloads?: number; comments?: number; votes?: number; rating?: number; ratings?: number; rank?: number; stars?: number; webOnly?: boolean; views?: number; likes?: number } | null
  popularity: number | null   // 0-100: share of this source's recent items it beats
  trend: number | null        // the same, per day since release (what's hot right now)
}
export interface NewsList {
  items: NewsItem[]
  counts: Record<string, number>
  state: { checkedAt: string | null; running: boolean; errors: Record<string, string>; intervalMinutes: number; stale?: boolean
    feeds: { source: string; label: string; kind: string; country?: string | null; lastOk?: string | null; old?: boolean }[] }
}
export interface Digest { headline: string; intro: string; picks: { item: NewsItem; why: string }[]; madeAt: string }

interface HiddenEntry { kind: string; key: string; label: string }
interface Week { since: string; groups: { kind: string; name: string; items: NewsItem[] }[]; checkedAt: string | null }

type Tab = 'release' | 'video' | 'news' | 'product'
const TABS: { id: Tab; label: string; hint: string }[] = [
  { id: 'release', label: '🆕 New releases', hint: 'New games, demos and music from around the world: the scene (CSDb), homebrew developers (itch.io) and publisher shops' },
  { id: 'video', label: '🎬 Watch', hint: 'New videos from C64 YouTube channels — watch them here, on the TV too' },
  { id: 'news', label: '📰 News', hint: 'C64 news articles from several countries' },
  { id: 'product', label: '🛒 New hardware', hint: 'New products in the C64 makers\' shops (Commodore, Protovision, Fusion Retro, VideoGamePerfection…)' },
]
const CATEGORIES = [
  ['', 'All'], ['game', '🎮 Games'], ['demo', '✨ Demos'], ['music', '🎵 Music'], ['graphics', '🎨 Graphics'], ['tool', '🛠 Tools'], ['amiga', 'Amiga'],
] as const

const TOPICS = [
  ['', 'C64'], ['amiga', 'Amiga'], ['hardware', '🔌 Hardware & firmware'], ['tool', '🛠 Emulators & tools'], ['music', '🎵 Music'],
] as const

type Sort = 'newest' | 'popular' | 'trending'
const SORTS: { id: Sort; label: string; hint: string }[] = [
  { id: 'newest', label: '🕒 Newest', hint: 'Most recent first' },
  { id: 'popular', label: '🔥 Most popular', hint: 'CSDb downloads, comments, votes and rating · itch.io ratings and popular list · YouTube views and likes — ranked within each source' },
  { id: 'trending', label: '📈 Trending', hint: 'Popular for its age: what is catching on right now' },
]

const short = (n: number) => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e4 ? `${Math.round(n / 1e3)}k` : n >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : String(n)

/** The numbers behind the popularity, as the source shows them. */
function StatLine({ item }: { item: NewsItem }) {
  const s = item.stats
  if (!s) return null
  const parts: string[] = []
  if (s.downloads) parts.push(`⬇ ${short(s.downloads)}`)
  if (s.rating) parts.push(`★ ${s.rating}/10 (${s.votes})`)
  else if (s.votes) parts.push(`🗳 ${s.votes} vote${s.votes === 1 ? '' : 's'}`)
  if (s.comments) parts.push(`💬 ${s.comments}`)
  if (s.rank) parts.push(`#${s.rank} popular`)
  if (s.ratings) parts.push(`★ ${s.stars}/5 (${s.ratings})`)
  if (s.views) parts.push(`👁 ${short(s.views)}`)
  if (s.likes) parts.push(`👍 ${short(s.likes)}`)
  return parts.length ? <span className="stat-line small" title={`Popularity on ${item.sourceLabel}`}>{parts.join(' · ')}</span> : null
}

function PopBadge({ item, sort }: { item: NewsItem; sort: Sort }) {
  const v = sort === 'trending' ? item.trend : item.popularity
  if (v === null || v < 75) return null
  const top = Math.max(1, Math.round(100 - v))
  return <span className={`badge-pop ${v >= 90 ? 'hot' : ''}`} title={`Top ${top}% of recent ${item.sourceLabel} ${item.kind === 'video' ? 'videos' : 'releases'}${sort === 'trending' ? ' for its age' : ''}`}>
    {sort === 'trending' ? '📈' : '🔥'} Top {top}%</span>
}

const SEEN_KEY = 'c64.newsSeenAt'
export function newsSeenAt(): string {
  try { return localStorage.getItem(SEEN_KEY) || new Date(Date.now() - 3 * 86400000).toISOString() } catch { return new Date().toISOString() }
}
function markSeen() {
  try { localStorage.setItem(SEEN_KEY, new Date().toISOString()) } catch { /* private mode */ }
}

function ago(iso: string | null): string {
  if (!iso) return ''
  const d = (Date.now() - new Date(iso).getTime()) / 86400000
  if (d < 1) return 'today'
  if (d < 2) return 'yesterday'
  if (d < 14) return `${Math.floor(d)} days ago`
  return new Date(iso).toLocaleDateString()
}

/** 📰 C64 news, 🆕 new releases you can play right away, and 🎬 videos — checked every 30 minutes. */
export function NewsPage() {
  const toast = useToast()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const tab = (params.get('tab') as Tab) || 'release'
  const category = params.get('category') || ''
  const sort = (params.get('sort') as Sort) || 'newest'
  const [q, setQ] = useState('')
  const [data, setData] = useState<NewsList | null>(null)
  const [busy, setBusy] = useState<number | 'refresh' | 'digest' | null>(null)
  const [digest, setDigest] = useState<Digest | null>(null)
  const [topics, setTopics] = useState<{ text: string; sources: number; mentions: number }[]>([])
  const [watching, setWatching] = useState<NewsItem | null>(null)
  const [seenAt] = useState(newsSeenAt)
  const { news } = useLive()

  const load = useCallback(() => {
    api.news({ kind: tab, category: tab === 'product' ? undefined : category || undefined, q: q.trim() || undefined, limit: 120,
      sort: tab === 'news' || tab === 'product' ? 'newest' : sort })
      .then(setData).catch((e) => toast(errorMessage(e), 'error'))
  }, [tab, category, q, sort, toast])
  useEffect(() => { const t = window.setTimeout(load, q ? 300 : 0); return () => window.clearTimeout(t) }, [load, q, news?.at])
  useEffect(() => { api.newsDigest().then((r) => setDigest(r.digest)).catch(() => {}); markSeen() }, [])

  useEffect(() => { get<{ topics: typeof topics }>('/api/news/topics').then((r) => setTopics(r.topics)).catch(() => {}) }, [news?.at])

  const [week, setWeek] = useState<Week | null>(null)
  const [hidden, setHidden] = useState<HiddenEntry[]>([])
  useEffect(() => {                                 // a download from itch.io has reached the library
    window.addEventListener('pickup-added', load)
    return () => window.removeEventListener('pickup-added', load)
  }, [load])
  const loadHidden = useCallback(() => { get<{ items: HiddenEntry[] }>('/api/hidden').then((r) => setHidden(r.items.filter((x) => x.kind === 'news' || x.kind === 'source'))).catch(() => {}) }, [])
  useEffect(loadHidden, [loadHidden])
  const hide = async (kind: 'news' | 'source', key: string, label: string) => {
    try { await post('/api/hidden', { kind, key, label }); load(); loadHidden(); toast(`${label} is hidden. You can show it again below.`, 'ok') } catch (e) { toast(errorMessage(e), 'error') }
  }
  const showAgain = async (x: HiddenEntry) => {
    try { await request('DELETE', `/api/hidden?${new URLSearchParams({ kind: x.kind, key: x.key })}`); load(); loadHidden() } catch (e) { toast(errorMessage(e), 'error') }
  }
  const set = (k: string, v: string) => setParams((p) => { const n = new URLSearchParams(p); if (v) n.set(k, v); else n.delete(k); return n })
  const refresh = async () => {
    setBusy('refresh')
    try {
      const r = await api.refreshNews()
      toast(r.added ? `🆕 ${r.added} new item${r.added === 1 ? '' : 's'}` : 'Up to date — nothing new right now', 'ok')
      load()
    } catch (e) { toast(errorMessage(e), 'error') } finally { setBusy(null) }
  }
  const makeDigest = async () => {
    setBusy('digest')
    try { setDigest((await api.makeNewsDigest()).digest) } catch (e) { toast(errorMessage(e), 'error') } finally { setBusy(null) }
  }
  /** Add a release to the library (downloaded from CSDb), then play it. */
  const play = async (item: NewsItem, where: 'c64' | 'browser') => {
    setBusy(item.id)
    try {
      const gameId = item.gameId ?? (await api.addNewsRelease(item.id)).gameId
      if (where === 'browser') navigate(`/emulate/${gameId}`)
      else { await api.play(gameId); navigate('/stream') }
    } catch (e) { toast(errorMessage(e), 'error'); load() } finally { setBusy(null) }
  }

  const fresh = (i: NewsItem) => !!i.publishedAt && i.publishedAt > seenAt
  const items = data?.items ?? []
  const st = data?.state
  return (
    <div className="page news-page">
      <header className="page-head">
        <div>
          <h1>📰 C64 News &amp; New Releases</h1>
          <p className="muted">New games, demos, music, videos and news from the Commodore 64 world — checked every {st?.intervalMinutes ?? 30} minutes.
            {st?.checkedAt ? ` Last checked ${new Date(st.checkedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.` : ''}
            {' '}<a href="/settings#updates">🔄 Sources & updates</a></p>
        </div>
        <div className="row-actions">
          <button className="btn btn-ghost" aria-expanded={!!week} onClick={() => week ? setWeek(null) : get<Week>('/api/news/week').then(setWeek).catch((e) => toast(errorMessage(e), 'error'))}>This week's list</button>
          <button className="btn btn-ghost" onClick={makeDigest} disabled={busy !== null}
            title="The AI reads this week's news and picks what's worth a look">{busy === 'digest' ? '🤖 Reading…' : '🤖 This week in C64'}</button>
          <button className="btn" onClick={refresh} disabled={busy !== null}>{busy === 'refresh' ? <Spinner /> : '↻'} Check now</button>
        </div>
      </header>

      {st?.stale && <p role="status">This list is from {new Date(st.checkedAt!).toLocaleString()}. The console has not been able to check since then.</p>}
      {week && (
        <Card title="The last seven days" actions={<button className="btn btn-ghost btn-sm" onClick={() => setWeek(null)}>Close</button>}>
          {!week.groups.length && <p className="muted">Nothing new was found in the last seven days.</p>}
          {week.groups.map((g) => <div key={g.kind}><h3>{g.name}</h3><ul className="home-list">{g.items.map((i) => (
            <li key={i.id}><a href={i.url} target="_blank" rel="noopener noreferrer">{i.title}</a> <span className="muted small">{[i.author, i.sourceLabel, ago(i.publishedAt)].filter(Boolean).join(', ')}</span></li>))}</ul></div>)}
        </Card>)}
      {digest && (
        <Card title={`🤖 ${digest.headline}`} className="news-digest" actions={<button className="btn btn-ghost btn-sm" onClick={() => setDigest(null)}>✕</button>}>
          {digest.intro && <p>{digest.intro}</p>}
          <ul className="digest-picks">
            {digest.picks.map(({ item, why }) => (
              <li key={item.id}>
                <button className="link" onClick={() => item.kind === 'video' ? setWatching(item) : set('tab', item.kind)}>
                  {item.kind === 'video' ? '🎬' : item.kind === 'news' ? '📰' : '🆕'} <strong>{item.title}</strong></button>
                {why && <span className="muted"> — {why}</span>}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <div className="news-bar">
        <div className="seg" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={`seg-btn ${tab === t.id ? 'on' : ''}`} title={t.hint}
            onClick={() => setParams((p) => { const n = new URLSearchParams(p); n.set('tab', t.id); n.delete('category'); return n })}>{t.label}{data?.counts[t.id] ? <span className="muted small"> {data.counts[t.id]}</span> : null}</button>
        ))}
        </div>
        {tab !== 'news' && tab !== 'product' && (
          <div className="seg" role="group" aria-label="Sort">
            {SORTS.map((o) => (
              <button key={o.id} className={`seg-btn ${sort === o.id ? 'on' : ''}`} title={o.hint}
                onClick={() => set('sort', o.id === 'newest' ? '' : o.id)}>{o.label}</button>
            ))}
          </div>
        )}
        <input className="news-search" type="search" placeholder="Search titles, groups, channels…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {topics.length > 0 && (
        <div className="chips" aria-label="Being talked about">
          <span className="muted small" title="Names that at least two sites or channels mentioned in the last two weeks">🔥 Being talked about:</span>
          {topics.map((t) => (
            <button key={t.text} className={`chip ${q === t.text ? 'on' : ''}`} title={`In ${t.mentions} items from ${t.sources} sources`}
              onClick={() => setQ(q === t.text ? '' : t.text)}>{t.text}</button>
          ))}
        </div>
      )}
      {tab !== 'product' && (
        <div className="chips">
          {(tab === 'release' ? CATEGORIES : tab === 'video' ? TOPICS.slice(0, 2) : TOPICS).map(([id, label]) => (
            <button key={id} className={`chip ${category === id ? 'on' : ''}`} onClick={() => set('category', id)}>{label}</button>
          ))}
        </div>
      )}
      {st && Object.keys(st.errors).length > 0 && (
        <p className="muted small">Couldn't reach {Object.keys(st.errors).slice(0, 4).join(', ')}{Object.keys(st.errors).length > 4 ? ` and ${Object.keys(st.errors).length - 4} more` : ''} this time — it's tried again on the next check.</p>
      )}

      {tab !== 'news' && sort !== 'newest' && (
        <p className="muted small">{sort === 'popular'
          ? '🔥 Ranked by what each site shows: CSDb downloads, comments, votes and rating · itch.io ratings and its worldwide popular list · YouTube views and likes. Publisher shops share no sales numbers, so their games show under Newest. Each item is compared with recent items from the same site; brand-new releases climb as their numbers come in (updated every few hours).'
          : '📈 Popular for its age — a day-old release with 300 downloads beats a month-old one with 500.'}</p>
      )}
      {!data ? <Spinner /> : items.length === 0 ? (
        <Empty>{tab === 'product' ? 'No new hardware yet — the makers\' shops are checked daily (the first look only notes what they already sell).' : st?.checkedAt ? 'Nothing here yet.' : 'The first check is on its way — or press ↻ Check now.'}</Empty>
      ) : tab === 'video' ? (
        <div className="news-grid videos">
          {items.map((v) => (
            <button key={v.id} className="video-card" onClick={() => setWatching(v)} title={v.summary ?? v.title}>
              <span className="thumb">{v.image && <img src={v.image} alt="" loading="lazy" referrerPolicy="no-referrer" />}<span className="play">▶</span>
                {fresh(v) && <span className="badge-new">NEW</span>}<PopBadge item={v} sort={sort} /></span>
              <strong>{v.title}</strong>
              <span className="muted small">{v.author} · {ago(v.publishedAt)}</span>
              <StatLine item={v} />
            </button>
          ))}
        </div>
      ) : tab === 'product' ? (
        <ProductGrid items={items} fresh={fresh} />
      ) : tab === 'news' ? (
        <div className="news-list">
          {items.map((n) => (
            <article key={n.id} className="news-article">
              {n.image && <img src={n.image} alt="" loading="lazy" referrerPolicy="no-referrer" />}
              <div>
                <h3><a href={n.url} target="_blank" rel="noopener noreferrer">{n.title}</a> {fresh(n) && <span className="badge-new">NEW</span>}</h3>
                <p className="muted small">{n.sourceLabel} · {ago(n.publishedAt)}</p>
                {n.summary && <p>{n.summary}</p>}
                <a className="btn btn-ghost btn-sm" href={n.url} target="_blank" rel="noopener noreferrer">Read on {n.sourceLabel} ↗</a>
                <button className="btn btn-ghost btn-sm" onClick={() => hide('news', n.guid, n.title)}>Hide</button>
              </div>
            </article>
          ))}
        </div>
      ) : (
        <div className="news-grid releases">
          {items.map((r) => (
            <div key={r.id} className="release-card">
              <div className="thumb">
                {r.image ? <img src={r.image} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <span className="no-art">{r.category === 'music' ? '🎵' : r.category === 'demo' ? '✨' : '🕹'}</span>}
                {fresh(r) && <span className="badge-new">NEW</span>}
                <PopBadge item={r} sort={sort} />
              </div>
              <strong title={r.title}>{r.title}</strong>
              <span className="muted small">{[r.releaseType, r.author].filter(Boolean).join(' · ')}</span>
              <span className="muted small">{r.sourceLabel} · {ago(r.publishedAt)}</span>
              {!!r.alsoAt?.length && <span className="small">Also at {r.alsoAt.map((a, i) => <span key={a.url}>{i > 0 && ', '}<a href={a.url} target="_blank" rel="noopener noreferrer">{a.sourceLabel}</a></span>)}</span>}
              <StatLine item={r} />
              <div className="release-actions">
                {r.playable || r.gameId ? (
                  <PlayChoice busy={busy === r.id} onC64={() => play(r, 'c64')} onBrowser={() => play(r, 'browser')} />
                ) : r.source.startsWith('store:') ? (
                  <a className="btn btn-sm btn-primary" href={r.url} target="_blank" rel="noopener noreferrer" title={`Buy it from ${r.sourceLabel} (new tab)`}>🛍 Buy ↗</a>
                ) : r.url.includes('.itch.io/') ? (r.source === 'itch-amiga' || r.stats?.webOnly ? (
                  <a className="btn btn-sm" href={r.url} target="_blank" rel="noopener noreferrer" title="Play, download or support the developer on itch.io (new tab)">{r.stats?.webOnly ? '▶ Play on itch.io ↗' : '▶ On itch.io ↗'}</a>
                ) : <GetOnItch title={r.title} url={r.url} newsId={r.id} />
                ) : null}
                {(r.playable || r.source === 'csdb' || r.source === 'pouet') && <a className="btn btn-ghost btn-sm" href={r.url} target="_blank" rel="noopener noreferrer">{r.source === 'pouet' ? 'Pouët' : 'CSDb'} ↗</a>}
                {r.gameId && <button className="btn btn-ghost btn-sm" onClick={() => navigate(`/games/${r.gameId}`)} title="In your library">▤</button>}
                <button className="btn btn-ghost btn-sm" onClick={() => hide('news', r.guid, r.title)}>Hide</button>
              </div>
            </div>
          ))}
        </div>
      )}

      {st && <SourceList feeds={st.feeds} hidden={hidden} onHide={(f) => hide('source', f.source, f.label)} onShow={showAgain} />}
      {watching && <VideoPlayer item={watching} onClose={() => setWatching(null)} />}
    </div>
  )
}

/** Every site What's new reads, with its country. */
function SourceList({ feeds, hidden, onHide, onShow }: { feeds: NewsList['state']['feeds']; hidden: HiddenEntry[]
  onHide: (f: NewsList['state']['feeds'][number]) => void; onShow: (x: HiddenEntry) => void }) {
  const groups = [['release', '🆕 New releases'], ['news', '📰 News'], ['video', '🎬 YouTube channels']] as const
  return (
    <details className="card">
      <summary>🌍 Where this comes from ({feeds.length} sources, <Link to="/directory">all sites in the web directory</Link>)</summary>
      <div className="source-list">
        {groups.map(([kind, label]) => (
          <div key={kind}><strong>{label}</strong>
            <ul className="small">{feeds.filter((f) => f.kind === kind).map((f) => (
              <li key={f.label}>{f.label}{f.country && <span className="muted"> · {f.country}</span>}
                {f.old && <span className="muted"> · last answered {ago(f.lastOk ?? null)}</span>}{' '}
                {!hidden.some((h) => h.kind === 'source' && h.key === f.source) && <button className="linklike" onClick={() => onHide(f)}>Hide</button>}</li>))}</ul></div>
        ))}
        {hidden.length > 0 && <div><strong>Hidden by you</strong><ul className="small">{hidden.map((h) => (
          <li key={h.kind + h.key}>{h.label} <button className="linklike" onClick={() => onShow(h)}>Show again</button></li>))}</ul></div>}
      </div>
    </details>
  )
}

/** 🛒 New products in the makers' shops (opens the seller's page). */
export function ProductGrid({ items, fresh }: { items: NewsItem[]; fresh?: (i: NewsItem) => boolean }) {
  return (
    <div className="news-grid releases">
      {items.map((p) => (
        <a key={p.id} className="release-card product-card" href={p.url} target="_blank" rel="noopener noreferrer sponsored">
          <div className="thumb">
            {p.image ? <img src={p.image} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <span className="no-art">🛒</span>}
            {fresh?.(p) && <span className="badge-new">NEW</span>}
          </div>
          <strong title={p.title}>{p.title}</strong>
          <span className="muted small">{[p.releaseType, p.author].filter(Boolean).join(' · ')}</span>
          <span className="muted small">{ago(p.publishedAt)}</span>
          <span className="btn btn-sm">View at {p.author} ↗</span>
        </a>
      ))}
    </div>
  )
}

/** 🎬 Watch a video right here (YouTube's privacy-enhanced player: no cookies until you press play). */
export function VideoPlayer({ item, onClose }: { item: NewsItem; onClose: () => void }) {
  const box = useDialog(true, onClose)
  if (!item.videoId) return null
  return (
    <div ref={box} className="video-overlay" role="dialog" aria-modal aria-label={item.title} onClick={onClose}>
      <div className="video-box" onClick={(e) => e.stopPropagation()}>
        <header>
          <strong>{item.title}</strong>
          <span className="row-actions">
            <a className="btn btn-ghost btn-sm" href={item.url} target="_blank" rel="noopener noreferrer">YouTube ↗</a>
            <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">✕</button>
          </span>
        </header>
        <div className="video-frame">
          <iframe src={`https://www.youtube-nocookie.com/embed/${encodeURIComponent(item.videoId)}?autoplay=1&rel=0`} title={item.title}
            allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowFullScreen referrerPolicy="strict-origin-when-cross-origin" />
        </div>
        <p className="muted small">{item.author} · {ago(item.publishedAt)}{item.summary ? ` — ${item.summary}` : ''}</p>
      </div>
    </div>
  )
}

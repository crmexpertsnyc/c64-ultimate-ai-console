import { GetOnItch } from '../components/Pickup'
import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Empty, Spinner } from '../components/common'
import { useToast } from '../components/Toasts'
import { errorMessage, get, post } from '../services/api'
import { hobbyApi, money } from '../services/hobbyApi'
import { matchesFilters, offersFor, sortItems } from '../services/store'
import type { StoreData, StoreItem, StoreSort } from '../services/store'
import './hobby.css'
import { useDialog } from '../hooks/useDialog'

const FORMATS = ['Digital', 'Cartridge', 'Disk', 'Tape', 'USB']
const FORMAT_ICON: Record<string, string> = { Digital: '⬇', Cartridge: '🧩', Disk: '💾', Tape: '📼', USB: '🔌' }
const SORTS: [StoreSort, string][] = [
  ['featured', 'Best sellers first'], ['newest', 'Newest first'], ['low', 'Price: low to high'], ['high', 'Price: high to low'], ['title', 'Title A–Z'],
]
const PAGE = 60

function Price({ item }: { item: StoreItem }) {
  if (item.price === null) return <span className="store-price muted">See price in the shop</span>
  return (
    <span className="store-price">
      {money(item.price, item.currency)}
      {item.fullPrice && <><s className="muted small">{money(item.fullPrice, item.currency)}</s>
        <span className="badge-sale">−{Math.round((1 - item.price / item.fullPrice) * 100)}%</span></>}
    </span>
  )
}

function Cover({ src, big = false }: { src: string | null; big?: boolean }) {
  const [broken, setBroken] = useState(false)
  return src && !broken
    ? <img src={src} alt="" loading={big ? 'eager' : 'lazy'} referrerPolicy="no-referrer" onError={() => setBroken(true)} />
    : <span className="no-art">🕹</span>
}

/** 🛍 Commodore 64 games for sale from publishers and developers worldwide. Paying happens on the publisher's own site. */
export function StorePage() {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState<StoreData | null>(null)
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState<StoreItem | null>(null)
  const [shown, setShown] = useState(PAGE)
  const q = params.get('q') ?? ''
  const shop = params.get('shop') ?? ''
  const country = params.get('country') ?? ''
  const format = params.get('format') ?? ''
  const sort = (params.get('sort') as StoreSort) || 'featured'
  const soldOut = params.get('soldout') === '1'
  const sale = params.get('sale') === '1'

  useEffect(() => { get<StoreData>('/api/store').then(setData).catch((e) => toast(errorMessage(e), 'error')) }, [toast])
  const set = (k: string, v: string) => {
    setShown(PAGE)
    setParams((p) => { const n = new URLSearchParams(p); if (v) n.set(k, v); else n.delete(k); return n }, { replace: true })
  }
  const refresh = async () => {
    setBusy(true)
    try {
      const r = await post<{ items: number; new: number }>('/api/store/refresh')
      setData(await get<StoreData>('/api/store'))
      toast(`🛍 ${r.items} games on sale`, 'ok')
    } catch (e) { toast(errorMessage(e), 'error') } finally { setBusy(false) }
  }

  const shops = useMemo(() => Object.fromEntries((data?.shops ?? []).map((s) => [s.key, s])), [data])
  const items = useMemo(() => sortItems((data?.items ?? []).filter((i) =>
    matchesFilters(i, { q, shop, format, soldOut, sale }) && (!country || shops[i.shop]?.country === country)), sort),
  [data, shops, q, shop, country, format, soldOut, sale, sort])
  const countries = [...new Set((data?.shops ?? []).map((s) => s.country))]
  const checked = (data?.shops ?? []).map((s) => s.checkedAt).filter(Boolean).sort().pop()
  const failed = (data?.shops ?? []).filter((s) => s.error)

  return (
    <div className="page store-page">
      <header className="page-head">
        <div>
          <h1>🛍 Game Store</h1>
          <p className="muted">New Commodore 64 games from publishers and developers around the world. “Buy” opens the seller's own site, where you pay them directly.
            {checked ? ` Prices checked ${new Date(checked).toLocaleDateString()}.` : ''}</p>
        </div>
        <button className="btn" onClick={refresh} disabled={busy}>{busy ? <Spinner /> : '↻'} {busy ? 'Checking the shops…' : 'Check prices now'}</button>
      </header>

      <div className="news-bar">
        <input className="news-search" type="search" placeholder="Search games and publishers…" value={q} onChange={(e) => set('q', e.target.value)} />
        <select aria-label="Publisher" value={shop} onChange={(e) => set('shop', e.target.value)}>
          <option value="">All publishers</option>
          {data?.shops.map((s) => <option key={s.key} value={s.key}>{s.name} ({s.count})</option>)}
        </select>
        <select aria-label="Country" value={country} onChange={(e) => set('country', e.target.value)}>
          <option value="">All countries</option>
          {countries.map((c) => <option key={c}>{c}</option>)}
        </select>
        <select aria-label="Sort" value={sort} title="Different currencies are compared at approximate exchange rates"
          onChange={(e) => set('sort', e.target.value === 'featured' ? '' : e.target.value)}>
          {SORTS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </div>
      <div className="chips">
        <button className={`chip ${!format ? 'on' : ''}`} onClick={() => set('format', '')}>All formats</button>
        {FORMATS.map((f) => <button key={f} className={`chip ${format === f ? 'on' : ''}`} onClick={() => set('format', format === f ? '' : f)}>{FORMAT_ICON[f]} {f}</button>)}
        <button className={`chip ${sale ? 'on' : ''}`} aria-pressed={sale} onClick={() => set('sale', sale ? '' : '1')}>🏷 On sale</button>
        <button className={`chip ${soldOut ? 'on' : ''}`} aria-pressed={soldOut} onClick={() => set('soldout', soldOut ? '' : '1')}>Show sold out</button>
      </div>
      {failed.length > 0 && <p className="muted small">Couldn't reach {failed.map((s) => s.name).join(', ')} this time, so those prices may be older.</p>}

      {!data ? <Spinner /> : data.items.length === 0 ? (
        <Empty>The shops haven't been read yet. Press “Check prices now” (about half a minute).</Empty>
      ) : items.length === 0 ? <Empty>No games match.</Empty> : (
        <>
          <p className="muted small">{items.length} game{items.length === 1 ? '' : 's'}</p>
          <div className="store-grid">
            {items.slice(0, shown).map((i) => (
              <article key={i.id} className={`store-card ${i.stock}`}>
                <button className="store-cover" onClick={() => setOpen(i)} aria-label={`Details of ${i.title}`}>
                  <Cover src={i.image} />
                  {i.stock === 'preorder' && <span className="badge-new">PRE-ORDER</span>}
                  {i.stock === 'out' && <span className="badge-out">SOLD OUT</span>}
                </button>
                <strong title={i.title}>{i.title}</strong>
                <span className="muted small">{i.maker}{shops[i.shop] && shops[i.shop].country !== 'Worldwide' ? ` · ${shops[i.shop].country}` : ''}</span>
                {i.formats.length > 0 && <span className="muted small">{i.formats.map((f) => `${FORMAT_ICON[f] ?? ''} ${f}`).join(' · ')}</span>}
                <Price item={i} />
                {i.shop === 'itch' ? <GetOnItch title={i.title} url={i.url} label="Buy ↗" className="btn btn-sm btn-primary" /> : <a className={`btn btn-sm ${i.stock === 'out' ? 'btn-ghost' : 'btn-primary'}`} href={i.url} target="_blank" rel="noopener noreferrer"
                  title={`Opens ${new URL(i.url).hostname}`}>{i.stock === 'out' ? 'View ↗' : i.stock === 'preorder' ? 'Pre-order ↗' : 'Buy ↗'}</a>}
              </article>
            ))}
          </div>
          {items.length > shown && <button className="btn store-more" onClick={() => setShown(shown + PAGE)}>Show more ({items.length - shown})</button>}
        </>
      )}

      {data && (
        <section className="store-shops">
          <h2>Where these games come from</h2>
          <ul>{data.shops.map((s) => <li key={s.key}><a href={s.home} target="_blank" rel="noopener noreferrer">{s.name} ↗</a> <span className="muted small">{s.country} · {s.count}</span></li>)}</ul>
          <p className="muted small">More shops to browse yourself (they can't be listed here automatically): {data.links.map((l, n) => (
            <span key={l.url}>{n > 0 && ' · '}<a href={l.url} target="_blank" rel="noopener noreferrer">{l.name} ↗</a> ({l.country})</span>))}</p>
        </section>
      )}
      {open && data && <Details item={open} all={data.items} shops={shops} onClose={() => setOpen(null)} onPick={setOpen} />}
    </div>
  )
}

function Details({ item, all, shops, onClose, onPick }: {
  item: StoreItem; all: StoreItem[]; shops: Record<string, StoreData['shops'][number]>; onClose: () => void; onPick: (i: StoreItem) => void
}) {
  const toast = useToast()
  const [pic, setPic] = useState(item.image)
  const [wished, setWished] = useState(false)
  useEffect(() => { setPic(item.image); setWished(false) }, [item])
  const box = useDialog(true, onClose)
  const others = offersFor(item, all)
  const wish = async () => {
    try {
      await hobbyApi.addItem({ kind: 'game', title: item.title, wishlist: true, target_price: item.price, currency: item.currency ?? 'USD', notes: item.url })
      setWished(true)
      toast('⭐ On your wishlist (Collection)', 'ok')
    } catch (e) { toast(errorMessage(e), 'error') }
  }
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div ref={box} className="modal store-details" role="dialog" aria-modal="true" aria-label={item.title} onClick={(e) => e.stopPropagation()}>
        <div className="store-big"><Cover key={pic} src={pic} big /></div>
        {item.images.length > 1 && (
          <div className="store-thumbs">{item.images.map((i, n) => (
            <button key={i} className={pic === i ? 'on' : ''} aria-label={`Picture ${n + 1}`} onClick={() => setPic(i)}><img src={i} alt="" loading="lazy" referrerPolicy="no-referrer" /></button>))}</div>
        )}
        <h2>{item.title}</h2>
        <p className="muted small">{[item.maker, shops[item.shop]?.country, ...item.formats].filter(Boolean).join(' · ')}</p>
        {item.text && <p>{item.text}</p>}
        <Price item={item} />
        <p className="muted small">Postage and taxes are added by the seller.</p>
        {others.length > 0 && (
          <div><strong className="small">Other editions and shops</strong>
            <ul className="store-offers">{others.map((o) => (
              <li key={o.id}><button className="link" onClick={() => onPick(o)}>{o.title}</button> <span className="muted small">{shops[o.shop]?.name}{o.price !== null ? ` · ${money(o.price, o.currency)}` : ''}{o.stock === 'out' ? ' · sold out' : ''}</span></li>))}</ul></div>
        )}
        <div className="modal-foot">
          <button className="btn btn-ghost" onClick={onClose}>Close</button>
          <button className="btn" onClick={wish} disabled={wished}>{wished ? '⭐ On your wishlist' : '☆ Wishlist'}</button>
          {item.shop === 'itch' ? <GetOnItch title={item.title} url={item.url} label="Buy at itch.io ↗" className="btn btn-primary" /> : <a className="btn btn-primary" href={item.url} target="_blank" rel="noopener noreferrer">{item.stock === 'out' ? 'View' : item.stock === 'preorder' ? 'Pre-order' : 'Buy'} at {new URL(item.url).hostname.replace(/^www\./, '')} ↗</a>}
        </div>
      </div>
    </div>
  )
}

import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, errorMessage } from '../services/api'
import { releases } from '../services/releases'
import type { Found, Versions } from '../services/releases'
import type { Game } from '../shared/types'
import { Card } from './common'
import { useToast } from './Toasts'

/** Other versions of this game in the library, what tells them apart, and the one to play when it is asked for by name. */
export function VersionsCard({ game, onChange }: { game: Game; onChange?: () => void }) {
  const toast = useToast()
  const navigate = useNavigate()
  const [v, setV] = useState<Versions | null>(null)
  const [adding, setAdding] = useState(false)
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<Game[]>([])
  const [like, setLike] = useState<Found | null>(null)
  const load = useCallback(() => { releases.versions(game.id).then(setV).catch(() => setV(null)) }, [game.id])
  useEffect(() => { load(); setLike(null); setAdding(false) }, [load])
  useEffect(() => {
    if (!adding || q.trim().length < 2) { setHits([]); return }
    const t = window.setTimeout(() => api.library({ q, limit: 8 }).then((r) => setHits(r.items)).catch(() => {}), 250)
    return () => window.clearTimeout(t)
  }, [adding, q])
  const act = async (label: string, fn: () => Promise<unknown>) => {
    try { await fn(); toast(label, 'ok'); load(); onChange?.() } catch (e) { toast(errorMessage(e), 'error') }
  }
  if (!v) return null
  const inGroup = new Set(v.members.map((m) => m.gameId))
  return (
    <Card title={v.members.length > 1 ? `Versions of this game (${v.members.length})` : 'Versions of this game'} actions={<>
      {v.undo && <button className="btn btn-sm btn-ghost" onClick={() => act('Undone', releases.undo)}>Undo last change</button>}
      <button className="btn btn-sm btn-ghost" onClick={() => releases.similar(game.id).then(setLike).catch((e) => toast(errorMessage(e), 'error'))}>Similar games</button>
      <button className="btn btn-sm" aria-expanded={adding} onClick={() => setAdding(!adding)}>Add a version</button>
    </>}>
      {v.members.length > 1 ? (
        <ul className="file-list">
          {v.members.map((m) => (
            <li key={m.gameId}>
              <span className="tag">{m.label}</span>{m.region && <span className="tag">{m.region}</span>}
              {m.gameId === game.id ? <strong className="path">{m.file} (this one)</strong> : <Link className="path" to={`/games/${m.gameId}`}>{m.file}</Link>}
              <span className="muted small">{m.reason}. {m.confidence < 100 && `${m.confidence}% sure.`}{m.missing && ' The file is missing.'}</span>
              {m.gameId === v.preferred ? <span className="badge badge-supported">{v.preferredBy === 'you' ? 'Your choice' : 'Suggested'}</span>
                : <button className="btn btn-sm" onClick={() => act('This version is played from now on', () => releases.prefer(m.gameId))}>Play this version</button>}
              <button className="btn btn-sm btn-ghost" onClick={() => act('Kept apart', () => releases.split(m.gameId))}>Not the same game</button>
            </li>))}
        </ul>
      ) : <p className="muted small">No other version of this game is in your library.</p>}
      {v.mixed.length > 0 && (
        <div className="banner banner-warn">
          <p>Two files here claim to be the same disk, so they are probably different versions. Give one its own entry; no file is moved.</p>
          {v.mixed.map((m) => <div key={m.mediaId} className="row-actions"><span className="path">Disk {m.disk}: {m.file}</span>
            <button className="btn btn-sm" onClick={() => act('It has its own entry now', () => releases.splitFiles(game.id, [m.mediaId]))}>Own entry</button></div>)}
        </div>)}
      {adding && (
        <div className="row-actions">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find the other version in your library" aria-label="Find the other version" autoFocus />
          {hits.filter((g) => !inGroup.has(g.id)).map((g) => (
            <button key={g.id} className="btn btn-sm" onClick={() => act(`${g.title} added`, () => releases.merge([game.id, g.id]))}>{g.title}{g.version ? ` (${g.version})` : ''}</button>))}
          {q.trim().length > 1 && hits.every((g) => inGroup.has(g.id)) && <span className="muted small">Nothing else found.</span>}
        </div>)}
      {like && <div><p className="small">{like.text}</p>
        {like.items.slice(0, 8).map((g) => <button key={g.id} className="chip" title={g.why} onClick={() => navigate(`/games/${g.id}`)}>{g.title}</button>)}</div>}
    </Card>
  )
}

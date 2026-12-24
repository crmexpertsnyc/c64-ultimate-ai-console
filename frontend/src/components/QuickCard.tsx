import { useCallback, useEffect, useState } from 'react'
import { errorMessage } from '../services/api'
import { manualsApi, sourceText } from '../services/manualsApi'
import type { Manual, QuickCardData } from '../services/manualsApi'
import { Card, formatBytes } from './common'
import { useToast } from './Toasts'

/** What to know before playing. Needs no AI and no internet. */
export function QuickCardRows({ card, onEdit }: { card: QuickCardData; onEdit?: (field: string, now: string) => void }) {
  return (
    <dl className="kv">{card.rows.filter((r) => onEdit || r.answers.length).map((r) => (
      <div key={r.field} style={{ display: 'contents' }}>
        <dt>{r.name}</dt>
        <dd>{r.answers.length === 0 ? <span className="muted">Not known</span>
          : (r.disagree ? r.answers : r.answers.slice(0, 1)).map((a, i) => (
            <div key={i}>{a.text} {a.url ? <a className="small" href={a.url} target="_blank" rel="noreferrer">{sourceText(a)}</a>
              : <span className="muted small">({sourceText(a)})</span>}</div>))}
        {r.disagree && <div className="small error-text">The sources disagree. Try both.</div>}
        {onEdit && <button className="linklike small" onClick={() => onEdit(r.field, r.yours ?? r.answers[0]?.text ?? '')} aria-label={`Change ${r.name}`}>Change</button>}</dd>
      </div>))}</dl>
  )
}

export function QuickCard({ gameId }: { gameId: number }) {
  const toast = useToast()
  const [card, setCard] = useState<QuickCardData | null>(null)
  const load = useCallback(() => { manualsApi.card(gameId).then(setCard).catch(() => setCard(null)) }, [gameId])
  useEffect(load, [load])
  if (!card) return null
  const edit = (field: string, now: string) => {
    const text = window.prompt('Your own text. Leave it empty to go back to what the app knows.', now)
    if (text !== null) manualsApi.edit(gameId, field, text).then(setCard).catch((e) => toast(errorMessage(e), 'error'))
  }
  return (
    <Card title="Quick card">
      <QuickCardRows card={card} onEdit={edit} />
      <Manuals gameId={gameId} onChange={load} />
    </Card>
  )
}

/** The person's own manuals, of one game or (no game) about the C64 itself. */
export function Manuals({ gameId, onChange }: { gameId: number | null; onChange?: () => void }) {
  const toast = useToast()
  const [list, setList] = useState<Manual[]>([])
  const [edition, setEdition] = useState('')
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => {
    manualsApi.list(gameId ?? undefined).then((r) => setList(r.manuals.filter((m) => m.gameId === gameId))).catch(() => {})
  }, [gameId])
  useEffect(load, [load])
  const done = () => { load(); onChange?.() }
  const add = async (f: File) => {
    setBusy(true)
    try {
      const m = await manualsApi.add(f, gameId, edition.trim())
      toast(m.readable ? `${m.title} is added: ${m.readable} of ${m.pages} pages can be searched` : `${m.title} is added, but its pages are pictures, so it can't be searched`, m.readable ? 'ok' : 'info')
      setEdition('')
      done()
    } catch (e) { toast(errorMessage(e), 'error') } finally { setBusy(false) }
  }
  return (
    <div>
      <h3>Your manuals</h3>
      {list.length > 0 && <ul className="file-list">{list.map((m) => (
        <li key={m.id}><a href={`/api/manuals/${m.id}/file`} target="_blank" rel="noreferrer">{m.title}{m.edition ? `, ${m.edition}` : ''}</a>
          <span className="muted small">{m.readable ? `${m.pages} pages` : 'pictures only'}, {formatBytes(m.size)}</span>
          <label className="check small"><input type="checkbox" checked={m.shareAi} onChange={(e) => manualsApi.share(m.id, e.target.checked).then(done).catch((x) => toast(errorMessage(x), 'error'))} />
            <span>The AI may read passages</span></label>
          <button className="btn btn-sm btn-ghost" onClick={() => { if (window.confirm(`Remove ${m.title} from the app?`)) manualsApi.remove(m.id).then(done).catch((x) => toast(errorMessage(x), 'error')) }}>Remove</button></li>))}</ul>}
      <div className="row-actions">
        <input value={edition} onChange={(e) => setEdition(e.target.value)} placeholder="Edition (optional)" aria-label="Edition of the manual" maxLength={100} />
        <label className="btn btn-sm">{busy ? 'Reading…' : 'Add a manual'}<input type="file" hidden disabled={busy} accept=".pdf,.txt,.md,.htm,.html"
          onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) add(f) }} /></label>
        <span className="muted small">PDF or text. It is read and searched on this computer.</span>
      </div>
    </div>
  )
}

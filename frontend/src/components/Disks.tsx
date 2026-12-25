import { useState } from 'react'
import { useLive } from '../hooks/useLive'
import { api, errorMessage, get, patch } from '../services/api'
import type { Seen } from '../services/diskPrompt'
import type { Game, Media, SessionDisk } from '../shared/types'
import { Card } from './common'
import { useToast } from './Toasts'

export const diskName = (d: { diskNumber: number; disk?: number | null; side?: string | null; role?: string | null; label?: string | null }) =>
  d.role === 'save' ? `Save disk${d.label ? ` ${d.label}` : ''}` : d.side ? `Disk ${d.disk} side ${d.side}` : `Disk ${d.diskNumber}`

/** Insert a disk of the running game. A disk that can be written is only taken out after a yes. */
export async function insertDisk(d: SessionDisk, current: SessionDisk | undefined) {
  if (current?.writable && current !== d && !window.confirm('A save disk is in the drive. Is the drive light off?')) return null
  return api.sessionDisk(d.diskNumber, !!current?.writable)
}

/** The disks of the game on the C64: choose one while the game keeps running. */
export function DiskBar({ big = false }: { big?: boolean }) {
  const { session, status } = useLive()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  if (!status?.connected || !session?.gameId || session.disks.length < 2) return null
  const current = session.disks.find((d) => d.diskNumber === session.currentDisk)
  const games = session.disks.filter((d) => d.role !== 'save')
  const at = current ? games.indexOf(current) : -1
  const go = async (d: SessionDisk | undefined) => {
    if (!d) return
    setBusy(true)
    try { if (await insertDisk(d, current)) toast(`${diskName(d)} is in the drive`, 'ok') } catch (e) { toast(errorMessage(e), 'error') } finally { setBusy(false) }
  }
  const size = big ? 'btn' : 'btn btn-sm'
  return (
    <div className="disk-bar" role="group" aria-label="Disks of this game">
      <button className={size} disabled={busy || at < 1} onClick={() => go(games[at - 1])}>◀ Previous disk</button>
      <div className="disk-pills">
        {session.disks.map((d) => (
          <button key={d.diskNumber} className={`pill ${d === current ? 'on' : ''}`} aria-pressed={d === current} disabled={busy} onClick={() => go(d)}>{diskName(d)}</button>))}
      </div>
      <button className={size} disabled={busy || at < 0 || at >= games.length - 1} onClick={() => go(games[at + 1])}>Next disk ▶</button>
      {!!session.missingDisks?.length && <span className="small error-text">Missing here: disk {session.missingDisks.join(', ')}</span>}
    </div>
  )
}

export interface AutoDisks { change: boolean; key: boolean }

/** "The game asks for disk 2": the suggestion, and the permission to do it by itself for this session. */
export function DiskQuestion({ seen, names, auto, setAuto, canAuto, onInsert, onClose }: {
  seen: Seen | null; names: (n: number) => string; auto: AutoDisks; setAuto: (a: AutoDisks) => void
  canAuto: boolean; onInsert: (n: number) => void; onClose: () => void
}) {
  if (!seen?.sure) return null
  const { answer, prompt } = seen
  return (
    <div className="banner" role="status">
      <strong>The game says: {prompt.line}</strong>
      {answer.ok ? <div className="row-actions">
        <button className="btn btn-primary btn-sm" onClick={() => onInsert(answer.number)}>Insert {names(answer.number)}</button>
        <button className="btn btn-sm btn-ghost" onClick={onClose}>Not now</button></div>
        : answer.why === 'save' ? <div className="row-actions">{answer.choices?.length ? answer.choices.map((n) => (
          <button key={n} className="btn btn-sm" onClick={() => onInsert(n)}>Insert {names(n)}</button>)) : <span>Make a save disk on the game's page, under Saves.</span>}</div>
          : <p>{answer.why === 'missing' ? "That disk isn't in your library." : answer.why === 'inserted' ? `That disk is in already.${prompt.key ? ` Press ${prompt.key}.` : ''}`
            : "It isn't clear which disk it means. Choose one above."}</p>}
      {answer.ok && canAuto && <div className="row-actions small">
        <label><input type="checkbox" checked={auto.change} onChange={(e) => setAuto({ change: e.target.checked, key: e.target.checked && auto.key })} /> Change disks by itself until this game ends</label>
        {auto.change && <label><input type="checkbox" checked={auto.key} onChange={(e) => setAuto({ ...auto, key: e.target.checked })} /> and press the key the screen names</label>}
      </div>}
    </div>
  )
}

/** Correct what the file names got wrong. Kept when the folder is scanned again. */
export function DiskEditor({ game, onSaved }: { game: Game; onSaved: (g: Game) => void }) {
  const toast = useToast()
  const disks = (game.media ?? []).filter((m) => ['d64', 'd71', 'd81', 'g64', 'g71'].includes(m.format))
  const [open, setOpen] = useState(false)
  if (disks.length < 2) return null
  const save = async (m: Media, change: { number?: number; label?: string; save?: boolean }) => {
    try {
      await patch(`/api/games/${game.id}/disks/${m.id}`, { number: Math.min(m.diskNumber, 60), label: m.label, save: m.info?.role === 'save', ...change })
      onSaved(await get<Game>(`/api/games/${game.id}`))
    } catch (e) { toast(errorMessage(e), 'error') }
  }
  const gaps = Array.from({ length: game.numDisks }, (_, i) => i + 1).filter((n) => !disks.some((d) => d.diskNumber === n && !d.missing && d.info?.role !== 'save'))
  return (
    <Card title={`Disks (${disks.length})`} actions={<button className="btn btn-sm" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Done' : 'Correct the order'}</button>}>
      {gaps.length > 0 && <p className="error-text">Missing: disk {gaps.join(', ')}. The game stops when it asks for it.</p>}
      <ul className="file-list">{disks.map((m) => (
        <li key={`${m.id}-${m.diskNumber}-${m.label}`}>
          {open && m.info?.role !== 'save' ? <input type="number" min={1} max={60} defaultValue={m.diskNumber} aria-label={`Number of ${m.label ?? m.path}`} style={{ width: '4.5rem' }}
            onBlur={(e) => { const n = Number(e.target.value); if (n >= 1 && n !== m.diskNumber) void save(m, { number: n }) }} />
            : <span className="tag">{m.info?.role === 'save' ? 'Save disk' : `Disk ${m.diskNumber}`}</span>}
          {open ? <input defaultValue={m.label ?? ''} maxLength={100} placeholder="Label, like Disk 1 Side B" aria-label="Label"
            onBlur={(e) => { if (e.target.value !== (m.label ?? '')) void save(m, { label: e.target.value }) }} /> : m.label && <span>{m.label}</span>}
          <span className="path">{m.path.split(/[\\/]/).pop()}</span>
          {m.missing && <span className="error-text small">The file is missing</span>}
          {open && <label className="small"><input type="checkbox" checked={m.info?.role === 'save'} onChange={(e) => save(m, { save: e.target.checked, number: 1 })} /> Save disk</label>}
        </li>))}</ul>
    </Card>
  )
}

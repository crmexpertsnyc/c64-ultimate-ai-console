import { useCallback, useEffect, useState } from 'react'
import { errorMessage, get } from '../services/api'
import { currentProfile } from '../services/profile'
import { vaultApi } from '../services/vaultApi'
import type { GameVault, Preview, Version } from '../services/vaultApi'
import type { Game } from '../shared/types'
import { BlankDisk } from './BlankDisk'
import type { Volume } from '../services/platformApi'
import { Card, Modal, formatBytes } from './common'
import { useToast } from './Toasts'

const DISKS = ['d64', 'd71', 'd81', 'g64']

/** Every save of this game that is kept: look first, put back, and go back if it was wrong. */
export function SavesCard({ game }: { game: Game }) {
  const toast = useToast()
  const [v, setV] = useState<GameVault | null>(null)
  const [volumes, setVolumes] = useState<Volume[]>([])
  const [look, setLook] = useState<Preview | null>(null)
  const [undo, setUndo] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [blank, setBlank] = useState(false)
  const load = useCallback(() => { vaultApi.game(game.id).then(setV).catch(() => setV(null)) }, [game.id])
  useEffect(() => { setUndo(null); load() }, [load])
  useEffect(() => { get<{ volumes: Volume[] }>('/api/machines').then((r) => setVolumes(r.volumes)).catch(() => {}) }, [])
  if (!v) return null
  const run = async (what: () => Promise<string>) => {
    setBusy(true)
    try { toast(await what(), 'ok'); load() } catch (e) { toast(errorMessage(e), 'error') } finally { setBusy(false) }
  }
  const restore = (x: Version) => run(async () => {
    const r = await vaultApi.restore(x.id)
    setLook(null)
    setUndo(r.kind === 'state' ? r.undo ?? null : null)
    return r.kind === 'disk' ? `The save disk is back as a new file: ${r.path}` : 'This save is in use now'
  })
  const rename = (x: Version) => {
    const name = window.prompt('A name for this save. Named saves are never removed by themselves.', x.label ?? '')
    if (name !== null) run(async () => { await vaultApi.rename(x.id, name.trim() || null); return 'Renamed' })
  }
  const target = volumes.find((x) => x.available && x.writable && (x.kind === 'ultimate' || x.kind === 'simulator'))
  const disk = (game.media ?? []).find((m) => DISKS.includes(m.format.toLowerCase()) && !m.missing)
  return (
    <Card title="Saves" actions={<span className="muted small">{v.versions.length ? `${v.versions.length} kept, ${formatBytes(v.bytes)}` : ''}</span>}>
      {undo && <div className="banner" role="status">The save you had before is kept too.{' '}
        <button className="btn btn-sm" disabled={busy} onClick={() => run(async () => { await vaultApi.restore(undo); setUndo(null); return 'You have your earlier save again' })}>Undo</button></div>}
      {v.versions.length === 0 ? <p className="muted">No saves are kept for this game yet.</p> : (
        <ul className="file-list">{v.versions.map((x) => (
          <li key={x.id}>
            {x.thumb && <img src={`${x.thumb}?profile=${currentProfile()}`} alt="" width={64} loading="lazy" />}
            <span><strong>{x.label || (x.kind === 'disk' ? 'Save disk' : x.made === 'auto' ? 'Saved by itself' : 'Saved by you')}</strong>{' '}
              {x.current && <span className="badge badge-ok">In use</span>}{x.conflict && <span className="badge badge-warn">From another computer</span>}
              {x.fits === false && <span className="badge badge-warn">Other files of this game</span>}</span>
            <span className="muted small">{new Date(x.at).toLocaleString()}{x.device ? `, ${x.device}` : ''}, {formatBytes(x.size)}</span>
            <button className="btn btn-sm" disabled={busy} onClick={() => vaultApi.preview(x.id).then(setLook).catch((e) => toast(errorMessage(e), 'error'))}>Look and restore</button>
            <button className="btn btn-sm btn-ghost" onClick={() => rename(x)}>Name</button>
          </li>))}</ul>)}
      {v.disks.length > 0 && <>
        <h3>Save disks on your C64</h3>
        <ul className="file-list">{v.disks.map((d) => (
          <li key={d.id}><span className="path">{d.path}</span><span className="muted small">{d.volume}</span>
            <button className="btn btn-sm" disabled={busy || !d.available} onClick={() => run(async () => { await vaultApi.keepDisk(game.id, d.id); return 'This disk is kept as a version' })}>Keep a version now</button></li>))}</ul></>}
      <div className="row-actions">
        <button className="btn btn-sm" disabled={!target} onClick={() => setBlank(true)}>Make a save disk</button>
        {disk && <button className="btn btn-sm" disabled={busy || !target} onClick={() => run(async () => {
          const r = await vaultApi.workingCopy(game.id, disk.id, target!.id, 'C64Console')
          return `A copy to play and save on: ${r.path}. The original stays as it is.`
        })}>Make a working copy of the disk</button>}
        {!target && <span className="muted small">{volumes.some((x) => x.available && (x.kind === 'ultimate' || x.kind === 'simulator'))
          ? 'Writing to your C64 is off. Turn it on in Settings to make disks.' : "Your C64's storage is not reachable now."}</span>}
      </div>
      <details><summary>How this game can save</summary>
        <ul className="file-list">{v.kinds.map((k) => (
          <li key={k.kind}><span className={`badge badge-${k.kept ? 'ok' : 'idle'}`}>{k.kept ? 'Can be kept' : 'Not by the app'}</span><strong>{k.name}</strong><span>{k.text}</span></li>))}</ul></details>
      <BlankDisk open={blank} onClose={() => setBlank(false)} onDone={load} volumes={volumes} game={{ id: game.id, title: game.title }} />
      <Modal open={!!look} title="Put this save back?" onClose={() => setLook(null)} footer={look && <>
        <a className="btn" href={`/api/vault/versions/${look.version.id}/file?profile=${currentProfile()}`}>Download</a>
        <button className="btn btn-danger" disabled={busy} onClick={() => {
          if (window.confirm('Delete this version for good? This cannot be undone.')) run(async () => { await vaultApi.remove(look.version.id); setLook(null); return 'Deleted' })
        }}>Delete</button>
        <button className="btn btn-primary" disabled={busy || look.same || (look.fits === false && look.version.kind === 'state')} onClick={() => restore(look.version)}>
          {look.version.kind === 'disk' ? 'Restore as a new disk' : 'Use this save'}</button></>}>
        {look && <>
          {look.version.thumb && <img src={`${look.version.thumb}?profile=${currentProfile()}`} alt="The screen when this was saved" style={{ maxWidth: '100%' }} />}
          <p>{look.same ? 'This is the same as what you have now.' : look.text}</p>
          {!!look.back?.length && <p>Comes back: {look.back.join(', ')}</p>}
          {!!look.gone?.length && <p>Not on this version: {look.gone.join(', ')}</p>}
          {look.files && <pre className="c64-dir">{look.files.map((f) => `${String(f.blocks).padEnd(5)}"${f.name}"`.padEnd(24) + f.type).join('\n')}</pre>}
        </>}
      </Modal>
    </Card>
  )
}

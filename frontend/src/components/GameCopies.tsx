import { useCallback, useEffect, useState } from 'react'
import { errorMessage } from '../services/api'
import { platformApi } from '../services/platformApi'
import type { DrivePlan, Location, Volume } from '../services/platformApi'
import type { Game } from '../shared/types'
import { api } from '../services/api'
import { BlankDisk } from './BlankDisk'
import { Card } from './common'
import { CopyDialog } from './CopyDialog'
import { useToast } from './Toasts'

const ROLE = { copy: 'Copy', save: 'Save disk', blank: 'Blank disk' }

/** Where this game is besides the library, and the disks it saves on. */
export function GameCopies({ game }: { game: Game }) {
  const toast = useToast()
  const [locations, setLocations] = useState<Location[]>([])
  const [volumes, setVolumes] = useState<Volume[]>([])
  const [plan, setPlan] = useState<DrivePlan | null>(null)
  const [disk, setDisk] = useState(false)
  const [target, setTarget] = useState<Volume | null>(null)
  const load = useCallback(() => {
    platformApi.locations(game.id).then((r) => setLocations(r.locations)).catch(() => {})
    platformApi.machines().then((m) => setVolumes(m.volumes)).catch(() => {})
    platformApi.drivePlan(game.id).then(setPlan).catch(() => {})
  }, [game.id])
  useEffect(load, [load])
  const act = async (label: string, fn: () => Promise<unknown>) => {
    try { await fn(); toast(label, 'ok'); load() } catch (e) { toast(errorMessage(e), 'error') }
  }
  const targets = volumes.filter((v) => v.available && v.writable && v.kind !== 'local')
  if (!locations.length && !targets.length) return null
  return (
    <Card title="Copies and save disks" actions={<>
      {targets.map((v) => <button key={v.id} className="btn btn-sm" onClick={() => setTarget(v)}>Copy to {v.label}</button>)}
      {targets.some((v) => v.kind !== 'teensyrom') && <button className="btn btn-sm" onClick={() => setDisk(true)}>New save disk</button>}
    </>}>
      {!locations.length ? <p className="muted small">Only on this PC so far.</p> : (
        <ul className="file-list">{locations.map((l) => (
          <li key={l.id}>
            <span className="tag">{ROLE[l.role]}</span>
            <span className="path" title={`${l.volume}: ${l.path}`}>{l.path.split('/').pop()}</span>
            <span className="muted small">{l.volume}</span>
            <span className={`badge badge-${!l.available ? 'unknown' : l.verified === 'none' ? 'unverified' : 'supported'}`}>
              {!l.available ? 'Not connected' : l.verified === 'none' ? 'Not checked' : 'Checked'}</span>
            {l.available && l.kind === 'teensyrom' && l.role === 'copy' && (<>
              <button className="btn btn-sm" onClick={() => act('Started from the cartridge', () => platformApi.playCartridge(l.id))}>Start from cartridge</button>
              <button className="btn btn-sm" title="Makes the text for an NFC card. The cards are on the Files page."
                onClick={() => act('Card added. Print it from the Files page.', () => platformApi.addCard(l.id, game.title))}>Add NFC card</button></>)}
            {l.available && l.kind !== 'teensyrom' && /\.(d64|d71|d81)$/i.test(l.path) && ['a', 'b'].map((d) => (
              <button key={d} className="btn btn-sm" title={l.role === 'copy' ? 'Read-only' : 'Writable'}
                onClick={() => act(`In drive ${d.toUpperCase()}`, () => platformApi.mount(l.id, d))}>Insert in {d.toUpperCase()}</button>))}
          </li>))}
        </ul>)}
      {plan && (plan.disks > 1 || plan.choices.some((c) => c.kind === 'save')) && (
        <div className="row-actions">
          <label>Drive B <select value={plan.driveB ? `${plan.driveB.kind}:${plan.driveB.id}` : ''} onChange={(e) => {
            const [kind, id] = e.target.value.split(':')
            act('Remembered', async () => setPlan(await platformApi.chooseDriveB(game.id, kind ? { kind, id: Number(id) } : null)))
          }}><option value="">Nothing</option>{plan.choices.map((c) => <option key={c.kind + c.id} value={`${c.kind}:${c.id}`}>{c.label}{c.kind === 'save' ? ' (save disk)' : ''}</option>)}</select></label>
          <button className="btn btn-sm" disabled={!plan.ready} onClick={() => act('In drive B', () => platformApi.insertDriveB(game.id))}>Insert in B</button>
          <button className="btn btn-sm" disabled={!plan.ready} onClick={() => act('Loading', async () => { await platformApi.insertDriveB(game.id); await api.play(game.id) })}>Play with this</button>
          {plan.problems.map((p) => <span key={p} className="muted small">{p}</span>)}
        </div>)}
      <BlankDisk open={disk} onClose={() => setDisk(false)} onDone={load} volumes={volumes} game={game} />
      {target && <CopyDialog body={{ volumeId: target.id, folder: target.folders[0] ?? '', gameIds: [game.id] }} play={game} kind={target.kind} onClose={() => setTarget(null)} onStarted={load} />}
    </Card>
  )
}

import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../services/api'
import { platformApi } from '../services/platformApi'
import type { DrivePlan, Location, Volume } from '../services/platformApi'
import { stick } from '../services/stick'
import type { StickTitle } from '../services/stick'
import { matchText } from '../services/places'
import type { PlaceName } from '../services/places'
import type { Game } from '../shared/types'
import { api } from '../services/api'
import { BlankDisk } from './BlankDisk'
import { Card } from './common'
import { CopyDialog } from './CopyDialog'
import { PlaceLabel } from './Places'
import { useToast } from './Toasts'

const placeOf = (kind: string): PlaceName | null => (kind === 'teensyrom' ? 'teensyrom' : kind === 'local' ? null : 'c64')
/** What is known about a copy, in plain words. */
const compared = (l: Location) => (l.role !== 'copy' ? (l.verified === 'none' ? 'Not checked' : 'Checked')
  : l.verified === 'hash' ? 'Compared: identical' : l.verified === 'size' ? 'Same size' : 'Not compared')

const ROLE = { copy: 'Copy', save: 'Save disk', blank: 'Blank disk' }

/** Every known copy of this game with its place, and the disks it saves on. */
export function GameCopies({ game, onChange }: { game: Game; onChange?: () => void }) {
  const toast = useToast()
  const [locations, setLocations] = useState<Location[]>([])
  const [volumes, setVolumes] = useState<Volume[]>([])
  const [plan, setPlan] = useState<DrivePlan | null>(null)
  const [disk, setDisk] = useState(false)
  const [target, setTarget] = useState<Volume | null>(null)
  const changed = useRef(onChange)
  useEffect(() => { changed.current = onChange })
  const [seen, setSeen] = useState<StickTitle[]>([])
  const load = useCallback(() => {
    stick.titles({ gameId: game.id }).then((r) => setSeen(r.items.filter((t) => t.match !== 'same'))).catch(() => {})
    // The devices first: looking at them is what tells which copies are connected.
    platformApi.machines().then((m) => setVolumes(m.volumes)).catch(() => {}).finally(() => {
      platformApi.locations(game.id).then((r) => setLocations(r.locations)).catch(() => {})
      changed.current?.()
    })
    platformApi.drivePlan(game.id).then(setPlan).catch(() => {})
  }, [game.id])
  useEffect(load, [load])
  const act = async (label: string, fn: () => Promise<unknown>) => {
    try { await fn(); toast(label, 'ok'); load() } catch (e) { toast(errorMessage(e), 'error') }
  }
  const targets = volumes.filter((v) => v.available && v.writable && v.kind !== 'local')
  const files = (game.media ?? []).filter((m) => !m.missing)
  const gone = new Set((game.media ?? []).filter((m) => m.missing).map((m) => m.id))
  return (
    <Card title="Where this game is" actions={<>
      {targets.map((v) => <button key={v.id} className="btn btn-sm" onClick={() => setTarget(v)}>Copy to {v.label}</button>)}
      {targets.some((v) => v.kind !== 'teensyrom') && <button className="btn btn-sm" onClick={() => setDisk(true)}>New save disk</button>}
    </>}>
        <ul className="file-list">
          {files.map((m) => (
            <li key={`m${m.id}`}><PlaceLabel place="app" />
              <span className="path" title={m.path}>{m.path.split(/[\\/]/).pop()}</span>
              <span className="muted small">This PC</span></li>))}
          {!files.length && <li><PlaceLabel place="nowhere" text="Not in my app" />
            <span className="muted small">The file is gone from this PC, so this app can't start the game.</span></li>}
          {locations.map((l) => (
          <li key={l.id}>
            {placeOf(l.kind) ? <PlaceLabel place={placeOf(l.kind)!} away={!l.available} /> : <span className="tag">On this PC</span>}
            {l.role !== 'copy' && <span className="tag">{ROLE[l.role]}</span>}
            <span className="path" title={`${l.volume}: ${l.path}`}>{l.path.split('/').pop()}</span>
            <span className="muted small">{l.volume}{l.lastSeen && `, last checked ${new Date(l.lastSeen).toLocaleDateString()}`}</span>
            <span className={`badge badge-${!l.available ? 'unknown' : l.verified === 'none' ? 'unverified' : 'supported'}`}>
              {!l.available ? 'Not connected' : compared(l)}</span>
            {l.available && l.role === 'copy' && l.mediaId !== null && gone.has(l.mediaId) && (
              <button className="btn btn-sm btn-primary" title="Reads this copy and compares it. Nothing changes where the copy is."
                onClick={() => (l.kind !== 'teensyrom' || window.confirm('Reading a TeensyROM can reset the C64 and stop what is running. Read this copy now?'))
                  && act('Back in your app', () => platformApi.restore(l.id, l.kind === 'teensyrom'))}>Add back to my app</button>)}
            {l.available && l.kind === 'teensyrom' && l.role === 'copy' && (<>
              <button className="btn btn-sm" onClick={() => act('Started from the cartridge', () => platformApi.playCartridge(l.id))}>Start from cartridge</button>
              <button className="btn btn-sm" title="Makes the text for an NFC card. The cards are on the Files page."
                onClick={() => act('Card added. Print it from the Files page.', () => platformApi.addCard(l.id, game.title))}>Add NFC card</button></>)}
            {l.available && l.kind !== 'teensyrom' && /\.(d64|d71|d81)$/i.test(l.path) && ['a', 'b'].map((d) => (
              <button key={d} className="btn btn-sm" title={l.role === 'copy' ? 'Read-only' : 'Writable'}
                onClick={() => act(`In drive ${d.toUpperCase()}`, () => platformApi.mount(l.id, d))}>Insert in {d.toUpperCase()}</button>))}
          </li>))}
          {seen.map((t) => (
            <li key={`s${t.id}`}><PlaceLabel place={t.place} away={!t.connected} text={matchText(t.place, t.match === 'likely' ? 'likely' : 'version')} />
              <span className="path" title={t.files.join('\n')}>{t.files.join(', ')}</span>
              <span className="muted small">{t.volume}</span>
              <span className="badge badge-unknown">{t.match === 'likely' ? 'Not compared' : 'Same title, other file'}</span></li>))}
        </ul>
        {seen.some((t) => t.match === 'likely') && <p className="muted small"><Link to="/stick">Compare it on the list of that storage</Link> to be sure.</p>}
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

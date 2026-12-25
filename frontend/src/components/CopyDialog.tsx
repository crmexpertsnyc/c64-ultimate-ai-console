import { useEffect, useState } from 'react'
import { api, errorMessage } from '../services/api'
import { RESET_OK, needsReset, platformApi } from '../services/platformApi'
import type { CopyBody, CopyPlan, SyncBody } from '../services/platformApi'
import { Modal, Spinner, formatBytes } from './common'
import { useToast } from './Toasts'

const STATE = { new: ['supported', 'New'], check: ['unknown', 'Compare'], conflict: ['unverified', 'Name taken'], unsupported: ['unsupported', 'Skipped'] } as const

/** Waits for the copy and starts the game: from the cartridge when it went there, else the usual way. */
async function playWhenCopied(job: number, game: { id: number; title: string }, cartridge: boolean) {
  for (let i = 0; i < 600; i++) {
    const t = await platformApi.transfer(job)
    if (t.state === 'completed') {
      if (cartridge) {
        const there = (await platformApi.locations(game.id)).locations.find((l) => l.kind === 'teensyrom' && l.role === 'copy')
        if (!there) throw new Error('The copy was not found on the cartridge')
        await platformApi.playCartridge(there.id)
      } else await api.play(game.id)
      return `Starting ${game.title}`
    }
    if (t.state !== 'queued' && t.state !== 'running') throw new Error('Not started: the copy did not finish. See Transfers on the Files page.')
    await new Promise((r) => setTimeout(r, 1000))
  }
  throw new Error('Not started: the copy takes too long')
}

/** What a copy (or a sync) will do, file by file, before anything happens. */
export function CopyDialog({ body, sync, onClose, onStarted, play, kind }: {
  play?: { id: number; title: string }; kind?: string | null; body?: CopyBody; sync?: SyncBody; onClose: () => void; onStarted: () => void }) {
  const toast = useToast()
  const [plan, setPlan] = useState<CopyPlan | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [rename, setRename] = useState(false)
  const [interrupt, setInterrupt] = useState(false)
  const [playAfter, setPlayAfter] = useState(false)
  const [busy, setBusy] = useState(false)
  const [ask, setAsk] = useState(false)       // reading the folders there needs the person's word first
  const key = JSON.stringify(body ?? sync)
  useEffect(() => {
    let live = true
    const p = { ...JSON.parse(key), allowInterrupt: interrupt }
    ;(sync ? platformApi.syncPlan(p) : platformApi.planCopy(p)).then((r) => live && setPlan(r))
      .catch((e) => live && (needsReset(e) ? setAsk(true) : setProblem(errorMessage(e))))
    return () => { live = false }
  }, [key, sync, interrupt])
  const conflicts = plan?.items.filter((i) => i.state === 'conflict').length ?? 0
  const count = (plan?.files ?? 0) + (rename && !sync ? conflicts : 0)
  const start = async () => {
    setBusy(true)
    try {
      if (sync) await platformApi.sync({ ...sync, allowInterrupt: interrupt })
      else {
        const job = await platformApi.copy({ ...body!, rename, allowInterrupt: interrupt })
        if (play && playAfter) playWhenCopied(job.id, play, kind === 'teensyrom').then((m) => toast(m, 'ok')).catch((e) => toast(errorMessage(e), 'error'))
      }
      toast('Copying. You can follow it under Transfers on the Files page.', 'ok')
      onStarted(); onClose()
    } catch (e) { setProblem(errorMessage(e)) } finally { setBusy(false) }
  }
  return (
    <Modal open title={plan ? `Copy to ${plan.volume}` : 'Copy'} onClose={onClose} footer={
      <button className="btn btn-primary" disabled={busy || !plan || !!plan.blocked || !count || (plan.interrupts && !interrupt)} onClick={start}>
        {count === 1 ? 'Copy 1 file' : `Copy ${count} files`}</button>}>
      {problem && <div className="banner banner-bad" role="alert">{problem}</div>}
      {!plan && !problem && (!ask || interrupt) && <Spinner />}
      {ask && !plan && <p>To see what is there already, the app has to read the TeensyROM first.</p>}
      {plan && <>
        {plan.blocked && <div className="banner banner-warn">{plan.blocked}</div>}
        <p>To “{plan.folder || '/'}”, {formatBytes(plan.bytes)}.{plan.already ? ` ${plan.already} already there.` : ''}{plan.later ? ` ${plan.later} more after this round.` : ''} Every copy is read back and compared. Nothing is replaced or deleted.</p>
        <ul className="pane-list">{plan.items.map((i) => (
          <li key={i.path + i.name}>
            <span className={`badge badge-${STATE[i.state][0]}`}>{STATE[i.state][1]}</span>
            <span className="grow" title={i.note ?? i.path}>{i.path}{i.note && <span className="muted small"><br />{i.note}{i.suggested && rename ? ` Saved as ${i.suggested}.` : ''}</span>}</span>
            <span className="muted small">{formatBytes(i.size)}</span>
          </li>))}
          {!plan.items.length && <li className="muted">Nothing to copy.</li>}
        </ul>
        {conflicts > 0 && !sync && <label className="toggle"><input type="checkbox" checked={rename} onChange={(e) => setRename(e.target.checked)} /> Copy files with a taken name under a new name</label>}
        {play && !plan.blocked && <label className="toggle"><input type="checkbox" checked={playAfter} onChange={(e) => setPlayAfter(e.target.checked)} /> Play it when it is copied</label>}
      </>}
      {(ask || plan?.interrupts) && <label className="toggle"><input type="checkbox" checked={interrupt} onChange={(e) => setInterrupt(e.target.checked)} /> {RESET_OK}</label>}
    </Modal>
  )
}

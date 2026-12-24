import { useEffect, useState } from 'react'
import { errorMessage } from '../services/api'
import { platformApi } from '../services/platformApi'
import type { DiskPlan, Volume } from '../services/platformApi'
import { Modal, formatBytes } from './common'
import { useToast } from './Toasts'

/** New blank disk, or a save disk for one game. Two steps: details, then a check that shows exactly what will be made. */
export function BlankDisk({ open, onClose, onDone, volumes, game }: {
  open: boolean; onClose: () => void; onDone: () => void; volumes: Volume[]; game?: { id: number; title: string } | null
}) {
  const toast = useToast()
  const usable = volumes.filter((v) => v.available && v.writable && (v.kind === 'ultimate' || v.kind === 'simulator'))
  const [volumeId, setVolumeId] = useState<number | null>(null)
  const [folder, setFolder] = useState('')
  const [name, setName] = useState('')
  const [format, setFormat] = useState('d64')
  const [tracks, setTracks] = useState(35)
  const [label, setLabel] = useState('')
  const [plan, setPlan] = useState<DiskPlan | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const vol = usable.find((v) => v.id === volumeId) ?? usable[0]
  useEffect(() => {
    if (!open) return
    setPlan(null); setProblem(null)
    setName(game ? `${game.title.replace(/[^\w -]+/g, '').slice(0, 40).trim()} save` : '')
    setLabel(game ? 'SAVES' : '')
  }, [open, game])
  const act = async (fn: () => Promise<void>) => {
    setBusy(true); setProblem(null)
    try { await fn() } catch (e) { setProblem(errorMessage(e)); setPlan(null) } finally { setBusy(false) }
  }
  const check = () => act(async () => {
    const sized = format === 'd64' || format === 'dnp'
    setPlan(await platformApi.planDisk({ volumeId: vol!.id, folder: folder || vol!.folders[0], name: name.trim(), format,
      tracks: sized ? tracks : undefined, label: label || undefined, gameId: game?.id }))
  })
  const create = () => act(async () => {
    const r = await platformApi.createDisk(plan!.plan)
    toast(r.note ?? `Disk created: ${r.path}`, 'ok')
    onDone(); onClose()
  })
  return (
    <Modal open={open} title={game ? `Save disk for ${game.title}` : 'New blank disk'} onClose={onClose} footer={plan
      ? <><button className="btn" onClick={() => setPlan(null)}>Back</button><button className="btn btn-primary" disabled={busy} onClick={create}>Create disk</button></>
      : <button className="btn btn-primary" disabled={busy || !vol || !name.trim()} onClick={check}>Check</button>}>
      {!usable.length && <div className="banner banner-warn">There is no storage in the C64 the console may write to. Connect a USB stick and allow writing under Storage settings.</div>}
      {problem && <div className="banner banner-bad" role="alert">{problem}</div>}
      {plan ? (
        <dl className="kv">
          <dt>Where</dt><dd>{plan.volume}</dd><dt>File</dt><dd>{plan.path}</dd>
          <dt>Kind</dt><dd>{plan.format.toUpperCase()}{plan.tracks ? `, ${plan.tracks} tracks` : ''}, {formatBytes(plan.bytes)}</dd>
          {plan.game && <><dt>For</dt><dd>{plan.game}. Only your profile sees it.</dd></>}
          <dt>Note</dt><dd>No file has this name now. The game itself must be able to save to disk.</dd>
        </dl>
      ) : (
        <>
          <label className="field"><span>Storage</span>
            <select value={vol?.id ?? ''} onChange={(e) => { setVolumeId(Number(e.target.value)); setFolder('') }}>
              {usable.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}</select></label>
          <label className="field"><span>Folder</span>
            <input value={folder} placeholder={vol?.folders[0]} onChange={(e) => setFolder(e.target.value)} /></label>
          <label className="field"><span>File name</span><input value={name} maxLength={100} onChange={(e) => setName(e.target.value)} /></label>
          <label className="field"><span>Kind</span>
            <select value={format} onChange={(e) => { setFormat(e.target.value); setTracks(e.target.value === 'dnp' ? 16 : 35) }}>
              <option value="d64">D64 (1541, 170 KB)</option><option value="d71">D71 (1571, 340 KB)</option>
              <option value="d81">D81 (1581, 800 KB)</option>{!game && <option value="dnp">DNP (hard disk partition, can't be inserted in a drive)</option>}
            </select></label>
          {(format === 'd64' || format === 'dnp') && (
            <label className="field"><span>Tracks ({format === 'd64' ? '35 to 41; 35 works everywhere' : '1 to 255, 64 KB each'})</span>
              <input type="number" min={format === 'd64' ? 35 : 1} max={format === 'd64' ? 41 : 255} value={tracks} onChange={(e) => setTracks(Number(e.target.value))} /></label>)}
          <label className="field"><span>Disk name (optional)</span><input value={label} maxLength={16} onChange={(e) => setLabel(e.target.value)} /></label>
        </>
      )}
    </Modal>
  )
}

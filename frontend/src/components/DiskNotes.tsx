import { useState } from 'react'
import { errorMessage } from '../services/api'
import { preserveApi } from '../services/preserveApi'
import type { BadSector, DiskNote } from '../services/preserveApi'
import { useToast } from './Toasts'

export function BadList({ bad }: { bad: BadSector[] }) {
  if (!bad.length) return null
  return <details><summary className="small">{bad.length} bad {bad.length === 1 ? 'sector' : 'sectors'}</summary>
    <ul className="problems small">{bad.slice(0, 200).map((b) => <li key={`${b.track}/${b.sector}`}>Track {b.track}, sector {b.sector}: {b.why}</li>)}</ul></details>
}

/** Label, date, notes and a photo of one disk. They belong to the content, so they stay when the file moves. */
export function DiskNotes({ mediaId, note, onSaved }: { mediaId?: number; note: DiskNote | null; onSaved: () => void }) {
  const toast = useToast()
  const [d, setD] = useState({ label: note?.label ?? '', dated: note?.dated ?? '', note: note?.note ?? '' })
  const [stamp, setStamp] = useState(0)
  const save = () => preserveApi.note({ mediaId: note ? undefined : mediaId, noteId: note?.id, ...d })
  const run = async (fn: () => Promise<unknown>, ok: string) => { try { await fn(); toast(ok, 'ok'); setStamp((s) => s + 1); onSaved() } catch (e) { toast(errorMessage(e), 'error') } }
  return (
    <div className="disk-notes">
      {note?.photo && <a href={`/api/archive/${note.id}/photo`} target="_blank" rel="noreferrer"><img src={`/api/archive/${note.id}/photo?v=${stamp}`} alt={`Photo of ${note.label ?? note.name}`} width={160} loading="lazy" /></a>}
      <label className="field"><span>Text on the label</span><input value={d.label} maxLength={200} onChange={(e) => setD({ ...d, label: e.target.value })} /></label>
      <label className="field"><span>Date on the disk</span><input value={d.dated} maxLength={40} placeholder="1987" onChange={(e) => setD({ ...d, dated: e.target.value })} /></label>
      <label className="field"><span>Notes</span><textarea rows={2} value={d.note} maxLength={4000} onChange={(e) => setD({ ...d, note: e.target.value })} /></label>
      <div className="row-actions"><button className="btn btn-sm" onClick={() => run(save, 'Saved')}>Save notes</button>
        <label className="btn btn-sm btn-ghost">{note?.photo ? 'Other photo' : 'Add a photo'}<input type="file" accept="image/jpeg,image/png" hidden onChange={(e) => {
          const f = e.target.files?.[0]; e.target.value = ''
          if (f) run(async () => preserveApi.photo((note ?? await save()).id, f), 'Photo added')
        }} /></label></div>
    </div>)
}

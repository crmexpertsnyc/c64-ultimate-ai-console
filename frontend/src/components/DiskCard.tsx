import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { errorMessage } from '../services/api'
import { platformApi } from '../services/platformApi'
import { preserveApi } from '../services/preserveApi'
import type { DiskLook, Listing } from '../services/preserveApi'
import type { Game } from '../shared/types'
import { Card, Modal, Spinner } from './common'
import { BadList, DiskNotes } from './DiskNotes'
import { useToast } from './Toasts'

const FORMATS = ['d64', 'd71', 'd81', 'g64', 't64']

/** What is on a disk of this game: its files, bad sectors, BASIC programs as text, and your notes. */
export function DiskCard({ game }: { game: Game }) {
  const toast = useToast()
  const navigate = useNavigate()
  const disks = (game.media ?? []).filter((m) => FORMATS.includes(m.format.toLowerCase()) && !m.missing && m.storage === 'local')
  const [id, setId] = useState<number | null>(null)
  const [look, setLook] = useState<DiskLook | null>(null)
  const [text, setText] = useState<Listing | null>(null)
  const load = useCallback((m: number) => { preserveApi.look(m).then(setLook).catch((e) => { toast(errorMessage(e), 'error'); setId(null) }) }, [toast])
  useEffect(() => { setId(null); setLook(null) }, [game.id])
  useEffect(() => { if (id !== null) { setLook(null); load(id) } }, [id, load])
  if (!disks.length) return null
  return (
    <Card title="Look inside" actions={<div className="row-actions">{disks.map((m) => (
      <button key={m.id} className={`btn btn-sm ${id === m.id ? 'btn-primary' : ''}`} aria-expanded={id === m.id} onClick={() => setId(id === m.id ? null : m.id)}>
        {m.label || (disks.length > 1 ? `Disk ${m.diskNumber}` : m.format.toLowerCase() === 't64' ? 'Open the tape' : 'Open the disk')}</button>))}</div>}>
      {id === null ? <p className="muted small">See the files, bad spots and BASIC programs on it, and keep notes and a photo.</p> : !look ? <Spinner /> : <>
        {look.kind && <p className="small"><strong>{look.kind.name}.</strong> {look.kind.about} {look.kind.use}</p>}
        {look.damage && (look.damage.bad.length > 0 || look.damage.missing > 0) && <div className="banner banner-warn">
          {look.damage.missing > 0 && `${look.damage.missing} sectors are missing from this file. `}
          {look.damage.bad.length > 0 && 'The program that read this disk could not read some sectors. '}Some games do this on purpose as copy protection.</div>}
        {look.damage && <BadList bad={look.damage.bad} />}
        {look.files.length > 0 && <ul className="file-list">{look.files.map((f) => (
          <li key={f.index}><span className="path">{f.name || '(no name)'}</span><span className="muted small">{f.type}, {f.blocks} blocks</span>
            {f.damaged && <span className="badge badge-warn">Has a bad sector</span>}
            {f.basic && <button className="btn btn-sm btn-ghost" onClick={() => preserveApi.listing(look.mediaId, f.index).then(setText).catch((e) => toast(errorMessage(e), 'error'))}>Show as text</button>}</li>))}</ul>}
        <DiskNotes key={`${look.mediaId}-${look.note?.id ?? 0}`} mediaId={look.mediaId} note={look.note} onSaved={() => load(look.mediaId)} /></>}
      <Modal open={!!text} title={text?.name ?? ''} onClose={() => setText(null)} footer={<><button className="btn" onClick={() => setText(null)}>Close</button>
        <button className="btn btn-primary" onClick={async () => { try { await platformApi.createProject(text!.name, 'basic-v2', text!.source); navigate('/studio'); toast('It is in your projects. The disk is not changed.', 'ok') } catch (e) { toast(errorMessage(e), 'error') } }}>Open in AI Studio</button></>}>
        {text && <>{text.machineCode > 0 && <p className="small muted">After these lines the file holds {text.machineCode} bytes of machine code, which is not shown.</p>}
          {!text.exact && !text.machineCode && <p className="small muted">This text comes close, but does not give exactly the same file.</p>}
          <pre className="code-sample">{text.source}</pre></>}</Modal>
    </Card>)
}

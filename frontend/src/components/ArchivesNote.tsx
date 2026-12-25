import { useEffect, useState } from 'react'
import { errorMessage } from '../services/api'
import { releases } from '../services/releases'
import type { ArchiveState } from '../services/releases'
import { useToast } from './Toasts'

/** ZIP files a scan found: they are only opened when asked, and copies go to the app's own folder. */
export function ArchivesNote({ running }: { running?: boolean }) {
  const toast = useToast()
  const [s, setS] = useState<ArchiveState | null>(null)
  useEffect(() => { if (!running) releases.archives().then(setS).catch(() => {}) }, [running])
  useEffect(() => {
    if (!s?.running) return
    const t = window.setInterval(() => releases.archives().then(setS).catch(() => {}), 1500)
    return () => window.clearInterval(t)
  }, [s?.running])
  if (!s || (!s.running && !s.waiting && !s.done)) return null
  return (
    <div className="small" role="status">
      {s.running ? `Adding ZIP files: ${s.done} of ${s.waiting}…` : s.waiting > 0 ? <>
        {s.waiting} ZIP {s.waiting === 1 ? 'file' : 'files'} in your folders can be added too. Your files stay as they are.{' '}
        <button className="btn btn-sm" onClick={() => releases.addArchives().then(setS).catch((e) => toast(errorMessage(e), 'error'))}>Add them</button></>
        : `${s.added} of ${s.done} ZIP files added.`}
      {s.problems.length > 0 && <details><summary>{s.problems.length} not added</summary>
        <ul>{s.problems.map((p) => <li key={p.file}>{p.file}: {p.why}</li>)}</ul></details>}
    </div>
  )
}

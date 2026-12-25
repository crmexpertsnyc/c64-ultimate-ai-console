import { useCallback, useEffect, useState } from 'react'
import { errorMessage } from '../services/api'
import { syncText, vaultApi } from '../services/vaultApi'
import type { VaultOverview } from '../services/vaultApi'
import { Card, formatBytes } from './common'
import { useToast } from './Toasts'

/** All saves together: room used, the optional synced folder, saves of people who were removed. */
export function VaultSettings() {
  const toast = useToast()
  const [v, setV] = useState<VaultOverview | null>(null)
  const [folder, setFolder] = useState('')
  const [said, setSaid] = useState('')
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => { vaultApi.overview().then((r) => { setV(r); setFolder(r.sync.folder ?? '') }).catch(() => {}) }, [])
  useEffect(load, [load])
  if (!v) return null
  const run = async (what: () => Promise<string>) => {
    setBusy(true)
    try { setSaid(await what()); load() } catch (e) { toast(errorMessage(e), 'error') } finally { setBusy(false) }
  }
  return (
    <Card title="Saves">
      <p>{v.games.length ? `Saves of ${v.games.length} game${v.games.length === 1 ? '' : 's'} use ${formatBytes(v.bytes)}. ${formatBytes(v.free)} is free.` : 'No saves are kept yet.'}</p>
      {v.games.length > 0 && <details><summary>By game</summary><ul className="file-list">{v.games.map((g) => (
        <li key={g.gameId ?? g.title}><span>{g.title}</span><span className="muted small">{g.versions} kept, {formatBytes(g.bytes)}</span></li>))}</ul></details>}
      <h3>Also keep saves in a folder</h3>
      <p className="muted small">Off unless you choose a folder. Use one that Dropbox, OneDrive or Google Drive copies to your other computers. This app only writes to the
        folder; that program does the copying, and its company then has your saves. Only the saves of the person who is playing now go there.</p>
      <div className="row-actions">
        <input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="Full path of a folder that exists" aria-label="Folder for saves" style={{ flex: '1 1 16rem' }} />
        <button className="btn" disabled={busy || !folder.trim() || folder.trim() === v.sync.folder} onClick={() => run(async () => syncText(await vaultApi.setFolder(folder.trim())))}>Use this folder</button>
        {v.sync.folder && <>
          <button className="btn" disabled={busy} onClick={() => run(async () => syncText(await vaultApi.sync()))}>Compare now</button>
          <button className="btn btn-ghost" disabled={busy} onClick={() => run(async () => { await vaultApi.setFolder(null); return 'Off. What is in the folder stays there.' })}>Stop</button></>}
      </div>
      {said && <p role="status">{said}</p>}
      {v.sync.folder && !v.sync.there && <p className="error-text small">The folder is not there now. Saves wait and are copied when it is back.</p>}
      {v.sync.conflicts.length > 0 && <p className="small">Played on two computers: {v.sync.conflicts.map((c) => c.title).join(', ')}. Both saves are kept. Choose on the game's page, under Saves.</p>}
      {v.former.length > 0 && <>
        <h3>Saves of people who were removed</h3>
        <ul className="file-list">{v.former.map((f) => (
          <li key={f.id}><span>{f.name}</span><span className="muted small">{f.versions} kept</span>
            <button className="btn btn-sm" disabled={busy} onClick={() => run(async () => `${(await vaultApi.takeOver(f.id)).versions} saves are now yours. The ones you use don't change.`)}>Take over</button></li>))}</ul></>}
    </Card>
  )
}

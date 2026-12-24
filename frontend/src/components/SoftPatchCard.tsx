import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage } from '../services/api'
import type { SoftPatchCopy, SoftPatchStatus } from '../services/api'
import { Card, Spinner } from './common'

/**
 * 🧩 Try the unofficial Spiffy-style firmware from memory. The console downloads, checks and copies the file; the user
 * starts it on the C64, because the patch asks its question there and only the C64's own keyboard can answer.
 * Only the version that writes nothing is offered: the permanent one can leave a C64 that no longer starts.
 */
export function SoftPatchCard({ onClose }: { onClose: () => void }) {
  const [st, setSt] = useState<SoftPatchStatus | null>(null)
  const [copied, setCopied] = useState<SoftPatchCopy | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(() => api.softpatch().then(setSt).catch((e) => setError(errorMessage(e))), [])
  useEffect(() => { refresh() }, [refresh])
  // After the copy, watch for the C64 coming back with the patched firmware.
  const waiting = !!copied && !st?.running
  useEffect(() => {
    if (!waiting) return
    const t = window.setInterval(refresh, 5000)
    return () => window.clearInterval(t)
  }, [waiting, refresh])

  const copy = async () => {
    setBusy(true)
    setError(null)
    try { setCopied(await api.softpatchCopy()) } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }

  const project = <a href={st?.project ?? 'https://github.com/jusii/prkl_ultimate'} target="_blank" rel="noopener noreferrer">prkl ↗</a>
  return (
    <Card title="🧩 Spiffy features on firmware 1.2.1" className="softpatch"
      actions={<button className="btn btn-ghost" onClick={onClose}>Close</button>}>
      {!st && !error && <Spinner />}
      {st?.running ? (
        <p role="status">✅ <strong>Your C64 is running {st.running}.</strong> If you started it from this page, it is only in memory:
          switch the C64 off and on to go back to Commodore's firmware.</p>
      ) : st && !copied && (
        <>
          <p>{project} is an unofficial version of Spiffy: Assembly64 search, menu hotkeys and custom branding.
            This loads it into the C64's memory only. <strong>Switch the C64 off and on, and Commodore's firmware is back.</strong></p>
          <p className="muted small">Commodore doesn't support it, and you use it at your own risk. It was tested on the first C64 Ultimate
            hardware, not on newer machines that only take .cfw files. Don't use this if you installed MultiCore.</p>
          {st.reason
            ? <div className="banner banner-warn">{st.reason} <button className="link" onClick={refresh}>Check again</button></div>
            : <button className="btn btn-primary" onClick={copy} disabled={busy}>{busy ? 'Downloading and copying…' : 'Copy the patch to my C64'}</button>}
        </>
      )}
      {waiting && copied && (
        <>
          <p role="status">✅ <strong>{copied.file}</strong> passed its checksum and is on your C64. Nothing has been started yet.</p>
          <p>Now start it <strong>on the C64 itself</strong>, with its own keyboard. Save your game first: whatever is running will stop.</p>
          <ol>
            <li>Open the C64's menu and go to the file browser.</li>
            <li>Open the <strong>{copied.folder}</strong> folder and select <strong>{copied.file}</strong>.</li>
            <li>Press RETURN and choose <strong>Run Update</strong>.</li>
            <li>Check that the screen says <strong>“Loading to RAM only”</strong>, then answer <strong>Yes</strong> to “Kickstart {copied.version}?”.
              If it says “Programming FLASH!”, answer No.</li>
          </ol>
          <p className="muted small">The live picture stops while the C64 restarts. This card says so when the patch is running.
            Not what you want? Answer No, or switch the C64 off and on. The copied file also disappears when it is switched off.{' '}
            <a href={copied.notesUrl} target="_blank" rel="noopener noreferrer">What's in {copied.version} ↗</a></p>
        </>
      )}
      {error && <p className="error-text" role="alert">{error}</p>}
    </Card>
  )
}

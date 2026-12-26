import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, Empty, Spinner } from '../components/common'
import { useToast } from '../components/Toasts'
import { errorMessage } from '../services/api'
import { years } from '../services/years'
import type { YearStatus } from '../services/years'
import './years.css'

const many = (v: number, one: string) => `${v.toLocaleString()} ${one}${v === 1 ? '' : 's'}`

/** When games first came out. Suggestions only: a year changes when the person says so. */
export function YearsPage() {
  const toast = useToast()
  const [st, setSt] = useState<YearStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [flipped, setFlipped] = useState<Set<string>>(new Set())      // ticked although not sure, or the other way round
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => years.status().then((s) => { setSt(s); setError(null) }).catch((e) => setError(errorMessage(e))), [])
  useEffect(() => { void load() }, [load])
  const running = !!st?.job.running
  useEffect(() => {
    if (!running) return
    const t = window.setInterval(() => void load(), 1500)
    return () => window.clearInterval(t)
  }, [running, load])
  if (!st) return error ? <div className="page"><div className="page-head"><h1>Release years</h1></div><Card><p className="error-text">{error}</p></Card></div> : <Spinner />

  const go = (fn: Promise<YearStatus>) => fn.then(setSt).catch((e) => toast(errorMessage(e), 'error'))
  const rows = st.suggestions
  const on = rows.filter((r) => r.sure !== flipped.has(r.key))
  const flip = (k: string) => setFlipped((old) => { const x = new Set(old); if (!x.delete(k)) x.add(k); return x })
  const answer = async (keys: string[], accept: boolean) => {
    setBusy(true)
    try {
      const r = await years.answer(keys, accept)
      setSt(r)
      if (accept) toast(`${many(r.changed, 'year')} set`, 'ok')
    } catch (e) { toast(errorMessage(e), 'error') }
    setBusy(false)
  }
  return (
    <div className="page">
      <div className="page-head"><h1>Release years</h1></div>
      <Card title="When your games first came out">
        <p className="muted">The year in a file name or catalog is often that of a later version. This looks for the earliest release of each title
          in CSDb, through the online catalog. The titles are sent there to search for them. No year changes until you say so, and years you typed yourself are left alone.</p>
        <div className="row-actions">
          {running ? <>
            <progress max={st.job.total || 1} value={st.job.done} aria-label="Progress" />
            <span role="status">{st.job.done.toLocaleString()} of {many(st.job.total, 'title')}{st.job.current && ` · ${st.job.current}`}</span>
            <button className="btn btn-sm" onClick={() => go(years.cancel())}>Stop</button></>
            : <><button className={`btn ${st.toLookUp ? 'btn-primary' : ''}`} disabled={!st.ready || !st.toLookUp} onClick={() => go(years.lookUp())}>Look up {many(st.toLookUp, 'title')}</button>
              {!st.toLookUp && <span className="muted small">Every title has been looked up.</span>}</>}
        </div>
        {!st.ready && <p className="small">This needs the online catalog. <Link to="/catalog">Set it up at the bottom of Find games</Link>.</p>}
        {st.job.error && !running && <p className="error-text" role="alert">{st.job.error}</p>}
        {st.unknown > 0 && !running && <p className="muted small">For {many(st.unknown, 'title')} without a year, nothing was found. You can type it on the game's page.</p>}
      </Card>
      <Card title={rows.length ? `${many(rows.length, 'suggestion')}` : 'Suggestions'}>
        {!rows.length ? <Empty>{running ? 'Nothing yet.' : 'No suggestions.'}</Empty> : <>
          <ul className="years">{rows.map((r) => (
            <li key={r.key}>
              <label><input type="checkbox" checked={r.sure !== flipped.has(r.key)} disabled={busy} onChange={() => flip(r.key)} />
                <span><b>{r.title}</b>{r.where === 'stick' && <span className="muted small"> on your C64</span>}
                  <span className="muted small year-why">{r.sure ? `Earliest of ${many(r.releases, 'release')} found` : 'Please check: only one release says so'}</span></span></label>
              <span className="year-new">{r.year ? <><s className="muted">{r.year}</s> → </> : null}<b>{r.first}</b></span>
              <button className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Don't change ${r.title}`} onClick={() => answer([r.key], false)}>No</button>
            </li>))}
          </ul>
          <div className="row-actions"><button className="btn btn-primary" disabled={busy || !on.length} onClick={() => answer(on.map((r) => r.key), true)}>Use {many(on.length, 'year')}</button></div>
        </>}
      </Card>
    </div>
  )
}

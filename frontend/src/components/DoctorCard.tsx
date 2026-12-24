import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, errorMessage } from '../services/api'
import { STATE_BADGE, STATE_WORD, doctorApi, saveText } from '../services/doctorApi'
import type { Diagnosis } from '../services/doctorApi'
import { eventsApi } from '../services/eventsApi'
import type { FirmwareStatus } from '../services/eventsApi'
import type { Game } from '../shared/types'
import { Card } from './common'
import { useToast } from './Toasts'

/** Choose what you see, get what is known and one thing to try. Works without AI. */
export function DoctorCard() {
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const gameId = Number(params.get('game')) || null
  const [game, setGame] = useState<Game | null>(null)
  const [symptoms, setSymptoms] = useState<{ id: string; label: string }[]>([])
  const [d, setD] = useState<Diagnosis | null>(null)
  const [tried, setTried] = useState<string[]>([])
  const [solved, setSolved] = useState(false)
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<Game[]>([])
  useEffect(() => { doctorApi.symptoms().then(setSymptoms).catch(() => {}) }, [])
  useEffect(() => { setD(null); if (gameId) api.game(gameId).then(setGame).catch(() => setGame(null)); else setGame(null) }, [gameId])
  useEffect(() => {
    if (q.trim().length < 2) { setHits([]); return }
    const t = window.setTimeout(() => api.library({ q, limit: 6 }).then((r) => setHits(r.items)).catch(() => {}), 250)
    return () => window.clearTimeout(t)
  }, [q])
  const pick = (g: Game | null) => { setParams(g ? { game: String(g.id) } : {}); setQ('') }
  const ask = async (symptom: string, done: string[]) => {
    try { setD(await doctorApi.diagnose(symptom, gameId, done)); setTried(done); setSolved(false) } catch (e) { toast(errorMessage(e), 'error') }
  }
  return (
    <Card title="Game Doctor" actions={<button className="btn btn-sm btn-ghost" onClick={() => doctorApi.report(gameId)
      .then((r) => saveText('retropilot-report.json', JSON.stringify(r, null, 2))).catch((e) => toast(errorMessage(e), 'error'))}>Download report</button>}>
      <div className="row-actions">
        {game ? <><span>Game: <strong>{game.title}</strong></span><button className="btn btn-sm btn-ghost" onClick={() => pick(null)}>Other game</button></>
          : <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Which game? (optional)" aria-label="Which game" />}
        {!game && hits.map((g) => <button key={g.id} className="chip" onClick={() => pick(g)}>{g.title}</button>)}
      </div>
      <p>What happens?</p>
      <div className="chips">{symptoms.map((s) => (
        <button key={s.id} className={`chip ${d?.symptom === s.id ? 'on' : ''}`} aria-pressed={d?.symptom === s.id} onClick={() => ask(s.id, [])}>{s.label}</button>))}</div>
      {d && (
        <div role="status">
          {solved ? <p><strong>Good.</strong> If it was the game, choose It worked on its page, so the app remembers how your C64 was set.</p>
            : d.next ? <div className="banner"><p><strong>Try this: </strong>{d.next.text}</p><p className="muted small">To go back: {d.next.undo}</p>
              <div className="row-actions"><button className="btn btn-primary" onClick={() => setSolved(true)}>That fixed it</button>
                <button className="btn" onClick={() => ask(d.symptom, [...tried, d.next!.id])}>Still wrong</button></div></div>
              : <p><strong>Nothing more to try from here.</strong> {d.escalate}</p>}
          <h3>What is known</h3>
          <ul className="file-list">{d.facts.map((f, i) => (
            <li key={i}><span className={`badge badge-${STATE_BADGE[f.state]}`}>{STATE_WORD[f.state]}</span><span>{f.text}</span></li>))}</ul>
          <p className="muted small">{{ high: 'The cause is probably the first problem in this list.', medium: 'There is a likely cause, but it is not certain.', low: 'No cause was found yet, so this goes step by step.' }[d.confidence]}</p>
        </div>)}
    </Card>
  )
}

/** Which firmware is there, which file its maker names, and what to do first. Nothing is downloaded or installed. */
export function FirmwareCard() {
  const toast = useToast()
  const [fw, setFw] = useState<FirmwareStatus | null>(null)
  useEffect(() => { eventsApi.firmware().then(setFw).catch(() => {}) }, [])
  if (!fw) return null
  const g = fw.guide
  return (
    <Card title="Firmware" actions={<button className="btn btn-sm" onClick={() => eventsApi.checkFirmware().then(setFw).catch((e) => toast(errorMessage(e), 'error'))}>Look for a newer one</button>}>
      <dl className="kv"><dt>On your C64</dt><dd>{fw.installed ?? 'Not known yet'}</dd>
        <dt>Newest official</dt><dd>{fw.latest ?? 'Not looked up yet'}{fw.checkedAt && ` (looked up ${new Date(fw.checkedAt).toLocaleDateString()})`}</dd>
        <dt>Source</dt><dd><a href={g.source} target="_blank" rel="noopener noreferrer">{fw.sourceLabel} ↗</a></dd></dl>
      {fw.error && <p className="error-text small">The last look-up failed. This is what was known before.</p>}
      <p>{g.reason}</p>
      {fw.newer && (<>
        {g.changes.map((c) => <div key={c.version}><h3>New in {c.version}</h3><ul>{c.changes.map((x) => <li key={x}>{x}</li>)}</ul>
          {c.warnings.map((x) => <p key={x} className="small">⚠ {x}</p>)}</div>)}
        <h3>Before you update</h3><ul>{g.backup.map((x) => <li key={x}>{x}</li>)}</ul>
        <h3>If something goes wrong</h3><p>{g.recovery}</p>
        <p className="muted small">{fw.note} The maker's page was read on {new Date(g.readOn).toLocaleDateString()}.</p></>)}
    </Card>
  )
}

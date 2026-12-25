import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useLive } from '../hooks/useLive'
import { api, errorMessage } from '../services/api'
import { communityApi } from '../services/communityApi'
import { STATE_BADGE, STATE_WORD, doctorApi, saveText } from '../services/doctorApi'
import type { Compat, Preflight } from '../services/doctorApi'
import type { Game } from '../shared/types'
import { Card, Modal } from './common'
import { useToast } from './Toasts'

const VERDICT = { unknown: ['unknown', 'Not tried yet'], worked: ['supported', 'Works'], failed: ['unsupported', "Doesn't work"], mixed: ['unverified', 'Sometimes works'] }

/** Will this file run here? What is known, what to set, and one button to look before starting. */
export function CompatCard({ game }: { game: Game }) {
  const toast = useToast()
  const navigate = useNavigate()
  const { status } = useLive()
  const [c, setC] = useState<Compat | null>(null)
  const [use, setUse] = useState<number>()
  const [check, setCheck] = useState<Preflight | null>(null)
  const [cfg, setCfg] = useState<{ name: string; text: string; diff: string[]; note: string } | null>(null)
  const [numbers, setNumbers] = useState('')
  const load = useCallback(() => {
    doctorApi.compat(game.id, use).then(setC).catch(() => setC(null))
    communityApi.numbers(game.id).then((n) => setNumbers(n.text)).catch(() => setNumbers(''))
  }, [game.id, use])
  useEffect(load, [load, status?.connected])
  useEffect(() => { setCheck(null); setUse(undefined) }, [game.id])
  const act = async (label: string, fn: () => Promise<unknown>) => {
    try { await fn(); toast(label, 'ok'); load() } catch (e) { toast(errorMessage(e), 'error') }
  }
  if (!c || game.category === 'music') return null
  const [badge, word] = VERDICT[c.verdict]
  return (
    <Card title="Will it run on my C64?" actions={<>
      <button className="btn btn-sm" onClick={() => doctorApi.preflight(game.id).then(setCheck).catch((e) => toast(errorMessage(e), 'error'))}>Check before playing</button>
      <Link className="btn btn-sm btn-ghost" to={`/troubleshooting?game=${game.id}`}>Fix a problem</Link>
    </>}>
      <p><span className={`badge badge-${badge}`}>{word}</span> {c.message}
        {c.otherVersions > 0 && ` ${c.otherVersions} other ${c.otherVersions === 1 ? 'version' : 'versions'} of it worked.`}</p>
      {numbers && <p className="small">{numbers} <Link to="/compatibility#shared">Share results</Link></p>}
      {check && (
        <div role="status">
          <p><strong>{check.message}</strong></p>
          <ul className="file-list">{check.checks.map((x) => (
            <li key={x.name}><span className={`badge badge-${STATE_BADGE[x.state]}`}>{STATE_WORD[x.state]}</span><span>{x.text}</span></li>))}</ul>
        </div>)}
      {c.needsChoice && (
        <div className="banner banner-warn"><p>Results differ. Choose which settings to look at:</p>
          <div className="row-actions">{c.options.map((o) => <button key={o.id} className="btn btn-sm" onClick={() => setUse(o.id)}>
            {Object.values(o.settings).flatMap((s) => Object.entries(s).map(([k, v]) => `${k}: ${v}`)).join(', ')}</button>)}</div></div>)}
      {!c.needsChoice && c.disagreement && <p className="muted small">Not everyone had the same result. The best evidence is used.</p>}
      {c.changes.length > 0 && (<>
        <div className="table-wrap"><table><thead><tr><th>Setting</th><th>Now</th><th>Better</th><th>Why</th><th>What can go wrong</th></tr></thead>
          <tbody>{c.changes.map((x) => <tr key={x.category + x.item}><td>{x.item}</td><td>{x.now}</td><td><strong>{x.recommended}</strong></td><td>{x.reason}</td><td>{x.risk}</td></tr>)}</tbody></table></div>
        <div className="row-actions">
          {c.liveChanges ? <button className="btn btn-primary" onClick={() => act('Settings changed. The game is starting.', async () => {
            await doctorApi.apply(game.id, use); await api.play(game.id); navigate('/stream')
          })}>Use these settings and play</button>
            : <span className="small">Change these by hand in the C64's menu. This app does not change them on a real C64, because it is not proven that they can be put back safely.</span>}
          <button className="btn btn-sm" onClick={() => doctorApi.cfg(game.id, '', use).then(setCfg).catch((e) => toast(errorMessage(e), 'error'))}>Settings file</button>
        </div></>)}
      {c.refused.map((x) => <p key={x.category + x.item} className="muted small">{x.item}: {x.reason}</p>)}
      <div className="row-actions">
        <span className="small">Played it?</span>
        <button className="btn btn-sm" disabled={!status?.connected || !c.canPlayAsIs} onClick={() => act('Thanks. Kept for this file.', () => doctorApi.result(game.id, true))}>It worked</button>
        <button className="btn btn-sm" disabled={!status?.connected || !c.canPlayAsIs} onClick={() => act('Kept for this file.', () => doctorApi.result(game.id, false))}>It didn't work</button>
      </div>
      {c.evidence.length > 0 && <details><summary>Where this comes from ({c.evidence.length})</summary>
        <ul className="file-list">{c.evidence.map((e) => (
          <li key={e.id}><span className="tag">{e.label}</span><span>{e.worked === null ? 'Settings only' : e.worked ? 'Worked' : "Didn't work"}</span>
            <span className="muted small">{[e.firmware && `firmware ${e.firmware}`, new Date(e.at).toLocaleDateString(), e.exact ? 'this exact file' : 'same title, file unknown', e.note, e.source !== 'you' && e.source].filter(Boolean).join(', ')}</span>
            {e.source === 'you' && <button className="btn btn-sm btn-ghost" onClick={() => act('Taken back', () => doctorApi.withdraw(e.id))}>Take back</button>}</li>))}</ul></details>}
      <Modal open={!!cfg} title={cfg?.name ?? ''} onClose={() => setCfg(null)}
        footer={<button className="btn btn-primary" onClick={() => { if (cfg) saveText(cfg.name, cfg.text) }}>Save to this computer</button>}>
        <p>{cfg?.note}</p><pre className="json">{cfg?.text}</pre>
        <label className="field"><span>Compare with a .cfg your C64 saved</span><input type="file" accept=".cfg" onChange={async (e) => {
          const f = e.target.files?.[0]
          if (f) doctorApi.cfg(game.id, await f.text(), use).then(setCfg).catch((x) => toast(errorMessage(x), 'error'))
        }} /></label>
        {!!cfg?.diff.length && <pre className="json">{cfg.diff.join('\n')}</pre>}
      </Modal>
    </Card>
  )
}

/** Shown on every page while settings of a game are still changed, also after an interruption or a restart. */
export function SettingsBanner() {
  const toast = useToast()
  const { session, status } = useLive()
  const [s, setS] = useState<Awaited<ReturnType<typeof doctorApi.session>>['session']>(null)
  const load = useCallback(() => { doctorApi.session().then((r) => setS(r.session)).catch(() => {}) }, [])
  useEffect(load, [load, session?.gameId, session?.startedAt, status?.connected])
  if (!s) return null
  return (
    <div className="banner banner-warn" role="status">
      <strong>{s.state === 'applied' ? `Settings are changed for ${s.title}.` : `Changing settings for ${s.title} was interrupted.`}</strong>{' '}
      {s.items.filter((i) => i.state !== 'planned').map((i) => `${i.item}: ${i.before} → ${i.want}`).join(', ')}{' '}
      <button className="btn btn-sm" onClick={() => doctorApi.restore().then((r) => {
        toast(r.kept.length ? `Restored. ${r.kept.map((k) => k.item).join(', ')} stays: you changed it yourself.` : 'Settings are back', 'ok'); load()
      }).catch((e) => toast(errorMessage(e), 'error'))}>Restore settings</button>
    </div>
  )
}

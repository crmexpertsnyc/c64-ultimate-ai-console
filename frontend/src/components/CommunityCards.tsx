import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, errorMessage } from '../services/api'
import { communityApi } from '../services/communityApi'
import type { Batch, Challenge, Reviews, SharedFile, SharedLine } from '../services/communityApi'
import { saveJson } from '../services/platformApi'
import type { Game } from '../shared/types'
import { Card, Empty, Modal } from './common'
import { useToast } from './Toasts'

/** What the people of this console wrote about a game. */
export function ReviewsCard({ game }: { game: Game }) {
  const toast = useToast()
  const [r, setR] = useState<Reviews | null>(null)
  const [text, setText] = useState<string | null>(null)
  useEffect(() => { setText(null); communityApi.reviews(game.id).then(setR).catch(() => setR(null)) }, [game.id])
  if (!r) return null
  const mine = r.items.find((x) => x.mine)
  const save = async () => {
    try { setR(await communityApi.review(game.id, text ?? '')); setText(null); toast('Saved', 'ok') } catch (e) { toast(errorMessage(e), 'error') }
  }
  return (
    <Card title="Reviews" actions={text === null && <button className="btn btn-sm" onClick={() => setText(mine?.text ?? '')}>{mine ? 'Change mine' : 'Write a review'}</button>}>
      {r.up + r.down > 0 && <p className="small">{r.up} thumbs up, {r.down} thumbs down on this console.</p>}
      {text !== null && (<>
        <label className="field"><span>Your review (only on this console)</span><textarea rows={4} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} /></label>
        <div className="row-actions"><button className="btn btn-primary btn-sm" onClick={save}>Save</button>
          <button className="btn btn-sm" onClick={() => setText(null)}>Cancel</button>
          {mine && <span className="muted small">Save an empty text to remove it.</span>}</div></>)}
      {r.items.map((x, i) => <blockquote key={i} className="review"><p>{x.text}</p>
        <footer className="muted small">{x.emoji} {x.name}{x.thumb ? (x.thumb > 0 ? ' 👍' : ' 👎') : ''}, {new Date(x.at).toLocaleDateString()}</footer></blockquote>)}
      {!r.items.length && text === null && <Empty>No reviews yet.</Empty>}
    </Card>
  )
}

/** Who gets the most points (or furthest) before a date. Scores are read from the game's screen, never typed. */
export function ChallengesCard({ game }: { game?: Game }) {
  const toast = useToast()
  const [items, setItems] = useState<Challenge[] | null>(null)
  const [metric, setMetric] = useState('score')
  const [days, setDays] = useState('7')
  const load = useCallback(() => { communityApi.challenges(game?.id).then((r) => setItems(r.items)).catch(() => setItems(null)) }, [game?.id])
  useEffect(load, [load])
  if (!items || (game && game.category === 'music')) return null
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); load() } catch (e) { toast(errorMessage(e), 'error') } }
  return (
    <Card title="Challenges">
      {game && <form className="row-actions" onSubmit={(e) => { e.preventDefault(); act(() => communityApi.startChallenge(game.id, metric, Number(days))) }}>
        <select aria-label="What counts" value={metric} onChange={(e) => setMetric(e.target.value)}><option value="score">Highest score</option><option value="level">Furthest level</option></select>
        <select aria-label="How long" value={days} onChange={(e) => setDays(e.target.value)}><option value="1">1 day</option><option value="7">1 week</option><option value="30">30 days</option></select>
        <button className="btn btn-sm btn-primary">Start a challenge</button>
      </form>}
      {items.map((ch) => (
        <div key={ch.id} className="challenge">
          <div className="job-head"><strong style={{ flex: 1 }}>{ch.gameId && !game ? <Link to={`/games/${ch.gameId}`}>{ch.title}</Link> : ch.title}</strong>
            <span className="muted small">{ch.over ? 'Ended' : 'Until'} {new Date(ch.endsAt).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}</span>
            {ch.mine && <button className="btn btn-sm btn-ghost" onClick={() => act(() => communityApi.endChallenge(ch.id, ch.over))}>{ch.over ? 'Remove' : 'End now'}</button>}</div>
          {ch.winner && <p>🏆 {ch.winner} won.</p>}
          {ch.board.length ? <ol>{ch.board.map((b) => <li key={b.name} className={b.me ? 'me' : ''}>{b.emoji} {b.name}: {b.value.toLocaleString()} <span className="muted small">{b.source === 'c64' ? 'on the C64' : 'in the browser'}</span></li>)}</ol>
            : <p className="muted small">{ch.over ? 'Nobody set a score.' : 'No score yet. Play the game; the score is read from its screen.'}</p>}
        </div>))}
      {!items.length && !game && <Empty>No challenges yet. Start one on a game&apos;s page.</Empty>}
    </Card>
  )
}

const Lines = ({ rows }: { rows: SharedLine[] }) => (
  <div className="table-wrap"><table><thead><tr><th>Game</th><th>Result</th><th>On</th><th>When</th><th>Settings and note</th></tr></thead>
    <tbody>{rows.map((r) => <tr key={r.id}><td>{r.title}</td><td>{r.worked ? 'Worked' : "Didn't work"}</td>
      <td>{r.kind === 'simulator' ? 'Simulator' : r.product ?? 'C64'} {r.firmware}</td><td>{r.month}</td><td>{[...(r.needs ?? []), r.note].filter(Boolean).join('; ')}</td></tr>)}</tbody></table></div>)

const STATE = { waiting: 'Waiting for you', used: 'In use', refused: 'Not used', undone: 'Taken back' }
const LEFT: Record<string, string> = { unreadable: 'could not be read', double: 'were there twice', known: 'were here already' }

/** Results as a file: what goes out is shown first, what comes in waits for a yes. */
export function SharedResults() {
  const toast = useToast()
  const [data, setData] = useState<{ items: Batch[]; pointOn: boolean } | null>(null)
  const [out, setOut] = useState<SharedFile | null>(null)
  const [notes, setNotes] = useState(false)
  const load = useCallback(() => { communityApi.shared().then(setData).catch(() => {}); window.dispatchEvent(new Event('waiting-changed')) }, [])
  useEffect(() => { communityApi.shared().then(setData).catch(() => {}) }, [])
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); load() } catch (e) { toast(errorMessage(e), 'error') } }
  const show = async (withNotes: boolean) => { setNotes(withNotes); try { setOut(await communityApi.share(withNotes)) } catch (e) { toast(errorMessage(e), 'error') } }
  const pick = (f: File | undefined) => f && act(async () => {
    let doc: unknown
    try { doc = JSON.parse(await f.text()) } catch { throw new Error('This is not a file with shared results.') }
    const b = await communityApi.bringIn(doc, f.name.replace(/\.json$/i, ''))
    toast(b.already ? 'This file is here already.' : 'Look at the results and choose.', 'ok')
  })
  return (
    <Card title="Share what worked" className="shared" actions={<>
      <button className="btn btn-sm" onClick={() => show(false)}>Make a file</button>
      <label className="btn btn-sm">Open a file<input type="file" accept="application/json" hidden onChange={(e) => { pick(e.target.files?.[0]); e.target.value = '' }} /></label></>}>
      <p id="shared" className="muted small">Swap results with other C64 owners as a small file. Nothing is sent by itself. What others report is kept apart from your own results and never changes a setting.</p>
      {data?.items.map((b) => (
        <details key={b.id} open={b.state === 'waiting'}><summary>{b.name || (b.via === 'point' ? 'Left at your exchange point' : 'A file')}: {b.count} {b.count === 1 ? 'result' : 'results'}, {STATE[b.state].toLowerCase()}</summary>
          <Lines rows={b.results} />
          {Object.entries(b.leftOut).map(([k, n]) => <p key={k} className="muted small">{n} {LEFT[k] ?? k}.</p>)}
          <div className="row-actions">
            {b.state === 'waiting' && <><button className="btn btn-sm btn-primary" onClick={() => act(() => communityApi.answer(b.id, true))}>Use these results</button>
              <button className="btn btn-sm" onClick={() => act(() => communityApi.answer(b.id, false))}>Don&apos;t use</button></>}
            {b.state === 'used' && <button className="btn btn-sm" onClick={() => act(() => communityApi.undo(b.id))}>Take back all of them</button>}
          </div></details>))}
      <label className="toggle"><input type="checkbox" checked={!!data?.pointOn} onChange={(e) => act(() => api.saveSettings({ EXCHANGE_POINT: e.target.checked }))} /> Let others on my network leave results here</label>
      <p className="muted small">Off unless you turn it on. Files left here wait for your yes. Others can then fetch the results you approved.</p>
      <Modal open={!!out} title="This is the whole file" onClose={() => setOut(null)}
        footer={<button className="btn btn-primary" disabled={!out?.results.length} onClick={() => { saveJson('c64-results.json', out); setOut(null) }}>Save to this computer</button>}>
        {out && (out.results.length ? <><p>No names, places on your computer, addresses, pictures or games are in it.</p><Lines rows={out.results} />
          <label className="toggle"><input type="checkbox" checked={notes} onChange={(e) => show(e.target.checked)} /> Include my notes (addresses and folders are blanked out)</label>
          <details><summary>Exact text</summary><pre className="json">{JSON.stringify(out, null, 2)}</pre></details></>
          : <Empty>You have no results yet. Press It worked or It didn&apos;t work on a game&apos;s page after playing.</Empty>)}
      </Modal>
    </Card>
  )
}

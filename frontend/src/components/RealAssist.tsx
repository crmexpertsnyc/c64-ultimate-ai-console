import { useEffect, useRef, useState } from 'react'
import { api, errorMessage } from '../services/api'
import { analyze, keyLabel } from '../services/startAnalyzer'
import type { Analysis, InputProfileInfo, ScreenSample } from '../services/startAnalyzer'
import type { InputSignals } from '../services/autoInput'
import { useLive } from '../hooks/useLive'
import { DiskPromptWatch, mayChange } from '../services/diskPrompt'
import type { Seen } from '../services/diskPrompt'
import { doctorApi } from '../services/doctorApi'
import { DiskQuestion, diskName, insertDisk } from './Disks'
import type { AutoDisks } from './Disks'
import { Copilot } from './Copilot'
import { HintPanel } from './HintPanel'
import { useToast } from './Toasts'

interface Progress {
  gameId: number | null
  metrics: Record<string, number>
  newBest: number | null
  unlocked: { title: string; icon: string; description: string }[]
  sample: ScreenSample | null
  /** Nothing was read: a game is being launched, or a disk is inserted and could be loading. */
  paused?: 'launching' | 'disk'
}

const STATE_LABEL: Record<string, string> = {
  loading: 'loading', basic: 'BASIC prompt', intro: 'intro', title: 'title screen', trainer: 'trainer / options',
  menu: 'menu or question', gameplay: 'playing', unknown: 'running',
}

/** How the console can press a C64 key on the real machine (this firmware: keyboard buffer + joystick bridge). */
async function pressOnC64(key: string): Promise<void> {
  if (['FIRE', 'UP', 'DOWN', 'LEFT', 'RIGHT'].includes(key)) { await api.joystick([key.toLowerCase()], 'tap'); return }
  if (key === 'FIRE+SPACE') { await api.type(' '); return }
  if (key === 'RUN') { await api.type('RUN', true); return }
  if (key === 'RETURN') { await api.key('return'); return }
  if (key === 'SPACE' || key === 'ANY') { await api.type(' '); return }
  if (key === 'RUN/STOP') { await api.key('run_stop'); return }
  if (/^F[1357]$/.test(key)) { await api.key(key.toLowerCase()); return }
  if (/^[A-Z0-9]$/.test(key)) { await api.type(key); return }
  throw new Error(`press ${key} on the C64`)
}

/**
 * 🤖 AI assist for the REAL C64: reads what the C64 Ultimate shows (from its memory, read-only), says what the
 * game is waiting for — and presses it when the console can —, gives 💡 hints and runs the 🧭 co-pilot for text
 * adventures. Scores read from the screen count for 🏆 achievements and the family leaderboard (verified).
 *
 * `readsCloseMenu`: on older firmware (C64 Ultimate 1.1.0) every memory read closes the Ultimate's own menu
 * (GideonZ/1541ultimate pull request 714), so there the assist only reads after the player switches it on.
 *
 * Reading also halts the C64's CPU for a moment, which cuts a running disk load short without an error (1541ultimate
 * issue 1120). Nothing tells us when a drive is busy, so with a disk inserted it reads only when the player says so.
 */
export function RealAssist({ connected, readsCloseMenu }: { connected: boolean; readsCloseMenu: boolean }) {
  const [wanted, setWanted] = useState(false)
  const reading = connected && (wanted || !readsCloseMenu)
  const [keepReading, setKeepReading] = useState(false)   // the player: "nothing is loading"
  const force = useRef(false)
  const check = useRef<() => Promise<void>>(async () => {})
  const toast = useToast()
  const [p, setP] = useState<Progress | null>(null)
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [panel, setPanel] = useState<'hint' | 'copilot' | null>(null)
  const [busy, setBusy] = useState(false)
  const sample = useRef<ScreenSample | null>(null)
  const profile = useRef<{ gameId: number | null; info: InputProfileInfo | null }>({ gameId: null, info: null })
  const basicSince = useRef(0)
  const best = useRef<number | null>(null)
  // the disk the game asks for: a suggestion, or done by itself when the player allowed it for this session
  const { session } = useLive()
  const live = useRef(session)
  live.current = session
  const watch = useRef(new DiskPromptWatch())
  const [ask, setAsk] = useState<Seen | null>(null)
  const [auto, setAuto] = useState<AutoDisks>({ change: false, key: false })
  const autoNow = useRef(auto)
  autoNow.current = auto
  const [tested, setTested] = useState(false)
  const testedNow = useRef(false)
  testedNow.current = tested
  useEffect(() => {
    setAuto({ change: false, key: false }); setAsk(null); setTested(false); watch.current = new DiskPromptWatch()
    if (session?.gameId) doctorApi.compat(session.gameId).then((c) => setTested(c.verdict === 'worked')).catch(() => {})
  }, [session?.gameId, session?.startedAt])
  const insert = useRef<(n: number, key: string | null, self: boolean) => Promise<void>>(async () => {})
  insert.current = async (n, key, self) => {
    const s = live.current
    const disk = s?.disks.find((d) => d.diskNumber === n)
    const current = s?.disks.find((d) => d.diskNumber === s.currentDisk)
    if (!s || !disk || (self && current?.writable)) return
    watch.current.handled()
    setAsk(null)
    try {
      const after = await insertDisk(disk, current)
      if (!after) return
      if (after.gameId !== s.gameId || after.currentDisk !== n) throw new Error('Another disk is in the drive. Look at the C64.')
      setTested(true)
      toast(`${diskName(disk)} is in the drive`, 'ok')
      if (self && autoNow.current.key && key && after.inserted === 'confirmed') await pressOnC64(key)
    } catch (e) {
      setAuto({ change: false, key: false })            // any doubt: back to asking
      toast(errorMessage(e), 'error')
    }
  }

  useEffect(() => {
    if (!reading) return
    let stop = false
    const tick = async (once = false) => {
      try {
        const r = await api.deviceProgress(once || force.current)
        if (stop) return
        setError(null)
        if (!r.sample) {            // paused: keep what the last check showed
          setP((old) => ({ ...r, metrics: old?.metrics ?? {} }))
          return
        }
        sample.current = r.sample
        setP(r)
        {
          const s = live.current
          const disks = (s?.disks ?? []).map((d) => ({ number: d.diskNumber, disk: d.disk ?? null, side: d.side ?? null, role: d.role }))
          const text = r.sample.mode === 'text' ? r.sample.staticText : ''
          const seen = disks.length ? watch.current.update({ at: r.sample.at, text }, disks, s?.currentDisk ?? null, Date.now()) : null
          setAsk(seen)
          if (mayChange(seen, { allowed: autoNow.current.change, tested: testedNow.current, loading: false,
            writable: !!s?.disks.find((d) => d.diskNumber === s.currentDisk)?.writable }) && seen?.answer.ok) void insert.current(seen.answer.number, seen.prompt.key, true)
        }
        if (r.gameId !== profile.current.gameId) {
          profile.current = { gameId: r.gameId, info: null }
          best.current = null
          if (r.gameId) api.inputProfile(r.gameId).then((info) => { profile.current.info = info }).catch(() => {})
        }
        const s = r.sample
        if (s.basicBanner && s.lastLine === 'READY.') { if (!basicSince.current) basicSince.current = Date.now() } else basicSince.current = 0
        setAnalysis(analyze(s, { fps: 50 } as InputSignals, profile.current.info, {
          gameplay: !!r.metrics.score || !!r.metrics.level, nextStep: 0,
          basicSince: basicSince.current ? Date.now() - basicSince.current : 0, elapsed: 60,
        }))
        for (const u of r.unlocked) toast(`${u.icon} Achievement unlocked: ${u.title} — ${u.description}`, 'ok')
        if (r.newBest && (best.current === null || r.newBest > best.current)) best.current = r.newBest
      } catch (e) {
        if (!stop) setError(errorMessage(e))
      }
    }
    check.current = () => tick(true)
    tick()
    const t = window.setInterval(() => void tick(), 2000)
    return () => { stop = true; window.clearInterval(t) }
  }, [reading, toast])

  if (!connected) return null
  if (!reading) {
    return (
      <div className="real-assist">
        <div className="real-assist-bar">
          <strong>🤖 AI assist</strong>
          <span className="muted small">off, so the C64's own menu stays open (this firmware closes it whenever the screen is read)</span>
          <span className="row-actions"><button className="btn btn-sm" onClick={() => setWanted(true)}>Turn on</button></span>
        </div>
      </div>
    )
  }
  if (error && !p) return <div className="real-assist muted small">🤖 AI assist: {error}</div>

  const paused = p?.paused
  const act = paused ? undefined : analysis?.action
  const doIt = async () => {
    if (!act) return
    setBusy(true)
    try {
      await pressOnC64(act.key)
      toast(`⌨ Pressed ${keyLabel(act.key)} on your C64`, 'ok')
    } catch {
      toast(`Press ${keyLabel(act.key)} on the C64's keyboard (this firmware can't press it over the network)`, 'error')
    } finally {
      setBusy(false)
    }
  }
  const keep = (on: boolean) => {
    force.current = on
    setKeepReading(on)
    if (on) void check.current()
  }
  const openHint = async () => {
    if (panel === 'hint') { setPanel(null); return }
    if (paused) await check.current()       // a hint needs to see the screen once
    setPanel('hint')
  }
  const openCopilot = () => {
    if (panel === 'copilot') { setPanel(null); return }
    if (paused) keep(true)                  // the co-pilot follows the story as it is printed
    setPanel('copilot')
  }
  const m = p?.metrics ?? {}
  const gameId = p?.gameId ?? null
  return (
    <div className="real-assist">
      <div className="real-assist-bar">
        <strong>🤖 AI assist</strong>
        <span className="muted small">{paused === 'launching' ? 'waiting while the game starts'
          : paused === 'disk' ? "paused while a disk is inserted, because checking the screen can break a disk load"
          : `reading your C64's screen`}{analysis && !paused ? ` · ${STATE_LABEL[analysis.state] ?? analysis.state}` : ''}{p?.sample?.mode && p.sample.mode !== 'text' ? ` (${p.sample.mode})` : ''}</span>
        {act && analysis?.state !== 'gameplay' && (
          <button className="btn btn-sm emu-next emu-start" onClick={doIt} disabled={busy} title={act.reason}>
            ▶ Next: {keyLabel(act.key)} — press it</button>
        )}
        {analysis?.port && analysis.port.confidence >= 75 && <span className="small">🕹 port {analysis.port.port}</span>}
        {(m.score !== undefined || m.level !== undefined) && (
          <span className="score-chip">🏆 {m.score !== undefined ? m.score.toLocaleString() : ''}{m.level !== undefined ? ` · round ${m.level}` : ''}
            {m.lives !== undefined ? ` · ${m.lives} lives` : ''}{best.current ? ` · best ${best.current.toLocaleString()}` : ''} <span className="muted">✓ verified</span></span>
        )}
        <span className="row-actions">
          {paused === 'disk' && <>
            <button className="btn btn-sm" onClick={() => void check.current()} title="Look at the screen once. Do this when nothing is loading.">Check once</button>
            <button className="btn btn-sm btn-ghost" onClick={() => keep(true)} title="For games that have finished loading: keeps scores and tips up to date">Keep reading</button>
          </>}
          {keepReading && !paused && <button className="btn btn-sm btn-ghost" onClick={() => keep(false)}
            title="Press this before the game loads more from disk">Pause for loading</button>}
          {readsCloseMenu && <button className="btn btn-sm btn-ghost" onClick={() => { setWanted(false); setPanel(null) }}
            title="Stop reading the screen, so the C64's own menu stays open">Turn off</button>}
          <button className={`btn btn-sm ${panel === 'hint' ? 'btn-primary' : 'btn-ghost'}`} disabled={!gameId}
            onClick={() => void openHint()} title={gameId ? 'Spoiler-free help for what is on screen' : 'Start a game from the library first'}>💡 Stuck?</button>
          <button className={`btn btn-sm ${panel === 'copilot' ? 'btn-primary' : 'btn-ghost'}`} disabled={!gameId}
            onClick={openCopilot} title="Text adventure co-pilot — types commands on the C64">🧭 Co-pilot</button>
        </span>
      </div>
      <DiskQuestion seen={paused ? null : ask} auto={auto} setAuto={setAuto} canAuto={tested}
        names={(n) => { const d = session?.disks.find((x) => x.diskNumber === n); return d ? diskName(d) : `disk ${n}` }}
        onInsert={(n) => void insert.current(n, null, false)} onClose={() => { watch.current.handled(); setAsk(null) }} />
      {act && analysis?.state !== 'gameplay' && <p className="muted small" style={{ margin: '.2rem 0 0' }}>{act.reason}</p>}
      {panel === 'hint' && gameId && <HintPanel gameId={gameId} screen={() => sample.current} onClose={() => setPanel(null)} />}
      {panel === 'copilot' && gameId && (
        <Copilot gameId={gameId} screen={() => sample.current}
          type={async (t) => { await api.type(t.replace(/\n$/, ''), t.endsWith('\n')); return true }}
          onClose={() => setPanel(null)} />
      )}
    </div>
  )
}

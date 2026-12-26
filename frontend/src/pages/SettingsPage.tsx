import { ArchivesNote } from '../components/ArchivesNote'
import { useEffect, useState } from 'react'
import { AiPrivacy } from '../components/AiPrivacy'
import { VaultSettings } from '../components/VaultSettings'
import { BackupsCard } from '../components/BackupsCard'
import { UpdatesPanel } from '../components/UpdatesPanel'
import { FirmwareNotice } from '../components/FirmwareNotice'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { CapabilityTable } from '../components/CapabilityTable'
import { Card, Spinner } from '../components/common'
import { FolderPicker } from '../components/FolderPicker'
import { McpConnect } from '../components/McpConnect'
import { ShareAccessPanel } from '../components/ShareAccess'
import { JoyBridgeCard } from '../components/JoyBridgeCard'
import { PasswordCard } from '../components/SignIn'
import { startTour } from '../components/Tour'
import { AiSpending, WebSearchSettings } from '../components/WebSearchSettings'
import { UpdateCard } from '../components/UpdateCard'
import { useToast } from '../components/Toasts'
import { useLive } from '../hooks/useLive'
import { api, errorMessage } from '../services/api'
import type { AiCosts } from '../services/api'
import type { Settings } from '../shared/types'

const STREAM_PRESETS: Record<string, string> = {
  twitch: 'rtmp://live.twitch.tv/app',
  youtube: 'rtmp://a.rtmp.youtube.com/live2',
}

const CLAUDE_MODELS: Record<string, string> = {
  'claude-opus-5-6': 'Claude Opus 5.6 — best answers (default)',
  'claude-sonnet-5-6': 'Claude Sonnet 5.6 — about half the price',
  'claude-haiku-5-5': 'Claude Haiku 5.5 — fastest and cheapest',
}

export function SettingsPage() {
  const { status, scan } = useLive()
  const toast = useToast()
  const navigate = useNavigate()
  const [s, setS] = useState<Settings | null>(null)
  const [draft, setDraft] = useState<Settings>({})
  const [saving, setSaving] = useState(false)
  const [aiPing, setAiPing] = useState<any>(null)
  const [stats, setStats] = useState<any>(null)
  const [costs, setCosts] = useState<AiCosts | null>(null)

  const location = useLocation()

  useEffect(() => {
    api.settings().then(setS).catch((e) => toast(errorMessage(e), 'error'))
    api.stats().then(setStats).catch(() => {})
  }, [toast, scan?.running])

  useEffect(() => { api.aiCosts().then(setCosts).catch(() => {}) }, [s])

  // Deep links such as /settings#streaming scroll to that section once the page has loaded.
  useEffect(() => {
    if (!s || !location.hash) return
    document.getElementById(location.hash.slice(1))?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [s, location.hash])

  if (!s) return <div className="center"><Spinner /></div>
  const v = (k: string) => (k in draft ? draft[k] : s[k])
  const set = (k: string, val: unknown) => setDraft((d) => ({ ...d, [k]: val }))

  const save = async (extra: Settings = {}) => {
    setSaving(true)
    try {
      const next = await api.saveSettings({ ...draft, ...extra })
      setS(next)
      setDraft({})
      toast('Settings saved', 'ok')
    } catch (e) {
      toast(errorMessage(e), 'error')
    } finally {
      setSaving(false)
    }
  }

  const paths: string[] = String(v('LIBRARY_PATHS') || '').split(/[;,]/).map((p) => p.trim()).filter(Boolean)
  const addPath = async (p: string) => {
    const merged = Array.from(new Set([...paths, p]))
    await save({ LIBRARY_PATHS: merged.join(';') })
  }
  const removePath = (p: string) => save({ LIBRARY_PATHS: paths.filter((x) => x !== p).join(';') })
  const rescan = async () => {
    try {
      await api.scan(paths)
      toast('Scan started', 'ok')
    } catch (e) {
      toast(errorMessage(e), 'error')
    }
  }

  const dirty = Object.keys(draft).length > 0
  const aiDirty = Object.keys(draft).some((k) => k.startsWith('AI_') || k.startsWith('WEB_SEARCH_') || k === 'BRAVE_API_KEY' || k === 'ASK_WEB_SEARCH')

  const usesClaude = v('AI_PROVIDER') === 'anthropic'
  const claudeModel: string = String(v('AI_MODEL') || '').startsWith('claude-') ? v('AI_MODEL') : 'claude-opus-5-6'
  const claudeSettings = () => ({ AI_PROVIDER: 'anthropic', AI_BASE_URL: '', AI_MODEL: claudeModel })

  return (
    <div className="page">
      <div className="page-head">
        <h1>Settings</h1>
        <button className="btn btn-ghost" onClick={() => navigate('/setup')}>Run setup wizard</button>
        <button className="btn btn-primary" disabled={!dirty || saving} onClick={() => save()}>{saving ? 'Saving…' : 'Save changes'}</button>
      </div>

      <Card title="📱 Open on your phone, tablet or another computer">
        <div id="access" />
        <ShareAccessPanel />
      </Card>

      <div className="grid-2">
        <Card title="C64 Ultimate">
          <FirmwareNotice />
          <details className="plug-settings">
            <summary>⏻ Smart plug — power on from the app {v('POWER_PLUG_TYPE') ? `(${v('POWER_PLUG_TYPE')})` : '(not set up)'}</summary>
            <p className="muted small">The C64 Ultimate can't be woken over the network once it's off. Plug it into a smart plug with a local
              network API, leave the C64's own power switch ON, and the app's ⏻ Power on / off buttons switch the plug.{' '}
              <a href="/guides/smart-plug.html" target="_blank" rel="noopener noreferrer">Step-by-step guide ↗</a></p>
            <div className="form-grid">
              <label className="field"><span>Plug type</span>
                <select value={v('POWER_PLUG_TYPE') ?? ''} onChange={(e) => set('POWER_PLUG_TYPE', e.target.value)}>
                  <option value="">None</option>
                  <option value="shelly">Shelly (Gen1: Plug S, 1PM…)</option>
                  <option value="shelly-gen2">Shelly Plus / Gen2–Gen4 (e.g. Shelly Plug US Gen4)</option>
                  <option value="tasmota">Tasmota</option>
                </select></label>
              <label className="field"><span>Plug IP or hostname</span>
                <input value={v('POWER_PLUG_HOST') ?? ''} onChange={(e) => set('POWER_PLUG_HOST', e.target.value.trim())} placeholder="e.g. 192.168.1.50" /></label>
            </div>
          </details>
          <div className="form-grid">
            <label className="field"><span>Host / IP</span>
              <input value={v('C64_ULTIMATE_HOST') ?? ''} onChange={(e) => set('C64_ULTIMATE_HOST', e.target.value)} placeholder="192.168.1.64" /></label>
            <label className="field"><span>Port</span>
              <input type="number" value={v('C64_ULTIMATE_PORT')} onChange={(e) => set('C64_ULTIMATE_PORT', Number(e.target.value))} /></label>
            <label className="field"><span>Protocol</span>
              <select value={v('C64_ULTIMATE_PROTOCOL')} onChange={(e) => set('C64_ULTIMATE_PROTOCOL', e.target.value)}>
                <option value="http">http</option><option value="https">https</option></select></label>
            <label className="field"><span>Network password {s.C64_ULTIMATE_PASSWORD_SET ? '(set)' : '(none)'}</span>
              <input type="password" value={draft.C64_ULTIMATE_PASSWORD ?? ''} placeholder={s.C64_ULTIMATE_PASSWORD_SET ? '•••••• (unchanged)' : ''}
                onChange={(e) => set('C64_ULTIMATE_PASSWORD', e.target.value)} autoComplete="new-password" /></label>
            <label className="field"><span>Typing delay (ms per key)</span>
              <input type="number" value={v('C64_TYPE_DELAY_MS')} onChange={(e) => set('C64_TYPE_DELAY_MS', Number(e.target.value))} /></label>
            <label className="field"><span>Upload encoding</span>
              <select value={v('C64_UPLOAD_MODE')} onChange={(e) => set('C64_UPLOAD_MODE', e.target.value)}>
                <option value="raw">raw body (default)</option><option value="multipart">multipart form</option></select></label>
            <label className="field field-check"><span>Simulation mode (SIMULATE_C64)</span>
              <input type="checkbox" checked={!!v('SIMULATE_C64')} onChange={(e) => set('SIMULATE_C64', e.target.checked)} /></label>
            <label className="field"><span>Simulated firmware</span>
              <select value={v('SIMULATE_PROFILE')} onChange={(e) => set('SIMULATE_PROFILE', e.target.value)}>
                <option value="modern">modern (REST input + menu screen)</option>
                <option value="legacy">legacy (Commodore 1.1.0 / Spiffy)</option></select></label>
          </div>
          <div className="row-actions">
            {s.C64_ULTIMATE_PASSWORD_SET && <button className="btn btn-ghost" onClick={() => save({ CLEAR_C64_ULTIMATE_PASSWORD: true })}>Clear password</button>}
            <button className="btn" onClick={() => api.reconnect().then(() => toast('Re-probed', 'ok')).catch((e) => toast(errorMessage(e), 'error'))}>Reconnect & re-probe</button>
          </div>
        </Card>

        <Card title="AI assistant (optional)" className="anchor">
          <div id="ai" />
          {costs && usesClaude && <AiSpending costs={costs} />}
          <AiPrivacy />
          <p className="muted small">Claude answers your questions and runs the app's AI features. It needs a Claude API key:{' '}
            <a href="https://platform.claude.com/settings/keys" target="_blank" rel="noopener noreferrer">create one ↗</a>, paste it here and save.
            Each use is billed to that Claude API account.</p>
          {!usesClaude && <p className="small error-text">This app is set to “{v('AI_PROVIDER')}” instead of Claude. Saving here switches it to Claude.</p>}
          <div className="form-grid">
            <label className="field field-wide"><span>Claude API key {usesClaude && s.AI_API_KEY_SET ? '(set)' : '(none)'}</span>
              <input type="password" value={draft.AI_API_KEY ?? ''} placeholder={usesClaude && s.AI_API_KEY_SET ? '•••••• (unchanged)' : 'sk-ant-…'}
                onChange={(e) => set('AI_API_KEY', e.target.value.trim())} autoComplete="new-password" /></label>
            <label className="field field-wide"><span>Claude model</span>
              <select value={claudeModel} onChange={(e) => set('AI_MODEL', e.target.value)}>
                {!(claudeModel in CLAUDE_MODELS) && <option value={claudeModel}>{claudeModel}</option>}
                {Object.entries(CLAUDE_MODELS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select></label>
          </div>
          <WebSearchSettings s={s} draft={draft} set={set} mainModel={claudeModel} costs={costs} />
          <div className="row-actions">
            <button className="btn" onClick={async () => {
              try {
                const typed = Object.fromEntries(Object.entries(draft).filter(([k, val]) => k.startsWith('AI_') && val !== ''))
                setAiPing(await api.aiTest(usesClaude ? typed : { ...typed, ...claudeSettings() }))
              } catch (e) { toast(errorMessage(e), 'error') }
            }}>Test Claude</button>
            <button className="btn btn-primary" disabled={!aiDirty || saving} onClick={() => save(usesClaude ? undefined : { ...draft, ...claudeSettings() })}>Save AI settings</button>
          </div>
          {aiPing && (
            <div className={`small ${aiPing.ping?.ok ? '' : 'error-text'}`}>
              {aiPing.ping?.ok ? `Claude accepted the key (${aiPing.model}). This free check can't see whether the account has credit.` : `Not working: ${aiPing.ping?.detail}`}
              {aiPing.unsaved && <strong> Tested unsaved values — click “Save AI settings” to keep them.</strong>}
            </div>
          )}
        </Card>
      </div>

      <Card title="🛒 Hardware shop & eBay (optional)">
        <p className="muted small">The Hardware page uses a built-in catalog that links to the sellers. To publish your own catalog (with your affiliate
          links) from your website, enter its https address. eBay keys turn on live used-gear listings and 💰 price alerts; an eBay Partner Network
          campaign id tags eBay links as affiliate links.</p>
        <div className="form-grid">
          <label className="field field-wide"><span>Catalog URL (JSON from your website)</span>
            <input value={v('SHOP_CATALOG_URL') ?? ''} onChange={(e) => set('SHOP_CATALOG_URL', e.target.value)} placeholder="https://… — empty = built-in catalog" /></label>
          <label className="field"><span>eBay app ID (Client ID)</span>
            <input value={v('EBAY_CLIENT_ID') ?? ''} onChange={(e) => set('EBAY_CLIENT_ID', e.target.value)} autoComplete="off" /></label>
          <label className="field"><span>eBay Cert ID (Client secret) {s.EBAY_CLIENT_SECRET_SET ? '(set)' : '(none)'}</span>
            <input type="password" value={draft.EBAY_CLIENT_SECRET ?? ''} placeholder={s.EBAY_CLIENT_SECRET_SET ? '•••••• (unchanged)' : 'from developer.ebay.com'}
              onChange={(e) => set('EBAY_CLIENT_SECRET', e.target.value)} autoComplete="new-password" /></label>
          <label className="field"><span>eBay Partner Network campaign id</span>
            <input value={v('EBAY_CAMPAIGN_ID') ?? ''} onChange={(e) => set('EBAY_CAMPAIGN_ID', e.target.value.replace(/\D/g, ''))} placeholder="10 digits — optional" /></label>
          <label className="field"><span>eBay site</span>
            <select value={v('EBAY_MARKETPLACE') ?? 'EBAY_US'} onChange={(e) => set('EBAY_MARKETPLACE', e.target.value)}>
              {['EBAY_US', 'EBAY_GB', 'EBAY_DE', 'EBAY_FR', 'EBAY_IT', 'EBAY_ES', 'EBAY_CA', 'EBAY_AU'].map((m) => <option key={m} value={m}>{m.replace('EBAY_', 'eBay ')}</option>)}
            </select></label>
          <label className="toggle"><input type="checkbox" checked={v('NEWS_MONITOR') !== false}
            onChange={(e) => set('NEWS_MONITOR', e.target.checked)} /> Check news, releases, events, firmware and price alerts in the background</label>
        </div>
      </Card>

      <Card title="🔄 Sources & updates" className="anchor">
        <div id="updates" />
        <p className="muted small">The console keeps news, new releases, events, magazines, hardware and firmware news up to date by itself, one source at a time.
          Change how often each is checked, switch any off, or check one now.</p>
        <label className="field"><span>⭐ Events: highlight and list first</span>
          <input value={v('EVENTS_HOME_COUNTRY') ?? 'United States'} onChange={(e) => set('EVENTS_HOME_COUNTRY', e.target.value)} placeholder="United States" /></label>
        <UpdatesPanel />
      </Card>

      <div id="saves"><VaultSettings /></div>

      <BackupsCard dir={v('BACKUP_DIR') ?? ''} keep={Number(v('BACKUP_KEEP') ?? 14)}
        onDir={(x) => set('BACKUP_DIR', x)} onKeep={(x) => set('BACKUP_KEEP', x)} />

      <Card title="Game library" className="anchor" actions={
        <button className="btn btn-primary" disabled={!paths.length || scan?.running} onClick={rescan}>{scan?.running ? 'Scanning…' : 'Scan now'}</button>
      }>
        <div id="library" />
        {stats && <p className="muted small">{stats.games} titles · {stats.media} files · {stats.favorites} favorites. Source files are only read — never renamed, moved or deleted.</p>}
        <ul className="path-list">
          {paths.map((p) => {
            const root = stats?.roots?.find((r: any) => r.path === p)
            return (
              <li key={p}>
                <span className="mono">{p}</span>
                {root && <span className="muted small"> · {root.fileCount} files{root.lastScan ? ` · scanned ${new Date(root.lastScan).toLocaleString()}` : ''}</span>}
                {root?.lastError && <span className="error-text small"> · {root.lastError}</span>}
                <button className="btn btn-ghost btn-sm" onClick={() => removePath(p)}>Remove</button>
              </li>
            )
          })}
          {!paths.length && <li className="muted">No folders yet.</li>}
        </ul>
        {scan?.results?.length > 0 && !scan.running && (
          <p className="small">Last scan: {scan.results.map((r: any) => `${r.root}: ${r.files_found} files, ${r.games_created} new titles, ${r.missing} missing${r.moved ? `, ${r.moved} renamed or moved` : ''}${Object.keys(r.unsupported ?? {}).length ? `, not usable: ${Object.entries(r.unsupported).map(([k, n]) => `${n} ${k}`).join(', ')}` : ''}`).join(' · ')}</p>
        )}
        <ArchivesNote running={scan?.running} />
        <p className="small"><Link to="/on-this-pc">Find folders with C64 games on this PC</Link> · <Link to="/sync">Sync with another RetroPilot</Link></p>
        <FolderPicker onPick={addPath} />
      </Card>

      <div id="password"><PasswordCard /></div>

      <div id="updates-app"><UpdateCard /></div>

      <Card title="🧭 Tour">
        <p className="small">A one-minute walk through the main places of the console.</p>
        <button className="btn btn-sm" onClick={startTour}>Take the tour</button>
      </Card>

      <JoyBridgeCard />

      <McpConnect />

      <Card title="Streaming & screenshots">
        <div id="streaming" />
        <div className="form-grid">
          <label className="field"><span>Service</span>
            <select value={Object.entries(STREAM_PRESETS).find(([, u]) => u === v('LIVE_RTMP_URL'))?.[0] ?? 'custom'}
              onChange={(e) => { if (e.target.value !== 'custom') set('LIVE_RTMP_URL', STREAM_PRESETS[e.target.value]) }}>
              <option value="twitch">Twitch</option>
              <option value="youtube">YouTube</option>
              <option value="custom">Custom RTMP server</option>
            </select></label>
          <label className="field field-wide"><span>RTMP server</span>
            <input value={v('LIVE_RTMP_URL') ?? ''} onChange={(e) => set('LIVE_RTMP_URL', e.target.value)}
              placeholder="rtmp://live.twitch.tv/app" /></label>
          <label className="field field-wide"><span>Stream key {s.LIVE_STREAM_KEY_SET ? '(set)' : '(none)'}</span>
            <input type="password" value={draft.LIVE_STREAM_KEY ?? ''} autoComplete="new-password"
              placeholder={s.LIVE_STREAM_KEY_SET ? '•••••• (unchanged)' : 'from your Twitch/YouTube dashboard'}
              onChange={(e) => set('LIVE_STREAM_KEY', e.target.value)} /></label>
          <label className="field"><span>Video bitrate (kbps)</span>
            <input type="number" min={500} max={8000} value={v('LIVE_VIDEO_BITRATE_KBPS')}
              onChange={(e) => set('LIVE_VIDEO_BITRATE_KBPS', Number(e.target.value))} /></label>
          <label className="field field-check"><span>Automatic cover art (grab a frame after a game starts)</span>
            <input type="checkbox" checked={!!v('AUTO_COVER_ART')} onChange={(e) => set('AUTO_COVER_ART', e.target.checked)} /></label>
        </div>
        <p className="muted small">
          For OBS instead: add a <strong>Browser Source</strong> with URL <code>{window.location.origin}/stream-view</code> (1280×720,
          “Control audio via OBS”). Screenshots and recordings are in the Gallery.
        </p>
        <div className="row-actions">
          <button className="btn btn-primary" disabled={!dirty || saving} onClick={() => save()}>Save</button>
        </div>
      </Card>

      <details className="advanced">
        <summary>Advanced</summary>
        <div className="row-actions">
          <button className="btn" onClick={() => navigate('/troubleshooting')}>≡ Logs & troubleshooting</button>
          <button className="btn" onClick={() => navigate('/assembly64')}>⇅ Assembly64 servers</button>
          <a className="btn" href="/docs" target="_blank" rel="noreferrer">API docs</a>
        </div>
        {status?.capabilities && (
          <Card title={`Capabilities — ${status.capabilities.product || 'device'} ${status.capabilities.firmware}`}>
            <CapabilityTable caps={status.capabilities} />
          </Card>
        )}
      </details>
    </div>
  )
}

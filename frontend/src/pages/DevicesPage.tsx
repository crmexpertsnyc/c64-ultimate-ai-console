import { useCallback, useEffect, useState } from 'react'
import { CapBadge, Card, Empty, Modal, Spinner } from '../components/common'
import { useToast } from '../components/Toasts'
import { useLive } from '../hooks/useLive'
import { useVisiblePoll } from '../hooks/useVisiblePoll'
import { api, errorMessage } from '../services/api'
import { platformApi, saveJson } from '../services/platformApi'
import { C64Program } from '../components/C64Program'
import type { CapabilityReport, Machines, SettingDiff, SettingItem, Snapshot } from '../services/platformApi'
import './platform.css'

const TABS = [['machines', 'Machines'], ['drives', 'Drives'], ['capabilities', 'Capabilities'], ['settings', 'Hardware settings'], ['input', 'Input'], ['program', 'C64 program']] as const
type Tab = (typeof TABS)[number][0]
const KIND: Record<string, string> = { ultimate: 'Ultimate', teensyrom: 'TeensyROM', simulator: 'Simulator' }

/** Devices: what is connected, its drives, what it can do and how it is set up. */
export function DevicesPage() {
  const [tab, setTab] = useState<Tab>(() => (TABS.some(([t]) => t === window.location.hash.slice(1)) ? window.location.hash.slice(1) as Tab : 'machines'))
  return (
    <div className="page">
      <div className="page-head"><h1>Devices</h1></div>
      <div className="chips" role="tablist">{TABS.map(([id, label]) => (
        <button key={id} role="tab" aria-selected={tab === id} className={`chip ${tab === id ? 'on' : ''}`}
          onClick={() => { setTab(id); window.history.replaceState(null, '', `#${id}`) }}>{label}</button>))}</div>
      {tab === 'machines' && <MachinesTab />}
      {tab === 'drives' && <DrivesTab />}
      {tab === 'capabilities' && <CapabilitiesTab />}
      {tab === 'settings' && <SettingsTab />}
      {tab === 'input' && <InputTab />}
      {tab === 'program' && <C64Program />}
    </div>
  )
}

function useAct() {
  const toast = useToast()
  return useCallback(async (fn: () => Promise<unknown>, ok?: string) => {
    try { await fn(); if (ok) toast(ok, 'ok') } catch (e) { toast(errorMessage(e), 'error') }
  }, [toast])
}

function MachinesTab() {
  const act = useAct()
  const [m, setM] = useState<Machines | null>(null)
  useEffect(() => { act(async () => setM(await platformApi.machines())) }, [act])
  if (!m) return <Spinner />
  const rename = (id: number, old: string) => {
    const name = window.prompt('Name of this machine', old)
    if (name) act(async () => setM(await platformApi.rename(id, name)))
  }
  return <>
    {Object.values(m.problems).map((p) => <div key={p} className="banner banner-warn">{p}</div>)}
    {!m.machines.length && <Card><Empty>No C64 has been connected yet. Set one up under <a href="/setup">Setup</a>.</Empty></Card>}
    {m.machines.map((x) => (
      <Card key={x.id} title={x.name} actions={<button className="btn btn-sm" onClick={() => rename(x.id, x.name)}>Rename</button>}>
        {x.interfaces.map((f) => (
          <div key={f.id} className="job">
            <div className="job-head"><span className={`badge badge-${f.online ? 'supported' : 'unknown'}`}>{f.online ? 'Online' : 'Offline'}</span>
              <strong>{KIND[f.kind] ?? f.kind}</strong><span className="muted">{f.product}{f.firmware && `, firmware ${f.firmware}`}{f.fpga && `, FPGA ${f.fpga}`}</span>
              {f.kind === 'teensyrom' && m.machines.length > 1 && (
                <label className="small">Is in <select value={x.id} onChange={(e) => act(async () => setM(await platformApi.attach(Number(e.target.value), f.id)))}>
                  {m.machines.map((o) => <option key={o.id} value={o.id}>{o.id === x.id ? 'its own' : o.name}</option>)}</select></label>)}
            </div>
          </div>))}
      </Card>))}
    <Card title="Storage" actions={<><a className="btn btn-sm" href="/files">Open Files</a><button className="btn btn-sm" onClick={() => act(async () => setM(await platformApi.refresh()))}>Look again</button></>}>
      <div className="table-wrap"><table className="table"><thead><tr><th>Storage</th><th>State</th><th>Copies</th><th>New files</th></tr></thead>
        <tbody>{m.volumes.map((v) => <tr key={v.id}><td>{v.label}</td><td>{v.available ? 'Connected' : 'Not connected'}</td><td>{v.copies}</td><td>{v.writable ? (v.folders.filter(Boolean).join(', ') || 'Allowed') : 'Not allowed'}</td></tr>)}</tbody></table></div>
    </Card>
  </>
}

function DrivesTab() {
  const act = useAct()
  const { status: device } = useLive()
  const [confirm, setConfirm] = useState<{ text: string; run: () => Promise<unknown> } | null>(null)
  const drives = device?.drives ?? []
  const usable = (c: string) => device?.capabilities?.usable?.[c] ?? false
  if (!device?.connected) return <Card><Empty>The C64 is not connected.</Empty></Card>
  const ask = (d: (typeof drives)[number], text: string, run: () => Promise<unknown>) =>
    (d.mounted ? setConfirm({ text: `${text} “${d.imageFile}” is in drive ${d.id.toUpperCase()}; a game using it can stop, and anything it has not finished saving is lost.`, run }) : act(run, 'Done'))
  return <div className="grid-2">
    {!drives.length && <Card><Empty>The C64 reports no drives.</Empty></Card>}
    {drives.map((d) => {
      const real = ['a', 'b'].includes(d.id)
      return (
        <Card key={d.id} title={real ? `Drive ${d.id.toUpperCase()}` : d.id}>
          <dl className="kv"><dt>Power</dt><dd>{d.enabled ? 'On' : 'Off'}</dd><dt>Number</dt><dd>{d.busId ?? 'not reported'}</dd>
            <dt>Type</dt><dd>{d.type || 'not reported'}</dd><dt>Disk</dt><dd>{d.imageFile || 'none'}</dd>
            <dt>Can be written</dt><dd>not reported by the C64</dd><dt>Last message</dt><dd>{d.lastError || 'none'}</dd></dl>
          {real && usable('driveControl') && <div className="row-actions">
            {d.enabled ? <button className="btn btn-sm" onClick={() => ask(d, 'Switch this drive off?', () => api.driveAction(d.id, 'off'))}>Switch off</button>
              : <button className="btn btn-sm" onClick={() => act(() => api.driveAction(d.id, 'on'), 'Drive on')}>Switch on</button>}
            <button className="btn btn-sm" disabled={!d.mounted} onClick={() => ask(d, 'Take the disk out?', () => api.driveAction(d.id, 'remove'))}>Eject</button>
            <button className="btn btn-sm" title="Resets the drive only, not the C64" onClick={() => ask(d, 'Reset this drive?', () => api.driveAction(d.id, 'reset'))}>Reset drive</button>
            {usable('driveMode') && <label className="small">Type <select value={d.type} onChange={(e) => { const t = e.target.value; ask(d, `Change to a ${t}?`, () => api.driveMode(d.id, t)) }}>
              {!['1541', '1571', '1581'].includes(d.type) && <option value={d.type}>{d.type || '?'}</option>}
              {['1541', '1571', '1581'].map((t) => <option key={t}>{t}</option>)}</select></label>}
          </div>}
        </Card>)
    })}
    <Modal open={!!confirm} title="Are you sure?" onClose={() => setConfirm(null)} footer={<><button className="btn" onClick={() => setConfirm(null)}>Cancel</button>
      <button className="btn btn-primary" onClick={() => { const c = confirm!; setConfirm(null); act(c.run, 'Done') }}>Continue</button></>}><p>{confirm?.text}</p></Modal>
  </div>
}

function CapabilitiesTab() {
  const act = useAct()
  const [r, setR] = useState<CapabilityReport | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { act(async () => setR(await platformApi.capabilities())) }, [act])
  if (!r) return <Spinner />
  const recheck = async () => { setBusy(true); await act(async () => setR(await platformApi.recheck()), 'Checked'); setBusy(false) }
  return <>
    <Card title={r.product || 'No C64'} actions={<>
      <button className="btn btn-sm" onClick={recheck} disabled={busy} title="Nothing is reset, started or written. Stop the C64's picture and sound first.">{busy ? <Spinner /> : 'Check again'}</button>
      <button className="btn btn-sm" onClick={() => act(async () => saveJson('c64-status.json', await platformApi.report()))}>Export status</button></>}>
      <p className="muted">{r.simulated ? 'Simulated. ' : ''}{r.firmware && `Firmware ${r.firmware}, FPGA ${r.fpga || 'unknown'}, API ${r.apiVersion || 'unknown'}.`} The export has no addresses, names, paths or titles.</p>
      {r.changes && <div className="banner banner-info"><strong>Since firmware {r.changes.from}:</strong>{' '}
        {r.changes.features.length ? r.changes.features.map((f) => `${f.label}: ${f.before} → ${f.now}`).join('; ') : 'no differences.'}</div>}
      <div className="table-wrap"><table className="table"><thead><tr><th>Function</th><th>State</th><th>Usable now</th><th>Why</th></tr></thead>
        <tbody>{r.features.map((f) => <tr key={f.name}><td>{f.label}</td><td><CapBadge state={f.state} /></td><td>{f.usableNow ? 'Yes' : 'No'}</td>
          <td title={f.evidence}>{f.reason}{f.checkedAt && <span className="muted small"> {new Date(f.checkedAt * 1000).toLocaleString()}</span>}</td></tr>)}</tbody></table></div>
      <p className="muted small">{r.note}</p>
    </Card>
  </>
}

const show = (v: unknown) => (v === '' || v === null || v === undefined ? '–' : String(v))

function SettingsTab() {
  const act = useAct()
  const [groups, setGroups] = useState<{ name: string; private: boolean }[] | null>(null)
  const [snaps, setSnaps] = useState<Snapshot[]>([])
  const [open, setOpen] = useState<string | null>(null)
  const [items, setItems] = useState<SettingItem[] | null>(null)
  const [q, setQ] = useState('')
  const [diff, setDiff] = useState<{ id: string; sameFirmware: boolean; differences: SettingDiff[] } | null>(null)
  const load = useCallback(() => act(async () => {
    try { const r = await platformApi.settingGroups(); setGroups(r.groups); setSnaps(r.snapshots) } catch (e) { setGroups([]); throw e }
  }), [act])
  useEffect(() => { load() }, [load])
  const pick = (name: string) => { setOpen(name); setItems(null); act(async () => setItems((await platformApi.settingGroup(name)).items)) }
  const importFile = (f: File | undefined) => f && act(async () => { await platformApi.snapshotImport(JSON.parse(await f.text())); load() }, 'Imported')
  if (!groups) return <Spinner />
  const shown = items?.filter((i) => i.name.toLowerCase().includes(q.toLowerCase()))
  return <>
    <Card title="Settings on the C64">
      <p className="muted small">For reading. To change one, use the C64's own menu. Passwords, addresses and other private values are never shown or saved.</p>
      {!groups.length && <Empty>The C64 gave no settings.</Empty>}
      <div className="chips">{groups.map((g) => <button key={g.name} className={`chip ${open === g.name ? 'on' : ''}`} onClick={() => pick(g.name)}>{g.private ? '🔒 ' : ''}{g.name}</button>)}</div>
      {open && <>
        <div className="pane-top" style={{ marginTop: '.75rem' }}><input type="search" placeholder={`Search in ${open}`} aria-label="Search settings" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        {!shown ? <Spinner /> : <div className="table-wrap"><table className="table"><thead><tr><th>Setting</th><th>Now</th><th>Standard</th><th>Choices</th></tr></thead>
          <tbody>{shown.map((i) => <tr key={i.name}><td>{i.name}</td><td>{show(i.current)}</td><td>{show(i.default)}</td>
            <td className="muted small">{i.values?.length ? i.values.slice(0, 12).join(', ') + (i.values.length > 12 ? ' …' : '') : i.min !== undefined ? `${i.min} to ${i.max}` : ''}</td></tr>)}</tbody></table></div>}
      </>}
    </Card>
    <Card title="Snapshots" actions={<>
      <button className="btn btn-sm" onClick={() => act(async () => { await platformApi.snapshot(); load() }, 'Saved on this PC')}>Save now</button>
      <label className="btn btn-sm">Import<input type="file" accept="application/json" hidden onChange={(e) => importFile(e.target.files?.[0])} /></label></>}>
      <p className="muted small">A list of values on this PC, to see what changed after an update. It is separate from what the C64 keeps itself, and can't be written back.</p>
      {snaps.map((s) => <div key={s.id} className="job job-head"><span style={{ flex: 1 }}>{s.id}, {s.product} {s.firmware}, {s.items} settings</span>
        <button className="btn btn-sm" onClick={() => act(async () => setDiff({ id: s.id, ...(await platformApi.compare(s.id)) }))}>Compare with now</button>
        <button className="btn btn-sm" onClick={() => act(async () => saveJson(`c64-settings-${s.id}.json`, await platformApi.snapshotExport(s.id)))}>Export</button></div>)}
      {diff && <>
        {!diff.sameFirmware && <div className="banner banner-warn">This snapshot is from another product or firmware.</div>}
        <h3>{diff.differences.length ? `${diff.differences.length} differences with ${diff.id}` : `No differences with ${diff.id}`}</h3>
        <ul>{diff.differences.map((d) => <li key={d.category + d.name}>{d.category}, {d.name}: {show(d.saved)} → {d.gone ? 'no longer there' : show(d.current)}</li>)}</ul></>}
    </Card>
  </>
}

function InputTab() {
  const act = useAct()
  const [st, setSt] = useState<Awaited<ReturnType<typeof platformApi.input>> | null>(null)
  const load = useCallback(async () => setSt(await platformApi.input()), [])
  useEffect(() => { act(load) }, [act, load])
  useVisiblePoll(load, 1000)
  if (!st) return <Spinner />
  return (
    <Card title="What is held down" actions={<button className="btn btn-sm btn-primary" onClick={() => act(async () => { await api.releaseAll(); await load() }, 'Everything released')}>Release all</button>}>
      <p className="muted small">Looks once a second while this page is open. Nothing here is saved.</p>
      <div className="grid-2">
        <div><h3>Asked by the console</h3>{st.requested.length ? <ul>{st.requested.map((h) => <li key={h.key}>{h.key}, {h.heldFor} s</li>)}</ul> : <p className="muted">Nothing.</p>}</div>
        <div><h3>Reported by the C64</h3>{st.observed ? <pre className="c64-dir">{JSON.stringify(st.observed, null, 1)}</pre> : <p className="muted">This firmware does not report it.</p>}</div>
      </div>
    </Card>
  )
}

import { BROWSER_PLAY } from '../edition'
import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Card, Empty, Modal } from '../components/common'
import { useToast } from '../components/Toasts'
import { errorMessage } from '../services/api'
import { platformApi, saveJson } from '../services/platformApi'
import type { Problem, Project } from '../services/platformApi'
import './platform.css'

/** AI Studio: write Commodore BASIC, check it, try it in the browser, load it into the C64. */
export function StudioPage() {
  const toast = useToast()
  const navigate = useNavigate()
  const [list, setList] = useState<{ id: string; name: string; updatedAt: string }[]>([])
  const [p, setP] = useState<Project | null>(null)
  const [text, setText] = useState('')
  const [problems, setProblems] = useState<Problem[]>([])
  const [askLoad, setAskLoad] = useState(false)
  const act = useCallback(async (fn: () => Promise<unknown>, ok?: string) => {
    try { await fn(); if (ok) toast(ok, 'ok') } catch (e) { toast(errorMessage(e), 'error') }
  }, [toast])
  const load = useCallback(() => act(async () => setList((await platformApi.projects()).projects)), [act])
  useEffect(() => { load() }, [load])
  const show = (x: Project) => { setP(x); setText(x.source); setProblems(x.check) }
  const dirty = !!p && text !== p.source
  useEffect(() => {
    if (!dirty) return
    const t = window.setTimeout(() => { platformApi.checkBasic(text).then((r) => setProblems(r.check)).catch(() => {}) }, 400)
    return () => window.clearTimeout(t)
  }, [text, dirty])
  useEffect(() => {
    if (!dirty) return
    const stop = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', stop)
    return () => window.removeEventListener('beforeunload', stop)
  }, [dirty])
  const open = (id: string) => { if (!dirty || window.confirm('Your changes are not saved. Open another project anyway?')) act(async () => show(await platformApi.project(id))) }
  const save = async () => { const x = await platformApi.saveProject(p!.id, { source: text }); show(x); load(); return x }
  const create = () => { const name = window.prompt('Name of the project'); if (name) act(async () => { show(await platformApi.createProject(name)); load() }) }
  const importFile = (f: File | undefined) => f && act(async () => { show(await platformApi.importProject(JSON.parse(await f.text()))); load() }, 'Imported')
  const errors = problems.filter((x) => !x.warning).length
  return (
    <div className="page">
      <div className="page-head"><h1>AI Studio</h1><button className="btn" onClick={create}>New project</button>
        <label className="btn btn-ghost">Import<input type="file" accept="application/json" hidden onChange={(e) => importFile(e.target.files?.[0])} /></label></div>
      <div className="studio">
        <Card title={p ? p.name : 'BASIC'} actions={p && <>
          <button className="btn btn-sm" disabled={!dirty} onClick={() => act(save, 'Saved')}>Save</button>
          {BROWSER_PLAY && <button className="btn btn-sm btn-primary" disabled={errors > 0} onClick={() => act(async () => { await save(); const r = await platformApi.projectToLibrary(p.id); navigate(`/emulate/${r.gameId}`) })}>Try in browser</button>}
          <button className="btn btn-sm" disabled={errors > 0} onClick={() => setAskLoad(true)}>Load on C64</button></>}>
          {p ? <textarea aria-label="Program" spellCheck={false} autoCapitalize="off" value={text} onChange={(e) => setText(e.target.value)} />
            : <Empty>Open a project, or make a new one. AI agents connected to the console can write projects here too.</Empty>}
          {p && <div className="row-actions"><a className="btn btn-sm btn-ghost" href={`/api/projects/${p.id}/build.prg`}>Download PRG</a>
            <button className="btn btn-sm btn-ghost" onClick={() => saveJson(`${p.name}.json`, { kind: 'c64-basic-project', name: p.name, source: p.source })}>Export project</button>
            <span className="muted small">Colours and keys: {'{clr} {red} {down} {rvon}'} or {'{$93}'}</span></div>}
        </Card>
        <div>
          {p && <Card title={errors ? `${errors} to fix` : 'Ready to run'}>
            <ul className="problems">{problems.map((x, i) => <li key={i} className={x.warning ? 'muted' : 'error-text'}>Row {x.row}: {x.message}</li>)}
              {!problems.length && <li className="muted">No problems found.</li>}</ul></Card>}
          {p && p.history.length > 0 && <Card title="Earlier versions"><ul className="problems">{p.history.slice(0, 10).map((h, i) => (
            <li key={h.at + i}><button className="linklike" onClick={() => act(async () => setText((await platformApi.projectVersion(p.id, i)).source), 'Shown. Save to keep it.')}>{new Date(h.at).toLocaleString()}</button></li>))}</ul></Card>}
          <Card title="Projects">{!list.length ? <Empty>None yet.</Empty> : <ul className="problems">{list.map((x) => <li key={x.id}><button className="linklike" onClick={() => open(x.id)}>{x.name}</button></li>)}</ul>}</Card>
        </div>
      </div>
      <Modal open={askLoad} title="Load on the C64?" onClose={() => setAskLoad(false)} footer={<><button className="btn" onClick={() => setAskLoad(false)}>Cancel</button>
        <button className="btn btn-primary" onClick={() => { setAskLoad(false); act(async () => { await save(); toast((await platformApi.loadProject(p!.id)).message, 'ok') }) }}>Load</button></>}>
        <p>The C64 restarts, then the program is put in its memory and not started. What is running or in memory now is lost.</p></Modal>
    </div>
  )
}

import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { CodeEditor } from '../components/CodeEditor'
import type { EditorHandle } from '../components/CodeEditor'
import { Card, Empty, Modal } from '../components/common'
import { DrawDialog } from '../components/DrawEditors'
import { StudioCourse } from '../components/StudioCourse'
import { useToast } from '../components/Toasts'
import { BROWSER_PLAY } from '../edition'
import { errorMessage } from '../services/api'
import { platformApi, saveJson } from '../services/platformApi'
import type { Block, Details, Language, Project, TryResult } from '../services/platformApi'
import { C64_ERRORS, diff, explainStop, nextLine } from '../services/studioText'
import './platform.css'

const hex = (n: number) => `$${n.toString(16).toUpperCase().padStart(4, '0')}`
const LANGUAGE: Record<Language, string> = { 'basic-v2': 'BASIC', asm6502: '6502 assembly' }

/** Two texts, line by line. */
function Diff({ before, after }: { before: string; after: string }) {
  const rows = diff(before, after)
  if (rows.every((r) => r.kind === 'same')) return <p className="muted">The texts are the same.</p>
  return <pre className="code-sample diff">{rows.map((r, i) => <span key={i} className={`d-${r.kind}`}>{r.kind === 'old' ? '- ' : r.kind === 'new' ? '+ ' : '  '}{r.text}{'\n'}</span>)}</pre>
}

/** AI Studio: write BASIC or 6502 assembly, check and test it, try it in the browser, load it into the C64. */
export function StudioPage() {
  const toast = useToast()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const course = params.get('tab') === 'course'
  const [list, setList] = useState<{ id: string; name: string; updatedAt: string; language: Language }[]>([])
  const [p, setP] = useState<Project | null>(null)
  const [text, setText] = useState('')
  const [blocks, setBlocks] = useState<Block[]>([])
  const [info, setInfo] = useState<Details | null>(null)
  const [ask, setAsk] = useState<'load' | 'draw' | 'renumber' | 'ai' | 'new' | null>(null)
  const [compare, setCompare] = useState<{ title: string; source: string; use: string } | null>(null)
  const [numbers, setNumbers] = useState({ start: 10, step: 10 })
  const [ran, setRan] = useState<TryResult | null>(null)
  const [inputs, setInputs] = useState('')
  const [question, setQuestion] = useState('')
  const [help, setHelp] = useState<{ answer: string; source: string | null; sent: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [fresh, setFresh] = useState<{ name: string; language: Language }>({ name: '', language: 'basic-v2' })
  const editor = useRef<EditorHandle>(null)
  const act = useCallback(async (fn: () => Promise<unknown>, ok?: string) => {
    try { await fn(); if (ok) toast(ok, 'ok') } catch (e) { toast(errorMessage(e), 'error') }
  }, [toast])
  const load = useCallback(() => act(async () => setList((await platformApi.projects()).projects)), [act])
  useEffect(() => { load() }, [load])
  const show = (x: Project) => { setP(x); setText(x.source); setBlocks(x.blocks ?? []); setRan(null); setHelp(null) }
  const language = p?.language ?? 'basic-v2'
  const dirty = !!p && (text !== p.source || JSON.stringify(blocks) !== JSON.stringify(p.blocks ?? []))
  useEffect(() => {
    if (!p) return
    const t = window.setTimeout(() => { platformApi.checkText(text, language, blocks).then(setInfo).catch(() => {}) }, 300)
    return () => window.clearTimeout(t)
  }, [p, text, language, blocks])
  useEffect(() => {
    if (!dirty) return
    const stop = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', stop)
    return () => window.removeEventListener('beforeunload', stop)
  }, [dirty])
  const leave = () => !dirty || window.confirm('Your changes are not saved. Go on and lose them?')
  const open = (id: string) => { if (leave()) act(async () => show(await platformApi.project(id))) }
  const save = async () => { const x = await platformApi.saveProject(p!.id, { source: text, blocks, seen: p!.updatedAt }); setP(x); load(); return x }
  const create = (name: string, lang: Language, source?: string) => act(async () => { show(await platformApi.createProject(name, lang, source)); setAsk(null); load() })
  const importFile = (f: File | undefined) => f && leave() && act(async () => {
    if (/\.json$/i.test(f.name)) { show(await platformApi.importProject(JSON.parse(await f.text()))); toast('Imported', 'ok') }
    else {
      const x = await platformApi.importProgram(f)
      show(x)
      toast(x.imported.machineCode ? `Only the BASIC part was read. The file also holds ${x.imported.machineCode} bytes of machine code.`
        : x.imported.exact ? 'Imported' : 'Imported. Building this text gives slightly different bytes than the original file.', x.imported.exact ? 'ok' : 'info')
    }
    load()
  })
  const download = () => act(async () => { if (dirty) await save(); const a = document.createElement('a'); a.href = `/api/projects/${p!.id}/build.prg`; a.download = ''; a.click() })
  const test = () => act(async () => setRan(await platformApi.tryProgram(text, language, inputs.split('\n').filter((l, i, all) => l || i < all.length - 1))))
  const problems = info?.check ?? []
  const errors = problems.filter((x) => !x.warning).length
  const tab = (t: string) => { if (t === 'course' ? leave() : true) setParams(t ? { tab: t } : {}); if (t === 'course') setP(null) }
  return (
    <div className="page">
      <div className="page-head"><h1>AI Studio</h1>
        <div className="seg" role="tablist"><button role="tab" aria-selected={!course} className={`seg-btn ${course ? '' : 'on'}`} onClick={() => tab('')}>Projects</button>
          <button role="tab" aria-selected={course} className={`seg-btn ${course ? 'on' : ''}`} onClick={() => tab('course')}>30-day course</button></div>
        {!course && <><button className="btn" onClick={() => { if (leave()) setAsk('new') }}>New project</button>
          <label className="btn btn-ghost">Import<input type="file" accept=".json,.prg,.p00,.bas,.txt,.asm,.s,.a65" hidden onChange={(e) => { importFile(e.target.files?.[0]); e.target.value = '' }} /></label></>}</div>
      {course ? <StudioCourse onProject={(name, source, lang) => { setParams({}); create(name, lang, source) }} /> : (
      <div className="studio">
        <div>
        <Card title={p ? `${p.name}${dirty ? ' (not saved)' : ''}` : 'Program'} actions={p && <>
          <button className="btn btn-sm" disabled={!dirty} onClick={() => act(save, 'Saved')}>Save</button>
          <button className="btn btn-sm" disabled={errors > 0} onClick={test}>Quick test</button>
          {BROWSER_PLAY && <button className="btn btn-sm btn-primary" disabled={errors > 0} onClick={() => act(async () => { if (dirty) await save(); const r = await platformApi.projectToLibrary(p.id); navigate(`/emulate/${r.gameId}`) })}>Try in browser</button>}
          <button className="btn btn-sm" disabled={errors > 0} onClick={() => setAsk('load')}>Load on C64</button></>}>
          {p ? <CodeEditor ref={editor} value={text} onChange={setText} language={language} problems={problems} />
            : <Empty>Open a project, or make a new one. New to programming? Try the 30-day course.</Empty>}
          {p && <div className="row-actions">
            {language === 'basic-v2' && <><button className="btn btn-sm btn-ghost" onClick={() => setAsk('draw')}>Draw</button><button className="btn btn-sm btn-ghost" onClick={() => setAsk('renumber')}>Renumber</button></>}
            <button className="btn btn-sm btn-ghost" onClick={() => setAsk('ai')}>Ask the AI</button>
            {dirty && <button className="btn btn-sm btn-ghost" onClick={() => setCompare({ title: 'What you changed', source: p.source, use: 'Undo all changes' })}>Show changes</button>}
            <button className="btn btn-sm btn-ghost" disabled={errors > 0} onClick={download}>Download PRG</button>
            <button className="btn btn-sm btn-ghost" onClick={() => saveJson(`${p.name}.json`, { kind: 'c64-basic-project', name: p.name, source: text, language, blocks })}>Export project</button></div>}
          {p && language === 'basic-v2' && <p className="muted small">Colors and keys: {'{clr} {red} {down} {rvon}'} or {'{$93}'}</p>}
        </Card>
        {ran && <Card title="Quick test" actions={<button className="btn btn-sm btn-ghost" onClick={() => setRan(null)}>Close</button>}>
          <pre className="code-sample" aria-label="What the program printed">{ran.output || 'Nothing was printed.'}</pre>
          <p>{ran.stopped.startsWith('?') && <strong>{ran.stopped}. </strong>}{explainStop(ran.stopped)}
            {/ IN (\d+)$/.test(ran.stopped) && <> <button className="linklike" onClick={() => { const n = / IN (\d+)$/.exec(ran.stopped)![1]; editor.current?.goTo(text.split('\n').findIndex((l) => new RegExp(`^\\s*${n}(\\D|$)`).test(l)) + 1) }}>Go to that line</button></>}</p>
          {ran.registers && <p className="small">A={ran.registers.a} X={ran.registers.x} Y={ran.registers.y} carry={ran.registers.carry}</p>}
          <label>Typed answers or keys, one per line<textarea className="inputs" rows={2} value={inputs} onChange={(e) => setInputs(e.target.value)} /></label>
          <p className="muted small">This test runs on the computer and knows text, sums and memory. For pictures and sound use the browser emulator.</p></Card>}
        </div>
        <div>
          {p && <Card title={errors ? `${errors} to fix` : 'Ready to run'}>
            <ul className="problems">{problems.map((x, i) => <li key={i}><button className={`linklike ${x.warning ? 'muted' : 'error-text'}`} onClick={() => editor.current?.goTo(x.row)}>Row {x.row}</button> {x.message}</li>)}
              {!problems.length && <li className="muted">No problems found.</li>}</ul>
            <details><summary className="small">What do the C64's own error messages mean?</summary><dl className="small">{C64_ERRORS.map(([n, t]) => <div key={n}><dt>?{n} ERROR</dt><dd>{t}</dd></div>)}</dl></details></Card>}
          {p && info && <Card title="Memory">
            {info.memory.warnings.map((w) => <p key={w} className="error-text">{w}</p>)}
            {info.size !== null && <p>{info.size.toLocaleString()} bytes</p>}
            <table className="small mem"><tbody>{info.memory.areas.map((a, i) => <tr key={i} className={a.fixed ? 'muted' : ''}><td>{hex(a.start)}-{hex(a.end)}</td><td>{a.name}</td>
              <td>{!a.fixed && blocks.some((b) => b.name === a.name && b.start === a.start) && <button className="linklike" aria-label={`Remove ${a.name}`} onClick={() => setBlocks(blocks.filter((b) => !(b.name === a.name && b.start === a.start)))}>Remove</button>}</td></tr>)}</tbody></table>
            <button className="btn btn-sm btn-ghost" onClick={() => {
              const got = window.prompt('Name, start and size of a part of memory that you use, for example: Tune, $1000, 4096')?.split(',').map((x) => x.trim())
              if (!got) return
              const num = (x = '') => x.startsWith('$') ? parseInt(x.slice(1), 16) : Number(x)
              const b = { name: got[0], start: num(got[1]), size: num(got[2]) }
              if (!b.name || !(b.start >= 0 && b.start <= 65535) || !(b.size >= 1 && b.size <= 65536)) toast('Write a name, a start and a size, with commas between them.', 'error')
              else setBlocks([...blocks, b])
            }}>Add a part</button>
            {info.symbols.length > 0 && <details><summary className="small">Labels ({info.symbols.length})</summary><ul className="problems small">{info.symbols.map((s) => <li key={s.name}>{hex(s.value & 0xffff)} {s.name}</li>)}</ul></details>}</Card>}
          {p && p.history.length > 0 && <Card title="Earlier versions"><ul className="problems">{p.history.slice(0, 30).map((h, i) => (
            <li key={h.at + i}><button className="linklike" onClick={() => act(async () => setCompare({ title: `Version of ${new Date(h.at).toLocaleString()}`, source: (await platformApi.projectVersion(p.id, i)).source, use: 'Go back to this version' }))}>{new Date(h.at).toLocaleString()}</button></li>))}</ul></Card>}
          <Card title="Projects">{!list.length ? <Empty>None yet.</Empty> : <ul className="problems">{list.map((x) => <li key={x.id}><button className="linklike" onClick={() => open(x.id)}>{x.name}</button>{x.language === 'asm6502' && <span className="muted small"> 6502</span>}</li>)}</ul>}</Card>
        </div>
      </div>)}
      <Modal open={ask === 'new'} title="New project" onClose={() => setAsk(null)} footer={<><button className="btn" onClick={() => setAsk(null)}>Cancel</button>
        <button className="btn btn-primary" disabled={!fresh.name.trim()} onClick={() => create(fresh.name, fresh.language)}>Make it</button></>}>
        <label>Name <input value={fresh.name} maxLength={60} onChange={(e) => setFresh({ ...fresh, name: e.target.value })} /></label>
        <label>Language <select value={fresh.language} onChange={(e) => setFresh({ ...fresh, language: e.target.value as Language })}>{(Object.keys(LANGUAGE) as Language[]).map((l) => <option key={l} value={l}>{LANGUAGE[l]}</option>)}</select></label></Modal>
      <Modal open={ask === 'renumber'} title="Renumber" onClose={() => setAsk(null)} footer={<><button className="btn" onClick={() => setAsk(null)}>Cancel</button>
        <button className="btn btn-primary" onClick={() => act(async () => { const r = await platformApi.renumber(text, numbers.start, numbers.step); setText(r.source); setAsk(null); toast(r.missing.length ? `Done. These lines were not there and stay as they are: ${r.missing.join(', ')}` : 'Done. Save to keep it.', r.missing.length ? 'info' : 'ok') })}>Renumber</button></>}>
        <p>All lines get new numbers, also behind GOTO, GOSUB, THEN, ON, RUN and LIST.</p>
        <label>First line <input type="number" min={0} value={numbers.start} onChange={(e) => setNumbers({ ...numbers, start: Number(e.target.value) })} /></label>
        <label>Step <input type="number" min={1} value={numbers.step} onChange={(e) => setNumbers({ ...numbers, step: Number(e.target.value) })} /></label></Modal>
      <Modal open={!!compare} title={compare?.title ?? ''} onClose={() => setCompare(null)} footer={<><button className="btn" onClick={() => setCompare(null)}>Close</button>
        <button className="btn btn-primary" onClick={() => { const c = compare!; if (c.use === 'Undo all changes' || leave()) { setText(c.source); setCompare(null); toast('Put back. Save to keep it.', 'ok') } }}>{compare?.use}</button></>}>
        <p className="small muted">Lines with - are only in that version, lines with + only in your text now.</p>
        {compare && <Diff before={compare.source} after={text} />}</Modal>
      <Modal open={ask === 'ai'} title="Ask the AI about this program" onClose={() => setAsk(null)} footer={<><button className="btn" onClick={() => setAsk(null)}>Close</button>
        <button className="btn btn-primary" disabled={busy || !question.trim()} onClick={async () => { setBusy(true); await act(async () => setHelp(await platformApi.assist(text, language, question))); setBusy(false) }}>{busy ? 'Asking' : 'Ask'}</button></>}>
        <label>Your question <input value={question} maxLength={500} placeholder="Why does the ball leave a trail?" onChange={(e) => setQuestion(e.target.value)} /></label>
        <p className="muted small">Asking sends your question and this program to the AI. It can't save, build or run anything.</p>
        {help && <><p style={{ whiteSpace: 'pre-wrap' }}>{help.answer}</p>
          {help.source && <><h3>Suggested change</h3><Diff before={text} after={help.source} />
            <button className="btn" onClick={() => { setText(help.source!); setHelp(null); setAsk(null); toast('Put in the editor. Read it, test it, then save.', 'ok') }}>Put this in the editor</button></>}</>}</Modal>
      {ask === 'draw' && <DrawDialog line={nextLine(text)} onClose={() => setAsk(null)} onAdd={(source, block) => {
        setText((t) => `${t.replace(/\n*$/, t.trim() ? '\n' : '')}${source}`)
        if (block) setBlocks((b) => [...b.filter((x) => x.name !== block.name), block])
        toast('Added. Save to keep it.', 'ok')
      }} />}
      <Modal open={ask === 'load'} title="Load on the C64?" onClose={() => setAsk(null)} footer={<><button className="btn" onClick={() => setAsk(null)}>Cancel</button>
        <button className="btn btn-primary" onClick={() => { setAsk(null); act(async () => { if (dirty) await save(); toast((await platformApi.loadProject(p!.id)).message, 'ok') }) }}>Load</button></>}>
        <p>The C64 restarts, then the program is put in its memory and not started. What is running or in memory now is lost.</p></Modal>
    </div>
  )
}

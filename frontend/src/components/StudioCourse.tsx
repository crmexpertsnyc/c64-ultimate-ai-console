import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage, get, post, request } from '../services/api'
import type { Language } from '../services/platformApi'
import { CodeEditor } from './CodeEditor'
import { Card, Spinner } from './common'
import { useToast } from './Toasts'

interface Overview { days: { day: number; title: string; topic: string; goal: string; done: boolean; started: boolean }[]; done: number; next: number | null; doneToday: boolean }
interface Lesson { day: number; title: string; topic: string; goal: string; text: string[]; example: string; exercise: string; starter: string; language: Language
  hints: string[]; source: string | null; done: boolean; tries: number; solution: string | null }
interface Result { passed: boolean; message: string; output: string }

/** The 30-day course: read, look at an example, do the exercise, have it tested. */
export function StudioCourse({ onProject }: { onProject: (name: string, source: string, language: Language) => void }) {
  const toast = useToast()
  const [all, setAll] = useState<Overview | null>(null)
  const [x, setX] = useState<Lesson | null>(null)
  const [text, setText] = useState('')
  const [hints, setHints] = useState(0)
  const [result, setResult] = useState<Result | null>(null)
  const [answer, setAnswer] = useState(false)
  const kept = useRef('')
  const load = useCallback(() => get<Overview>('/api/course').then(setAll).catch((e) => toast(errorMessage(e), 'error')), [toast])
  useEffect(() => { load() }, [load])
  const put = useCallback((day: number, source: string) => { kept.current = source; return request('PUT', `/api/course/${day}`, { source }) }, [])
  const open = async (day: number) => {
    try {
      if (x && text !== kept.current) await put(x.day, text)
      const l = await get<Lesson>(`/api/course/${day}`)
      kept.current = l.source ?? l.starter
      setX(l); setText(kept.current); setHints(0); setResult(null); setAnswer(false)
      window.scrollTo({ top: 0 })
    } catch (e) { toast(errorMessage(e), 'error') }
  }
  useEffect(() => {
    if (!x || text === kept.current) return
    const t = window.setTimeout(() => { put(x.day, text).catch((e) => toast(errorMessage(e), 'error')) }, 1200)
    return () => window.clearTimeout(t)
  }, [text, x, put, toast])
  const check = async () => {
    try { const r = await post<Result & { lesson: Lesson }>(`/api/course/${x!.day}/check`, { source: text }); kept.current = text; setResult(r); setX(r.lesson); load() } catch (e) { toast(errorMessage(e), 'error') }
  }
  if (!all) return <Spinner />
  if (!x) return (
    <Card title="Learn to program in 30 days" actions={all.next && <button className="btn btn-primary" onClick={() => open(all.next!)}>{all.done ? `Go on with day ${all.next}` : 'Start with day 1'}</button>}>
      <p>{all.done === 30 ? 'You did all 30 lessons.' : `${all.done} of 30 done.${all.doneToday ? ' You finished one today.' : ' One lesson a day is enough.'}`}</p>
      <ol className="course-list">{all.days.map((d, i) => <li key={d.day}>
        {(i === 0 || all.days[i - 1].topic !== d.topic) && <h3>{d.topic}</h3>}
        <button className="linklike" onClick={() => open(d.day)}>Day {d.day}: {d.title}</button> <span className="muted small">{d.goal}</span>{' '}{d.done ? <span className="tag">Done</span> : d.started && <span className="tag">Started</span>}</li>)}</ol>
      {all.done > 0 && <button className="btn btn-sm btn-ghost" onClick={async () => { if (window.confirm('Start again? Your answers and progress in this course are removed.')) { await request('DELETE', '/api/course').catch(() => {}); load() } }}>Start the course again</button>}
    </Card>)
  return (
    <div className="studio">
      <div>
        <Card title={`Day ${x.day}: ${x.title}`} actions={<button className="btn btn-sm" onClick={async () => { if (text !== kept.current) await put(x.day, text).catch(() => {}); setX(null); load() }}>All lessons</button>}>
          <p><strong>Goal:</strong> {x.goal}</p>
          {x.text.map((t) => <p key={t}>{t}</p>)}
          <h3>Example</h3><pre className="code-sample">{x.example}</pre>
          <button className="btn btn-sm" onClick={() => onProject(`Day ${x.day} example`, x.example, x.language)}>Open the example as a project</button>
        </Card>
        <Card title="Your turn" actions={<button className="btn btn-primary btn-sm" onClick={check}>Test my program</button>}>
          <p>{x.exercise}</p>
          <CodeEditor label="Your exercise" value={text} onChange={setText} language={x.language} problems={[]} />
          <div className="row-actions">
            <button className="btn btn-sm" onClick={() => onProject(`Day ${x.day}`, text, x.language)}>Open as a project</button>
            {hints < x.hints.length && <button className="btn btn-sm btn-ghost" onClick={() => setHints(hints + 1)}>Give me a hint</button>}
            <button className="btn btn-sm btn-ghost" onClick={() => { if (window.confirm('Put the starting text back? Your answer is replaced.')) setText(x.starter) }}>Start over</button>
            {x.solution && <button className="btn btn-sm btn-ghost" onClick={() => setAnswer(!answer)}>{answer ? 'Hide the answer' : 'Show an answer'}</button>}</div>
          {x.hints.slice(0, hints).map((h) => <p key={h} className="small">Hint: {h}</p>)}
          {answer && x.solution && <pre className="code-sample">{x.solution}</pre>}
        </Card>
      </div>
      <div aria-live="polite">
        <Card title={result ? (result.passed ? 'Passed' : 'Not yet') : x.done ? 'Done' : 'Result'}>
          <p>{result ? result.message : x.done ? 'You passed this exercise. You can still change it and test again.' : 'Test your program to see if it does what is asked.'}</p>
          {result?.output && <pre className="code-sample">{result.output}</pre>}
          <p className="muted small">The test runs on this computer. Your answer is saved as you type.</p>
          {(result?.passed || x.done) && x.day < 30 && <button className="btn btn-primary" onClick={() => open(x.day + 1)}>Day {x.day + 1}</button>}
        </Card>
      </div>
    </div>)
}

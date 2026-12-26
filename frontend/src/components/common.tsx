import type { ReactNode } from 'react'
import { useDialog } from '../hooks/useDialog'
import { errorMessage, post } from '../services/api'
import type { SortOrder } from '../services/api'
import type { AuditEntry, CapState, LaunchJob } from '../shared/types'
import { useToast } from './Toasts'

export function Card({ title, actions, children, className = '' }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string
}) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h2>{title}</h2>}
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  )
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value ?? '—'}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  )
}

export function Dot({ tone }: { tone: 'ok' | 'warn' | 'bad' | 'idle' }) {
  return <span className={`dot dot-${tone}`} aria-hidden />
}

const CAP_TEXT: Record<CapState, string> = {
  supported: 'Supported', unsupported: 'Unsupported', unverified: 'Unverified', unknown: 'Unknown',
}

export function CapBadge({ state }: { state: CapState }) {
  return <span className={`badge badge-${state}`}>{CAP_TEXT[state]}</span>
}

export function Modal({ open, title, onClose, children, footer }: {
  open: boolean; title: string; onClose: () => void; children: ReactNode; footer?: ReactNode
}) {
  const box = useDialog(open, onClose)
  if (!open) return null
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div ref={box} className="modal" role="dialog" aria-modal aria-label={title} onClick={(e) => e.stopPropagation()}>
        <header className="card-head"><h2>{title}</h2><button className="btn btn-ghost" onClick={onClose} aria-label="Close">✕</button></header>
        <div className="modal-body">{children}</div>
        {footer && <footer className="modal-foot">{footer}</footer>}
      </div>
    </div>
  )
}

export function Spinner() {
  return <span className="spinner" aria-label="loading" />
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

/** Order of a list of games. Games without a known year come last. */
export function SortBy<T extends string = 'title'>({ value, onChange, others = [['title' as T, 'Title']] }: {
  value: T | 'year' | 'year_desc'; onChange: (s: T | 'year' | 'year_desc') => void; others?: [T, string][]
}) {
  const up = value === 'year', down = value === 'year_desc'
  return (
    <div className="sort-by" role="group" aria-label="Sort by">
      <span className="muted small">Sort by:</span>
      {others.map(([k, label]) => <button key={k} type="button" className={`chip ${value === k ? 'on' : ''}`} aria-pressed={value === k} onClick={() => onChange(k)}>{label}</button>)}
      <button type="button" className={`chip ${up || down ? 'on' : ''}`} aria-pressed={up || down} onClick={() => onChange(up ? 'year_desc' : 'year')}
        title="Click again to turn the order around. Games without a known year come last.">{up ? 'Year ▲ oldest first' : down ? 'Year ▼ newest first' : 'Year ▲▼'}</button>
    </div>
  )
}

/** For lists that are already here: by year, unknown last, otherwise in the order they came. */
export function byYear<T>(rows: T[], sort: SortOrder, year: (r: T) => number | null | undefined): T[] {
  if (sort === 'title') return rows
  const sign = sort === 'year_desc' ? -1 : 1
  return [...rows].sort((a, b) => Number(!year(a)) - Number(!year(b)) || sign * ((year(a) || 0) - (year(b) || 0)))
}

export function LaunchProgress({ job }: { job: LaunchJob | null }) {
  const toast = useToast()
  if (!job) return null
  const stop = () => post(`/api/launches/${job.id}/cancel`).catch((e) => toast(errorMessage(e), 'error'))
  const icon = { pending: '·', running: '▶', ok: '✓', skipped: '–', failed: '✕' }
  return (
    <div className={`launch launch-${job.status}`}>
      <div className="launch-head">
        <strong>{job.title}</strong>
        <span className="muted"> · {job.method.replace(/_/g, ' ')}</span>
        <span className={`badge badge-${job.status === 'done' ? 'supported' : job.status === 'failed' ? 'unsupported' : 'unverified'}`}>
          {job.status}
        </span>
        {job.status === 'running' && <button className="btn btn-sm" onClick={stop} title="Nothing more is sent to the C64">Stop</button>}
      </div>
      {job.status === 'running' && job.needs && <div className="banner banner-warn" role="alert"><strong>Your turn:</strong> {job.needs}</div>}
      <ol className="steps">
        {job.steps.map((s, i) => (
          <li key={i} className={`step step-${s.status}`}>
            <span className="step-icon">{icon[s.status]}</span>
            <span>{s.name}</span>
            {s.detail && <span className="muted"> — {s.detail}</span>}
          </li>
        ))}
      </ol>
      {job.error && <div className="error-text">{job.error}</div>}
    </div>
  )
}

export function ActivityFeed({ entries, limit = 12 }: { entries: AuditEntry[]; limit?: number }) {
  if (!entries.length) return <Empty>No actions yet.</Empty>
  return (
    <ul className="feed">
      {entries.slice(0, limit).map((e) => (
        <li key={e.id} className={e.success ? '' : 'feed-fail'}>
          <span className={`feed-src src-${e.source}`}>{e.source}</span>
          <span className="feed-op">{e.userCommand ? `“${e.userCommand}”` : e.operation}</span>
          <span className="muted feed-meta">
            {e.userCommand ? e.operation + ' · ' : ''}{Math.round(e.durationMs)} ms
          </span>
          {e.error && <div className="error-text small">{e.error}</div>}
        </li>
      ))}
    </ul>
  )
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

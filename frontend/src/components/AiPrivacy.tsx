import { useEffect, useState } from 'react'
import { manualsApi } from '../services/manualsApi'
import type { Privacy } from '../services/manualsApi'
import { Manuals } from './QuickCard'

/** What leaves this computer, when, and to whom. */
export function AiPrivacy() {
  const [p, setP] = useState<Privacy | null>(null)
  useEffect(() => { manualsApi.privacy().then(setP).catch(() => {}) }, [])
  if (!p) return null
  return (
    <details><summary>What is sent, and when</summary>
      <p>{p.ai ? `Sent to ${p.ai}${p.search ? `. Questions are also looked up with ${p.search}` : ''}.` : 'No AI is set up, so nothing is sent to one.'}</p>
      <table className="keys-table"><thead><tr><th>Feature</th><th>When</th><th>What is sent</th></tr></thead>
        <tbody>{p.rows.map((r) => <tr key={r.what}><td>{r.what}</td><td>{r.when}</td><td>{r.sent}</td></tr>)}</tbody></table>
      <p>Never sent: {p.never.join(', ').toLowerCase()}.</p>
      <p className="muted small">Manuals about the C64 itself, for questions that are not about one game:</p>
      <Manuals gameId={null} />
    </details>
  )
}

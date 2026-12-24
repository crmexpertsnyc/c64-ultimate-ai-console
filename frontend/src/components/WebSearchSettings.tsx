import { useEffect, useState } from 'react'
import { api, errorMessage } from '../services/api'
import type { AiCosts, SearchEngine } from '../services/api'
import { CLAUDE_MODELS, modelName, money } from '../services/money'
import type { Settings } from '../shared/types'
import { useToast } from './Toasts'

/** 💰 What the AI features have cost so far this month (estimates). */
export function AiSpending({ costs }: { costs: AiCosts }) {
  const m = costs.month
  return (
    <div className="ai-spend">
      <div className="ai-spend-total"><span className="muted small">AI spending this month (estimate)</span>
        <strong>{money(m.usd)}</strong><span className="muted small">{money(m.todayUsd)} today</span></div>
      <div className="small">
        <div>🤖 Claude: {money(m.claudeUsd)} · {m.claudeCalls} request{m.claudeCalls === 1 ? '' : 's'}{m.claudeSearches ? `, ${m.claudeSearches} web searches` : ''}</div>
        <div>🔎 Brave: {money(m.braveUsd)} · {m.braveSearches} search{m.braveSearches === 1 ? '' : 'es'} (Brave gives ${costs.braveFreeUsd} of free credit a month)</div>
        <div className="muted">Counts every AI feature{m.since ? ` since ${m.since}` : ''}. Your bill:{' '}
          <a href="https://platform.claude.com/cost" target="_blank" rel="noopener noreferrer">Claude ↗</a>{' · '}
          <a href="https://api-dashboard.search.brave.com" target="_blank" rel="noopener noreferrer">Brave ↗</a>
          {!m.complete && ' · some requests used a model whose price the app does not know'}</div>
      </div>
    </div>
  )
}

/** 🔎 Who searches the web for questions, which model reads the results, and what each choice costs. */
export function WebSearchSettings({ s, draft, set, mainModel, costs }: {
  s: Settings; draft: Settings; set: (k: string, v: unknown) => void; mainModel: string; costs: AiCosts | null
}) {
  const toast = useToast()
  const v = (k: string) => (k in draft ? draft[k] : s[k])
  const engine: SearchEngine = v('ASK_WEB_SEARCH') === false ? 'off' : v('WEB_SEARCH_ENGINE') === 'claude' ? 'claude' : 'brave'
  const own: string = v('WEB_SEARCH_MODEL') || ''
  const model = own || mainModel
  const [most, setMost] = useState(String(v('WEB_SEARCH_MAX') ?? 3))
  useEffect(() => setMost(String(s.WEB_SEARCH_MAX ?? 3)), [s.WEB_SEARCH_MAX])
  const pick = (e: SearchEngine) => { set('ASK_WEB_SEARCH', e !== 'off'); if (e !== 'off') set('WEB_SEARCH_ENGINE', e) }
  const about = (e: SearchEngine, m: string) => {
    const usd = costs?.estimates[e][m]
    return usd == null ? 'price unknown' : `about ${money(usd)}`
  }
  const hasBrave = s.BRAVE_API_KEY_SET || !!draft.BRAVE_API_KEY
  const choices: { id: SearchEngine; title: string; text: string }[] = [
    { id: 'brave', title: 'Brave Search', text: `One search, then Claude reads short summaries. ${costs ? money(costs.searchUsd.brave) : '…'} per search. ${hasBrave ? 'Your key is set.' : 'Needs a Brave key.'}` },
    { id: 'claude', title: 'Claude search', text: `Claude searches and reads the pages itself. ${costs ? money(costs.searchUsd.claude) : '…'} per search, plus more reading. Uses your Claude key.` },
    { id: 'off', title: 'No web search', text: 'Claude answers from what it already knows. It can miss new games.' },
  ]
  return (
    <fieldset className="websearch">
      <legend>🔎 Web search for your questions</legend>
      <div className="websearch-choices">
        {choices.map((c) => (
          <label key={c.id} className={`websearch-choice ${engine === c.id ? 'on' : ''}`}>
            <input type="radio" name="websearch" checked={engine === c.id} onChange={() => pick(c.id)} />
            <span><strong>{c.title}</strong><span className="websearch-price">{about(c.id, c.id === 'off' ? mainModel : model)} <small>per question</small></span>
              <span className="muted small">{c.text}</span></span>
          </label>
        ))}
      </div>
      <div className="form-grid">
        {engine !== 'off' && (
          <label className="field field-wide"><span>Model for answers that use the web</span>
            <select value={own} onChange={(e) => set('WEB_SEARCH_MODEL', e.target.value)}>
              <option value="">Same as above: {modelName(mainModel)} ({about(engine, mainModel)} per question)</option>
              {own && !(own in CLAUDE_MODELS) && <option value={own}>{own}</option>}
              {Object.entries(CLAUDE_MODELS).map(([id, label]) => <option key={id} value={id}>{label} ({about(engine, id)} per question)</option>)}
            </select></label>
        )}
        {engine === 'claude' && (
          <label className="field"><span>Most searches per question</span>
            <input type="number" min={1} max={10} value={most} onChange={(e) => {
              setMost(e.target.value)
              const n = Number(e.target.value)
              if (Number.isInteger(n) && n >= 1 && n <= 10) set('WEB_SEARCH_MAX', n)
            }} /></label>
        )}
        <label className="field field-wide"><span>Brave Search API key {s.BRAVE_API_KEY_SET ? '(set)' : '(none)'}</span>
          <input type="password" value={draft.BRAVE_API_KEY ?? ''} placeholder={s.BRAVE_API_KEY_SET ? '•••••• (unchanged)' : 'from brave.com/search/api'}
            onChange={(e) => set('BRAVE_API_KEY', e.target.value.trim())} autoComplete="new-password" /></label>
      </div>
      {engine === 'brave' && !hasBrave && <p className="small error-text">Brave needs a key. Until you add one, questions are answered without the web.</p>}
      <p className="muted small">Game guides, details, picks and the weekly event search always use Brave, and only when its key is set and web search is on.
        They use the model chosen here too. Prices are list prices from {costs?.pricesAsOf ?? '…'}; real costs vary with the question.</p>
      {hasBrave && (
        <button type="button" className="btn btn-sm" title="Runs one Brave search with the typed key, or the saved one" onClick={async () => {
          try {
            const r = await api.testSearch(draft.BRAVE_API_KEY || undefined)
            toast(r.ok ? `🔎 Brave Search works (${r.results} results, e.g. “${r.sample}”)` : `Brave Search: ${r.error}`, r.ok ? 'ok' : 'error')
          } catch (e) { toast(errorMessage(e), 'error') }
        }}>Test Brave{costs ? ` (${money(costs.searchUsd.brave)})` : ''}</button>
      )}
    </fieldset>
  )
}

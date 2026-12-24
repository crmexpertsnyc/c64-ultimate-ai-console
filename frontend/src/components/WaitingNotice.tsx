import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useVisiblePoll } from '../hooks/useVisiblePoll'
import { communityApi } from '../services/communityApi'
import { platformApi } from '../services/platformApi'

/** On every page: something waits for a yes or no (an AI agent's request, results that others shared). */
export function WaitingNotice() {
  const [asks, setAsks] = useState(0)
  const [files, setFiles] = useState(0)
  const load = useCallback(async () => {
    const [a, b] = await Promise.allSettled([platformApi.agentRequests(), communityApi.shared()])
    if (a.status === 'fulfilled') setAsks(a.value.requests.filter((r) => r.state === 'waiting').length)
    if (b.status === 'fulfilled') setFiles(b.value.items.filter((r) => r.state === 'waiting').length)
  }, [])
  useEffect(() => {
    load().catch(() => {})
    const again = () => { load().catch(() => {}) }
    window.addEventListener('waiting-changed', again)
    return () => window.removeEventListener('waiting-changed', again)
  }, [load])
  useVisiblePoll(load, 60000)
  return (
    <span role="status" className="waiting-notice">
      {asks > 0 && <Link className="btn btn-sm btn-primary" to="/files">{asks === 1 ? 'An agent asks' : `${asks} agent requests`}</Link>}
      {files > 0 && <Link className="btn btn-sm" to="/compatibility#shared">{files === 1 ? 'Shared results to look at' : `${files} files to look at`}</Link>}
    </span>
  )
}

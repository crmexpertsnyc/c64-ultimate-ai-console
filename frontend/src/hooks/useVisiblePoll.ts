import { useEffect, useRef } from 'react'

/** Calls ``fn`` every ``ms`` while the page is visible and ``on`` is true. After an error it waits longer, up to 30 s. */
export function useVisiblePoll(fn: () => Promise<unknown>, ms: number, on = true) {
  const latest = useRef(fn)
  latest.current = fn
  useEffect(() => {
    if (!on) return
    let timer = 0
    let stopped = false
    let wait = ms
    const tick = async () => {
      if (!document.hidden) {
        try { await latest.current(); wait = ms } catch { wait = Math.min(wait * 2, 30_000) }
      }
      if (!stopped) timer = window.setTimeout(tick, wait)
    }
    timer = window.setTimeout(tick, ms)
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [ms, on])
}

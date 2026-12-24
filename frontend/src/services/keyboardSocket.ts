/**
 * Live keyboard channel (WS /ws/keyboard): sends what is held after every change. The server lets go of
 * everything when the page closes or the connection drops.
 */
let ws: WebSocket | null = null
let waiting: string[] = []
let onError: (msg: string) => void = () => {}

export function setKeyboardErrorHandler(fn: (msg: string) => void) {
  onError = fn
}

/** Hold this key or combination ('' = nothing). 'restore' is tapped. */
export function holdKeys(key: string) {
  if (ws?.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ key }))
    return
  }
  waiting.push(key)
  if (ws && ws.readyState === WebSocket.CONNECTING) return
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const sock = new WebSocket(`${proto}://${location.host}/ws/keyboard`)
  sock.onopen = () => {
    waiting.forEach((k) => sock.send(JSON.stringify({ key: k })))
    waiting = []
  }
  sock.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data)
      if (msg.type === 'error') onError(msg.detail)
    } catch { /* ignored */ }
  }
  sock.onclose = () => {
    if (ws !== sock) return
    ws = null
    waiting = []
  }
  ws = sock
}

export function closeKeyboard() {
  ws?.close()
  ws = null
  waiting = []
}

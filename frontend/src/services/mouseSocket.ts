/**
 * Live mouse channel (WS /ws/mouse). Moves arrive far faster than the C64 can use them, so they are added up
 * and sent about 60 times a second; clicks keep their place between the moves. The server lets go of every
 * button when the page closes or the connection drops.
 */
export type MouseButtonName = 'left' | 'right' | 'middle'
export type MouseOp = ['move', number, number] | ['wheel', number] | ['press' | 'release' | 'tap', MouseButtonName]

/** Turns fractional movement into whole steps, keeping the rest for the next move. */
export class Remainder {
  private rest = 0
  take(delta: number): number {
    this.rest += delta
    const whole = Math.trunc(this.rest)
    this.rest -= whole
    return whole
  }
}

/** Adds an operation to the queue, merging it with the last one when both are moves (or wheel turns). */
export function addOp(ops: MouseOp[], op: MouseOp): void {
  const last = ops[ops.length - 1]
  if (op[0] === 'move' && last?.[0] === 'move') {
    last[1] += op[1]
    last[2] += op[2]
  } else if (op[0] === 'wheel' && last?.[0] === 'wheel') {
    last[1] += op[1]
  } else {
    ops.push([...op] as MouseOp)
  }
}

let ws: WebSocket | null = null
let ops: MouseOp[] = []
let timer: number | undefined
let onError: (msg: string) => void = () => {}

export function setMouseErrorHandler(fn: (msg: string) => void) {
  onError = fn
}

function flush() {
  timer = undefined
  if (!ops.length || ws?.readyState !== WebSocket.OPEN) return
  ws.send(JSON.stringify({ ops }))
  ops = []
}

function open() {
  if (ws && ws.readyState <= WebSocket.OPEN) return
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const sock = new WebSocket(`${proto}://${location.host}/ws/mouse`)
  sock.onopen = flush
  sock.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data)
      if (msg.type === 'error') onError(msg.detail)
    } catch { /* ignored */ }
  }
  sock.onclose = () => {
    if (ws !== sock) return
    ws = null
    ops = []
  }
  ws = sock
}

function send(op: MouseOp) {
  open()
  addOp(ops, op)
  timer ??= window.setTimeout(flush, 16)
}

export const mouse = {
  move: (dx: number, dy: number) => { if (dx || dy) send(['move', dx, dy]) },
  wheel: (clicks: number) => { if (clicks) send(['wheel', clicks]) },
  button: (transition: 'press' | 'release' | 'tap', button: MouseButtonName) => send([transition, button]),
}

export function closeMouse() {
  window.clearTimeout(timer)
  timer = undefined
  flush()
  ws?.close()
  ws = null
  ops = []
}

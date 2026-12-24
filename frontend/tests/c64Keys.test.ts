import assert from 'node:assert/strict'
import { test } from 'node:test'
import { C64Keys } from '../src/services/c64Keys.ts'

/** Presses/releases keys and returns the states sent to the C64. "+x" = down, "-x" = up, "S"/"C" prefix = Shift/Ctrl held. */
function run(steps: [string, string, { shift?: boolean; ctrl?: boolean; alt?: boolean; altGr?: boolean; repeat?: boolean }?][]) {
  const k = new C64Keys(), out: string[] = []
  for (const [dir, key, m = {}] of steps) {
    const code = key === 'Tab' ? 'Tab' : `Key${key}`.toUpperCase()
    const r = k.event({ key, code, repeat: !!m.repeat, shiftKey: !!m.shift, ctrlKey: !!m.ctrl || !!m.altGr, altKey: !!m.alt || !!m.altGr,
      metaKey: false, getModifierState: (n) => n === 'AltGraph' && !!m.altGr }, dir === 'down')
    if (r.state !== null) out.push(r.state)
  }
  return out
}

test('overlapping keys give each letter once', () => {
  assert.deepEqual(run([['down', 'h'], ['down', 'e'], ['up', 'h'], ['up', 'e']]), ['h', 'e', ''])
  assert.deepEqual(run([['down', 'h'], ['down', 'e'], ['up', 'e'], ['up', 'h']]), ['h', 'e', ''])
})

test('characters use the C64 combination, not the PC one', () => {
  assert.deepEqual(run([['down', 'Shift', { shift: true }], ['down', ':', { shift: true }], ['up', ':', { shift: true }], ['up', 'Shift']]),
    ['left_shift', ':', 'left_shift', ''])
  assert.deepEqual(run([['down', '+', { shift: true }]]), ['plus'])
  assert.deepEqual(run([['down', 'A', { shift: true }]]), ['left_shift+a'])
  assert.deepEqual(run([['down', 'A']]), ['a'])                    // Caps Lock
  assert.deepEqual(run([['down', '@', { altGr: true }]]), ['@'])   // European keyboards
})

test('Commodore key, CTRL and RUN/STOP', () => {
  assert.deepEqual(run([['down', 'Control', { ctrl: true }], ['down', 'c', { ctrl: true }], ['up', 'c', { ctrl: true }], ['up', 'Control']]),
    ['commodore', 'commodore+c', 'commodore', ''])
  assert.deepEqual(run([['down', 'Tab'], ['down', '2'], ['up', '2'], ['up', 'Tab']]), ['ctrl', 'ctrl+2', 'ctrl', ''])
  assert.deepEqual(run([['down', 'Escape'], ['up', 'Escape']]), ['run_stop', ''])
  assert.deepEqual(run([['down', 'ArrowLeft', { shift: true }]]), ['cursor_left'])
  assert.deepEqual(run([['down', 'F1', { shift: true }]]), ['left_shift+f1'])
})

test('holding a key sends it once, unknown keys nothing', () => {
  assert.deepEqual(run([['down', 'x'], ['down', 'x', { repeat: true }], ['up', 'x']]), ['x', ''])
  assert.deepEqual(run([['down', 'ü'], ['up', 'ü'], ['down', 'x', { alt: true }]]), [])
})

test('clear lets go once', () => {
  const k = new C64Keys()
  k.event({ key: 'a', code: 'KeyA', shiftKey: false, ctrlKey: false, altKey: false, metaKey: false }, true)
  assert.equal(k.clear(), '')
  assert.equal(k.clear(), null)
})

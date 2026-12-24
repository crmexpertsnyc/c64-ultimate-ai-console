import assert from 'node:assert/strict'
import { test } from 'node:test'
import '../public/emulator/gamepad-map.js'

type Pad = { id: string; index: number; connected: boolean; mapping: string; axes: number[]; buttons: { pressed: boolean }[] }
const std = (globalThis as unknown as { c64StandardPad: (p: Pad | null) => Pad }).c64StandardPad
const UP = 12, DOWN = 13, LEFT = 14, RIGHT = 15

/** The user's "USB GamePad" (0e8f:3013): 13 buttons, 10 axes, D-pad centred at 3.29. */
const usb = (down: number[] = [], axes: Record<number, number> = {}): Pad => ({
  id: 'USB GamePad (Vendor: 0e8f Product: 3013)', index: 1, connected: true, mapping: '',
  axes: Array.from({ length: 10 }, (_, i) => axes[i] ?? (i === 9 ? 3.2857 : 0)),
  buttons: Array.from({ length: 13 }, (_, i) => ({ pressed: down.includes(i) })),
})
const held = (p: Pad) => std(p).buttons.flatMap((b, i) => (b.pressed ? [i] : []))

test('nothing is held at rest', () => {
  assert.deepEqual(held(usb()), [])
  assert.deepEqual(held(usb([], { 9: 0 })), []) // before the first report
})

test('hat D-pad, all eight directions', () => {
  const want = [[UP], [UP, RIGHT], [RIGHT], [DOWN, RIGHT], [DOWN], [DOWN, LEFT], [LEFT], [UP, LEFT]]
  want.forEach((w, i) => assert.deepEqual(held(usb([], { 9: -1 + (i * 2) / 7 })), w))
})

test('D-pad on the first two axes', () => {
  assert.deepEqual(held(usb([], { 0: -1 })), [LEFT])
  assert.deepEqual(held(usb([], { 0: 1, 1: -1 })), [UP, RIGHT])
  assert.deepEqual(held(usb([], { 1: 1 })), [DOWN])
})

test('each main button fires; button 13 is not "up"', () => {
  for (const b of [0, 2, 3]) assert.deepEqual(held(usb([b])), [0])
  assert.deepEqual(held(usb([1])), [1])
  assert.deepEqual(held(usb([9])), [9])
  assert.deepEqual(held(usb([12])), [])
})

test('standard pads and empty slots are left alone', () => {
  const xbox = { ...usb([2]), mapping: 'standard' }
  assert.equal(std(xbox), xbox)
  assert.equal(std(null), null)
})

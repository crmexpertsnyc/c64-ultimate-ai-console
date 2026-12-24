import assert from 'node:assert/strict'
import { test } from 'node:test'
import { Remainder, addOp } from '../src/services/mouseSocket.ts'
import type { MouseOp } from '../src/services/mouseSocket.ts'

test('moves are added up, clicks keep their place', () => {
  const ops: MouseOp[] = []
  const first: MouseOp = ['move', 1, 2]
  addOp(ops, first)
  addOp(ops, ['move', 3, -1])
  addOp(ops, ['press', 'left'])
  addOp(ops, ['move', 5, 0])
  addOp(ops, ['release', 'left'])
  addOp(ops, ['wheel', 1])
  addOp(ops, ['wheel', 2])
  assert.deepEqual(ops, [['move', 4, 1], ['press', 'left'], ['move', 5, 0], ['release', 'left'], ['wheel', 3]])
  assert.deepEqual(first, ['move', 1, 2])      // the caller's operation is not changed
})

test('slow movement is not lost to rounding', () => {
  const r = new Remainder()
  let sum = 0
  for (let i = 0; i < 10; i++) sum += r.take(0.25)
  assert.equal(sum, 2)
  assert.equal(r.take(-0.5), 0)
  assert.equal(r.take(-1), -1)
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { DiskPromptWatch, answerPrompt, bundleIndex, fileOfBundle, mayChange, readDiskPrompt } from '../src/services/diskPrompt.ts'

const sides = [['1', 'A'], ['1', 'B'], ['2', 'A']].map(([d, s], n) => ({ number: n + 1, disk: Number(d), side: s }))
const plain = [1, 2, 3].map((n) => ({ number: n, disk: n, side: null }))
const save = { number: 91, disk: null, side: null, role: 'save' }

test('questions are read', () => {
  const cases: [string, string, number | null, string | null][] = [
    ['PLEASE INSERT DISK 2 / AND PRESS SPACE', 'disk', 2, null], ['INSERT DISK TWO SIDE B', 'disk', 2, 'B'], ['TURN DISK OVER', 'flip', null, null],
    ['FLIP THE DISK AND PRESS FIRE', 'flip', null, null], ['INSERT SIDE 2', 'disk', null, 'B'], ['BITTE DISKETTE 2 EINLEGEN', 'disk', 2, null],
    ['INSERT YOUR SAVE DISK', 'save', null, null], ['INSERT DATA DISK IN DRIVE 8', 'save', null, null], ['PLEASE INSERT THE CORRECT DISK', 'unclear', null, null]]
  for (const [text, kind, disk, side] of cases) {
    const p = readDiskPrompt(text)
    assert.deepEqual([p?.kind, p?.disk, p?.side], [kind, disk, side], text)
  }
  assert.equal(readDiskPrompt('PLEASE INSERT DISK 2 / AND PRESS SPACE')?.key, 'SPACE')
})

test('other text is not a question', () => {
  for (const t of ['LOAD"$",8 / SEARCHING FOR $', 'THE DISK TWO GAMES MAGAZINE', 'DO NOT INSERT ANOTHER DISK', 'SCORE 2000 SIDE 2', 'PRESS FIRE TO START']) assert.equal(readDiskPrompt(t), null, t)
})

test('the right file, or a reason', () => {
  const ask = (t: string, disks: typeof plain | typeof sides, now: number) => answerPrompt(readDiskPrompt(t)!, disks, now)
  assert.deepEqual(ask('INSERT DISK 2', sides, 1), { ok: true, number: 3 })
  assert.deepEqual(ask('INSERT DISK 2 SIDE B', sides, 1), { ok: false, why: 'missing' })
  assert.deepEqual(ask('TURN DISK OVER', sides, 1), { ok: true, number: 2 })
  assert.deepEqual(ask('TURN DISK OVER', sides, 3), { ok: false, why: 'missing' })
  assert.deepEqual(ask('TURN DISK OVER', plain, 1), { ok: false, why: 'unclear' })
  assert.deepEqual(ask('INSERT DISK 2', plain, 2), { ok: false, why: 'inserted' })
  assert.deepEqual(ask('INSERT DISK 7', plain, 2), { ok: false, why: 'missing' })
  assert.deepEqual(answerPrompt(readDiskPrompt('INSERT SAVE DISK')!, [...plain, save], 1), { ok: false, why: 'save', choices: [91] })
})

const run = (w: DiskPromptWatch, texts: (string | null)[], start = 0, frozen = false) => {
  let last = null
  texts.forEach((t, i) => { last = w.update(t === null ? null : { at: frozen ? 1 : start + i + 1, text: t }, plain, 1, (start + i) * 1000) })
  return last as ReturnType<DiskPromptWatch['update']>
}
const ok = { allowed: true, tested: true, writable: false, loading: false }

test('sure only after several new pictures', () => {
  const w = new DiskPromptWatch()
  assert.equal(run(w, ['INSERT DISK 2'])?.sure, false)
  assert.equal(run(w, ['INSERT DISK 2', 'INSERT DISK 2'], 1)?.sure, true)
})

test('a repeated question gives one change, and again after it was gone', () => {
  const w = new DiskPromptWatch()
  assert.ok(mayChange(run(w, Array(4).fill('INSERT DISK 2')), ok))
  w.handled()
  assert.equal(run(w, Array(4).fill('INSERT DISK 2'), 4), null)
  assert.ok(mayChange(run(w, ['LEVEL 3', ...Array(4).fill('INSERT DISK 2')], 8), ok))
})

test('a frozen picture proves nothing', () => assert.equal(run(new DiskPromptWatch(), Array(9).fill('INSERT DISK 2'), 0, true), null))

test('a key press starts the count again', () => {
  const w = new DiskPromptWatch()
  run(w, Array(3).fill('INSERT DISK 2'))
  assert.equal(w.update({ at: 9, text: 'INSERT DISK 2' }, plain, 1, 4000, true)?.sure, false)
})

test('never by itself: not allowed, untested, writable, loading, missing, save, unclear', () => {
  const seen = run(new DiskPromptWatch(), Array(4).fill('INSERT DISK 2'))
  for (const off of [{ allowed: false }, { tested: false }, { writable: true }, { loading: true }]) assert.equal(mayChange(seen, { ...ok, ...off }), false)
  for (const t of ['INSERT DISK 9', 'INSERT SAVE DISK', 'INSERT THE OTHER DISK']) assert.equal(mayChange(run(new DiskPromptWatch(), Array(4).fill(t)), ok), false, t)
})

test('programs in the list do not shift the disks', () => {
  const files = [{ format: 'prg' }, { format: 'd64' }, { format: 'd64' }]
  assert.deepEqual([0, 1, 2].map((n) => bundleIndex(files, n)), [-1, 0, 1])
  assert.deepEqual([0, 1].map((d) => fileOfBundle(files, d)), [1, 2])
})

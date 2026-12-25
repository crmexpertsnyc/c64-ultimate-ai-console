import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { nextFocus, rank } from '../src/services/focus.ts'

test('Tab stays inside a dialog at both edges', () => {
  assert.equal(nextFocus(3, 2, false), 0)
  assert.equal(nextFocus(3, 0, true), 2)
  assert.equal(nextFocus(3, 1, false), null)
  assert.equal(nextFocus(3, -1, false), 0)
  assert.equal(nextFocus(3, -1, true), 2)
  assert.equal(nextFocus(0, -1, false), -1)
})

test('the Ctrl+K list finds by the start of words and needs every word', () => {
  assert.ok(rank('dev', 'Devices') > rank('dev', 'My devices'))
  assert.ok(rank('my dev', 'My devices') > 0)
  assert.equal(rank('dev xyz', 'Devices'), 0)
  assert.ok(rank('drives', 'Devices', 'Machines, drives') > 0)
  assert.ok(rank('', 'Anything') > 0)
})

const css = readFileSync(new URL('../src/styles.css', import.meta.url), 'utf8')
const hex = (name: string) => css.match(new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`))![1]
const light = (c: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
const contrast = (a: string, b: string) => {
  const [hi, lo] = [light(a), light(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

test('text can be read on every surface (WCAG AA, 4.5 to 1)', () => {
  for (const text of ['text', 'muted', 'ok', 'warn', 'bad', 'info']) {
    for (const on of ['bg', 'bg-2', 'card', 'card-2']) {
      const got = contrast(hex(text), hex(on))
      assert.ok(got >= 4.5, `${text} on ${on}: ${got.toFixed(2)}`)
    }
  }
  assert.ok(contrast('#ffffff', hex('button')) >= 4.5)
})

test('text on a TV is at least 16 px, and movement stops when asked', () => {
  assert.match(css, /\.tv \{[^}]*font-size: clamp\(16px/)
  for (const small of ['tv-sub', 'tv-hint']) assert.match(css, new RegExp(`\\.${small} \\{[^}]*font-size: 1em`))
  assert.match(css, /prefers-reduced-motion: reduce/)
})

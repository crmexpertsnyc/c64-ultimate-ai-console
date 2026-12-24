import assert from 'node:assert/strict'
import test from 'node:test'
import { colorAsm, colorBasic, diff, explainStop, nextLine } from '../src/services/studioText.ts'

test('coloring never changes the text', () => {
  for (const l of ['10 PRINT "{clr}HI:GOTO"; A$:GOTO 20', '20 REM PRINT 5', '30 DATA A,"B:C",1:PRINT X', '', '  abc', '40 PRINT "{open'])
    assert.equal(colorBasic(l).map((p) => p.text).join(''), l)
  for (const l of ["loop:   LDA #$01  ; load", '.text "A;B",0', "LDX #'A'", "'", '  %10', 'x = 5 * (2+1)'])
    assert.equal(colorAsm(l).map((p) => p.text).join(''), l)
  const kinds = colorBasic('10 PRINT "GOTO":DATA GOTO')
  assert.deepEqual(kinds.filter((p) => p.kind === 'word').map((p) => p.text), ['PRINT', 'DATA'])
  assert.equal(colorAsm('LDA #1 ; x')[0].kind, 'word')
})
test('differences between two versions', () => {
  assert.deepEqual(diff('A\nB\nC\n', 'A\nX\nC\nD\n').map((r) => r.kind[0] + r.text), ['sA', 'oB', 'nX', 'sC', 'nD'])
  assert.ok(diff('A\n', 'A\n').every((r) => r.kind === 'same'))
  const long = Array.from({ length: 2500 }, (_, i) => String(i))
  assert.equal(diff(long.join('\n'), [...long.slice(0, 1200), 'new', ...long.slice(1200)].join('\n')).filter((r) => r.kind !== 'same').length, 1)
})
test('helpers', () => {
  assert.equal(nextLine('10 A\n250 B\n'), 300)
  assert.equal(nextLine(''), 100)
  assert.match(explainStop('?OUT OF DATA ERROR IN 20'), /DATA/)
})

import assert from 'node:assert/strict'
import test from 'node:test'
import { isFilter, placeText, shownFilters } from '../src/services/places.ts'

const none = { app: 5, c64: 0, teensyrom: 0, 'only-app': 5, 'only-c64': 0, 'only-teensyrom': 0, nowhere: 0 }

test('a label says when only a part is there and when the place is away', () => {
  assert.equal(placeText({ place: 'app', connected: true, files: 2, of: 2 }), 'In my app')
  assert.equal(placeText({ place: 'c64', connected: false, files: 1, of: 2 }), 'On my C64 · 1 of 2 files · not connected')
  assert.equal(placeText({ place: 'c64', connected: true, files: null, of: 1, match: 'likely' }), 'Probably on my C64')
  assert.equal(placeText({ place: 'c64', connected: false, files: null, of: 1, match: 'version' }), 'Other version on my C64 · not connected')
  assert.equal(placeText({ place: 'teensyrom', connected: true, files: null, of: 2 }), 'On my TeensyROM')
  assert.equal(placeText({ place: 'teensyrom', connected: true, files: null, of: 1, match: 'likely' }), 'Probably on my TeensyROM')
  assert.equal(placeText({ place: 'teensyrom', connected: true, files: null, of: 1, match: 'version' }), 'Other version on my TeensyROM')
})

test('filters without games stay out of the way, except the C64 and the one that is picked', () => {
  assert.deepEqual(shownFilters(none, null), ['app', 'c64'])
  assert.deepEqual(shownFilters({ ...none, c64: 1 }, null), ['app', 'c64', 'only-app'])
  assert.deepEqual(shownFilters(none, 'nowhere'), ['app', 'c64', 'nowhere'])
})

test('an address with an unknown place is ignored', () => {
  assert.equal(isFilter('only-c64'), true)
  for (const x of ['usb', 'toString', '', null]) assert.equal(isFilter(x), false)
})

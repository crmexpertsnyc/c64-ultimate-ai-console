import assert from 'node:assert/strict'
import { test } from 'node:test'
import { matchesSite } from '../src/services/directory.ts'
import type { Site } from '../src/services/directory.ts'

const site: Site = { section: 'Reddit communities', name: 'Commodore 64', url: 'https://www.reddit.com/r/c64/', note: null, news: true, loads: false, store: false, state: null }

test('directory search: every word counts, in any order, and the use filter applies', () => {
  assert.equal(matchesSite(site, ''), true)
  assert.equal(matchesSite(site, 'reddit commodore'), true)
  assert.equal(matchesSite(site, 'reddit amiga'), false)
  assert.equal(matchesSite(site, '', 'news'), true)
  assert.equal(matchesSite(site, 'c64', 'loads'), false)
})

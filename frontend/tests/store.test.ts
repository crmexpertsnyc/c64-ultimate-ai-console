import assert from 'node:assert/strict'
import { test } from 'node:test'
import { gameKey, matchesFilters, offersFor, sortItems } from '../src/services/store.ts'
import type { StoreItem } from '../src/services/store.ts'

const item = (o: Partial<StoreItem>): StoreItem => ({ id: o.title ?? 'x', shop: 'psytronik', maker: 'M', title: 'T', url: 'https://x.y', price: 5, fullPrice: null,
  currency: 'USD', image: null, images: [], formats: [], stock: 'in', text: '', released: null, ...o })
const none = { q: '', shop: '', format: '', soldOut: false, sale: false }

test('editions of one game are found across shops', () => {
  assert.equal(gameKey("VAN HELSING (C64 Cartridge Collector's Edition) PRE-ORDER"), gameKey('Van Helsing – C64'))
  assert.notEqual(gameKey('Steel Ranger'), gameKey('Steel Ranger 2'))
  const a = item({ title: 'GP Cars' }), b = item({ title: 'GP Cars GOLD edition' })
  assert.deepEqual(offersFor(a, [a, b, item({ title: 'Other' })]), [b])
})

test('sold out games are hidden unless asked for', () => {
  const i = item({ title: 'Argus', maker: 'RGCD', stock: 'out' })
  assert.equal(matchesFilters(i, none), false)
  assert.equal(matchesFilters(i, { ...none, soldOut: true, q: 'rgcd arg' }), true)
})

test('prices in different currencies sort by value; unknown prices go last', () => {
  const l = [item({ title: 'gbp', price: 10, currency: 'GBP' }), item({ title: 'none', price: null }), item({ title: 'usd', price: 11 })]
  assert.deepEqual(sortItems(l, 'low').map((i) => i.title), ['usd', 'gbp', 'none'])
  assert.deepEqual(sortItems(l, 'high').map((i) => i.title), ['gbp', 'usd', 'none'])
})

test('the first screen mixes best sellers with every publisher', () => {
  const l = [item({ title: 'i2', shop: 'itch', rank: 2 }), item({ title: 'i1', shop: 'itch', rank: 1 }), item({ title: 'plain', shop: 'itch' }),
    item({ title: 'p1' }), item({ title: 'p2' }), item({ title: 'v1', shop: 'protovision' })]
  assert.deepEqual(sortItems(l, 'featured').map((i) => i.title), ['i1', 'p1', 'i2', 'v1', 'p2', 'plain'])
})
